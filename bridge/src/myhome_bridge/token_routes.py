"""HTTP routes for API token CRUD, signed webhooks, and SSE event streaming."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
import hashlib
import json
import secrets
from typing import Any

from aiohttp import web

from ._storage_models import (
    VALID_TOKEN_SCOPES,
    ApiTokenRecord,
    BridgeState,
    WebhookRecord,
    clone_state,
    has_control_chars,
)
from .events import ALLOWED_EVENT_TYPES, MAX_WEBHOOKS, EventBus, validate_webhook_url
from .storage import BridgeStorage

MAX_API_TOKENS = 32
SSE_KEEPALIVE_SEC = 25.0
_MAX_NAME_LEN = 64
_TOKEN_PREFIX = "mhb_"


def _validate_name(raw: Any) -> str:
    if not isinstance(raw, str):
        raise ValueError("invalid_name")
    cleaned = raw.strip()
    if not cleaned or len(cleaned) > _MAX_NAME_LEN or has_control_chars(cleaned):
        raise ValueError("invalid_name")
    return cleaned


def _validate_scope(raw: Any) -> str:
    if not isinstance(raw, str) or raw not in VALID_TOKEN_SCOPES:
        raise ValueError("invalid_scope")
    return raw


def _validate_events(raw: Any) -> list[str]:
    if not isinstance(raw, list) or not raw:
        raise ValueError("invalid_events")
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str) or item not in ALLOWED_EVENT_TYPES:
            raise ValueError("invalid_events")
        if item not in out:
            out.append(item)
    return out


def _validate_secret(raw: Any) -> str:
    if not isinstance(raw, str) or len(raw) < 16 or has_control_chars(raw):
        raise ValueError("invalid_secret")
    return raw


def _public_token(record: ApiTokenRecord) -> dict[str, str]:
    return {
        "token_id": record.token_id,
        "name": record.name,
        "scope": record.scope,
        "created_at": record.created_at,
    }


def _public_webhook(record: WebhookRecord) -> dict[str, Any]:
    return {
        "webhook_id": record.webhook_id,
        "name": record.name,
        "url": record.url,
        "events": list(record.events),
        "enabled": record.enabled,
        "has_secret": True,
    }


def _parse_webhook_updates(body: dict[str, Any], current: WebhookRecord) -> WebhookRecord:
    name = _validate_name(body["name"]) if "name" in body else current.name
    url = validate_webhook_url(body["url"]) if "url" in body else current.url
    events = _validate_events(body["events"]) if "events" in body else list(current.events)
    if "enabled" in body:
        if not isinstance(body["enabled"], bool):
            raise ValueError("invalid_enabled")
        enabled = body["enabled"]
    else:
        enabled = current.enabled
    secret = _validate_secret(body["secret"]) if "secret" in body else current.secret
    return WebhookRecord(
        webhook_id=current.webhook_id,
        name=name,
        url=url,
        secret=secret,
        events=events,
        enabled=enabled,
    )


def _format_sse_event(event: dict[str, Any]) -> bytes:
    payload = json.dumps(event, separators=(",", ":"), ensure_ascii=False)
    return (
        f"event: {event['event']}\n"
        f"id: {event['event_id']}\n"
        f"data: {payload}\n\n"
    ).encode("utf-8")


class TokenAndAutomationRouteHandler:
    """Register admin token/webhook CRUD routes and authenticated SSE event streaming."""

    def __init__(
        self,
        storage: BridgeStorage,
        event_bus: EventBus,
        require_access: Callable[..., Any],
        require_admin: Callable[..., Any],
        read_json_dict: Callable[[web.Request], Awaitable[dict[str, Any]]],
    ) -> None:
        self._storage = storage
        self._event_bus = event_bus
        self._require_access = require_access
        self._require_admin = require_admin
        self._read_json_dict = read_json_dict

    def register(self, router: web.UrlDispatcher) -> None:
        """Attach token management, webhook CRUD/test, and SSE stream routes."""
        router.add_get("/api/v1/tokens", self._handle_list_tokens)
        router.add_post("/api/v1/tokens", self._handle_create_token)
        router.add_delete("/api/v1/tokens/{token_id}", self._handle_delete_token)
        router.add_get("/api/v1/webhooks", self._handle_list_webhooks)
        router.add_post("/api/v1/webhooks", self._handle_create_webhook)
        router.add_patch("/api/v1/webhooks/{webhook_id}", self._handle_patch_webhook)
        router.add_delete("/api/v1/webhooks/{webhook_id}", self._handle_delete_webhook)
        router.add_post("/api/v1/webhooks/{webhook_id}/test", self._handle_test_webhook)
        router.add_get("/api/v1/events/stream", self._handle_event_stream)

    async def _handle_list_tokens(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=False)
        tokens = [_public_token(rec) for rec in self._storage.state.api_tokens]
        return web.json_response({"tokens": tokens})

    async def _handle_create_token(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        body = await self._read_json_dict(request)
        try:
            name = _validate_name(body.get("name"))
            scope = _validate_scope(body.get("scope"))
        except ValueError as err:
            return web.json_response({"error": str(err)}, status=400)
        secret = f"{_TOKEN_PREFIX}{secrets.token_urlsafe(32)}"
        record = ApiTokenRecord(
            token_id=secrets.token_hex(8),
            name=name,
            scope=scope,
            token_hash=hashlib.sha256(secret.encode("utf-8")).hexdigest(),
            created_at=datetime.now(UTC).isoformat(),
        )
        limit_hit = False

        def _mutate(state: BridgeState) -> BridgeState | None:
            nonlocal limit_hit
            if len(state.api_tokens) >= MAX_API_TOKENS:
                limit_hit = True
                return None
            return clone_state(state, api_tokens=[*state.api_tokens, record])

        await self._storage.async_mutate(_mutate)
        if limit_hit:
            return web.json_response({"error": "token_limit_reached"}, status=409)
        return web.json_response(
            {**_public_token(record), "token": secret},
            status=201,
            headers={"Cache-Control": "no-store"},
        )

    async def _handle_delete_token(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        token_id = request.match_info["token_id"]
        found = False

        def _mutate(state: BridgeState) -> BridgeState | None:
            nonlocal found
            remaining = [t for t in state.api_tokens if t.token_id != token_id]
            if len(remaining) == len(state.api_tokens):
                return None
            found = True
            return clone_state(state, api_tokens=remaining)

        await self._storage.async_mutate(_mutate)
        if not found:
            return web.json_response({"error": "token_not_found"}, status=404)
        closed = self._event_bus.revoke_token(token_id)
        return web.json_response({"ok": True, "closed_streams": closed})

    async def _handle_list_webhooks(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=False)
        items = [_public_webhook(wh) for wh in self._storage.state.webhooks]
        return web.json_response({"webhooks": items})

    def _build_new_webhook(self, body: dict[str, Any]) -> tuple[WebhookRecord, bool]:
        name = _validate_name(body.get("name"))
        url = validate_webhook_url(body.get("url", ""))
        events = _validate_events(body.get("events"))
        enabled = body.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ValueError("invalid_enabled")
        raw_secret = body.get("secret")
        if raw_secret is None:
            return (
                WebhookRecord(
                    webhook_id=secrets.token_hex(8),
                    name=name,
                    url=url,
                    secret=secrets.token_urlsafe(32),
                    events=events,
                    enabled=enabled,
                ),
                True,
            )
        return (
            WebhookRecord(
                webhook_id=secrets.token_hex(8),
                name=name,
                url=url,
                secret=_validate_secret(raw_secret),
                events=events,
                enabled=enabled,
            ),
            False,
        )

    async def _handle_create_webhook(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        body = await self._read_json_dict(request)
        try:
            record, generated = self._build_new_webhook(body)
        except ValueError as err:
            return web.json_response({"error": str(err)}, status=400)
        limit_hit = False

        def _mutate(state: BridgeState) -> BridgeState | None:
            nonlocal limit_hit
            if len(state.webhooks) >= MAX_WEBHOOKS:
                limit_hit = True
                return None
            return clone_state(state, webhooks=[*state.webhooks, record])

        await self._storage.async_mutate(_mutate)
        if limit_hit:
            return web.json_response({"error": "webhook_limit_reached"}, status=409)
        payload = _public_webhook(record)
        if generated:
            payload["secret"] = record.secret
        return web.json_response(
            payload, status=201, headers={"Cache-Control": "no-store"}
        )

    async def _handle_patch_webhook(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        webhook_id = request.match_info["webhook_id"]
        body = await self._read_json_dict(request)
        updated: WebhookRecord | None = None
        validation_error: str | None = None

        def _mutate(state: BridgeState) -> BridgeState | None:
            nonlocal updated, validation_error
            items = list(state.webhooks)
            for idx, item in enumerate(items):
                if item.webhook_id != webhook_id:
                    continue
                try:
                    updated = _parse_webhook_updates(body, item)
                except ValueError as err:
                    validation_error = str(err)
                    return None
                items[idx] = updated
                return clone_state(state, webhooks=items)
            return None

        await self._storage.async_mutate(_mutate)
        if validation_error is not None:
            return web.json_response({"error": validation_error}, status=400)
        if updated is None:
            return web.json_response({"error": "webhook_not_found"}, status=404)
        return web.json_response(_public_webhook(updated))

    async def _handle_delete_webhook(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        webhook_id = request.match_info["webhook_id"]
        found = False

        def _mutate(state: BridgeState) -> BridgeState | None:
            nonlocal found
            remaining = [wh for wh in state.webhooks if wh.webhook_id != webhook_id]
            if len(remaining) == len(state.webhooks):
                return None
            found = True
            return clone_state(state, webhooks=remaining)

        await self._storage.async_mutate(_mutate)
        if not found:
            return web.json_response({"error": "webhook_not_found"}, status=404)
        return web.json_response({"ok": True})

    async def _handle_test_webhook(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        webhook_id = request.match_info["webhook_id"]
        webhook = next(
            (wh for wh in self._storage.state.webhooks if wh.webhook_id == webhook_id),
            None,
        )
        if webhook is None:
            return web.json_response({"error": "webhook_not_found"}, status=404)
        event: dict[str, Any] = {
            "event_id": secrets.token_hex(12),
            "event": "test",
            "ts": datetime.now(UTC).isoformat(),
            "data": {"webhook_id": webhook_id, "message": "test"},
        }
        ok, status_code = await self._event_bus.deliver_webhook(
            webhook, event, max_attempts=1
        )
        return web.json_response({"ok": ok, "status_code": status_code})

    async def _handle_event_stream(self, request: web.Request) -> web.StreamResponse:
        ctx = self._require_access(request, check_csrf=False)
        try:
            sub = self._event_bus.subscribe(token_id=ctx.token_id)
        except RuntimeError:
            return web.json_response({"error": "too_many_subscribers"}, status=503)
        response = web.StreamResponse(
            status=200,
            headers={
                "Content-Type": "text/event-stream",
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )
        try:
            await response.prepare(request)
            await response.write(b": connected\n\n")
            while not sub.closed:
                try:
                    item = await asyncio.wait_for(
                        sub.queue.get(), timeout=SSE_KEEPALIVE_SEC
                    )
                except TimeoutError:
                    await response.write(b": keepalive\n\n")
                    continue
                if item is None:
                    break
                await response.write(_format_sse_event(item))
        except ConnectionError:
            pass
        finally:
            self._event_bus.unsubscribe(sub)
        return response
