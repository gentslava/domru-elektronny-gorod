"""Negative regression tests for media probe validation and fixture expiry audit."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from aiohttp import ClientSession
import pytest

from myhome_bridge.fixture import SyntheticFlvFixture

_PROBE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "rtsp_decoder.py"
_SPEC = importlib.util.spec_from_file_location("bridge_media_probe", _PROBE_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_PROBE_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_PROBE_MOD)
evaluate_decode_result = _PROBE_MOD.evaluate_decode_result
parse_ffmpeg_progress = _PROBE_MOD.parse_ffmpeg_progress


def test_parse_ffmpeg_progress_ignores_numeric_403_substrings() -> None:
    benign = (
        "configuration: --disable-xlib --disable-debug\n"
        "frame=  403\n"
        "bitrate=1403.2kbits/s\n"
        "out_time_us=26800000\n"
        "progress=continue\n"
    )
    parsed = parse_ffmpeg_progress(benign)
    assert parsed["frames_decoded"] == 403
    assert parsed["decoded_media_sec"] == 26.8
    assert parsed["error_lines"] == 0

    real_errors = (
        "[http @ 0x1234] HTTP error 403 Forbidden\n"
        "[rtsp @ 0x5678] Server returned 410 Gone\n"
    )
    assert parse_ffmpeg_progress(real_errors)["error_lines"] == 2


def test_evaluate_decode_rejects_truncated_fake_silence_and_unexpected_audio() -> None:
    # Negative 1: ffmpeg exit 0 with only 5 frames for 30s request MUST fail.
    ok_trunc, reason_trunc = evaluate_decode_result(
        exit_code=0,
        requested_sec=30,
        expect_audio=False,
        probe={"ok": True, "video_streams": 1, "audio_streams": 0},
        stats={"frames_decoded": 5, "decoded_media_sec": 0.3, "error_lines": 0},
        audio={"audio_samples": 0, "non_empty": False},
    )
    assert ok_trunc is False
    assert "truncated" in reason_trunc

    # Negative 2: fake silent PCM track when audio is expected MUST fail.
    ok_silent, reason_silent = evaluate_decode_result(
        exit_code=0,
        requested_sec=10,
        expect_audio=True,
        probe={"ok": True, "video_streams": 1, "audio_streams": 1},
        stats={"frames_decoded": 150, "decoded_media_sec": 10.0, "error_lines": 0},
        audio={"audio_samples": 441000, "rms": 0.0, "peak": 0, "non_empty": False},
    )
    assert ok_silent is False
    assert reason_silent == "silent_or_empty_pcm"

    # Negative 3: artificial silence track in video-only camera MUST fail.
    ok_vo, reason_vo = evaluate_decode_result(
        exit_code=0,
        requested_sec=10,
        expect_audio=False,
        probe={"ok": True, "video_streams": 1, "audio_streams": 1},
        stats={"frames_decoded": 150, "decoded_media_sec": 10.0, "error_lines": 0},
        audio={"audio_samples": 441000, "rms": 0.0, "peak": 0, "non_empty": False},
    )
    assert ok_vo is False
    assert reason_vo == "unexpected_audio_in_video_only"


@pytest.mark.asyncio
async def test_fixture_verify_expiry_status_probes_410_on_old_token() -> None:
    fixture = SyntheticFlvFixture(host="127.0.0.1", port=0, token_ttl=60.0)
    await fixture.async_start()
    try:
        await fixture.async_issue_source_url("cam_door_audio")
        fixture.expire_camera_tokens("cam_door_audio")
        await fixture.async_issue_source_url("cam_door_audio")
        async with ClientSession() as session:
            status = await fixture.async_verify_expiry_status("cam_door_audio", session)
        assert status["issued_count"] == 2
        assert status["previous_expired"] is True
        assert status["previous_probe_status"] == 410
        assert status["expired_rejections"] == 1
    finally:
        await fixture.async_stop()
