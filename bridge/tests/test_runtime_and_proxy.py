"""Tests for Go2RtcClient, ScopedMediaProxy relays, HTTP routes, and BridgeApplication."""

from __future__ import annotations

import asyncio
import inspect
from pathlib import Path
from unittest.mock import patch

from aiohttp import ClientSession, ClientWSTimeout, WSMsgType, web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from myhome_bridge.__main__ import BridgeApplication
from myhome_bridge.config import BridgeConfig
from myhome_bridge.go2rtc_client import Go2RtcClient, Go2RtcRequestError
from myhome_bridge.media_proxy import _WS_CONNECT_TIMEOUT

from ._helpers import async_build_bridge_stack, start_tcp_app


async def _mock_api_root(request: web.Request) -> web.Response:
    return web.json_response({"version": "1.9.15"})


async def _mock_get_streams(request: web.Request) -> web.Response:
    item = {"producers": [{"bytes_recv": 4096}], "consumers": [{"id": 1}]}
    if request.query.get("src"):
        return web.json_response(item)
    return web.json_response({"mhb_test_cam1": item})


async def _mock_stream_mp4(request: web.Request) -> web.StreamResponse:
    resp = web.StreamResponse(status=200, headers={"Content-Type": "video/mp4"})
    await resp.prepare(request)
    await resp.write(b"ftypmp42data")
    await resp.write_eof()
    return resp


async def _mock_stream_ws(request: web.Request) -> web.WebSocketResponse:
    ws = web.WebSocketResponse()
    await ws.prepare(request)
    async for msg in ws:
        if msg.type == WSMsgType.TEXT:
            await ws.send_str('{"type":"mse","value":"video/mp4"}')
            await ws.send_bytes(b"moofdata")
            await ws.close()
    return ws


async def _mock_list_preload(request: web.Request) -> web.Response:
    return web.json_response({"mhb_test_cam1": ["video"]})


async def _mock_stream_m3u8(request: web.Request) -> web.Response:
    return web.Response(
        text="#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=100000\nhls/playlist.m3u8?id=sid1\n",
        content_type="application/vnd.apple.mpegurl",
    )


async def _mock_stream_hls(request: web.Request) -> web.Response:
    tail = request.match_info.get("tail", "")
    if request.query.get("id", "") != "sid1":
        return web.Response(status=404)
    if tail == "playlist.m3u8":
        return web.Response(
            text='#EXTM3U\n#EXT-X-MAP:URI="init.mp4?id=sid1"\nsegment.m4s?id=sid1&n=0\n',
            content_type="application/vnd.apple.mpegurl",
        )
    if tail == "init.mp4":
        return web.Response(body=b"ftypmp42", content_type="video/mp4")
    if tail == "segment.m4s":
        return web.Response(body=b"moofmdat", content_type="video/iso.segment")
    return web.Response(status=404)


async def _start_mock_go2rtc() -> tuple[web.AppRunner, str, list[str]]:
    events: list[str] = []
    app = web.Application()

    async def patch_streams(request: web.Request) -> web.Response:
        events.append(f"PATCH:{request.query.get('name')}")
        return web.Response(status=200)

    async def delete_stream(request: web.Request) -> web.Response:
        events.append(f"DELETE_STREAM:{request.query.get('src')}")
        return web.Response(status=200)

    async def mutate_preload(request: web.Request) -> web.Response:
        events.append(f"{request.method}_PRELOAD:{request.query.get('src')}")
        return web.Response(status=200)

    app.router.add_get("/api", _mock_api_root)
    app.router.add_patch("/api/streams", patch_streams)
    app.router.add_get("/api/streams", _mock_get_streams)
    app.router.add_delete("/api/streams", delete_stream)
    app.router.add_get("/api/preload", _mock_list_preload)
    app.router.add_put("/api/preload", mutate_preload)
    app.router.add_delete("/api/preload", mutate_preload)
    app.router.add_get("/api/stream.mp4", _mock_stream_mp4)
    app.router.add_get("/api/stream.m3u8", _mock_stream_m3u8)
    app.router.add_get("/api/hls/{tail:.*}", _mock_stream_hls)
    app.router.add_get("/api/ws", _mock_stream_ws)
    runner, base_url = await start_tcp_app(app)
    return runner, base_url, events


def test_client_ws_timeout_runtime_contract() -> None:
    sig = inspect.signature(ClientWSTimeout)
    assert "ws_receive" in sig.parameters
    assert "ws_close" in sig.parameters
    assert _WS_CONNECT_TIMEOUT.ws_close == 15.0


@pytest.mark.asyncio
async def test_go2rtc_client_operations() -> None:
    runner, base_url, _events = await _start_mock_go2rtc()
    try:
        async with ClientSession() as session:
            client = Go2RtcClient(
                base_url=base_url, session=session, username="api", password="pw"
            )
            await client.async_patch_stream("mhb_x_cam1", "ffmpeg:http://127.0.0.1/x#video=copy")
            assert "mhb_test_cam1" in await client.async_list_streams()
            assert (await client.async_list_preloads()) == {"mhb_test_cam1"}
            await client.async_enable_preload("mhb_x_cam1")
            await client.async_disable_preload("mhb_x_cam1")
            await client.async_delete_stream("mhb_x_cam1")
            bad_client = Go2RtcClient(base_url="http://127.0.0.1:9", session=session)
            with pytest.raises(Go2RtcRequestError):
                await bad_client.async_list_streams()
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_auth_rate_limit_login_and_bearer_isolation(tmp_path: Path) -> None:
    runner, base_url, _ = await _start_mock_go2rtc()
    stack = await async_build_bridge_stack(tmp_path, base_url, admin_password="password123")
    try:
        async with TestClient(TestServer(stack.server.app)) as tc:
            assert (await tc.get("/")).status == 200
            assert (await tc.get("/styles.css")).status == 200
            for _ in range(5):
                bad = await tc.post(
                    "/api/v1/auth/login", json={"username": "admin", "password": "wrong"}
                )
                assert bad.status == 401
            limited = await tc.post(
                "/api/v1/auth/login", json={"username": "admin", "password": "wrong"}
            )
            assert limited.status == 429
            stack.auth.record_login_result("127.0.0.1", success=True)
            login = await tc.post(
                "/api/v1/auth/login", json={"username": "admin", "password": "password123"}
            )
            assert login.status == 200
            # Explicit invalid Bearer must NOT escalate via admin cookie.
            bad_bearer = await tc.get(
                "/api/v1/cameras", headers={"Authorization": "Bearer wrong-token"}
            )
            assert bad_bearer.status == 401
    finally:
        await stack.session.close()
        await runner.cleanup()


@pytest.mark.asyncio
async def test_media_proxy_relays_publish_mp4_hls_and_ws(tmp_path: Path) -> None:
    runner, base_url, _ = await _start_mock_go2rtc()
    stack = await async_build_bridge_stack(
        tmp_path,
        base_url,
        admin_password="password123",
        api_password="pw",
        extra_env={"BRIDGE_RTSP_PUBLIC_HOST": "192.168.1.10"},
    )
    try:
        async with TestClient(TestServer(stack.server.app)) as tc:
            login = await tc.post(
                "/api/v1/auth/login", json={"username": "admin", "password": "password123"}
            )
            csrf = (await login.json())["csrf_token"]
            assert (
                await tc.post("/api/v1/cameras/cam1/publish", headers={"X-Bridge-CSRF": csrf})
            ).status == 200
            frigate = await tc.get("/api/v1/nvr/frigate-config?include_credentials=1")
            assert frigate.status == 200
            assert "192.168.1.10:18554" in (await frigate.json())["yaml"]
            mp4 = await tc.get("/api/v1/cameras/cam1/live.mp4")
            assert mp4.status == 200 and await mp4.read() == b"ftypmp42data"
            master_txt = await (await tc.get("/api/v1/cameras/cam1/live/hls/stream.m3u8")).text()
            assert "playlist.m3u8?id=sid1" in master_txt and "hls/playlist.m3u8" not in master_txt
            child = await tc.get("/api/v1/cameras/cam1/live/hls/playlist.m3u8?id=sid1")
            assert child.status == 200 and "init.mp4?id=sid1" in await child.text()
            assert await (
                await tc.get("/api/v1/cameras/cam1/live/hls/init.mp4?id=sid1")
            ).read() == b"ftypmp42"
            assert await (
                await tc.get("/api/v1/cameras/cam1/live/hls/segment.m4s?id=sid1&n=0")
            ).read() == b"moofmdat"
            async with tc.ws_connect("/api/v1/cameras/cam1/live/ws") as ws:
                await ws.send_str('{"type":"mse","value":"avc1"}')
                assert "mse" in await ws.receive_str()
                assert await ws.receive_bytes() == b"moofdata"
            assert (
                await tc.post("/api/v1/cameras/cam1/refresh", headers={"X-Bridge-CSRF": csrf})
            ).status == 200
            assert (
                await tc.delete("/api/v1/cameras/cam1/publish", headers={"X-Bridge-CSRF": csrf})
            ).status == 200
    finally:
        await stack.session.close()
        await runner.cleanup()


@pytest.mark.asyncio
async def test_application_default_mode_starts_without_fixture(tmp_path: Path) -> None:
    class _MockProc:
        returncode = None

        def terminate(self) -> None:
            self.returncode = 0

        async def wait(self) -> int:
            return 0

        class _Pipe:
            async def readline(self) -> bytes:
                await asyncio.sleep(0.05)
                return b""

        stdout = _Pipe()
        stderr = _Pipe()

    runner, base_url, _ = await _start_mock_go2rtc()
    api_port = int(base_url.rsplit(":", 1)[1])
    cfg_with_port = BridgeConfig.from_env(
        {
            "BRIDGE_DATA_DIR": str(tmp_path / "data"),
            "BRIDGE_RUNTIME_DIR": str(tmp_path / "runtime"),
            "BRIDGE_HTTP_BIND": "127.0.0.1:0",
            "BRIDGE_GO2RTC_API_PORT": str(api_port),
        }
    )
    try:
        app = BridgeApplication(cfg_with_port)
        with patch("asyncio.create_subprocess_exec", return_value=_MockProc()):
            await app.async_start()
            assert app.fixture is None
            assert app.streams is not None and app.streams.list_cameras() == []
            assert app.storage.state.published_cameras == []
            await app.async_stop()
    finally:
        await runner.cleanup()
