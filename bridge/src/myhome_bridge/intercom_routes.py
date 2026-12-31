"""HTTP routes for intercom locks, snapshots, emergency codes, balances, DND, and snippets."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from aiohttp import web

from ._storage_models import has_control_chars
from .auth import AuthContext
from .frigate import (
    FrigateCameraEntry,
    render_frigate_yaml,
    render_generic_rtsp_entries,
    render_scrypted_snippet,
)
from .intercom_service import IntercomService, IntercomServiceError

_NO_STORE = {"Cache-Control": "no-store"}


def _truthy_query(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes"}


def _clean_rtsp_host(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = raw.strip()
    if not cleaned or has_control_chars(cleaned) or any(ch in cleaned for ch in "/:@\\?# \t\r\n"):
        return None
    return cleaned


def _error_response(err: IntercomServiceError) -> web.Response:
    return web.json_response({"error": err.code}, status=err.status)


def _unwrap_dnd_payload(body: dict[str, Any]) -> Any:
    if len(body) == 1 and "items" in body:
        return body["items"]
    if len(body) == 1 and "settings" in body:
        return body["settings"]
    return body


class IntercomRouteHandler:
    """Role- and CSRF-enforced HTTP adapter over IntercomService and snippet builders."""

    def __init__(
        self,
        *,
        service: IntercomService,
        streams: Any,
        storage: Any,
        config: Any,
        require_access: Callable[..., AuthContext],
        require_control: Callable[..., AuthContext],
        read_json_dict: Callable[..., Awaitable[dict[str, Any]]],
    ) -> None:
        self._service = service
        self._streams = streams
        self._storage = storage
        self._config = config
        self._require_access = require_access
        self._require_control = require_control
        self._read_json_dict = read_json_dict

    def register(self, router: web.UrlDispatcher) -> None:
        """Attach intercom control, telemetry, snapshot, DND, and snippet routes."""
        router.add_get("/api/v1/locks", self._handle_list_locks)
        router.add_post("/api/v1/locks/{lock_id}/open", self._handle_open_lock)
        router.add_get("/api/v1/cameras/{camera_id}/snapshot", self._handle_camera_snapshot)
        router.add_get("/api/v1/locks/{lock_id}/snapshot", self._handle_lock_snapshot)
        router.add_get("/api/v1/locks/{lock_id}/emergency-code", self._handle_emergency_code)
        router.add_get("/api/v1/balances", self._handle_balances)
        router.add_get("/api/v1/places/{place_id}/dnd", self._handle_get_dnd)
        router.add_post("/api/v1/places/{place_id}/dnd", self._handle_set_dnd)
        router.add_get("/api/v1/integrations/snippets", self._handle_snippets)

    async def _handle_list_locks(self, request: web.Request) -> web.Response:
        self._require_access(request)
        return web.json_response({"locks": [lk.to_dict() for lk in self._service.list_locks()]})

    async def _handle_open_lock(self, request: web.Request) -> web.Response:
        self._require_control(request, check_csrf=True)
        try:
            result = await self._service.async_open_lock(request.match_info["lock_id"])
        except IntercomServiceError as err:
            return _error_response(err)
        return web.json_response(result)

    async def _handle_camera_snapshot(self, request: web.Request) -> web.Response:
        self._require_access(request)
        fresh = _truthy_query(request.query.get("fresh"))
        try:
            data = await self._service.async_get_camera_snapshot(
                request.match_info["camera_id"], fresh=fresh
            )
        except IntercomServiceError as err:
            return _error_response(err)
        return web.Response(body=data, content_type="image/jpeg", headers=_NO_STORE)

    async def _handle_lock_snapshot(self, request: web.Request) -> web.Response:
        self._require_access(request)
        fresh = _truthy_query(request.query.get("fresh"))
        try:
            data = await self._service.async_get_lock_snapshot(
                request.match_info["lock_id"], fresh=fresh
            )
        except IntercomServiceError as err:
            return _error_response(err)
        return web.Response(body=data, content_type="image/jpeg", headers=_NO_STORE)

    async def _handle_emergency_code(self, request: web.Request) -> web.Response:
        self._require_control(request, check_csrf=False)
        try:
            payload = await self._service.async_get_emergency_code(request.match_info["lock_id"])
        except IntercomServiceError as err:
            return _error_response(err)
        return web.json_response(payload, headers=_NO_STORE)

    async def _handle_balances(self, request: web.Request) -> web.Response:
        ctx = self._require_access(request)
        include_link = ctx.role in {"admin", "control"}
        try:
            balances = await self._service.async_get_balances(include_payment_link=include_link)
        except IntercomServiceError as err:
            return _error_response(err)
        return web.json_response({"balances": balances})

    async def _handle_get_dnd(self, request: web.Request) -> web.Response:
        self._require_access(request)
        place_id = request.match_info["place_id"]
        try:
            items = await self._service.async_get_dnd(place_id)
        except IntercomServiceError as err:
            return _error_response(err)
        return web.json_response({"place_id": place_id, "items": items})

    async def _handle_set_dnd(self, request: web.Request) -> web.Response:
        self._require_control(request, check_csrf=True)
        place_id = request.match_info["place_id"]
        body = await self._read_json_dict(request)
        try:
            items = await self._service.async_set_dnd(place_id, _unwrap_dnd_payload(body))
        except IntercomServiceError as err:
            return _error_response(err)
        return web.json_response({"place_id": place_id, "items": items})

    def _collect_published_entries(
        self, rtsp_host: str, rtsp_port: int, *, include_credentials: bool
    ) -> list[FrigateCameraEntry]:
        entries: list[FrigateCameraEntry] = []
        for cam in self._streams.list_cameras():
            state = self._streams.get_state(cam.camera_id)
            if not state.published:
                continue
            url = self._streams.rtsp_url(
                cam.camera_id,
                rtsp_host=rtsp_host,
                rtsp_port=rtsp_port,
                include_credentials=include_credentials,
            )
            if url is not None:
                entries.append(
                    FrigateCameraEntry(
                        cam.camera_id, cam.name, state.stream_name, url, state.has_audio
                    )
                )
        return entries

    async def _handle_snippets(self, request: web.Request) -> web.Response:
        ctx = self._require_access(request)
        rtsp_port = self._config.rtsp_public_port
        if rtsp_port is None:
            return web.json_response({"error": "rtsp_port_disabled"}, status=400)
        rtsp_host = (
            _clean_rtsp_host(request.query.get("rtsp_host"))
            or _clean_rtsp_host(self._storage.state.rtsp_public_host)
            or _clean_rtsp_host(self._config.rtsp_public_host)
            or _clean_rtsp_host(request.url.host)
        )
        if not rtsp_host:
            return web.json_response({"error": "rtsp_host_required"}, status=400)
        entries = self._collect_published_entries(
            rtsp_host, rtsp_port, include_credentials=(ctx.role == "admin")
        )
        return web.json_response(
            {
                "frigate_yaml": render_frigate_yaml(entries),
                "generic_rtsp": render_generic_rtsp_entries(entries),
                "scrypted": render_scrypted_snippet(entries),
            },
            headers=_NO_STORE,
        )
