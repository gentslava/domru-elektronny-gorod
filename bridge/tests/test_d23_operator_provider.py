"""Tests for D2.3 OperatorMediaService, track detection, retries, reauth, and races."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import json
import logging
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

from aiohttp.test_utils import TestClient, TestServer
import pytest

from myhome_bridge.__main__ import BridgeApplication
from myhome_bridge.config import BridgeConfig
from myhome_bridge.go2rtc_client import Go2RtcClient, Go2RtcStreamInfo, _parse_stream_info
from myhome_bridge.onboarding import OperatorAccountService
from myhome_bridge.operator_provider import OperatorMediaService
from myhome_bridge.storage import DurabilitySyncError
import myhome_bridge.storage as storage_module
from myhome_bridge.streams import BridgeStreamManager, CameraDescriptor

from ._helpers import BridgeTestStack, async_build_bridge_stack
from ._operator_simulator import OperatorSimulator
from .test_d2_account_lifecycle import _StubProc, _start_stub_go2rtc_api


def _setup_operator_places(
    sim: OperatorSimulator, *, place_id: int = 101, cam_ids: tuple[str, ...] = ("9001", "9002")
) -> None:
    sim.state.place_data[str(place_id)] = {
        "screens": {"screens": []},
        "accesscontrols": {"data": []},
        "sections": {"sections": []},
        "cameras": {"data": [{"id": cid, "name": f"Cam {cid}"} for cid in cam_ids]},
        "public_cameras": {"data": []},
    }


def _make_stub_go2rtc(
    medias_map: dict[str, list[str]],
) -> tuple[Any, set[str], set[str], list[tuple[str, str]]]:
    client = AsyncMock(spec=Go2RtcClient)
    registered, preloads, patched = set(), set(), []

    async def patch_stream(name: str, src: str) -> None:
        registered.add(name)
        patched.append((name, src))

    async def get_stream(name: str) -> Go2RtcStreamInfo | None:
        if name not in registered:
            return None
        raw = {
            "producers": [{"url": "ffmpeg:secret", "medias": medias_map.get(name) or []}],
            "consumers": [],
        }
        return _parse_stream_info(raw)

    client.async_list_preloads.side_effect = lambda: set(preloads)
    client.async_get_stream.side_effect = get_stream
    client.async_patch_stream.side_effect = patch_stream
    client.async_delete_stream.side_effect = lambda name: registered.discard(name)
    client.async_enable_preload.side_effect = lambda name: preloads.add(name)
    client.async_disable_preload.side_effect = lambda name: preloads.discard(name)
    return client, registered, preloads, patched


def _wire_services(
    sim_url: str, stack: BridgeTestStack, mgr: BridgeStreamManager
) -> tuple[OperatorAccountService, OperatorMediaService]:
    media_svc: OperatorMediaService | None = None

    async def _on_conn(mode: Any, acc: Any) -> None:
        assert media_svc is not None
        await media_svc.async_on_account_connected(mode, acc)

    async def _on_prep() -> None:
        assert media_svc is not None
        await media_svc.async_prepare_disconnect()

    onboarding = OperatorAccountService(
        storage=stack.storage,
        session=stack.session,
        streams=mgr,
        on_account_connected=_on_conn,
        on_disconnect_prepare=_on_prep,
        api_base_url=sim_url,
    )
    media_svc = OperatorMediaService(
        storage=stack.storage, streams=mgr, onboarding=onboarding, catalog_retry_delays=(0.04, 0.1)
    )
    mgr._source_provider = media_svc.async_issue_source_url
    return onboarding, media_svc


@asynccontextmanager
async def _open_wired_env(tmp_path: Path, *, place_id: int) -> AsyncIterator[dict[str, Any]]:
    sim = OperatorSimulator()
    _setup_operator_places(sim, place_id=place_id, cam_ids=("9001", "9002"))
    sim_url = await sim.start()
    medias: dict[str, list[str]] = {}
    client, registered, preloads, patched = _make_stub_go2rtc(medias)
    stack = await async_build_bridge_stack(
        tmp_path, "http://127.0.0.1:1984", admin_password="admin-pass-123", cameras=[]
    )
    mgr = BridgeStreamManager(
        storage=stack.storage,
        client=client,
        source_provider=AsyncMock(side_effect=AssertionError("unwired")),
        refresh_interval=100.0,
        retry_delays=(0.04, 0.12, 0.2),
    )
    onboarding, media_svc = _wire_services(sim_url, stack, mgr)
    try:
        await mgr.async_start()
        yield {
            "sim": sim, "stack": stack, "mgr": mgr, "onboarding": onboarding, "media": media_svc,
            "medias": medias, "registered": registered, "preloads": preloads, "patched": patched,
        }
    finally:
        await media_svc.async_stop()
        await onboarding.async_stop()
        await mgr.async_stop()
        await stack.streams.async_stop()
        await stack.session.close()
        await sim.stop()


async def _login_password(
    onboarding: OperatorAccountService, phone: str, pw: str, *, mode: str = "connect"
) -> Any:
    step = await onboarding.start_login(mode=mode, phone=phone)  # type: ignore[arg-type]
    assert step.flow_id is not None
    return await onboarding.submit_password(step.flow_id, pw)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("phone", "pw", "place_id", "expected_brand"),
    [("9990000001", "ntk-pass-1", 101, "ntk"), ("9990000002", "erth-pass-2", 202, "erth")],
)
async def test_lazy_audio_detection_reopen_track_change_and_empty_url(
    tmp_path: Path, phone: str, pw: str, place_id: int, expected_brand: str
) -> None:
    async with _open_wired_env(tmp_path, place_id=place_id) as env:
        sim, mgr = env["sim"], env["mgr"]
        done = await _login_password(env["onboarding"], phone, pw)
        assert done.account is not None and done.account.brand_hint == expected_brand
        assert len(mgr.list_cameras()) == 2 and sim.state.video_requests == []
        st = mgr.get_state("9001")
        assert st.has_audio is None and st.audio_mode == "auto"

        sim.state.video_urls["9001"] = None
        with pytest.raises(RuntimeError, match="EmptyStreamUrlError"):
            await mgr.async_publish("9001")
        assert env["patched"] == []

        sim.state.video_urls.pop("9001", None)
        s_name = mgr.stream_name("9001")
        env["medias"][s_name] = ["video, recvonly, H264", "audio, recvonly, MPEG4-GENERIC/44100"]
        _, pid1 = await mgr.async_prepare_preview("9001")
        assert len(env["patched"]) == 1 and "#video=copy#audio=aac" in env["patched"][0][1]
        assert st.has_audio is True and st.audio_mode == "aac"
        await mgr.async_release_preview("9001", preview_id=pid1)
        assert st.has_audio is None and st.audio_mode == "auto"

        env["medias"][s_name] = ["video, recvonly, H264"]
        _, pid2 = await mgr.async_prepare_preview("9001")
        assert st.has_audio is False and st.audio_mode == "none"
        await mgr.async_release_preview("9001", preview_id=pid2)


@pytest.mark.asyncio
async def test_bounded_retry_waf_and_401_reauth_restore(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    async with _open_wired_env(tmp_path, place_id=101) as env:
        sim, stack, mgr, media_svc = env["sim"], env["stack"], env["mgr"], env["media"]
        await _login_password(env["onboarding"], "9990000001", "ntk-pass-1")
        await mgr.async_publish("9001")

        # Disable CoreHTTP GET retries so injected 503s reach BridgeStreamManager directly.
        with patch("myhome_core.http._GET_RETRY_DELAYS", ()):
            sim.state.video_faults["9001"] = [(503, {"error": "busy"}), (503, {"error": "busy"})]
            await mgr.async_refresh_camera("9001")
            assert mgr.get_state("9001").last_error == "provider_OperatorTransientError"
            assert mgr._retry_attempts["9001"] == 1
            await asyncio.sleep(0.08)
            assert mgr._retry_attempts["9001"] >= 2

        sim.state.video_waf_cameras.add("9001")
        await mgr.async_refresh_camera("9001")
        assert stack.storage.state.account is not None
        assert stack.storage.state.account.auth_status == "waf_blocked"
        await mgr.async_refresh_camera("9001")
        assert stack.storage.state.account.auth_status == "ok"

        old_tok = stack.storage.state.account.access_token
        sim.state.revoked_tokens.add(old_tok)
        await mgr.async_refresh_camera("9001")
        assert stack.storage.state.account.auth_status == "reauth_required"
        assert mgr._refresh_handles == {} and stack.storage.state.published_cameras == ["9001"]
        sim.state.video_requests.clear()
        await media_svc.async_on_go2rtc_restart()
        await asyncio.sleep(0.08)
        assert sim.state.video_requests == []

        sim.state.place_data["101"]["cameras"] = {"data": [{"id": "9001", "name": "Cam 9001"}]}
        env["registered"].clear()
        env["preloads"].clear()
        await _login_password(env["onboarding"], "9990000001", "ntk-pass-1", mode="reauth")
        assert stack.storage.state.account.auth_status == "ok"
        assert [c.camera_id for c in mgr.list_cameras()] == ["9001"]
        assert mgr.stream_name("9001") in env["preloads"]


@pytest.mark.asyncio
async def test_no_secret_leaks_in_logs_or_camera_api(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    async with _open_wired_env(tmp_path, place_id=101) as env:
        stack = env["stack"]
        await _login_password(env["onboarding"], "9990000001", "ntk-pass-1")
        await env["mgr"].async_publish("9001")
        tok = stack.storage.state.account.access_token
        async with TestClient(TestServer(stack.server.app)) as tc:
            await tc.post(
                "/api/v1/auth/login", json={"username": "admin", "password": "admin-pass-123"}
            )
            body_text = await (await tc.get("/api/v1/cameras")).text()
        assert tok not in caplog.text and "/sim-flv/" not in caplog.text
        assert tok not in body_text and "/sim-flv/" not in body_text
        assert stack.storage.state.rtsp.password not in caplog.text


def _app_config(tmp_path: Path, api_port: int) -> BridgeConfig:
    return BridgeConfig.from_env(
        {
            "BRIDGE_DATA_DIR": str(tmp_path / "data"),
            "BRIDGE_RUNTIME_DIR": str(tmp_path / "runtime"),
            "BRIDGE_HTTP_BIND": "127.0.0.1:0",
            "BRIDGE_GO2RTC_API_PORT": str(api_port),
            "BRIDGE_FIXTURE_MODE": "0",
        }
    )


@pytest.mark.asyncio
async def test_startup_verifies_cameras_and_retries_transient_failure(tmp_path: Path) -> None:
    runner, api_port = await _start_stub_go2rtc_api()
    sim = OperatorSimulator()
    _setup_operator_places(sim, place_id=101, cam_ids=("9001", "9002"))
    sim_url = await sim.start()
    cfg = _app_config(tmp_path, api_port)
    app1, app2 = BridgeApplication(cfg, api_base_url=sim_url), BridgeApplication(
        cfg, api_base_url=sim_url
    )
    try:
        with patch("asyncio.create_subprocess_exec", side_effect=lambda *a, **k: _StubProc()):
            await app1.async_start()
            assert app1.onboarding is not None and app1.streams is not None
            await _login_password(app1.onboarding, "9990000001", "ntk-pass-1")
            await app1.streams.async_publish("9001")
            await app1.streams.async_publish("9002")
            await app1.async_stop()

            # Transient /places failure preserves published_cameras without unverified publish.
            sim.state.place_data["101"]["cameras"] = {"data": [{"id": "9001", "name": "Cam 9001"}]}
            sim.state.next_fault = (503, {"error": "temp"})
            with patch("myhome_core.http._GET_RETRY_DELAYS", ()):
                await app2.async_start()
            assert app2.streams is not None and app2.operator_media is not None
            assert app2.streams.list_cameras() == []
            assert app2.storage.state.published_cameras == ["9001", "9002"]

            # Clean retry verifies 9001, prunes confirmed-gone 9002, and restores 9001.
            await app2.operator_media.async_sync_catalog(reconcile=True)
            assert [c.camera_id for c in app2.streams.list_cameras()] == ["9001"]
            assert app2.storage.state.published_cameras == ["9001"]
    finally:
        await app1.async_stop()
        await app2.async_stop()
        await sim.stop()
        await runner.cleanup()


@pytest.mark.asyncio
async def test_disconnect_during_slow_sync_cancel_and_save_errors(tmp_path: Path) -> None:
    runner, api_port = await _start_stub_go2rtc_api()
    sim = OperatorSimulator()
    _setup_operator_places(sim, place_id=101, cam_ids=("9001",))
    sim_url = await sim.start()
    app = BridgeApplication(_app_config(tmp_path, api_port), api_base_url=sim_url)
    try:
        with patch("asyncio.create_subprocess_exec", side_effect=lambda *a, **k: _StubProc()):
            await app.async_start()
            assert app.onboarding is not None and app.streams is not None
            assert app.operator_media is not None
            step = await app.onboarding.start_login(phone="9990000001")
            assert await app.onboarding.cancel_onboarding(step.flow_id) is True
            assert app.streams.list_cameras() == []

            await _login_password(app.onboarding, "9990000001", "ntk-pass-1")
            await app.streams.async_publish("9001")
            sim.state.delay_sec = 0.25
            sync_task = asyncio.create_task(app.operator_media.async_sync_catalog(reconcile=True))
            await asyncio.sleep(0.03)
            await app.onboarding.disconnect_account()
            await asyncio.gather(sync_task, return_exceptions=True)
            await app.operator_media.async_on_go2rtc_restart()
            assert app.storage.state.account is None and app.streams.list_cameras() == []
            assert app.streams._refresh_handles == {}

            sim.state.delay_sec = 0.0
            await _login_password(app.onboarding, "9990000001", "ntk-pass-1")
            await app.streams.async_publish("9001")
            sim.state.place_data["101"]["cameras"] = {"data": []}
            with patch.object(
                storage_module, "write_secret_file_atomic", side_effect=DurabilitySyncError("fsync")
            ):
                with pytest.raises(DurabilitySyncError):
                    await app.operator_media.async_sync_catalog(reconcile=False)
            assert app.streams.list_cameras() == [] and app.storage.state.published_cameras == []
    finally:
        await app.async_stop()
        await sim.stop()
        await runner.cleanup()


def test_stream_info_strips_urls_and_handles_missing_and_present_audio() -> None:
    audio_info = _parse_stream_info(
        {
            "producers": [
                {
                    "url": "ffmpeg:https://forpost-secret/token=abc",
                    "source": "exec:ffmpeg -i https://forpost-secret/token=abc",
                    "medias": ["video, recvonly, H264", "audio, recvonly, MPEG4-GENERIC/44100"],
                    "bytes_recv": 1024,
                }
            ],
            "consumers": [{}],
        }
    )
    assert audio_info is not None and audio_info.has_audio is True
    assert "forpost-secret" not in json.dumps(audio_info.producers)

    video_info = _parse_stream_info(
        {
            "producers": [
                {
                    "url": "ffmpeg:https://forpost-secret/token=xyz",
                    "medias": ["video, recvonly, H264"],
                }
            ],
            "consumers": [],
        }
    )
    assert video_info is not None and video_info.has_audio is False
    unprobed = _parse_stream_info({"producers": [{"url": "ffmpeg:http://a"}], "consumers": []})
    assert unprobed is not None and unprobed.producer_active is False and unprobed.has_audio is None
    assert CameraDescriptor("x", "X").resolved_audio_mode() == "auto"


@pytest.mark.asyncio
async def test_ha_d23_02_malformed_sections_preserves_disk_selection_and_recovers(
    tmp_path: Path,
) -> None:
    async with _open_wired_env(tmp_path, place_id=101) as env:
        sim, stack, mgr, media = env["sim"], env["stack"], env["mgr"], env["media"]
        good_sections = {
            "sections": [
                {
                    "type": "ACCESS_CONTROL_CAMERA",
                    "entities": [
                        {
                            "externalCameraId": "9004",
                            "accessControlId": 77,
                            "name": "Neighbor 9004",
                            "allowVideo": True,
                            "serviceActivated": True,
                        }
                    ],
                }
            ]
        }
        sim.state.place_data["101"]["cameras"] = {"data": []}
        sim.state.place_data["101"]["sections"] = good_sections
        await _login_password(env["onboarding"], "9990000001", "ntk-pass-1")
        await mgr.async_publish("9004")
        assert json.loads(stack.storage.state_path.read_text())["published_cameras"] == ["9004"]

        # Malformed sections collection must fail partially while keeping published_cameras on disk.
        sim.state.place_data["101"]["sections"] = {"sections": "malformed_str"}
        sim.state.place_data["101"]["cameras"] = {"data": [{"id": "9006", "name": "Cam 9006"}]}
        bad = await media.async_sync_catalog(reconcile=False)
        assert bad is not None and bad.partial_failure is True and bad.failed_places == ("101",)
        assert media.catalog.has_camera("9004") and media.catalog.has_camera("9006")
        assert mgr.get_camera("9004") is not None
        assert stack.storage.state.published_cameras == ["9004"]
        assert json.loads(stack.storage.state_path.read_text())["published_cameras"] == ["9004"]

        # Valid sections keep published camera; empty list confirms loss and unpublishes.
        sim.state.place_data["101"]["sections"] = good_sections
        ok = await media.async_sync_catalog(reconcile=True)
        assert ok is not None and not ok.partial_failure and mgr.get_camera("9004") is not None
        assert json.loads(stack.storage.state_path.read_text())["published_cameras"] == ["9004"]

        sim.state.place_data["101"]["sections"] = {"sections": []}
        gone = await media.async_sync_catalog(reconcile=False)
        assert gone is not None and not gone.partial_failure
        assert not media.catalog.has_camera("9004")
        assert json.loads(stack.storage.state_path.read_text())["published_cameras"] == []
