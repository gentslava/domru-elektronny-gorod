"""Regression tests for C1..C5 lifecycle/leases and QA-1/QA-2/P2 probe evaluators."""

from __future__ import annotations

import asyncio
from pathlib import Path
import time
from unittest.mock import AsyncMock, patch

from aiohttp import ClientSession, CookieJar, web
from aiohttp.test_utils import TestServer
import pytest

from myhome_bridge.__main__ import BridgeApplication
from myhome_bridge.config import BridgeConfig
from myhome_bridge.fixture import SyntheticFlvFixture
from myhome_bridge.go2rtc_client import Go2RtcClient
from myhome_bridge.storage import BridgeStorage
from myhome_bridge.streams import BridgeStreamManager, CameraDescriptor

from ._helpers import async_build_bridge_stack, load_script_module, start_tcp_app


async def _start_long_ws_mock_go2rtc() -> tuple[web.AppRunner, str]:
    app = web.Application()

    async def ok_200(_request: web.Request) -> web.Response:
        return web.Response(status=200)

    async def get_streams(_request: web.Request) -> web.Response:
        return web.json_response({})

    async def long_ws(request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_str('{"type":"mse","value":"video/mp4"}')
        try:
            async for _msg in ws:
                await asyncio.sleep(30.0)
        except asyncio.CancelledError:
            pass
        return ws

    app.router.add_patch("/api/streams", ok_200)
    app.router.add_get("/api/streams", get_streams)
    app.router.add_delete("/api/streams", ok_200)
    app.router.add_get("/api/ws", long_ws)
    return await start_tcp_app(app)


def _sample(
    sec: int, t: float, frames: int, vb: int, ab: int, ws: int | None
) -> dict[str, object]:
    return {
        "wall_sec": float(sec),
        "width": 640,
        "t": t,
        "frames": frames,
        "vbytes": vb,
        "abytes": ab,
        "muted": False,
        "wsReadyState": ws,
        "telemetry": "Транспорт: WS MSE (avc1)",
    }


async def _login_and_preview_ws(session: ClientSession, base: str, csrf: str) -> object:
    async with session.post(
        f"{base}/api/v1/cameras/cam1/preview", headers={"X-Bridge-CSRF": csrf}
    ) as resp:
        ws_path = (await resp.json())["ws_path"].lstrip(".")
    ws = await session.ws_connect(f"{base}{ws_path}")
    await ws.receive_str()
    return ws


@pytest.mark.asyncio
async def test_c3_ws_tab_isolation_keeps_stream_until_last_close(tmp_path: Path) -> None:
    runner, go2rtc_url = await _start_long_ws_mock_go2rtc()
    stack = await async_build_bridge_stack(
        tmp_path, go2rtc_url, admin_password="password123", cookie_jar=CookieJar(unsafe=True)
    )
    delete_calls: list[str] = []
    orig_del = stack.streams._client.async_delete_stream

    async def _track_del(name: str) -> None:
        delete_calls.append(name)
        await orig_del(name)

    stack.streams._client.async_delete_stream = _track_del  # type: ignore[method-assign]
    try:
        await stack.server.async_start()
        base = f"http://127.0.0.1:{stack.server.bound_port}"
        async with stack.session.post(
            f"{base}/api/v1/auth/login", json={"username": "admin", "password": "password123"}
        ) as lr:
            csrf = (await lr.json())["csrf_token"]
        ws1 = await _login_and_preview_ws(stack.session, base, csrf)
        ws2 = await _login_and_preview_ws(stack.session, base, csrf)
        assert len(stack.proxy._active_ws) == 2
        await ws1.close()  # type: ignore[attr-defined]
        await asyncio.sleep(0.1)
        assert delete_calls == []
        await ws2.close()  # type: ignore[attr-defined]
        await asyncio.sleep(0.1)
        assert len(delete_calls) == 1
    finally:
        await stack.server.async_stop()
        await stack.streams.async_stop()
        await stack.session.close()
        await runner.cleanup()


@pytest.mark.asyncio
async def test_c1_shutdown_closes_active_ws_quickly(tmp_path: Path) -> None:
    runner, go2rtc_url = await _start_long_ws_mock_go2rtc()
    stack = await async_build_bridge_stack(
        tmp_path, go2rtc_url, admin_password="password123", cookie_jar=CookieJar(unsafe=True)
    )
    try:
        await stack.server.async_start()
        base = f"http://127.0.0.1:{stack.server.bound_port}"
        await stack.session.post(
            f"{base}/api/v1/auth/login", json={"username": "admin", "password": "password123"}
        )
        ws = await stack.session.ws_connect(f"{base}/api/v1/cameras/cam1/live/ws")
        await ws.receive_str()
        t0 = time.monotonic()
        await stack.server.async_stop()
        assert time.monotonic() - t0 < 5.0
        assert len(stack.proxy._active_ws) == 0
        assert len(stack.proxy._active_tasks) == 0
        await ws.close()
    finally:
        await stack.server.async_stop()
        await stack.streams.async_stop()
        await stack.session.close()
        await runner.cleanup()


@pytest.mark.asyncio
async def test_c2_rollback_on_bind_failure(tmp_path: Path) -> None:
    busy = TestServer(web.Application())
    await busy.start_server()
    try:
        cfg = BridgeConfig.from_env(
            {
                "BRIDGE_DATA_DIR": str(tmp_path / "data"),
                "BRIDGE_RUNTIME_DIR": str(tmp_path / "runtime"),
                "BRIDGE_HTTP_BIND": f"127.0.0.1:{busy.port}",
                "BRIDGE_GO2RTC_API_PORT": "1989",
            }
        )
        app = BridgeApplication(cfg)
        with (
            patch("myhome_bridge.__main__.Go2RtcSupervisor.async_start", new=AsyncMock()),
            patch(
                "myhome_bridge.__main__.Go2RtcSupervisor.async_stop", new=AsyncMock()
            ) as sup_stop,
        ):
            with pytest.raises(OSError):
                await app.async_start()
        sup_stop.assert_awaited()
        assert app.session is None and app.streams is None
    finally:
        await busy.close()


@pytest.mark.asyncio
async def test_c4_refresh_stop_synchronization(tmp_path: Path) -> None:
    storage = BridgeStorage(tmp_path / "c4_data")
    await storage.async_load_or_init()
    client = AsyncMock(spec=Go2RtcClient)
    client.async_list_preloads.return_value = set()
    client.async_get_stream.return_value = None
    patch_entered = asyncio.Event()
    release_gate = asyncio.Event()

    async def slow_patch(name: str, src_url: str) -> None:
        if mgr._refresh_tasks:
            patch_entered.set()
            await release_gate.wait()

    client.async_patch_stream.side_effect = slow_patch
    mgr = BridgeStreamManager(
        storage=storage,
        client=client,
        source_provider=AsyncMock(return_value="http://127.0.0.1:9000/flv/cam1?v=1"),
        refresh_interval=1500.0,
    )
    mgr.register_cameras([CameraDescriptor("cam1", "Cam 1", True)])
    await mgr.async_publish("cam1")
    await mgr.async_start()
    mgr._spawn_refresh("cam1")
    await asyncio.wait_for(patch_entered.wait(), timeout=2.0)
    stop_task = asyncio.create_task(mgr.async_stop())
    release_gate.set()
    await asyncio.wait_for(stop_task, timeout=2.0)
    assert len(mgr._refresh_tasks) == 0
    assert mgr.get_state("cam1").published is True


def test_p2_rtsp_decoder_integer_us_pts_and_tail_stall() -> None:
    rtsp_mod = load_script_module("d1_rtsp_decoder", "rtsp_decoder.py")
    dec_acc = rtsp_mod.ContinuousRtspDecoder(
        "rtsp://127.0.0.1/acc", expect_audio=False, duration_sec=None
    )
    dec_acc._record_out_time(0, 100.0)
    for step in range(1, 4801):
        dec_acc._record_out_time(step * 508_000, 100.0 + step * 0.508)
    assert dec_acc.snapshot()["media_sec"] == 2438.4
    dec_acc._record_out_time(100_000, 3000.0)
    dec_acc._record_out_time(29_000_000_000, 3001.0)
    assert dec_acc.snapshot()["media_sec"] == 2438.4

    dec = rtsp_mod.ContinuousRtspDecoder(
        "rtsp://127.0.0.1/x", expect_audio=False, duration_sec=None
    )
    dec._started_wall = 100.0
    dec._handle_progress_line("frame=20", 101.0, 0.0)
    dec._record_out_time(1_000_000, 101.0)
    dec._record_out_time(28_048_940_000, 103.0)
    dec._ended_wall = 111.0
    snap = dec.snapshot()
    assert snap["first_frame_sec"] == 1.0 and snap["max_stall_sec"] >= 9.9
    assert snap["media_sec"] == 1.0 and snap["raw_out_time_sec"] == 28048.94


def test_qa2_evaluator_rejects_frozen_zero_hls_and_ws_drop() -> None:
    browser_mod = load_script_module("d1_browser_probe", "browser_probe.py")
    frozen = [_sample(s, 0.2 + s, 15 * s + 3, 4000 * (s + 1), 0, 1) for s in range(0, 14)] + [
        _sample(s, 0.2 + s, 15 * 13 + 3, 4000 * 14, 0, 1) for s in range(14, 21)
    ]
    assert not browser_mod.evaluate_browser_window(
        requested_sec=20,
        startup_sec=0.8,
        samples=frozen,
        has_audio_track=False,
        expect_unmuted=False,
    )["ok"]
    zero = [_sample(s, 0.2 + s, 0, 4000 * (s + 1), 0, 1) for s in range(0, 9)]
    bad_zero = browser_mod.evaluate_browser_window(
        requested_sec=8,
        startup_sec=0.8,
        samples=zero,
        has_audio_track=False,
        expect_unmuted=False,
    )
    assert bad_zero["ok"] is False and bad_zero["reason"] == "missing_or_zero_decoded_frames"
    hls_t = "Транспорт: HLS native"
    hls_stalled = [
        {**_sample(0, 0.2, 5, 4000, 0, None), "telemetry": hls_t, "hlsSegments": 1},
        *[
            {**_sample(s, 1.2 + s, 20, 8000, 0, None), "telemetry": hls_t, "hlsSegments": 2}
            for s in range(1, 10)
        ],
    ]
    assert not browser_mod.evaluate_browser_window(
        requested_sec=9,
        startup_sec=0.8,
        samples=hls_stalled,
        has_audio_track=False,
        expect_unmuted=False,
    )["ok"]
    drop = [_sample(0, 0.39, 6, 1000, 400, 1), _sample(1, 1.39, 21, 5000, 1600, 1)] + [
        _sample(s, 1.39, 21, 5000, 1600, 3) for s in range(2, 9)
    ]
    assert not browser_mod.evaluate_browser_window(
        requested_sec=8,
        startup_sec=1.2,
        samples=drop,
        has_audio_track=True,
        expect_unmuted=True,
    )["ok"]


def test_qa2_evaluator_accepts_healthy_reopen_video_only_and_rejects_bad_vo() -> None:
    browser_mod = load_script_module("d1_browser_probe", "browser_probe.py")
    good_samples = [
        _sample(s, 0.2 + s, 15 * s + 3, 4000 * (s + 1), 1200 * (s + 1), 1) for s in range(0, 9)
    ]
    assert browser_mod.evaluate_browser_window(
        requested_sec=8,
        startup_sec=1.0,
        samples=good_samples,
        has_audio_track=True,
        expect_unmuted=True,
    )["ok"]
    assert browser_mod.evaluate_browser_window(
        requested_sec=3,
        startup_sec=0.8,
        samples=[{**s, "muted": True} for s in good_samples[:4]],
        has_audio_track=True,
        expect_unmuted=False,
    )["ok"]
    vo_samples = [{**s, "abytes": 0} for s in good_samples[:6]]
    assert browser_mod.evaluate_browser_window(
        requested_sec=5,
        startup_sec=0.8,
        samples=vo_samples,
        has_audio_track=False,
        expect_unmuted=False,
    )["ok"]
    bad_vo = browser_mod.evaluate_browser_window(
        requested_sec=5,
        startup_sec=0.8,
        samples=good_samples[:6],
        has_audio_track=False,
        expect_unmuted=False,
    )
    assert bad_vo["ok"] is False and bad_vo["reason"] == "unexpected_audio_bytes"
    bad_start = browser_mod.evaluate_browser_window(
        requested_sec=300,
        startup_sec=16.0,
        samples=[{**_sample(0, 0.0, 0, 0, 0, 3), "width": 0}],
        has_audio_track=True,
        expect_unmuted=True,
    )
    assert bad_start["ok"] is False and bad_start["reason"] == "startup_timeout_or_zero_width"
    fix = SyntheticFlvFixture(host="127.0.0.1", port=0, token_ttl=60.0)
    assert fix.drop_open_streams("cam_door_audio") == 0


@pytest.mark.asyncio
async def test_c5_scoped_hls_preview_isolation_and_expiry_cleanup(tmp_path: Path) -> None:
    storage = BridgeStorage(tmp_path / "c5_data")
    await storage.async_load_or_init()
    client = AsyncMock(spec=Go2RtcClient)
    client.async_list_preloads.return_value = set()
    client.async_get_stream.return_value = None
    mgr = BridgeStreamManager(
        storage=storage,
        client=client,
        source_provider=AsyncMock(return_value="http://127.0.0.1:9000/flv/cam1?v=1"),
        refresh_interval=1500.0,
    )
    mgr.register_cameras([CameraDescriptor("cam1", "Cam 1", True)])

    _, p1 = await mgr.async_prepare_preview("cam1")
    _, p2 = await mgr.async_prepare_preview("cam1")
    await mgr.async_touch_hls_session("cam1", "sid1", preview_id=p1)
    await mgr.async_touch_hls_session("cam1", "sid2", preview_id=p2)
    await mgr.async_release_preview("cam1", preview_id=p1, hls_session_ids=("sid1",))
    client.async_delete_stream.assert_not_awaited()
    await mgr.async_release_preview("cam1", preview_id="stale_p", hls_session_ids=())
    client.async_delete_stream.assert_not_awaited()
    await mgr.async_release_preview("cam1", preview_id=p2, hls_session_ids=("sid2",))
    client.async_delete_stream.assert_awaited_once()
