"""Scoped media proxy forwarding authorized relative live routes with clean shutdown."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import re
import time
from typing import Any, Protocol, cast
from urllib.parse import urlencode

from aiohttp import (
    ClientError,
    ClientSession,
    ClientTimeout,
    ClientWSTimeout,
    WSMsgType,
    web,
)
from yarl import URL

from .auth import AuthContext, BridgeAuth
from .go2rtc_client import go2rtc_auth_headers
from .streams import BridgeStreamManager

_HLS_ENTRY_FILES = frozenset({"stream.m3u8", "playlist.m3u8"})
_HLS_CHILD_FILES = frozenset({"playlist.m3u8", "init.mp4", "segment.m4s", "segment.ts"})
_HLS_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_HLS_PLAYLIST_URI_RE = re.compile(r"hls/(playlist\.m3u8\?id=([A-Za-z0-9_-]{1,64}))")
_HLS_SESSION_TTL = 120.0
_MAX_HLS_SESSIONS = 256
class _WsTimeoutFactory(Protocol):
    def __call__(
        self, *, ws_receive: float | None = None, ws_close: float | None = None
    ) -> ClientWSTimeout: ...


# aiohttp.ClientWSTimeout uses legacy @attr.s/attr.ib(type=...) so Pyright omits init params.
_WS_CONNECT_TIMEOUT: ClientWSTimeout = cast(_WsTimeoutFactory, ClientWSTimeout)(ws_close=15.0)
_STREAM_READ_TIMEOUT = ClientTimeout(total=None, sock_connect=10.0, sock_read=30.0)


@dataclass
class _HlsSession:
    session_id: str
    camera_id: str
    owner_key: str
    preview_id: str | None
    last_seen: float


def _safe_hls_path(tail: str) -> str | None:
    cleaned = tail.lstrip("/")
    if not cleaned or ".." in cleaned or "/" in cleaned:
        return None
    if cleaned not in _HLS_ENTRY_FILES and cleaned not in _HLS_CHILD_FILES:
        return None
    return cleaned


def _safe_preview_id(raw: str | None) -> str | None:
    if not raw:
        return None
    return raw if _HLS_ID_RE.fullmatch(raw) else None


class ScopedMediaProxy:
    """Relay relative browser live preview requests safely without opening go2rtc /api/*."""

    def __init__(
        self,
        *,
        auth: BridgeAuth,
        streams: BridgeStreamManager,
        session: ClientSession,
        api_base_url: str,
        api_username: str,
        api_password: str,
    ) -> None:
        self._auth = auth
        self._streams = streams
        self._session = session
        self._api_base_url = api_base_url.rstrip("/")
        self._ws_base_url = self._api_base_url.replace("http://", "ws://", 1)
        self._headers = go2rtc_auth_headers(api_username, api_password)
        self._hls_sessions: dict[str, _HlsSession] = {}
        self._active_ws: set[web.WebSocketResponse] = set()
        self._active_tasks: set[asyncio.Task[Any]] = set()
        self._closing = False

    def drop_hls_sessions(
        self, camera_id: str, owner_key: str, *, preview_id: str | None = None
    ) -> tuple[str, ...]:
        """Invalidate and return active HLS session IDs matching camera, owner, and preview."""
        dropped: list[str] = []
        for sid, sess in list(self._hls_sessions.items()):
            if (
                sess.camera_id == camera_id
                and sess.owner_key == owner_key
                and sess.preview_id == preview_id
            ):
                self._hls_sessions.pop(sid, None)
                dropped.append(sid)
        return tuple(dropped)

    async def async_shutdown(self) -> None:
        """Close active WebSockets and cancel active media handler tasks cleanly."""
        self._closing = True
        for ws in list(self._active_ws):
            if not ws.closed:
                try:
                    await ws.close(code=1001, message=b"server_shutdown")
                except Exception:
                    pass
        current = asyncio.current_task()
        tasks = [t for t in list(self._active_tasks) if t is not current and not t.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def _track_current_task(self) -> asyncio.Task[Any] | None:
        task = asyncio.current_task()
        if task is not None:
            self._active_tasks.add(task)
        return task

    def _sweep_hls_sessions(self, now: float) -> None:
        expired = [
            sid
            for sid, sess in self._hls_sessions.items()
            if now - sess.last_seen > _HLS_SESSION_TTL
        ]
        for sid in expired:
            self._hls_sessions.pop(sid, None)
        while len(self._hls_sessions) >= _MAX_HLS_SESSIONS:
            oldest = next(iter(self._hls_sessions))
            self._hls_sessions.pop(oldest, None)

    def _authorize_camera(self, request: web.Request) -> tuple[str, AuthContext]:
        if self._closing:
            raise web.HTTPServiceUnavailable(text="Server shutting down")
        ctx = self._auth.authenticate_request(request)
        if not ctx.authenticated:
            raise web.HTTPUnauthorized(text="Authentication required")
        camera_id = request.match_info["camera_id"]
        if self._streams.get_camera(camera_id) is None:
            raise web.HTTPNotFound(text="Unknown camera")
        return camera_id, ctx

    def _validate_ws_origin(self, request: web.Request, *, via_ingress: bool) -> None:
        raw_origin = request.headers.get("Origin")
        if not raw_origin:
            return
        try:
            origin = URL(raw_origin)
        except ValueError as err:
            raise web.HTTPForbidden(text="Invalid WebSocket origin") from err
        if origin.scheme not in {"http", "https"} or not origin.raw_authority:
            raise web.HTTPForbidden(text="Invalid WebSocket origin")
        allowed_hosts = {request.host.lower()}
        if via_ingress:
            fwd_host = request.headers.get("X-Forwarded-Host", "").strip().lower()
            if fwd_host:
                allowed_hosts.add(fwd_host)
        if origin.raw_authority.lower() not in allowed_hosts:
            raise web.HTTPForbidden(text="Cross-origin WebSocket rejected")

    async def handle_live_ws(self, request: web.Request) -> web.StreamResponse:
        """Proxy WebSocket MSE/fMP4 stream for one authorized camera."""
        camera_id, ctx = self._authorize_camera(request)
        self._validate_ws_origin(request, via_ingress=ctx.via_ingress)
        task = self._track_current_task()
        preview_id = _safe_preview_id(request.query.get("preview_id"))
        lease_id = await self._streams.async_acquire_transport(camera_id, preview_id=preview_id)
        client_ws: web.WebSocketResponse | None = None
        try:
            client_ws = web.WebSocketResponse(max_msg_size=8 * 1024 * 1024)
            await client_ws.prepare(request)
            self._active_ws.add(client_ws)
            stream_name = self._streams.stream_name(camera_id)
            upstream_url = f"{self._ws_base_url}/api/ws?{urlencode({'src': stream_name})}"
            try:
                async with self._session.ws_connect(
                    upstream_url,
                    headers=self._headers,
                    timeout=_WS_CONNECT_TIMEOUT,
                    max_msg_size=8 * 1024 * 1024,
                ) as upstream_ws:
                    await self._relay_ws_pair(client_ws, upstream_ws)
            except (ClientError, asyncio.TimeoutError):
                await client_ws.close(code=1011, message=b"media_upstream_error")
            return client_ws
        finally:
            if client_ws is not None:
                self._active_ws.discard(client_ws)
                if not client_ws.closed:
                    try:
                        await client_ws.close()
                    except Exception:
                        pass
            if task is not None:
                self._active_tasks.discard(task)
            await self._streams.async_release_transport(camera_id, lease_id)

    async def _relay_ws_pair(self, client_ws: web.WebSocketResponse, upstream_ws: object) -> None:
        c2u = asyncio.create_task(self._forward_ws(client_ws, upstream_ws))
        u2c = asyncio.create_task(self._forward_ws(upstream_ws, client_ws))
        try:
            done, _ = await asyncio.wait(
                {c2u, u2c}, return_when=asyncio.FIRST_COMPLETED
            )
            for task in done:
                task.result()
        finally:
            for task in (c2u, u2c):
                if not task.done():
                    task.cancel()
            await asyncio.gather(c2u, u2c, return_exceptions=True)

    async def _forward_ws(self, src: object, dst: object) -> None:
        async for msg in src:  # type: ignore[attr-defined]
            if msg.type == WSMsgType.TEXT:
                await dst.send_str(msg.data)  # type: ignore[attr-defined]
            elif msg.type == WSMsgType.BINARY:
                await dst.send_bytes(msg.data)  # type: ignore[attr-defined]
            elif msg.type in {WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.CLOSED}:
                return
            elif msg.type == WSMsgType.ERROR:
                return

    async def handle_live_mp4(self, request: web.Request) -> web.StreamResponse:
        """Proxy progressive fMP4 stream over same-origin HTTP."""
        camera_id, _ = self._authorize_camera(request)
        task = self._track_current_task()
        preview_id = _safe_preview_id(request.query.get("preview_id"))
        lease_id = await self._streams.async_acquire_transport(camera_id, preview_id=preview_id)
        try:
            stream_name = self._streams.stream_name(camera_id)
            upstream_url = f"{self._api_base_url}/api/stream.mp4?{urlencode({'src': stream_name})}"
            return await self._stream_http_upstream(request, upstream_url, "video/mp4")
        finally:
            if task is not None:
                self._active_tasks.discard(task)
            await self._streams.async_release_transport(camera_id, lease_id)

    async def handle_live_hls(self, request: web.Request) -> web.StreamResponse:
        """Proxy go2rtc HLS master playlist, child session playlist, init, and segments."""
        camera_id, ctx = self._authorize_camera(request)
        tail = _safe_hls_path(request.match_info.get("tail", "stream.m3u8"))
        if tail is None:
            raise web.HTTPBadRequest(text="Invalid HLS path")
        owner_key = ctx.username or "anon"
        session_id = request.query.get("id")
        if session_id is None and tail in _HLS_ENTRY_FILES:
            preview_id = request.query.get("preview_id")
            if preview_id is not None and not _HLS_ID_RE.fullmatch(preview_id):
                raise web.HTTPBadRequest(text="Invalid preview id")
            return await self._serve_hls_entry(camera_id, owner_key, preview_id)
        if session_id is None or tail not in _HLS_CHILD_FILES:
            raise web.HTTPBadRequest(text="Missing or invalid HLS session id")
        return await self._serve_hls_child(request, camera_id, owner_key, tail, session_id)

    async def _serve_hls_entry(
        self, camera_id: str, owner_key: str, preview_id: str | None
    ) -> web.Response:
        task = self._track_current_task()
        try:
            if preview_id is None:
                await self._streams.async_prepare_preview(camera_id)
            stream_name = self._streams.stream_name(camera_id)
            upstream_url = (
                f"{self._api_base_url}/api/stream.m3u8?{urlencode({'src': stream_name})}&mp4"
            )
            text = await self._fetch_hls_entry_text(upstream_url)
            if isinstance(text, web.Response):
                return text
            now = time.monotonic()
            self._sweep_hls_sessions(now)
            for _uri, sid in _HLS_PLAYLIST_URI_RE.findall(text):
                self._hls_sessions[sid] = _HlsSession(
                    session_id=sid,
                    camera_id=camera_id,
                    owner_key=owner_key,
                    preview_id=preview_id,
                    last_seen=now,
                )
                await self._streams.async_touch_hls_session(
                    camera_id, sid, preview_id=preview_id
                )
            rewritten = _HLS_PLAYLIST_URI_RE.sub(r"\1", text)
            return web.Response(
                text=rewritten,
                content_type="application/vnd.apple.mpegurl",
                headers={"Cache-Control": "no-store"},
            )
        finally:
            if task is not None:
                self._active_tasks.discard(task)

    async def _fetch_hls_entry_text(self, upstream_url: str) -> str | web.Response:
        try:
            async with self._session.get(
                upstream_url, headers=self._headers, timeout=_STREAM_READ_TIMEOUT
            ) as upstream:
                if upstream.status != 200:
                    return web.Response(status=upstream.status, text="Upstream media error")
                return await upstream.text()
        except (ClientError, asyncio.TimeoutError):
            return web.Response(status=502, text="Media upstream disconnected")

    async def _serve_hls_child(
        self,
        request: web.Request,
        camera_id: str,
        owner_key: str,
        tail: str,
        session_id: str,
    ) -> web.StreamResponse:
        if not _HLS_ID_RE.fullmatch(session_id):
            raise web.HTTPBadRequest(text="Invalid HLS session id")
        now = time.monotonic()
        self._sweep_hls_sessions(now)
        sess = self._hls_sessions.get(session_id)
        if sess is None:
            raise web.HTTPNotFound(text="HLS session unknown or closed")
        if sess.camera_id != camera_id or sess.owner_key != owner_key:
            raise web.HTTPForbidden(text="HLS session does not belong to camera or client")
        sess.last_seen = now
        task = self._track_current_task()
        try:
            await self._streams.async_touch_hls_session(camera_id, session_id)
            params: dict[str, str] = {"id": session_id}
            seg_n = request.query.get("n")
            if seg_n is not None:
                if not seg_n.isascii() or not seg_n.isdecimal():
                    raise web.HTTPBadRequest(text="Invalid HLS segment index")
                params["n"] = seg_n
            upstream_url = f"{self._api_base_url}/api/hls/{tail}?{urlencode(params)}"
            ctype = "application/vnd.apple.mpegurl" if tail.endswith(".m3u8") else "video/mp4"
            return await self._stream_http_upstream(request, upstream_url, ctype)
        finally:
            if task is not None:
                self._active_tasks.discard(task)

    async def _stream_http_upstream(
        self, request: web.Request, upstream_url: str, default_type: str
    ) -> web.StreamResponse:
        try:
            async with self._session.get(
                upstream_url, headers=self._headers, timeout=_STREAM_READ_TIMEOUT
            ) as upstream:
                if upstream.status != 200:
                    return web.Response(status=upstream.status, text="Upstream media error")
                response = web.StreamResponse(
                    status=200,
                    headers={
                        "Content-Type": upstream.headers.get("Content-Type", default_type),
                        "Cache-Control": "no-store",
                    },
                )
                await response.prepare(request)
                async for chunk in upstream.content.iter_chunked(16384):
                    await response.write(chunk)
                await response.write_eof()
                return response
        except (ClientError, asyncio.TimeoutError, ConnectionResetError):
            return web.Response(status=502, text="Media upstream disconnected")
