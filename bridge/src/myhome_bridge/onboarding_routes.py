"""Authenticated admin HTTP routes for operator onboarding, disconnect, and place catalog."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import json
import logging
from typing import TYPE_CHECKING, Any

from aiohttp import web

from .storage import BridgeStorage, DurabilitySyncError
from .streams import BridgeStreamManager

if TYPE_CHECKING:
    from .account import OnboardingStepResult

_LOGGER = logging.getLogger(__name__)
_ERROR_STATUS: dict[str, int] = {
    "invalid_login": 400,
    "missing_phone": 400,
    "invalid_contract": 400,
    "invalid_step": 400,
    "invalid_token": 400,
    "invalid_mode": 400,
    "no_contracts": 400,
    "invalid_password": 401,
    "invalid_code": 401,
    "unauthorized": 401,
    "flow_not_found": 404,
    "flow_expired": 404,
    "wrong_account_disconnect_first": 409,
    "account_not_connected": 409,
    "wrong_account": 409,
    "onboarding_busy": 409,
    "onboarding_superseded": 409,
    "onboarding_cancelled": 409,
    "limit_exceeded": 429,
    "waf_blocked": 503,
}


def _clean_safe_message(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = "".join(" " if (ord(ch) < 32 or ord(ch) == 127) else ch for ch in raw)
    collapsed = " ".join(cleaned.split())
    return collapsed[:240] or None


def _error_response(
    code: str, message: str | None = None, status: int | None = None
) -> web.Response:
    payload: dict[str, Any] = {"error": code}
    if code == "operator_message":
        safe = _clean_safe_message(message)
        if safe:
            payload["message"] = safe
    return web.json_response(payload, status=status or _ERROR_STATUS.get(code, 502))


def _str_field(body: dict[str, Any], key: str) -> str:
    val = body.get(key)
    return val if isinstance(val, str) else ""


class OnboardingRouteHandler:
    """Admin-only CSRF-protected HTTP adapter over OperatorAccountService & catalog."""

    def __init__(
        self,
        *,
        storage: BridgeStorage,
        onboarding: Any,
        operator_media: Any,
        require_admin: Callable[..., Any],
        read_json_dict: Callable[[web.Request], Awaitable[dict[str, Any]]],
    ) -> None:
        self._storage = storage
        self._onboarding = onboarding
        self._operator_media = operator_media
        self._require_admin = require_admin
        self._read_json_dict = read_json_dict

    def register(self, router: web.UrlDispatcher) -> None:
        """Attach operator onboarding, account, and catalog sync routes."""
        router.add_get("/api/v1/account", self._handle_account_status)
        router.add_post("/api/v1/onboarding/start", self._handle_start)
        router.add_post("/api/v1/onboarding/contract", self._handle_contract)
        router.add_post("/api/v1/onboarding/password", self._handle_password)
        router.add_post("/api/v1/onboarding/sms", self._handle_sms)
        router.add_post("/api/v1/onboarding/cancel", self._handle_cancel)
        router.add_delete("/api/v1/account", self._handle_disconnect)
        router.add_post("/api/v1/catalog/sync", self._handle_catalog_sync)

    def sync_payload(self) -> dict[str, Any]:
        """Return non-secret catalog sync state summary."""
        media = self._operator_media
        if media is None:
            return {"in_progress": False, "last_error": None, "partial_failure": False}
        return {
            "in_progress": bool(getattr(media, "sync_in_progress", False)),
            "last_error": getattr(media, "last_sync_error", None),
            "partial_failure": bool(getattr(media, "last_partial_failure", False)),
        }

    def places_payload(self) -> list[dict[str, Any]]:
        """Return safe list of available subscriber places when connected."""
        media = self._operator_media
        if media is None or self._storage.state.account is None:
            return []
        return [
            {
                "place_id": place.place_id,
                "address": place.address,
                "operator_id": place.operator_id,
            }
            for place in media.catalog.list_places()
        ]

    def _account_payload(self) -> dict[str, Any]:
        if self._onboarding is None:
            return {"connected": False}
        return self._onboarding.get_account_snapshot().to_dict()

    def _step_to_dict(self, res: OnboardingStepResult) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "flow_id": res.flow_id,
            "mode": res.mode,
            "step": res.step,
            "contracts": [c.to_dict() for c in res.contracts],
        }
        if res.account is not None:
            payload["account"] = res.account.to_dict()
        if res.step == "done":
            payload["sync"] = self.sync_payload()
            payload["places"] = self.places_payload()
        return payload

    async def _run_step(
        self, coro_fn: Callable[[Any], Awaitable[OnboardingStepResult]]
    ) -> web.Response:
        if self._onboarding is None:
            return _error_response("operator_module_unavailable", status=503)
        from .account import OnboardingError

        try:
            res = await coro_fn(self._onboarding)
        except DurabilitySyncError:
            return _error_response("durability_sync_error", status=500)
        except OnboardingError as err:
            return _error_response(err.code, err.message)
        return web.json_response(self._step_to_dict(res))

    async def _read_optional_dict(self, request: web.Request) -> dict[str, Any]:
        if not request.can_read_body:
            return {}
        raw = await request.read()
        if not raw.strip():
            return {}
        try:
            body = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "invalid_json"}), content_type="application/json"
            ) from None
        if not isinstance(body, dict):
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "json_object_required"}), content_type="application/json"
            )
        return body

    async def _handle_account_status(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=False)
        pending = self._onboarding.get_pending_snapshot() if self._onboarding is not None else None
        return web.json_response(
            {
                "available": self._onboarding is not None,
                "account": self._account_payload(),
                "pending": self._step_to_dict(pending) if pending is not None else None,
                "sync": self.sync_payload(),
                "places": self.places_payload(),
            }
        )

    async def _handle_start(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        body = await self._read_json_dict(request)
        mode = body.get("mode", "connect")
        if not isinstance(mode, str) or mode not in {"connect", "reauth"}:
            return _error_response("invalid_mode")
        raw_phone = body.get("phone")
        raw_token = body.get("access_token")
        phone = raw_phone if isinstance(raw_phone, str) else None
        token = raw_token if isinstance(raw_token, str) else None
        return await self._run_step(
            lambda svc: svc.start_login(mode=mode, phone=phone, access_token=token)
        )

    async def _handle_contract(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        body = await self._read_json_dict(request)
        flow_id = _str_field(body, "flow_id")
        contract_key = _str_field(body, "contract_key")
        return await self._run_step(lambda svc: svc.select_contract(flow_id, contract_key))

    async def _handle_password(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        body = await self._read_json_dict(request)
        flow_id = _str_field(body, "flow_id")
        password = _str_field(body, "password")
        return await self._run_step(lambda svc: svc.submit_password(flow_id, password))

    async def _handle_sms(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        body = await self._read_json_dict(request)
        flow_id = _str_field(body, "flow_id")
        code = _str_field(body, "code")
        return await self._run_step(lambda svc: svc.submit_sms(flow_id, code))

    async def _handle_cancel(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        if self._onboarding is None:
            return _error_response("operator_module_unavailable", status=503)
        body = await self._read_optional_dict(request)
        raw_flow = body.get("flow_id")
        flow_id = raw_flow if isinstance(raw_flow, str) and raw_flow else None
        cancelled = await self._onboarding.cancel_onboarding(flow_id)
        return web.json_response({"cancelled": cancelled})

    async def _handle_disconnect(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        if self._onboarding is None:
            return _error_response("operator_module_unavailable", status=503)
        try:
            await self._onboarding.disconnect_account()
        except DurabilitySyncError:
            return _error_response("durability_sync_error", status=500)
        return web.json_response({"disconnected": True, "account": self._account_payload()})

    async def _handle_catalog_sync(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        if self._operator_media is None:
            return _error_response("operator_module_unavailable", status=503)
        await self._operator_media.async_sync_catalog(reconcile=True)
        return web.json_response({"sync": self.sync_payload(), "places": self.places_payload()})

    async def serialize_cameras(
        self,
        streams: BridgeStreamManager,
        *,
        rtsp_host: str | None,
        rtsp_port: int | None,
        include_creds: bool,
        place_id: str | None,
    ) -> dict[str, Any]:
        """Serialize global or place-scoped cameras alongside place metadata and sync status."""
        entries = self._select_camera_entries(streams, place_id)
        items = []
        for cam_id, name, source, place_refs in entries:
            state = await streams.async_snapshot_camera(cam_id)
            rtsp_url = (
                None
                if not state.published
                else streams.rtsp_url(
                    cam_id,
                    rtsp_host=rtsp_host,
                    rtsp_port=rtsp_port,
                    include_credentials=include_creds,
                )
            )
            items.append(
                {
                    "camera_id": cam_id,
                    "name": name,
                    "source": source,
                    "places": place_refs,
                    "has_audio": state.has_audio,
                    "audio_mode": state.audio_mode,
                    "stream_name": state.stream_name,
                    "published": state.published,
                    "preloaded": state.preloaded,
                    "producer_active": state.producer_active,
                    "consumer_count": state.consumer_count,
                    "status": state.status,
                    "last_error": state.last_error,
                    "refresh_count": state.refresh_count,
                    "last_refresh_at": state.last_refresh_at,
                    "rtsp_url": rtsp_url,
                }
            )
        return {"cameras": items, "places": self.places_payload(), "sync": self.sync_payload()}

    def _select_camera_entries(
        self, streams: BridgeStreamManager, place_id: str | None
    ) -> list[tuple[str, str, str | None, list[dict[str, str]]]]:
        media = self._operator_media
        if place_id and media is not None and self._storage.state.account is not None:
            return [
                (
                    member.camera_id,
                    member.name,
                    member.source,
                    [{"place_id": member.place_id, "address": member.place_address}],
                )
                for member in media.catalog.cameras_for_place(place_id)
                if streams.get_camera(member.camera_id) is not None
            ]
        by_id = {c.camera_id: c for c in media.catalog.list_cameras()} if media is not None else {}
        out: list[tuple[str, str, str | None, list[dict[str, str]]]] = []
        for cam in streams.list_cameras():
            cat_cam = by_id.get(cam.camera_id)
            source = cat_cam.source if cat_cam is not None else None
            refs = (
                [{"place_id": m.place_id, "address": m.place_address} for m in cat_cam.memberships]
                if cat_cam is not None
                else []
            )
            out.append((cam.camera_id, cam.name, source, refs))
        return out
