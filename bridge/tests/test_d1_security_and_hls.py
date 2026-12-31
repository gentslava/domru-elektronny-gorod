"""Regression tests for D1-SEC-01..04 and HA-D1-01 HLS isolation/proxy."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

from aiohttp import WSMsgType, web
from aiohttp.test_utils import TestClient, TestServer
import pytest

import myhome_bridge
from myhome_bridge.__main__ import BridgeApplication
from myhome_bridge.auth import hash_password
from myhome_bridge.config import BridgeConfig
from myhome_bridge.frigate import FrigateCameraEntry, render_frigate_yaml
from myhome_bridge.streams import CameraDescriptor
from myhome_bridge.supervisor import Go2RtcSupervisor

from ._helpers import async_build_bridge_stack, start_tcp_app


async def _hls_tail(request: web.Request) -> web.Response:
    tail = request.match_info.get("tail", "")
    sid = request.query.get("id", "")
    if not sid.startswith(("sid_cam1_", "sid_cam2_")):
        return web.Response(status=404)
    if tail == "playlist.m3u8":
        return web.Response(
            text=f'#EXTM3U\n#EXT-X-MAP:URI="init.mp4?id={sid}"\nsegment.m4s?id={sid}&n=0\n',
            content_type="application/vnd.apple.mpegurl",
        )
    return web.Response(body=f"{tail}:{sid}".encode(), content_type="video/mp4")


async def _start_hls_mock_go2rtc() -> tuple[web.AppRunner, str]:
    app = web.Application()
    seq = [0]

    async def hls_m3u8(request: web.Request) -> web.Response:
        src = request.query.get("src", "")
        seq[0] += 1
        sid = f"sid_cam1_{seq[0]}" if "cam1" in src else f"sid_cam2_{seq[0]}"
        return web.Response(
            text=f"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=100000\nhls/playlist.m3u8?id={sid}\n",
            content_type="application/vnd.apple.mpegurl",
        )

    async def ok_200(_req: web.Request) -> web.Response:
        return web.Response(status=200)

    async def get_streams(_req: web.Request) -> web.Response:
        return web.json_response({})

    async def stream_ws(request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                await ws.send_str('{"type":"mse","value":"video/mp4"}')
        return ws

    app.router.add_patch("/api/streams", ok_200)
    app.router.add_get("/api/streams", get_streams)
    app.router.add_delete("/api/streams", ok_200)
    app.router.add_get("/api/stream.m3u8", hls_m3u8)
    app.router.add_get("/api/hls/{tail:.*}", _hls_tail)
    app.router.add_get("/api/ws", stream_ws)
    return await start_tcp_app(app)


@pytest.mark.asyncio
async def test_sec02_concurrent_setup_single_winner(tmp_path: Path) -> None:
    runner, go2rtc_url = await _start_hls_mock_go2rtc()
    stack = await async_build_bridge_stack(tmp_path, go2rtc_url)
    try:
        stack.storage.bootstrap_path.write_text("boot-secret-12345\n", encoding="utf-8")

        async def _slow_hash(pw: str) -> tuple[str, str]:
            await asyncio.sleep(0.05)
            return await hash_password(pw)

        async with TestClient(TestServer(stack.server.app)) as tc:
            assert (await tc.post("/api/v1/auth/logout")).status == 401
            assert stack.storage.state.session_epoch == 1
            with patch("myhome_bridge.server.hash_password", side_effect=_slow_hash):
                p1 = {
                    "bootstrap_secret": "boot-secret-12345",
                    "username": "adm1",
                    "password": "password123",
                }
                p2 = {
                    "bootstrap_secret": "boot-secret-12345",
                    "username": "adm2",
                    "password": "password123",
                }
                r1, r2 = await asyncio.gather(
                    tc.post("/api/v1/setup", json=p1), tc.post("/api/v1/setup", json=p2)
                )
            assert sorted([r1.status, r2.status]) == [200, 409]
            assert (
                stack.storage.state.admin is not None
                and stack.storage.state.admin.username == "adm1"
            )
            assert not stack.storage.bootstrap_path.exists()
    finally:
        await stack.session.close()
        await runner.cleanup()


@pytest.mark.asyncio
async def test_sec01_https_secure_cookie_and_logout_authz(tmp_path: Path) -> None:
    runner, go2rtc_url = await _start_hls_mock_go2rtc()
    stack = await async_build_bridge_stack(
        tmp_path,
        go2rtc_url,
        admin_password="password123",
        extra_env={"BRIDGE_TRUSTED_PROXY_IP": "127.0.0.1"},
    )
    try:
        stack.auth.add_read_token_hash("r1", "read-tok")
        async with TestClient(TestServer(stack.server.app)) as tc:
            https_login = await tc.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": "password123"},
                headers={"X-Forwarded-Proto": "https"},
            )
            assert https_login.status == 200
            assert "Secure" in https_login.headers.get("Set-Cookie", "")

            login = await tc.post(
                "/api/v1/auth/login", json={"username": "admin", "password": "password123"}
            )
            assert login.status == 200 and "Secure" not in login.headers.get("Set-Cookie", "")
            csrf = (await login.json())["csrf_token"]
            assert (
                await tc.post("/api/v1/auth/logout", headers={"Authorization": "Bearer read-tok"})
            ).status == 403
            assert (await tc.post("/api/v1/auth/logout")).status == 403
            assert (
                await tc.post("/api/v1/auth/logout", headers={"X-Bridge-CSRF": csrf})
            ).status == 200
            assert stack.storage.state.session_epoch == 2
    finally:
        await stack.session.close()
        await runner.cleanup()


async def _login_and_preview(tc: TestClient, camera_id: str) -> tuple[str, str, dict[str, object]]:
    csrf = (
        await (
            await tc.post(
                "/api/v1/auth/login", json={"username": "admin", "password": "password123"}
            )
        ).json()
    )["csrf_token"]
    p_json = await (
        await tc.post(f"/api/v1/cameras/{camera_id}/preview", headers={"X-Bridge-CSRF": csrf})
    ).json()
    return csrf, str(p_json["preview_id"]), p_json


@pytest.mark.asyncio
async def test_sec04_cross_origin_ws_rejected(tmp_path: Path) -> None:
    runner, go2rtc_url = await _start_hls_mock_go2rtc()
    stack = await async_build_bridge_stack(
        tmp_path,
        go2rtc_url,
        admin_password="password123",
        cameras=[CameraDescriptor("cam1", "Cam 1", True)],
    )
    try:
        async with TestClient(TestServer(stack.server.app)) as tc:
            await _login_and_preview(tc, "cam1")
            bad_origin = await tc.get(
                "/api/v1/cameras/cam1/live/ws",
                headers={
                    "Origin": "https://attacker.invalid",
                    "Connection": "Upgrade",
                    "Upgrade": "websocket",
                },
            )
            assert bad_origin.status == 403
    finally:
        await stack.streams.async_stop()
        await stack.session.close()
        await runner.cleanup()


@pytest.mark.asyncio
async def test_ha_d1_01_hls_isolation_and_unknown_sid(tmp_path: Path) -> None:
    runner, go2rtc_url = await _start_hls_mock_go2rtc()
    stack = await async_build_bridge_stack(
        tmp_path,
        go2rtc_url,
        admin_password="password123",
        cameras=[
            CameraDescriptor("cam1", "Cam 1", True),
            CameraDescriptor("cam2", "Cam 2", False),
        ],
    )
    try:
        stack.auth.add_read_token_hash("r2", "ro-token-value")
        async with TestClient(TestServer(stack.server.app)) as tc:
            _csrf, pid1, p_json = await _login_and_preview(tc, "cam1")
            expected_hls = f"./api/v1/cameras/cam1/live/hls/stream.m3u8?preview_id={pid1}"
            assert p_json["hls_path"] == expected_hls
            master_txt = await (
                await tc.get(f"/api/v1/cameras/cam1/live/hls/stream.m3u8?preview_id={pid1}")
            ).text()
            sid1 = master_txt.split("playlist.m3u8?id=", 1)[1].strip()
            assert "hls/playlist.m3u8" not in master_txt
            assert (
                await tc.get(f"/api/v1/cameras/cam2/live/hls/playlist.m3u8?id={sid1}")
            ).status == 403
            assert (
                await tc.get(
                    f"/api/v1/cameras/cam1/live/hls/playlist.m3u8?id={sid1}",
                    headers={"Authorization": "Bearer ro-token-value"},
                )
            ).status == 403
            assert (
                await tc.get("/api/v1/cameras/cam1/live/hls/playlist.m3u8?id=unknown")
            ).status == 404
    finally:
        await stack.streams.async_stop()
        await stack.session.close()
        await runner.cleanup()


@pytest.mark.asyncio
async def test_c5_two_tabs_independent_hls_close(tmp_path: Path) -> None:
    runner, go2rtc_url = await _start_hls_mock_go2rtc()
    stack = await async_build_bridge_stack(tmp_path, go2rtc_url, admin_password="password123")
    base_hls = "/api/v1/cameras/cam1/live/hls"
    try:
        async with TestClient(TestServer(stack.server.app)) as tc:
            csrf = (
                await (
                    await tc.post(
                        "/api/v1/auth/login", json={"username": "admin", "password": "password123"}
                    )
                ).json()
            )["csrf_token"]
            pid1 = (
                await (
                    await tc.post("/api/v1/cameras/cam1/preview", headers={"X-Bridge-CSRF": csrf})
                ).json()
            )["preview_id"]
            pid2 = (
                await (
                    await tc.post("/api/v1/cameras/cam1/preview", headers={"X-Bridge-CSRF": csrf})
                ).json()
            )["preview_id"]
            assert pid2 != pid1
            sid1 = (
                await (await tc.get(f"{base_hls}/stream.m3u8?preview_id={pid1}")).text()
            ).split("playlist.m3u8?id=", 1)[1].strip()
            sid2 = (
                await (await tc.get(f"{base_hls}/stream.m3u8?preview_id={pid2}")).text()
            ).split("playlist.m3u8?id=", 1)[1].strip()
            assert sid2 != sid1
            assert (await tc.get(f"{base_hls}/init.mp4?id={sid1}")).status == 200
            assert (await tc.get(f"{base_hls}/segment.m4s?id={sid1}&n=0")).status == 200
            for _ in range(2):
                await tc.delete(
                    f"/api/v1/cameras/cam1/preview?preview_id={pid1}",
                    headers={"X-Bridge-CSRF": csrf},
                )
            assert (await tc.get(f"{base_hls}/playlist.m3u8?id={sid1}")).status == 404
            assert (await tc.get(f"{base_hls}/playlist.m3u8?id={sid2}")).status == 200
            assert (await tc.get(f"{base_hls}/segment.m4s?id={sid2}&n=0")).status == 200
            await tc.delete(
                f"/api/v1/cameras/cam1/preview?preview_id={pid2}", headers={"X-Bridge-CSRF": csrf}
            )
            assert (await tc.get(f"{base_hls}/playlist.m3u8?id={sid2}")).status == 404
    finally:
        await stack.streams.async_stop()
        await stack.session.close()
        await runner.cleanup()


@pytest.mark.asyncio
async def test_sec04_frigate_crlf_and_supervisor_yaml_unlink(tmp_path: Path) -> None:
    yaml_txt = render_frigate_yaml(
        [
            FrigateCameraEntry(
                camera_id="cam_ok_1",
                name="Door\r\nmalicious: true",
                stream_name="mhb_1_cam_ok_1",
                rtsp_url="rtsp://127.0.0.1:18554/mhb_1_cam_ok_1",
                has_audio=True,
            )
        ]
    )
    assert "malicious: true" in yaml_txt and "\r\nmalicious:" not in yaml_txt
    with pytest.raises(ValueError):
        render_frigate_yaml(
            [
                FrigateCameraEntry(
                    camera_id="../evil",
                    name="Evil",
                    stream_name="mhb_1_evil",
                    rtsp_url="rtsp://127.0.0.1:18554/mhb_1_evil",
                    has_audio=False,
                )
            ]
        )
    runtime_dir = tmp_path / "runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    sup = Go2RtcSupervisor(
        binary="go2rtc",
        runtime_dir=runtime_dir,
        api_port=1984,
        rtsp_listen=":8554",
        rtsp_username="nvr",
        rtsp_password="pw",
    )
    sup._config_path.write_text("streams: {}\n", encoding="utf-8")
    await sup.async_stop()
    assert not sup._config_path.exists()


def test_sec03_ui_no_auto_credentials_and_runtime_dir_mode(tmp_path: Path) -> None:
    assert myhome_bridge.__file__ is not None
    ui_dir = Path(myhome_bridge.__file__).resolve().parent / "ui"
    app_text = (ui_dir / "app.js").read_text(encoding="utf-8")
    player_text = (ui_dir / "player.js").read_text(encoding="utf-8")
    load_body = app_text.split("async function loadCameras()", 1)[1].split("async function ", 1)[0]
    assert "include_credentials" not in load_body
    assert "canPlayNativeHls" in player_text and "choosePreviewTransport" in player_text
    cfg = BridgeConfig.from_env(
        {"BRIDGE_DATA_DIR": str(tmp_path / "d"), "BRIDGE_RUNTIME_DIR": str(tmp_path / "r")}
    )
    assert BridgeApplication(cfg) is not None
