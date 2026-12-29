"""Dual-brand FCM realtime doorbell push receiver and HTTP route handler for Bridge."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
import importlib.util
import logging
import sys
import time
from typing import Any

from aiohttp import ClientSession, web
from myhome_core.brand import BRANDS, MY_HOME, AppBrand, brand_for_operator

from ._storage_models import BridgeState, FcmState, OperatorAccount, clone_state
from .account import build_operator_client, clone_user_agent
from .events import EventBus
from .storage import BridgeStorage

LOGGER = logging.getLogger(__name__)

FCM_ABORT_AFTER_ERRORS = 3
FCM_WATCHDOG_INTERVAL_SEC = 120.0
FCM_RETRY_BACKOFFS = (900, 3600, 21600, 86400)
CALL_AUTO_END_SEC = 60.0

_ENDED_PUSH_TYPES = frozenset(
    {"CALL_END_ANSWERED_MOBILE", "CALL_END", "CALL_ENDED", "CALL_CANCEL", "CALL_INVALIDATED"}
)


def _b64_pad(value: str) -> str:
    return value + "=" * (-len(value) % 4)


def _normalize_push_header(header: str, label: str) -> str:
    for segment in header.split(";"):
        name, sep, payload = segment.strip().partition("=")
        if sep and name == label:
            return f"{label}={_b64_pad(payload.strip())}"
    bare = header.strip()
    if not bare or "=" in bare.rstrip("="):
        return header
    return f"{label}={_b64_pad(bare)}"


def _patch_push_headers(client: Any) -> Callable[[], None]:
    """Patch Web Push header parsing on a single client instance and return a restore hook."""
    original = client._handle_data_message

    def _wrapped(msg: Any) -> Any:
        for item in msg.app_data:
            if item.key == "crypto-key":
                item.value = _normalize_push_header(item.value, "dh")
            elif item.key == "encryption":
                item.value = _normalize_push_header(item.value, "salt")
        return original(msg)

    client._handle_data_message = _wrapped

    def _restore() -> None:
        if getattr(client, "_handle_data_message", None) is _wrapped:
            client._handle_data_message = original

    return _restore


def _is_truthy_flag(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return isinstance(value, str) and value.strip().lower() in {"1", "true", "yes"}


def _first_str(data: Mapping[str, Any], *keys: str) -> str | None:
    for key in keys:
        val = data.get(key)
        if val is not None and not isinstance(val, bool):
            text = str(val).strip()
            if text:
                return text
    return None


def _classify_push(data: Mapping[str, Any]) -> tuple[str, str | None, bool] | None:
    push_type = (_first_str(data, "PushType", "google.c.a.m_l") or "").upper()
    invalidated = _is_truthy_flag(data.get("CallInvalidated") or data.get("callInvalidated"))
    if invalidated:
        return "doorbell.ended", "invalidated", True
    if push_type == "CALL_END_ANSWERED_MOBILE":
        return "doorbell.ended", "answered_elsewhere", False
    if push_type in _ENDED_PUSH_TYPES:
        return "doorbell.ended", "cancelled", False
    if push_type == "CALL_INCOMING":
        return "doorbell.ring", None, False
    return None


def parse_fcm_call_payload(notification: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Parse an operator FCM notification into a doorbell.ring or doorbell.ended payload."""
    data = notification.get("data") if isinstance(notification, Mapping) else None
    classified = _classify_push(data) if isinstance(data, Mapping) else None
    if classified is None or not isinstance(data, Mapping):
        return None
    event_name, reason, invalidated = classified
    payload: dict[str, Any] = {
        "call_id": _first_str(data, "Call-ID", "callId", "call_id"),
        "camera_id": _first_str(data, "CameraId", "cameraId", "camera_id"),
        "place_id": _first_str(data, "PlaceId", "placeId", "place_id"),
        "access_control_id": _first_str(
            data, "AccessControlId", "accessControlId", "access_control_id"
        ),
        "entrance_id": _first_str(data, "EntranceId", "entranceId", "entrance_id"),
        "address": _first_str(data, "address", "Address", "GateName", "gateName"),
        "gate_name": _first_str(data, "GateName", "gateName", "gate_name"),
        "apartment": _first_str(data, "Apartment", "apartment"),
        "allow_open": data.get("AllowOpen", data.get("allowOpen")),
        "call_started": data.get("CallStarted", data.get("callStarted")),
        "call_invalidated": invalidated,
    }
    if reason is not None:
        payload["reason"] = reason
    return {"event": event_name, "data": payload}


def resolve_account_brand(account: OperatorAccount | None) -> AppBrand:
    """Resolve AppBrand (`ntk-myhome` or `myhome-3b9cc`) from persisted operator account."""
    if account is None:
        return MY_HOME
    if account.brand_hint in BRANDS:
        return BRANDS[account.brand_hint]
    return brand_for_operator(account.operator_id) or MY_HOME


def _load_firebase_messaging() -> tuple[Any, Any, Any] | None:
    try:
        from firebase_messaging import FcmPushClient, FcmPushClientConfig, FcmRegisterConfig
    except Exception as err:  # noqa: BLE001
        LOGGER.warning("FCM dependency unavailable (%s)", type(err).__name__)
        return None
    return FcmPushClient, FcmPushClientConfig, FcmRegisterConfig


def _check_fcm_available() -> bool:
    if "firebase_messaging" in sys.modules:
        return sys.modules["firebase_messaging"] is not None
    try:
        return importlib.util.find_spec("firebase_messaging") is not None
    except (ImportError, ValueError):
        return False


class FcmListener:
    """Manage dual-brand FCM connection, circuit breaker, push binding, and call events."""

    def __init__(
        self,
        *,
        storage: BridgeStorage,
        event_bus: EventBus,
        session_getter: Callable[[], ClientSession | None] | None = None,
        client_factory: Callable[[OperatorAccount], Any] | None = None,
        api_base_url: str | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._storage = storage
        self._event_bus = event_bus
        self._session_getter = session_getter
        self._client_factory = client_factory
        self._api_base_url = api_base_url
        self._clock = clock
        self._client: Any = None
        self._restore_headers: Callable[[], None] | None = None
        self._bound_client: Any = None
        self._fcm_token: str | None = None
        self._transition_lock = asyncio.Lock()
        self._stopping = False
        self._available: bool | None = None
        self._state = "stopped"
        self._brand: AppBrand | None = None
        self._last_error: str | None = None
        self._last_event_at: str | None = None
        self._next_probe_at: float | None = None
        self._backoff_index = 0
        self._binding_pending = False
        self._watchdog_task: asyncio.Task[None] | None = None
        self._auto_end_handles: dict[str, asyncio.TimerHandle] = {}
        self._bg_tasks: set[asyncio.Task[Any]] = set()

    def status(self) -> dict[str, Any]:
        """Return safe non-secret FCM status summary."""
        fcm, account = self._storage.state.fcm, self._storage.state.account
        available = _check_fcm_available() if self._available is None else self._available
        brand_code = self._brand.code if self._brand else (
            resolve_account_brand(account).code if account else None
        )
        return {
            "available": available, "enabled": fcm.enabled, "state": self._state,
            "brand": brand_code, "last_error": self._last_error,
            "last_event_at": self._last_event_at,
        }

    async def async_start(self) -> None:
        """Start realtime FCM listener when enabled and operator account is connected."""
        self._stopping = False
        if not self._storage.state.fcm.enabled or self._storage.state.account is None:
            self._state = "disabled" if not self._storage.state.fcm.enabled else "stopped"
            self._last_error = None
            return
        async with self._transition_lock:
            if self._stopping:
                return
            if self._client is not None and self._client.is_started():
                return
            await self._async_connect()
            if self._stopping:
                await self._async_disconnect()
                return
            if self._state != "unavailable" and self._watchdog_task is None:
                self._watchdog_task = asyncio.create_task(self._watchdog_loop())

    async def async_stop(
        self, *, clear_credentials: bool = False, unregister: bool = False
    ) -> bool:
        """Stop FCM tasks and socket without wiping stored creds unless requested."""
        self._stopping = True
        self._cancel_auto_end_timers()
        watchdog, self._watchdog_task = self._watchdog_task, None
        if watchdog is not None:
            watchdog.cancel()
            await asyncio.gather(watchdog, return_exceptions=True)
        async with self._transition_lock:
            if unregister:
                await self._best_effort_unregister()
            stopped = await self._async_disconnect()
        await self._drain_bg_tasks()
        if clear_credentials:
            await self._storage.async_mutate(
                lambda st: clone_state(st, fcm=FcmState(enabled=st.fcm.enabled, credentials=None))
            )
        self._fcm_token = None
        self._binding_pending = False
        self._state = "disabled" if not self._storage.state.fcm.enabled else "stopped"
        return stopped

    async def async_on_account_changed(self) -> None:
        """Stop old listener, best-effort unregister device, and restart for new account."""
        await self.async_stop(clear_credentials=False, unregister=True)
        self._backoff_index = 0
        self._next_probe_at = None
        if self._storage.state.fcm.enabled and self._storage.state.account is not None:
            await self.async_start()

    async def async_on_disconnect(self) -> None:
        """Stop active listener and best-effort unregister push binding on disconnect."""
        await self.async_stop(clear_credentials=False, unregister=True)

    async def _best_effort_unregister(self) -> None:
        client = self._bound_client
        self._bound_client = None
        if client is None:
            return
        try:
            await client.unregister_push_device()
        except Exception as err:  # noqa: BLE001
            LOGGER.warning("FCM push unregister failed (%s)", type(err).__name__)

    def _default_op_client(self, account: OperatorAccount, brand: AppBrand) -> Any:
        session = self._session_getter() if self._session_getter is not None else None
        if session is None or session.closed:
            raise RuntimeError("http_session_unavailable")
        ua = clone_user_agent(account.user_agent)
        ua.brand = brand
        return build_operator_client(
            session, ua, access_token=account.access_token,
            refresh_token=account.refresh_token, operator=account.operator_id,
            api_base_url=self._api_base_url,
        )

    def _build_fcm_client(
        self, brand: AppBrand, fcm_classes: tuple[Any, Any, Any]
    ) -> tuple[Any, Callable[[], None]]:
        client_cls, config_cls, register_cls = fcm_classes
        reg_cfg = register_cls(
            project_id=brand.fcm_project_id, app_id=brand.fcm_app_id,
            api_key=brand.fcm_api_key, messaging_sender_id=brand.fcm_sender_id,
            bundle_id=brand.fcm_bundle_id,
        )
        credentials = self._storage.state.fcm.credentials
        if (credentials or {}).get("config", {}).get("project_id") != brand.fcm_project_id:
            credentials = None
        session = self._session_getter() if self._session_getter is not None else None
        client = client_cls(
            self._on_notification, reg_cfg, credentials, self._on_credentials_updated,
            config=config_cls(abort_on_sequential_error_count=FCM_ABORT_AFTER_ERRORS),
            http_client_session=session,
        )
        return client, _patch_push_headers(client)

    async def _async_connect(self) -> None:
        account = self._storage.state.account
        if account is None:
            return
        fcm_classes = _load_firebase_messaging()
        if fcm_classes is None:
            self._available = False
            self._state = "unavailable"
            self._last_error = "firebase_messaging_unavailable"
            return
        self._available = True
        brand = resolve_account_brand(account)
        self._brand = brand
        restore: Callable[[], None] | None = None
        client: Any = None
        try:
            operator_client = (
                self._client_factory(account)
                if self._client_factory is not None
                else self._default_op_client(account, brand)
            )
            client, restore = self._build_fcm_client(brand, fcm_classes)
            token = await client.checkin_or_register()
            if self._stopping:
                restore()
                return
            self._fcm_token = token
            bound = bool(await operator_client.register_push_device(token))
            self._bound_client = operator_client
            if self._stopping:
                await self._best_effort_unregister()
                restore()
                return
            await client.start()
            self._client = client
            self._restore_headers = restore
            self._binding_pending = not bound
            self._state = "healthy"
            self._last_error = None
            LOGGER.info("FCM listener started: brand=%s project=%s bound=%s",
                        brand.code, brand.fcm_project_id, bound)
        except Exception as err:  # noqa: BLE001
            if client is not None and client is not self._client:
                try:
                    await client.stop()
                except Exception:  # noqa: BLE001
                    pass
            if restore is not None:
                restore()
            self._last_error = type(err).__name__
            self._state = "suspect"
            LOGGER.warning("FCM listener connect failed (%s)", type(err).__name__)

    async def _async_disconnect(self) -> bool:
        client, self._client = self._client, None
        restore, self._restore_headers = self._restore_headers, None
        if restore is not None:
            restore()
        if client is None:
            return True
        try:
            await client.stop()
            return True
        except Exception as err:  # noqa: BLE001
            self._last_error = type(err).__name__
            LOGGER.warning("FCM listener stop failed (%s)", type(err).__name__)
            return False

    def _open_circuit(self, now: float) -> None:
        delay = FCM_RETRY_BACKOFFS[self._backoff_index]
        self._backoff_index = min(self._backoff_index + 1, len(FCM_RETRY_BACKOFFS) - 1)
        self._next_probe_at = now + delay
        self._state = "open"
        LOGGER.warning("FCM circuit open; next retry in %ds", delay)

    async def _watchdog_loop(self) -> None:
        while not self._stopping:
            await asyncio.sleep(FCM_WATCHDOG_INTERVAL_SEC)
            if self._stopping:
                return
            await self._async_watchdog_tick()

    async def _async_watchdog_tick(self, now: float | None = None) -> None:
        if self._stopping or self._transition_lock.locked():
            return
        async with self._transition_lock:
            if self._stopping:
                return
            ts = self._clock() if now is None else now
            if self._client is not None and self._client.is_started():
                self._state = "healthy"
                self._backoff_index = 0
                self._next_probe_at = None
                self._last_error = None
                await self._retry_binding()
                return
            await self._advance_recovery(ts)

    async def _advance_recovery(self, now: float) -> None:
        if self._state == "healthy":
            self._state = "suspect"
        elif self._state == "suspect":
            if not await self._async_reconnect():
                self._open_circuit(now)
        elif self._state == "verifying":
            await self._async_disconnect()
            self._open_circuit(now)
        elif self._state == "open" and (self._next_probe_at is None or now >= self._next_probe_at):
            if not await self._async_reconnect():
                self._open_circuit(now)

    async def _async_reconnect(self) -> bool:
        if not await self._async_disconnect() or self._stopping:
            return False
        await self._async_connect()
        if self._stopping:
            return False
        if self._client is None:
            return False
        self._state = "verifying"
        return True

    async def _retry_binding(self) -> None:
        if not self._binding_pending or not self._fcm_token or self._bound_client is None:
            return
        try:
            if await self._bound_client.register_push_device(self._fcm_token):
                self._binding_pending = False
        except Exception as err:  # noqa: BLE001
            LOGGER.warning("FCM binding retry failed (%s)", type(err).__name__)

    def _on_credentials_updated(self, credentials: dict[str, Any], *_: Any) -> None:
        if self._stopping or not isinstance(credentials, dict):
            return
        snapshot = dict(credentials)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(self._save_credentials(snapshot))
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    async def _save_credentials(self, credentials: dict[str, Any]) -> None:
        try:
            await self._storage.async_mutate(
                lambda st: clone_state(
                    st, fcm=FcmState(enabled=st.fcm.enabled, credentials=credentials)
                )
            )
        except Exception as err:  # noqa: BLE001
            LOGGER.warning("FCM state save failed (%s)", type(err).__name__)

    async def _drain_bg_tasks(self) -> None:
        tasks = [task for task in list(self._bg_tasks) if not task.done()]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._bg_tasks.clear()

    def _on_notification(self, notification: dict[str, Any], _persistent_id: str, *_: Any) -> None:
        if self._stopping:
            return
        parsed = parse_fcm_call_payload(notification)
        if parsed is None:
            return
        event_name = parsed["event"]
        data = parsed["data"]
        key = data.get("call_id") or "_default"
        self._last_event_at = datetime.now(UTC).isoformat()
        if event_name == "doorbell.ring":
            self._event_bus.emit("doorbell.ring", data)
            self._arm_auto_end(key, data)
            return
        if data.get("call_id"):
            self._cancel_timer(key)
        else:
            self._cancel_auto_end_timers()
        self._event_bus.emit("doorbell.ended", data)

    def _arm_auto_end(self, key: str, data: dict[str, Any]) -> None:
        self._cancel_timer(key)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._auto_end_handles[key] = loop.call_later(
            CALL_AUTO_END_SEC, self._fire_auto_end, key, {**data, "reason": "timeout"}
        )

    def _fire_auto_end(self, key: str, end_data: dict[str, Any]) -> None:
        self._auto_end_handles.pop(key, None)
        if self._stopping:
            return
        self._last_event_at = datetime.now(UTC).isoformat()
        self._event_bus.emit("doorbell.ended", end_data)

    def _cancel_timer(self, key: str) -> None:
        handle = self._auto_end_handles.pop(key, None)
        if handle is not None:
            handle.cancel()

    def _cancel_auto_end_timers(self) -> None:
        for handle in self._auto_end_handles.values():
            handle.cancel()
        self._auto_end_handles.clear()


class FcmRouteHandler:
    """Admin-only HTTP routes for safe FCM status inspection and enable/reset controls."""

    def __init__(
        self,
        listener: FcmListener,
        storage: BridgeStorage,
        require_admin: Callable[..., Any],
        read_json_dict: Callable[[web.Request], Awaitable[dict[str, Any]]],
    ) -> None:
        self._listener = listener
        self._storage = storage
        self._require_admin = require_admin
        self._read_json_dict = read_json_dict
        self._route_lock = asyncio.Lock()

    def register(self, router: web.UrlDispatcher) -> None:
        """Attach GET/POST /api/v1/fcm routes."""
        router.add_get("/api/v1/fcm", self._handle_get)
        router.add_post("/api/v1/fcm", self._handle_post)

    async def _handle_get(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=False)
        return web.json_response(self._listener.status())

    async def _handle_post(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        body = await self._read_json_dict(request)
        enabled = body.get("enabled")
        reset_creds = body.get("reset_credentials", False)
        if (enabled is not None and not isinstance(enabled, bool)) or not isinstance(
            reset_creds, bool
        ):
            return web.json_response({"error": "invalid_fcm_settings"}, status=400)

        def _mutate(state: BridgeState) -> BridgeState:
            new_enabled = state.fcm.enabled if enabled is None else enabled
            new_creds = None if reset_creds else state.fcm.credentials
            return clone_state(state, fcm=FcmState(enabled=new_enabled, credentials=new_creds))

        async with self._route_lock:
            updated = await self._storage.async_mutate(_mutate)
            if reset_creds or not updated.fcm.enabled:
                await self._listener.async_stop(clear_credentials=reset_creds)
            if updated.fcm.enabled:
                await self._listener.async_start()
        return web.json_response(self._listener.status())
