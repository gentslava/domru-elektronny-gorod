"""Tests for supervisor sanitization, stream isolation, video-only mode, and fixture."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

from aiohttp import ClientSession
from aiohttp.test_utils import TestClient, TestServer
import pytest

from myhome_bridge.fixture import SyntheticFlvFixture
from myhome_bridge.frigate import FrigateCameraEntry, render_frigate_yaml
from myhome_bridge.go2rtc_client import Go2RtcClient, Go2RtcRequestError, Go2RtcStreamInfo
from myhome_bridge.media_proxy import _safe_hls_path
from myhome_bridge.storage import BridgeStorage
from myhome_bridge.streams import BridgeStreamManager, CameraDescriptor, build_ffmpeg_source
from myhome_bridge.supervisor import render_go2rtc_config, sanitize_media_log_line

from ._helpers import async_build_bridge_stack


def _make_mock_stream_mgr(
    storage: BridgeStorage,
) -> tuple[BridgeStreamManager, AsyncMock]:
    fake_client = AsyncMock(spec=Go2RtcClient)
    fake_client.async_list_preloads.return_value = set()
    fake_client.async_get_stream.return_value = Go2RtcStreamInfo(
        producers=({"bytes_recv": 1234},),
        consumer_count=1,
        producer_active=True,
    )
    counter = 0

    async def provider(cam_id: str) -> str:
        nonlocal counter
        counter += 1
        return f"http://127.0.0.1:9100/flv/{cam_id}?v={counter}"

    mgr = BridgeStreamManager(
        storage=storage, client=fake_client, source_provider=provider, refresh_interval=1500.0
    )
    mgr.register_cameras(
        [
            CameraDescriptor("cam_a", "Audio Cam", True),
            CameraDescriptor("cam_b", "Video Only Cam", False),
        ]
    )
    return mgr, fake_client


def test_sanitize_media_log_line_and_render_config() -> None:
    raw = (
        'exec ffmpeg:https://edge.example.com/flv?token=supersecret#video=copy '
        'Authorization: "Bearer abc.def.ghi" rtsp://nvr_1:pass123@10.0.0.2:8554/cam'
    )
    cleaned = sanitize_media_log_line(raw, extra_secrets=("pass123", "supersecret"))
    assert "edge.example.com" not in cleaned
    assert "supersecret" not in cleaned
    assert "abc.def.ghi" not in cleaned
    assert "pass123" not in cleaned

    yaml_text = render_go2rtc_config(
        api_port=1984,
        api_username="mhb_api",
        api_password="api_pw",
        rtsp_listen=":8554",
        rtsp_username="nvr_1",
        rtsp_password="rtsp_pw",
    )
    assert "127.0.0.1:1984" in yaml_text
    assert 'username: "nvr_1"' in yaml_text
    assert "streams:\n" in yaml_text
    assert "streams: {}" not in yaml_text


def test_ffmpeg_source_video_only_has_no_audio_or_silence() -> None:
    audio_src = build_ffmpeg_source("http://127.0.0.1:9000/flv/a?token=1", has_audio=True)
    assert audio_src == "ffmpeg:http://127.0.0.1:9000/flv/a?token=1#video=copy#audio=aac"

    video_only_src = build_ffmpeg_source("http://127.0.0.1:9000/flv/b?token=2", has_audio=False)
    assert video_only_src == "ffmpeg:http://127.0.0.1:9000/flv/b?token=2#video=copy"
    assert "#audio=" not in video_only_src
    assert "anullsrc" not in video_only_src


def test_frigate_yaml_and_safe_hls_paths() -> None:
    assert render_frigate_yaml([]) == "cameras: {}\n"
    rendered = render_frigate_yaml(
        [
            FrigateCameraEntry(
                camera_id="cam_door",
                name="Door",
                stream_name="mhb_1_cam_door",
                rtsp_url="rtsp://nvr:pw@192.168.1.5:18554/mhb_1_cam_door",
                has_audio=False,
            )
        ]
    )
    assert "video-only camera" in rendered
    assert "192.168.1.5:18554/mhb_1_cam_door" in rendered
    assert _safe_hls_path("playlist.m3u8") == "playlist.m3u8"
    assert _safe_hls_path("../secret") is None
    assert _safe_hls_path("a/b/c") is None


@pytest.mark.asyncio
async def test_stream_preview_isolation_and_delete_when_unpublished(tmp_path: Path) -> None:
    storage = BridgeStorage(tmp_path / "data")
    await storage.async_load_or_init()
    mgr, fake_client = _make_mock_stream_mgr(storage)

    # Preview prepare + transport lease does NOT persist publish or enable preload.
    _, pid1 = await mgr.async_prepare_preview("cam_a")
    lease_1 = await mgr.async_acquire_transport("cam_a", preview_id=pid1)
    assert storage.state.published_cameras == []
    fake_client.async_enable_preload.assert_not_awaited()
    fake_client.async_patch_stream.assert_awaited_once()

    # Releasing unpublished transport lease deletes stream from go2rtc.
    await mgr.async_release_transport("cam_a", lease_1)
    fake_client.async_delete_stream.assert_awaited_once_with(mgr.stream_name("cam_a"))


@pytest.mark.asyncio
async def test_stream_published_preview_preserve_refresh_and_preload_error(tmp_path: Path) -> None:
    storage = BridgeStorage(tmp_path / "data")
    await storage.async_load_or_init()
    mgr, fake_client = _make_mock_stream_mgr(storage)

    await mgr.async_publish("cam_a")
    assert storage.state.published_cameras == ["cam_a"]
    fake_client.async_enable_preload.assert_awaited_once_with(mgr.stream_name("cam_a"))

    # Preview/transport release while published MUST preserve stream and preload.
    _, pid2 = await mgr.async_prepare_preview("cam_a")
    lease_2 = await mgr.async_acquire_transport("cam_a", preview_id=pid2)
    await mgr.async_release_transport("cam_a", lease_2)
    await mgr.async_release_preview("cam_a", preview_id=pid2)
    fake_client.async_delete_stream.assert_not_awaited()
    fake_client.async_disable_preload.assert_not_awaited()

    # Refresh replaces upstream URL via PATCH without changing RTSP URL.
    rtsp_before = mgr.rtsp_url(
        "cam_a", rtsp_host="192.168.1.20", rtsp_port=18554, include_credentials=True
    )
    await mgr.async_refresh_camera("cam_a")
    rtsp_after = mgr.rtsp_url(
        "cam_a", rtsp_host="192.168.1.20", rtsp_port=18554, include_credentials=True
    )
    assert rtsp_before == rtsp_after
    assert "v=2" in fake_client.async_patch_stream.call_args.args[1]

    fake_client.async_enable_preload.side_effect = Go2RtcRequestError("preload_enable", "http_404")
    with pytest.raises(RuntimeError, match="go2rtc_preload_unsupported"):
        await mgr.async_publish("cam_b")


@pytest.mark.asyncio
async def test_fixture_token_expiry_enforcement_and_isolation(tmp_path: Path) -> None:
    fixture = SyntheticFlvFixture(host="127.0.0.1", port=0, token_ttl=60.0)
    await fixture.async_start()
    try:
        url = await fixture.async_issue_source_url("cam_door_audio")
        assert "/flv/cam_door_audio?token=" in url
        fixture.expire_camera_tokens("cam_door_audio")
        async with ClientSession() as session:
            async with session.get(url) as expired_resp:
                assert expired_resp.status == 410
                assert expired_resp.headers.get("X-Fixture-Expired") == "1"
            bad_url = url.split("?", 1)[0] + "?token=invalid"
            async with session.get(bad_url) as bad_resp:
                assert bad_resp.status == 403
    finally:
        await fixture.async_stop()


@pytest.mark.asyncio
async def test_media_proxy_requires_auth_and_known_camera(tmp_path: Path) -> None:
    stack = await async_build_bridge_stack(
        tmp_path,
        "http://127.0.0.1:1984",
        cameras=[CameraDescriptor("cam_door_audio", "Door", True)],
        admin_password="password123",
    )
    try:
        async with TestClient(TestServer(stack.server.app)) as tc:
            assert (await tc.get("/api/streams")).status == 404
            assert (await tc.get("/api/v1/cameras/cam_door_audio/live.mp4")).status == 401
            login = await tc.post(
                "/api/v1/auth/login", json={"username": "admin", "password": "password123"}
            )
            assert login.status == 200
            assert (await tc.get("/api/v1/cameras/does_not_exist/live.mp4")).status == 404
    finally:
        await stack.session.close()
