"""Milestone 3 integration checks: server wiring, static modular UI, CSP, and rtsp-host."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from aiohttp.test_utils import TestClient, TestServer
import pytest

from myhome_bridge.events import EventBus
from myhome_bridge.fcm_listener import FcmListener
from myhome_bridge.intercom_service import IntercomService
from myhome_bridge.telegram_bot import TelegramBotService

from ._helpers import async_build_bridge_stack


@pytest.mark.asyncio
async def test_server_mounts_m3_routes_assets_csp_and_rtsp_host(tmp_path: Path) -> None:
    """Wired BridgeHttpServer serves split JS assets, blob CSP, rtsp-host, and M3 routes."""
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
    from myhome_bridge.server import BridgeHttpServer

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
            csp = idx.headers.get("Content-Security-Policy", "")
            assert "img-src 'self' data: blob:;" in csp
            html_text = await idx.text()
            for script in ("./player.js", "./controls.js", "./onboarding.js", "./app.js"):
                assert script in html_text
                asset = await tc.get(script.lstrip("."))
                assert asset.status == 200

            login = await tc.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": "password123"},
            )
            assert login.status == 200
            csrf = (await login.json())["csrf_token"]
            hdr = {"X-Bridge-CSRF": csrf}

            assert (await tc.get("/api/v1/locks")).status == 200
            assert (await tc.get("/api/v1/tokens")).status == 200
            assert (await tc.get("/api/v1/webhooks")).status == 200
            assert (await tc.get("/api/v1/fcm")).status == 200
            assert (await tc.get("/api/v1/telegram")).status == 200

            bad_host = await tc.put(
                "/api/v1/settings/rtsp-host",
                json={"rtsp_public_host": "bad/host"},
                headers=hdr,
            )
            assert bad_host.status == 400
            ok_host = await tc.put(
                "/api/v1/settings/rtsp-host",
                json={"rtsp_public_host": "192.168.1.25"},
                headers=hdr,
            )
            assert ok_host.status == 200
            assert (await ok_host.json())["rtsp_public_host"] == "192.168.1.25"
            assert stack.storage.state.rtsp_public_host == "192.168.1.25"
    finally:
        await event_bus.async_close()
        await stack.session.close()
