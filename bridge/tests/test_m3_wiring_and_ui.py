"""Milestone 3 integration checks: wiring, security hardening, supervisor recovery, and DND UI."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from myhome_bridge.events import EventBus
from myhome_bridge.fcm_listener import FcmListener
from myhome_bridge.intercom_service import IntercomService
from myhome_bridge.server import BridgeHttpServer
from myhome_bridge.supervisor import Go2RtcSupervisor
from myhome_bridge.telegram_bot import TelegramBotService

from ._helpers import async_build_bridge_stack
from .test_d24_browser_ui import _find_chrome, _open_chrome_page, _wait_js

_UI_DIR = Path(__file__).resolve().parents[1] / "src" / "myhome_bridge" / "ui"


@pytest.mark.asyncio
async def test_server_mounts_m3_routes_assets_csp_and_rtsp_host(tmp_path: Path) -> None:
    """Verify split JS assets, blob CSP, security headers on 401/403, and input validation."""
    stack = await async_build_bridge_stack(
        tmp_path, "http://127.0.0.1:1984", admin_password="password123"
    )
    event_bus = EventBus(storage=stack.storage, session_getter=lambda: stack.session)
    catalog = MagicMock()
    catalog.list_locks.return_value = []
    catalog.list_places.return_value = []
    onboarding = MagicMock()
    onboarding.build_account_client = AsyncMock()
    intercom = IntercomService(
        onboarding=onboarding,
        catalog=catalog,
        storage=stack.storage,
        event_bus=event_bus,
    )
    fcm = FcmListener(storage=stack.storage, event_bus=event_bus)
    telegram = TelegramBotService(
        storage=stack.storage, event_bus=event_bus, intercom=intercom
    )
    server = BridgeHttpServer(
        config=stack.cfg,
        storage=stack.storage,
        auth=stack.auth,
        supervisor=stack.supervisor,  # type: ignore[arg-type]
        streams=stack.streams,
        media_proxy=stack.proxy,
        onboarding=onboarding,
        event_bus=event_bus,
        intercom=intercom,
        fcm_listener=fcm,
        telegram_service=telegram,
    )
    try:
        async with TestClient(TestServer(server.app)) as tc:
            idx = await tc.get("/")
            assert idx.status == 200
            assert "img-src 'self' data: blob:;" in idx.headers.get("Content-Security-Policy", "")
            html_text = await idx.text()
            for script in ("./player.js", "./controls.js", "./onboarding.js", "./app.js"):
                assert script in html_text
                assert (await tc.get(script.lstrip("."))).status == 200

            # Raised HTTPException responses still carry security headers.
            unauth = await tc.get("/api/v1/locks")
            assert unauth.status == 401
            assert unauth.headers.get("X-Content-Type-Options") == "nosniff"
            assert "Content-Security-Policy" in unauth.headers

            login = await tc.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": "password123"},
            )
            assert login.status == 200
            csrf = (await login.json())["csrf_token"]
            hdr = {"X-Bridge-CSRF": csrf}

            for path in (
                "/api/v1/locks",
                "/api/v1/tokens",
                "/api/v1/webhooks",
                "/api/v1/fcm",
                "/api/v1/telegram",
            ):
                assert (await tc.get(path)).status == 200

            cams_creds = await tc.get("/api/v1/cameras?include_credentials=1")
            assert cams_creds.status == 200
            assert cams_creds.headers.get("Cache-Control") == "no-store"

            for bad in ("bad/host", "cam\x07.local", "cam.local?x=1", "cam.local#frag"):
                res = await tc.put(
                    "/api/v1/settings/rtsp-host",
                    json={"rtsp_public_host": bad},
                    headers=hdr,
                )
                assert res.status == 400

            ok_host = await tc.put(
                "/api/v1/settings/rtsp-host",
                json={"rtsp_public_host": "192.168.1.25"},
                headers=hdr,
            )
            assert ok_host.status == 200
            assert (await ok_host.json())["rtsp_public_host"] == "192.168.1.25"
            assert stack.storage.state.rtsp_public_host == "192.168.1.25"

            frigate_creds = await tc.get("/api/v1/nvr/frigate-config?include_credentials=1")
            assert frigate_creds.status == 200
            assert frigate_creds.headers.get("Cache-Control") == "no-store"
    finally:
        await event_bus.async_close()
        await stack.session.close()


@pytest.mark.asyncio
async def test_setup_rejects_colon_and_control_char_username(tmp_path: Path) -> None:
    stack = await async_build_bridge_stack(tmp_path, "http://127.0.0.1:1984")
    stack.auth.ensure_bootstrap_secret()
    secret = stack.storage.bootstrap_path.read_text(encoding="utf-8").strip()
    try:
        async with TestClient(TestServer(stack.server.app)) as tc:
            for bad_user in ("ad:min", "ad\x07min"):
                res = await tc.post(
                    "/api/v1/setup",
                    json={
                        "bootstrap_secret": secret,
                        "username": bad_user,
                        "password": "password123",
                    },
                )
                assert res.status == 400
                assert (await res.json())["error"] == "invalid_username"
    finally:
        await stack.session.close()


@pytest.mark.asyncio
async def test_supervisor_restart_cleanup_and_guarded_callback(tmp_path: Path) -> None:
    """Failed restart cleans up child/config; on_restart exceptions don't kill watcher."""
    called = asyncio.Event()

    async def _boom() -> None:
        called.set()
        raise RuntimeError("callback_boom")

    sup = Go2RtcSupervisor(
        binary="go2rtc",
        runtime_dir=tmp_path / "rt",
        api_port=1984,
        rtsp_listen="127.0.0.1:8554",
        rtsp_username="u",
        rtsp_password="p",
        on_restart=_boom,
    )
    stop_calls = 0

    async def _fake_stop() -> None:
        nonlocal stop_calls
        stop_calls += 1

    sup._stop_child = _fake_stop  # type: ignore[method-assign]
    sup._start_child = AsyncMock(side_effect=TimeoutError("ready timeout"))  # type: ignore[method-assign]
    with pytest.raises(TimeoutError):
        await sup.async_restart_with_credentials(
            MagicMock(), rtsp_username="u2", rtsp_password="p2"
        )
    assert sup.status == "failed" and sup._started is False and stop_calls >= 2

    sup._started = True
    proc = MagicMock()
    proc.wait = AsyncMock(side_effect=[1, asyncio.CancelledError()])
    sup._process = proc
    sup._attempt_bounded_restart = AsyncMock(return_value=True)  # type: ignore[method-assign]
    with pytest.raises(asyncio.CancelledError):
        await sup._watch_child(MagicMock())
    assert called.is_set() and sup._started is True


@pytest.mark.asyncio
async def test_real_browser_controls_js_renders_and_toggles_status_dnd() -> None:
    """Real CDP check confirming controls.js renders operator `status` DND toggles."""
    if _find_chrome() is None:
        pytest.skip("Chrome/Chromium binary not available")
    shim = """<script>
window.__dndPosts = [];
window.fetch = async (url, opts = {}) => {
  const mk = (obj) => ({ ok: true, status: 200, json: async () => obj });
  if (url.includes('/auth/session')) {
    return mk({
      authenticated: true, username: 'admin', setup_required: false,
      operator_available: true, csrf_token: 'c1',
    });
  }
  if (url.includes('/account')) {
    return mk({
      available: true,
      account: {
        connected: true, auth_status: 'ok', brand_hint: 'ntk', name: 'N', account_id: 'A1',
      },
    });
  }
  if (url.includes('/cameras')) {
    return mk({ cameras: [], places: [{ place_id: 'p1', address: 'ул. Ленина, 1' }], sync: {} });
  }
  if (url.includes('/locks')) return mk({ locks: [] });
  if (url.includes('/balances')) {
    return mk({
      balances: [{ place_id: 'p1', amount_sum: 250.0, blocked: false, days_to_block: 10 }],
    });
  }
  if (url.includes('/dnd') && (opts.method || 'GET') === 'POST') {
    window.__dndPosts.push(JSON.parse(opts.body));
    return mk({ items: [] });
  }
  if (url.includes('/dnd')) {
    return mk({ items: [{ type: 'INTERCOM_CALLS', name: 'Звонки домофона', status: true }] });
  }
  return mk({});
};
</script>"""
    http_app = web.Application()
    for asset in ("styles.css", "player.js", "controls.js", "onboarding.js", "app.js"):
        async def _serve_asset(_r: web.Request, n: str = asset) -> web.StreamResponse:
            return web.FileResponse(_UI_DIR / n)

        http_app.router.add_get(f"/{asset}", _serve_asset)
    html = (_UI_DIR / "index.html").read_text(encoding="utf-8").replace(
        '<script src="./player.js" defer></script>',
        f'{shim}<script src="./player.js" defer></script>',
    )

    async def _serve_idx(_r: web.Request) -> web.Response:
        return web.Response(text=html, content_type="text/html")

    http_app.router.add_get("/", _serve_idx)
    runner = web.AppRunner(http_app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    try:
        async with _open_chrome_page(f"http://127.0.0.1:{site.port}/") as page:
            await _wait_js(
                page,
                "return document.querySelectorAll('#dnd-list input[type=checkbox]').length === 1;",
            )
            checked = await page.eval_js(
                "return document.querySelector('#dnd-list input[type=checkbox]').checked;"
            )
            assert checked is True
            await page.eval_js(
                "document.querySelector('#dnd-list input[type=checkbox]').click();"
            )
            await _wait_js(page, "return window.__dndPosts.length === 1;")
            assert await page.eval_js("return window.__dndPosts[0];") == {"INTERCOM_CALLS": False}
    finally:
        await runner.cleanup()
