"""Lightweight HA OS Companion Media Engine runtime (zero operator credentials)."""

from __future__ import annotations

import html
import logging
import os

from aiohttp import ClientError, ClientSession, ClientTimeout, web

from .auth import _sanitize_ingress_prefix
from .config import BridgeConfig
from .supervisor import Go2RtcSupervisor

_LOGGER = logging.getLogger(__name__)
_CSP = "default-src 'none'; style-src 'unsafe-inline'"


class CompanionApplication:
    """Stateless go2rtc companion service for the native Home Assistant integration."""

    def __init__(self, config: BridgeConfig) -> None:
        self.config = config
        self.session: ClientSession | None = None
        self.supervisor: Go2RtcSupervisor | None = None
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None
        self.bound_port: int = config.http_port

    def _is_trusted_ingress(self, request: web.Request) -> bool:
        if not self.config.ingress_enabled:
            return False
        if (request.remote or "") != self.config.trusted_proxy_ip:
            return False
        raw = request.headers.get("X-Forwarded-Prefix") or request.headers.get("X-Ingress-Path")
        return _sanitize_ingress_prefix(raw) is not None

    async def _active_stream_count(self) -> int:
        if self.session is None or self.supervisor is None or not self.supervisor.is_running:
            return 0
        try:
            async with self.session.get(
                f"{self.supervisor.api_base_url}/api/streams",
                timeout=ClientTimeout(total=2.0),
            ) as resp:
                if resp.status != 200:
                    return 0
                payload = await resp.json(content_type=None)
                return len(payload) if isinstance(payload, dict) else 0
        except (ClientError, TimeoutError, ValueError):
            return 0

    async def _handle_health(self, _request: web.Request) -> web.Response:
        ok = self.supervisor is not None and self.supervisor.is_running
        return web.json_response(
            {
                "status": "ok" if ok else "degraded",
                "mode": "ha_companion",
                "go2rtc_status": self.supervisor.status if self.supervisor else "stopped",
                "go2rtc_version": self.supervisor.go2rtc_version if self.supervisor else None,
            },
            status=200 if ok else 503,
        )

    async def _handle_status_page(self, request: web.Request) -> web.Response:
        if self.config.ingress_only and not self._is_trusted_ingress(request):
            return web.Response(text="Ingress required", status=403)
        version = html.escape(
            (self.supervisor.go2rtc_version if self.supervisor else None) or "unknown"
        )
        status = html.escape(self.supervisor.status if self.supervisor else "stopped")
        streams = await self._active_stream_count()
        body = (
            "<!doctype html><html lang='ru'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<title>Дом.ру и Электронный город — Companion</title>"
            "<style>body{font-family:system-ui,sans-serif;max-width:680px;margin:2rem auto;"
            "padding:0 1rem;background:#0f172a;color:#e2e8f0;line-height:1.5}"
            ".card{background:#1e293b;border-radius:12px;padding:1.25rem 1.5rem;"
            "border:1px solid #334155}dt{color:#94a3b8;font-size:.85rem}"
            "dd{margin:0 0 .75rem;font-weight:600}code{background:#0f172a;"
            "padding:.1rem .35rem;border-radius:4px}</style></head><body>"
            "<div class='card'><h1>Дом.ру и Электронный город</h1>"
            "<p>Режим: <strong>HA Companion Media Engine</strong> "
            "(только изолированный go2rtc для нативной интеграции Home Assistant).</p>"
            f"<dl><dt>Статус go2rtc</dt><dd>{status}</dd>"
            f"<dt>Версия go2rtc</dt><dd>{version}</dd>"
            f"<dt>Активных потоков</dt><dd>{streams}</dd>"
            "<dt>Внутренний адрес API</dt><dd><code>http://&lt;hostname&gt;:1984</code></dd></dl>"
            "<p>Второй вход в аккаунт оператора не требуется: откройте "
            "<em>Настройки → Устройства и службы → Дом.ру и Электронный город</em> "
            "и подключите приложение в один клик.</p>"
            "<p>Для самостоятельного использования без HA (NVR/Frigate, REST API, "
            "Telegram-бот) переключите опцию <code>mode</code> на "
            "<code>standalone</code> в настройках приложения.</p></div></body></html>"
        )
        return web.Response(
            text=body,
            content_type="text/html",
            headers={"Cache-Control": "no-store", "Content-Security-Policy": _CSP},
        )

    async def async_start(self) -> None:
        """Start isolated go2rtc engine and minimal Ingress/health HTTP server."""
        self.config.runtime_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.config.runtime_dir, 0o700)
        self.session = ClientSession()
        try:
            self.supervisor = Go2RtcSupervisor(
                binary=self.config.go2rtc_binary,
                runtime_dir=self.config.runtime_dir,
                api_port=self.config.go2rtc_api_port,
                rtsp_listen=self.config.rtsp_listen,
                rtsp_username="",
                rtsp_password="",
                companion_mode=True,
                api_listen=self.config.go2rtc_api_listen,
            )
            await self.supervisor.async_start(self.session)
            app = web.Application()
            app.router.add_get("/api/v1/health", self._handle_health)
            app.router.add_get("/", self._handle_status_page)
            self._runner = web.AppRunner(app, access_log=None, shutdown_timeout=5.0)
            await self._runner.setup()
            self._site = web.TCPSite(self._runner, self.config.http_host, self.config.http_port)
            await self._site.start()
            server = getattr(self._site, "_server", None)
            sockets = getattr(server, "sockets", None) or ()
            if sockets:
                self.bound_port = int(sockets[0].getsockname()[1])
        except BaseException:
            await self.async_stop()
            raise

    async def async_stop(self) -> None:
        """Shut down HTTP server, go2rtc supervisor, and aiohttp session."""
        runner, self._runner = self._runner, None
        self._site = None
        supervisor, self.supervisor = self.supervisor, None
        session, self.session = self.session, None
        if runner is not None:
            await runner.cleanup()
        if supervisor is not None:
            await supervisor.async_stop()
        if session is not None and not session.closed:
            await session.close()
