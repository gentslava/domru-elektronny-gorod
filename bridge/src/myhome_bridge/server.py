"""HTTP API, static UI delivery, CSRF/role guards, and scoped media endpoints."""

from __future__ import annotations

import asyncio
import hmac
import json
import mimetypes
from pathlib import Path
from typing import Any

from aiohttp import web

from .auth import SESSION_COOKIE, AuthContext, BridgeAuth, hash_password, verify_password
from .config import BridgeConfig
from .events import EventBus
from .fcm_listener import FcmListener, FcmRouteHandler
from .fixture import SyntheticFlvFixture
from .frigate import FrigateCameraEntry, render_frigate_yaml
from .intercom_routes import IntercomRouteHandler
from .intercom_service import IntercomService
from .media_proxy import ScopedMediaProxy
from .onboarding_routes import OnboardingRouteHandler
from .storage import AdminAccount, BridgeStorage
from ._storage_models import has_control_chars
from .streams import BridgeStreamManager, CameraDescriptor
from .supervisor import Go2RtcSupervisor
from .telegram_bot import TelegramBotService
from .telegram_routes import TelegramRouteHandler
from .token_routes import TokenAndAutomationRouteHandler

_CSP_HEADER = (
    "default-src 'self'; media-src 'self' blob:; connect-src 'self' ws: wss:; "
    "img-src 'self' data: blob:; style-src 'self'; script-src 'self'"
)


def _truthy_query(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes"}


def _clean_rtsp_host(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = raw.strip()
    if not cleaned or has_control_chars(cleaned) or any(ch in cleaned for ch in "/:@\\?# \t\r\n"):
        return None
    return cleaned


class BridgeHttpServer:
    """Async aiohttp HTTP/WebSocket server for Bridge UI, NVR API, and live preview."""

    def __init__(
        self,
        *,
        config: BridgeConfig,
        storage: BridgeStorage,
        auth: BridgeAuth,
        supervisor: Go2RtcSupervisor,
        streams: BridgeStreamManager,
        media_proxy: ScopedMediaProxy,
        fixture: SyntheticFlvFixture | None = None,
        onboarding: Any = None,
        operator_media: Any = None,
        event_bus: EventBus | None = None,
        intercom: IntercomService | None = None,
        fcm_listener: FcmListener | None = None,
        telegram_service: TelegramBotService | None = None,
    ) -> None:
        self._config = config
        self._storage = storage
        self._auth = auth
        self._supervisor = supervisor
        self._streams = streams
        self._media_proxy = media_proxy
        self._fixture = fixture
        self._onboarding = onboarding
        self._operator_media = operator_media
        self._event_bus = event_bus
        self._intercom = intercom
        self._fcm_listener = fcm_listener
        self._telegram_service = telegram_service
        self._onboarding_routes = OnboardingRouteHandler(
            storage=storage,
            onboarding=onboarding,
            operator_media=operator_media,
            require_admin=self._require_admin,
            read_json_dict=self._read_json_dict,
        )
        self.app = web.Application(middlewares=[self._security_middleware])
        self._register_routes()
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None
        self.bound_port: int = config.http_port
        self._setup_lock = asyncio.Lock()

    def _register_routes(self) -> None:
        r = self.app.router
        r.add_get("/", self._handle_index)
        r.add_get("/styles.css", self._handle_static_asset)
        r.add_get("/player.js", self._handle_static_asset)
        r.add_get("/onboarding.js", self._handle_static_asset)
        r.add_get("/controls.js", self._handle_static_asset)
        r.add_get("/app.js", self._handle_static_asset)
        self._onboarding_routes.register(r)
        r.add_get("/api/v1/health", self._handle_health)
        r.add_get("/api/v1/auth/session", self._handle_session)
        r.add_post("/api/v1/setup", self._handle_setup)
        r.add_post("/api/v1/auth/login", self._handle_login)
        r.add_post("/api/v1/auth/logout", self._handle_logout)
        r.add_get("/api/v1/cameras", self._handle_cameras)
        r.add_post("/api/v1/cameras/{camera_id}/publish", self._handle_publish)
        r.add_delete("/api/v1/cameras/{camera_id}/publish", self._handle_unpublish)
        r.add_post("/api/v1/cameras/{camera_id}/refresh", self._handle_refresh)
        r.add_post("/api/v1/cameras/{camera_id}/preview", self._handle_preview_start)
        r.add_delete("/api/v1/cameras/{camera_id}/preview", self._handle_preview_stop)
        r.add_get("/api/v1/cameras/{camera_id}/live/ws", self._media_proxy.handle_live_ws)
        r.add_get("/api/v1/cameras/{camera_id}/live.mp4", self._media_proxy.handle_live_mp4)
        r.add_get(
            "/api/v1/cameras/{camera_id}/live/hls/{tail:.*}",
            self._media_proxy.handle_live_hls,
        )
        r.add_get("/api/v1/nvr/frigate-config", self._handle_frigate_config)
        r.add_post("/api/v1/rtsp/rotate", self._handle_rotate_rtsp)
        r.add_put("/api/v1/settings/rtsp-host", self._handle_set_rtsp_host)
        if self._intercom is not None:
            IntercomRouteHandler(
                service=self._intercom,
                streams=self._streams,
                storage=self._storage,
                config=self._config,
                require_access=self._require_access,
                require_control=self._require_control,
                read_json_dict=self._read_json_dict,
            ).register(r)
        if self._event_bus is not None:
            TokenAndAutomationRouteHandler(
                self._storage,
                self._event_bus,
                self._require_access,
                self._require_admin,
                self._read_json_dict,
            ).register(r)
        if self._fcm_listener is not None:
            FcmRouteHandler(
                self._fcm_listener, self._storage, self._require_admin, self._read_json_dict
            ).register(r)
        if self._telegram_service is not None:
            TelegramRouteHandler(
                self._telegram_service, self._storage, self._require_admin, self._read_json_dict
            ).register(r)
        if self._fixture is not None:
            r.add_post("/api/v1/fixture/{camera_id}/expire", self._handle_fixture_expire)
            r.add_get("/api/v1/fixture/{camera_id}/status", self._handle_fixture_status)
            r.add_post("/api/v1/fixture/{camera_id}/drop-upstream", self._handle_fixture_drop)

    async def async_start(self) -> None:
        """Start aiohttp server bound to configured host and port."""
        self._runner = web.AppRunner(self.app, access_log=None, shutdown_timeout=5.0)
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, self._config.http_host, self._config.http_port)
        await self._site.start()
        if self._site.port:
            self.bound_port = self._site.port
        elif self._runner.addresses:
            self.bound_port = int(self._runner.addresses[0][1])

    async def async_stop(self) -> None:
        """Stop aiohttp server cleanly."""
        await self._media_proxy.async_shutdown()
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    @web.middleware
    async def _security_middleware(
        self, request: web.Request, handler: Any
    ) -> web.StreamResponse:
        if (
            self._config.ingress_only
            and request.path != "/api/v1/health"
            and not self._auth.authenticate_request(request).via_ingress
        ):
            return web.json_response({"error": "ingress_required"}, status=403)
        try:
            response = await handler(request)
        except web.HTTPException as exc:
            exc.headers["X-Content-Type-Options"] = "nosniff"
            exc.headers["Referrer-Policy"] = "no-referrer"
            exc.headers["Content-Security-Policy"] = _CSP_HEADER
            raise
        if not isinstance(response, web.WebSocketResponse):
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["Content-Security-Policy"] = _CSP_HEADER
        return response

    def _require_access(self, request: web.Request, *, check_csrf: bool = False) -> AuthContext:
        ctx = self._auth.authenticate_request(request)
        if not ctx.authenticated:
            raise web.HTTPUnauthorized(
                text=json.dumps({"error": "unauthorized"}),
                content_type="application/json",
            )
        if check_csrf and ctx.csrf_token is not None and not self._auth.verify_csrf(request, ctx):
            raise web.HTTPForbidden(
                text=json.dumps({"error": "csrf_invalid"}),
                content_type="application/json",
            )
        return ctx

    def _require_control(self, request: web.Request, *, check_csrf: bool = False) -> AuthContext:
        ctx = self._require_access(request)
        if ctx.role not in {"admin", "control"}:
            raise web.HTTPForbidden(
                text=json.dumps({"error": "control_required"}),
                content_type="application/json",
            )
        if check_csrf and ctx.csrf_token is not None and not self._auth.verify_csrf(request, ctx):
            raise web.HTTPForbidden(
                text=json.dumps({"error": "csrf_invalid"}),
                content_type="application/json",
            )
        return ctx

    def _require_admin(self, request: web.Request, *, check_csrf: bool = False) -> AuthContext:
        ctx = self._require_access(request)
        if ctx.role != "admin":
            raise web.HTTPForbidden(
                text=json.dumps({"error": "admin_required"}),
                content_type="application/json",
            )
        if check_csrf and not self._auth.verify_csrf(request, ctx):
            raise web.HTTPForbidden(
                text=json.dumps({"error": "csrf_invalid"}),
                content_type="application/json",
            )
        return ctx

    def _resolve_camera(self, request: web.Request) -> CameraDescriptor:
        cam = self._streams.get_camera(request.match_info["camera_id"])
        if cam is None:
            raise web.HTTPNotFound(
                text=json.dumps({"error": "camera_not_found"}),
                content_type="application/json",
            )
        return cam

    async def _read_json_dict(self, request: web.Request) -> dict[str, Any]:
        try:
            body = await request.json()
        except (ValueError, UnicodeDecodeError):
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "invalid_json"}),
                content_type="application/json",
            ) from None
        if not isinstance(body, dict):
            raise web.HTTPBadRequest(
                text=json.dumps({"error": "json_object_required"}),
                content_type="application/json",
            )
        return body

    async def _handle_index(self, request: web.Request) -> web.Response:
        return self._serve_ui_file("index.html", "text/html")

    async def _handle_static_asset(self, request: web.Request) -> web.Response:
        name = Path(request.path).name
        ctype, _ = mimetypes.guess_type(name)
        return self._serve_ui_file(name, ctype or "application/octet-stream")

    def _serve_ui_file(self, filename: str, content_type: str) -> web.Response:
        target = (self._config.ui_dir / filename).resolve()
        if target.parent != self._config.ui_dir.resolve() or not target.is_file():
            raise web.HTTPNotFound(text="Not found")
        return web.Response(
            text=target.read_text(encoding="utf-8"),
            content_type=content_type,
            headers={"Cache-Control": "no-store"},
        )

    async def _handle_health(self, request: web.Request) -> web.Response:
        return web.json_response(
            {
                "status": "ok" if self._supervisor.is_running else "degraded",
                "mode": self._config.mode,
                "go2rtc_status": self._supervisor.status,
                "go2rtc_version": self._supervisor.go2rtc_version,
                "setup_required": self._storage.state.admin is None,
                "refresh_interval": self._config.refresh_interval,
                "rtsp_enabled": self._config.rtsp_public_port is not None,
                "rtsp_public_port": self._config.rtsp_public_port,
            }
        )

    async def _handle_session(self, request: web.Request) -> web.Response:
        ctx = self._auth.authenticate_request(request)
        setup_required = self._storage.state.admin is None
        return web.json_response(
            {
                "authenticated": ctx.authenticated,
                "setup_required": setup_required,
                "setup_hint": (
                    "docker compose exec bridge cat /data/bootstrap.secret"
                    if setup_required
                    else None
                ),
                "role": ctx.role,
                "username": ctx.username,
                "via_ingress": ctx.via_ingress,
                "ingress_prefix": ctx.ingress_prefix,
                "csrf_token": ctx.csrf_token,
                "fixture_mode": self._config.fixture_mode,
                "operator_available": self._onboarding is not None,
                "rtsp_public_host": (
                    self._storage.state.rtsp_public_host or self._config.rtsp_public_host
                ),
                "rtsp_public_port": self._config.rtsp_public_port,
            }
        )

    def _is_secure_request(self, request: web.Request) -> bool:
        if request.scheme == "https":
            return True
        if request.remote == self._config.trusted_proxy_ip:
            return request.headers.get("X-Forwarded-Proto", "").strip().lower() == "https"
        return False

    async def _handle_setup(self, request: web.Request) -> web.Response:
        key = request.remote or "unknown"
        wait = self._auth.check_rate_limit(key)
        if wait > 0.0:
            return web.json_response(
                {"error": "rate_limited", "retry_after": round(wait, 1)}, status=429
            )
        body = await self._read_json_dict(request)
        bootstrap = str(body.get("bootstrap_secret") or "")
        username = str(body.get("username") or "").strip()
        password = str(body.get("password") or "")
        async with self._setup_lock:
            if self._storage.state.admin is not None:
                return web.json_response({"error": "already_configured"}, status=409)
            if not self._auth.verify_bootstrap_secret(bootstrap):
                self._auth.record_login_result(key, success=False)
                return web.json_response({"error": "invalid_bootstrap_secret"}, status=403)
            if len(username) < 2 or len(password) < 8:
                return web.json_response({"error": "weak_credentials"}, status=400)
            if has_control_chars(username) or ":" in username:
                return web.json_response({"error": "invalid_username"}, status=400)
            salt_hex, hash_hex = await hash_password(password)
            admin = AdminAccount(username=username, salt_hex=salt_hex, hash_hex=hash_hex)
            await self._storage.async_set_admin(admin)
            self._auth.clear_bootstrap_secret()
            self._auth.record_login_result(key, success=True)
        cookie = self._auth.issue_session_cookie(username)
        response = web.json_response(
            {
                "authenticated": True,
                "role": "admin",
                "username": username,
                "csrf_token": self._auth.csrf_token_for(username),
            }
        )
        response.set_cookie(
            SESSION_COOKIE,
            cookie,
            httponly=True,
            samesite="Lax",
            secure=self._is_secure_request(request),
            path="/",
        )
        return response

    async def _handle_login(self, request: web.Request) -> web.Response:
        admin = self._storage.state.admin
        if admin is None:
            return web.json_response({"error": "setup_required"}, status=409)
        key = request.remote or "unknown"
        wait = self._auth.check_rate_limit(key)
        if wait > 0.0:
            return web.json_response(
                {"error": "rate_limited", "retry_after": round(wait, 1)}, status=429
            )
        body = await self._read_json_dict(request)
        username = str(body.get("username") or "").strip()
        password = str(body.get("password") or "")
        pwd_ok = await verify_password(password, admin)
        ok = hmac.compare_digest(username, admin.username) and pwd_ok
        self._auth.record_login_result(key, success=ok)
        if not ok:
            return web.json_response({"error": "invalid_credentials"}, status=401)
        cookie = self._auth.issue_session_cookie(username)
        response = web.json_response(
            {
                "authenticated": True,
                "role": "admin",
                "username": username,
                "csrf_token": self._auth.csrf_token_for(username),
            }
        )
        response.set_cookie(
            SESSION_COOKIE,
            cookie,
            httponly=True,
            samesite="Lax",
            secure=self._is_secure_request(request),
            path="/",
        )
        return response

    async def _handle_logout(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        await self._storage.async_bump_session_epoch()
        response = web.json_response({"authenticated": False})
        response.del_cookie(
            SESSION_COOKIE,
            httponly=True,
            samesite="Lax",
            secure=self._is_secure_request(request),
            path="/",
        )
        return response

    async def _handle_cameras(self, request: web.Request) -> web.Response:
        ctx = self._require_access(request)
        include_creds = _truthy_query(request.query.get("include_credentials"))
        if include_creds and ctx.role != "admin":
            return web.json_response({"error": "admin_required"}, status=403)
        rtsp_host = (
            _clean_rtsp_host(request.query.get("rtsp_host"))
            or self._storage.state.rtsp_public_host
            or self._config.rtsp_public_host
        )
        place_id = (request.query.get("place_id") or "").strip() or None
        payload = await self._onboarding_routes.serialize_cameras(
            self._streams,
            rtsp_host=rtsp_host,
            rtsp_port=self._config.rtsp_public_port,
            include_creds=include_creds,
            place_id=place_id,
        )
        return web.json_response(
            payload, headers={"Cache-Control": "no-store"} if include_creds else None
        )

    async def _handle_publish(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        cam = self._resolve_camera(request)
        try:
            state = await self._streams.async_publish(cam.camera_id)
        except RuntimeError as err:
            return web.json_response({"error": str(err)}, status=502)
        return web.json_response(
            {"camera_id": cam.camera_id, "published": state.published, "status": state.status}
        )

    async def _handle_unpublish(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        cam = self._resolve_camera(request)
        state = await self._streams.async_unpublish(cam.camera_id)
        return web.json_response(
            {"camera_id": cam.camera_id, "published": state.published, "status": state.status}
        )

    async def _handle_refresh(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        cam = self._resolve_camera(request)
        state = await self._streams.async_refresh_camera(cam.camera_id)
        return web.json_response(
            {
                "camera_id": cam.camera_id,
                "refresh_count": state.refresh_count,
                "status": state.status,
            }
        )

    async def _handle_preview_start(self, request: web.Request) -> web.Response:
        self._require_access(request, check_csrf=True)
        cam = self._resolve_camera(request)
        try:
            state, preview_id = await self._streams.async_prepare_preview(cam.camera_id)
        except RuntimeError as err:
            return web.json_response({"error": str(err)}, status=502)
        return web.json_response(
            {
                "camera_id": cam.camera_id,
                "preview_id": preview_id,
                "stream_name": state.stream_name,
                "has_audio": state.has_audio,
                "audio_mode": state.audio_mode,
                "ws_path": f"./api/v1/cameras/{cam.camera_id}/live/ws?preview_id={preview_id}",
                "mp4_path": f"./api/v1/cameras/{cam.camera_id}/live.mp4?preview_id={preview_id}",
                "hls_path": (
                    f"./api/v1/cameras/{cam.camera_id}/live/hls/stream.m3u8?preview_id={preview_id}"
                ),
                "published": state.published,
            }
        )

    async def _handle_preview_stop(self, request: web.Request) -> web.Response:
        ctx = self._require_access(request, check_csrf=True)
        cam = self._resolve_camera(request)
        pid = request.query.get("preview_id") or None
        sids = self._media_proxy.drop_hls_sessions(
            cam.camera_id, ctx.username or "anon", preview_id=pid
        )
        await self._streams.async_release_preview(
            cam.camera_id, preview_id=pid, hls_session_ids=sids
        )
        return web.json_response({"camera_id": cam.camera_id, "released": True})

    async def _handle_frigate_config(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=False)
        if self._config.rtsp_public_port is None:
            return web.json_response({"error": "rtsp_port_disabled"}, status=400)
        rtsp_host = (
            _clean_rtsp_host(request.query.get("rtsp_host"))
            or self._storage.state.rtsp_public_host
            or self._config.rtsp_public_host
        )
        if not rtsp_host:
            return web.json_response({"error": "rtsp_host_required"}, status=400)
        include_creds = _truthy_query(request.query.get("include_credentials"))
        entries = []
        for cam in self._streams.list_cameras():
            state = self._streams.get_state(cam.camera_id)
            if not state.published:
                continue
            url = self._streams.rtsp_url(
                cam.camera_id,
                rtsp_host=rtsp_host,
                rtsp_port=self._config.rtsp_public_port,
                include_credentials=include_creds,
            )
            if url is not None:
                row = (cam.camera_id, cam.name, state.stream_name, url, state.has_audio)
                entries.append(FrigateCameraEntry(*row))
        return web.json_response(
            {"yaml": render_frigate_yaml(entries)},
            headers={"Cache-Control": "no-store"} if include_creds else None,
        )

    async def _handle_rotate_rtsp(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        rtsp = await self._storage.async_rotate_rtsp_password()
        await self._supervisor.async_restart_with_credentials(
            self._media_proxy._session, rtsp_username=rtsp.username, rtsp_password=rtsp.password
        )
        return web.json_response({"rotated": True, "username": rtsp.username})

    async def _handle_set_rtsp_host(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        body = await self._read_json_dict(request)
        raw = body.get("rtsp_public_host")
        if raw is not None and not isinstance(raw, str):
            return web.json_response({"error": "invalid_rtsp_host"}, status=400)
        cleaned = _clean_rtsp_host(raw) if isinstance(raw, str) and raw.strip() else None
        if isinstance(raw, str) and raw.strip() and cleaned is None:
            return web.json_response({"error": "invalid_rtsp_host"}, status=400)
        saved = await self._storage.async_set_rtsp_public_host(cleaned)
        return web.json_response({"rtsp_public_host": saved})

    async def _handle_fixture_expire(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        assert self._fixture is not None
        cam = self._resolve_camera(request)
        expired = self._fixture.expire_camera_tokens(cam.camera_id)
        return web.json_response({"camera_id": cam.camera_id, "expired_tokens": expired})

    async def _handle_fixture_status(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=False)
        assert self._fixture is not None
        cam = self._resolve_camera(request)
        payload = await self._fixture.async_verify_expiry_status(
            cam.camera_id, self._media_proxy._session
        )
        return web.json_response(payload)

    async def _handle_fixture_drop(self, request: web.Request) -> web.Response:
        self._require_admin(request, check_csrf=True)
        assert self._fixture is not None
        cam = self._resolve_camera(request)
        dropped = self._fixture.drop_open_streams(cam.camera_id)
        return web.json_response({"camera_id": cam.camera_id, "dropped": dropped})
