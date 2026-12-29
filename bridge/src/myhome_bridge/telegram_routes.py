"""Admin CSRF-protected HTTP routes for built-in Telegram Bot configuration."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from aiohttp import web

from ._storage_models import BridgeState, TelegramState, clone_state
from .storage import BridgeStorage, DurabilitySyncError
from .telegram_bot import BOT_TOKEN_RE, TelegramBotService

_MAX_ALLOWED_CHAT_IDS = 32
_MAX_RAW_CHAT_IDS = 256
_BOOL_FIELDS = ("enabled", "notify_doorbell", "notify_balance", "allow_emergency_code")


def _parse_bool_updates(
    body: dict[str, Any], current: TelegramState
) -> tuple[dict[str, bool], str | None]:
    updates: dict[str, bool] = {}
    for field in _BOOL_FIELDS:
        if field in body:
            value = body[field]
            if not isinstance(value, bool):
                return {}, f"invalid_{field}"
            updates[field] = value
        else:
            updates[field] = bool(getattr(current, field))
    return updates, None


def _parse_bot_token(body: dict[str, Any], current: TelegramState) -> tuple[str | None, str | None]:
    clear_flag = body.get("clear_token", False)
    if not isinstance(clear_flag, bool):
        return None, "invalid_clear_token"
    raw_token = body.get("bot_token")
    if clear_flag:
        if isinstance(raw_token, str) and raw_token != "":
            return None, "conflicting_token_fields"
        return None, None
    if "bot_token" not in body or raw_token is None:
        return current.bot_token, None
    if not isinstance(raw_token, str):
        return None, "invalid_bot_token"
    if raw_token == "":
        return None, None
    if not BOT_TOKEN_RE.fullmatch(raw_token):
        return None, "invalid_bot_token"
    return raw_token, None


def _parse_chat_ids(body: dict[str, Any], current: TelegramState) -> tuple[list[int], str | None]:
    if "allowed_chat_ids" not in body:
        return list(current.allowed_chat_ids), None
    raw = body["allowed_chat_ids"]
    if not isinstance(raw, list) or len(raw) > _MAX_RAW_CHAT_IDS:
        return [], "invalid_allowed_chat_ids"
    if not all(type(item) is int for item in raw):
        return [], "invalid_allowed_chat_ids"
    deduped = list(dict.fromkeys(raw))
    if len(deduped) > _MAX_ALLOWED_CHAT_IDS:
        return [], "too_many_chat_ids"
    return deduped, None


def _build_telegram_state(
    body: dict[str, Any], current: TelegramState
) -> tuple[TelegramState | None, str | None]:
    bools, err = _parse_bool_updates(body, current)
    if err is not None:
        return None, err
    token, err = _parse_bot_token(body, current)
    if err is not None:
        return None, err
    chat_ids, err = _parse_chat_ids(body, current)
    if err is not None:
        return None, err
    return (
        TelegramState(
            enabled=bools["enabled"],
            bot_token=token,
            allowed_chat_ids=chat_ids,
            notify_doorbell=bools["notify_doorbell"],
            notify_balance=bools["notify_balance"],
            allow_emergency_code=bools["allow_emergency_code"],
        ),
        None,
    )


class TelegramRouteHandler:
    """Admin-only CSRF-protected HTTP adapter over TelegramBotService."""

    def __init__(
        self,
        service: TelegramBotService,
        storage: BridgeStorage,
        require_admin: Callable[..., Any],
        read_json_dict: Callable[[web.Request], Awaitable[dict[str, Any]]],
    ) -> None:
        self._service = service
        self._storage = storage
        self._require_admin = require_admin
        self._read_json_dict = read_json_dict

    def register(self, router: web.UrlDispatcher) -> None:
        """Attach Telegram status, config update, and test message routes."""
        router.add_get("/api/v1/telegram", self._handle_get)
        router.add_post("/api/v1/telegram", self._handle_post)
        router.add_post("/api/v1/telegram/test", self._handle_test)

    async def _read_optional_json(self, request: web.Request) -> dict[str, Any]:
        if not request.can_read_body:
            return {}
        raw = await request.read()
        if not raw.strip():
            return {}
        return await self._read_json_dict(request)

    async def _handle_get(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=False)
        return web.json_response(self._service.status())

    async def _handle_post(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        body = await self._read_json_dict(request)
        validation_err: str | None = None

        def _mutate(state: BridgeState) -> BridgeState | None:
            nonlocal validation_err
            updated, err = _build_telegram_state(body, state.telegram)
            if err is not None or updated is None:
                validation_err = err or "invalid_telegram_config"
                return None
            return clone_state(state, telegram=updated)

        try:
            await self._storage.async_mutate(_mutate)
        except DurabilitySyncError:
            return web.json_response({"error": "durability_sync_error"}, status=500)
        if validation_err is not None:
            return web.json_response({"error": validation_err}, status=400)
        await self._service.async_reload()
        return web.json_response(self._service.status())

    async def _handle_test(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        body = await self._read_optional_json(request)
        chat_id = body.get("chat_id")
        if chat_id is not None and type(chat_id) is not int:
            return web.json_response({"error": "invalid_chat_id"}, status=400)
        result = await self._service.async_send_test(chat_id=chat_id)
        if result.get("ok"):
            return web.json_response({"ok": True}, status=200)
        return web.json_response({"ok": False, "error": result.get("error")}, status=502)
