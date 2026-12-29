"""Pure periodic frame-based playback evaluator for D1 Chrome and HLS probes."""

from __future__ import annotations

from typing import Any

BROWSER_THRESHOLDS: dict[str, float] = {
    "max_startup_sec": 15.0,
    "min_valid_fraction": 0.75,
    "min_audio_fraction": 0.75,
    "max_stall_sec": 6.0,
    "min_time_ratio": 0.70,
    "min_fps": 8.0,
}


def _sample_progressed(prev: dict[str, Any], cur: dict[str, Any], *, is_hls: bool) -> bool:
    if is_hls and "hlsSegments" in cur and "hlsSegments" in prev:
        if int(cur["hlsSegments"]) <= int(prev["hlsSegments"]):
            return False
    return int(cur.get("frames", 0)) > int(prev.get("frames", 0))


def _window_stats(samples: list[dict[str, Any]], *, is_hls: bool) -> dict[str, float]:
    last_progress = float(samples[0]["wall_sec"])
    max_stall = 0.0
    frame_adv = 0
    audio_adv = 0
    for prev, cur in zip(samples, samples[1:]):
        if _sample_progressed(prev, cur, is_hls=is_hls):
            max_stall = max(max_stall, float(cur["wall_sec"]) - last_progress)
            last_progress = float(cur["wall_sec"])
            frame_adv += 1
        if int(cur.get("abytes", 0)) > int(prev.get("abytes", 0)):
            audio_adv += 1
    tail_stall = float(samples[-1]["wall_sec"]) - last_progress
    steps = max(1, len(samples) - 1)
    return {
        "max_stall_sec": round(max(max_stall, tail_stall), 2),
        "tail_stall_sec": round(tail_stall, 2),
        "valid_fraction": round(frame_adv / steps, 3),
        "audio_valid_fraction": round(audio_adv / steps, 3),
    }


def _check_window_audio(
    has_audio_track: bool,
    expect_unmuted: bool,
    start: dict[str, Any],
    end: dict[str, Any],
    stats: dict[str, float],
    cfg: dict[str, float],
) -> str | None:
    if not has_audio_track:
        return "unexpected_audio_bytes" if end.get("abytes", 0) != 0 else None
    if not expect_unmuted:
        return "expected_muted_state" if end.get("muted") is not True else None
    if end.get("muted") is not False:
        return "audio_still_muted"
    if (
        end.get("abytes", 0) <= start.get("abytes", 0)
        or stats["audio_valid_fraction"] < cfg["min_audio_fraction"]
    ):
        return "audio_bytes_stalled"
    return None


def _check_transport_state(end: dict[str, Any], samples: list[dict[str, Any]]) -> str | None:
    telemetry = str(end.get("telemetry", ""))
    if "WS MSE" in telemetry and end.get("wsReadyState") != 1:
        return f"ws_not_open_at_end_state_{end.get('wsReadyState')}"
    if "HLS" in telemetry and "hlsSegments" in end and "hlsSegments" in samples[0]:
        if int(end["hlsSegments"]) <= int(samples[0]["hlsSegments"]):
            return "hls_segments_stalled"
    return None


def _check_window_failure(
    requested_sec: int,
    has_audio_track: bool,
    expect_unmuted: bool,
    startup_sec: float,
    samples: list[dict[str, Any]],
    stats: dict[str, float],
    cfg: dict[str, float],
) -> str | None:
    start, end = samples[0], samples[-1]
    if startup_sec > cfg["max_startup_sec"] or start.get("width", 0) <= 0:
        return "startup_timeout_or_zero_width"
    frames_delta = int(end.get("frames", 0)) - int(start.get("frames", 0))
    if int(end.get("frames", 0)) <= 0 or frames_delta <= 0:
        return "missing_or_zero_decoded_frames"
    if stats["max_stall_sec"] > cfg["max_stall_sec"]:
        return f"stall_exceeded_{stats['max_stall_sec']}s"
    if stats["valid_fraction"] < cfg["min_valid_fraction"]:
        return f"low_valid_fraction_{stats['valid_fraction']}"
    if (end["t"] - start["t"]) < requested_sec * cfg["min_time_ratio"]:
        return "insufficient_playback_time_advance"
    if frames_delta < requested_sec * cfg["min_fps"]:
        return "insufficient_decoded_frames"
    t_err = _check_transport_state(end, samples)
    if t_err is not None:
        return t_err
    return _check_window_audio(has_audio_track, expect_unmuted, start, end, stats, cfg)


def _startup_or_sample_failure(
    requested_sec: int,
    startup_sec: float,
    samples: list[dict[str, Any]],
    cfg: dict[str, float],
) -> dict[str, Any] | None:
    if not samples or requested_sec <= 0:
        return {"ok": False, "reason": "insufficient_samples", "thresholds": cfg}
    if startup_sec > cfg["max_startup_sec"] or samples[0].get("width", 0) <= 0:
        return {
            "ok": False,
            "reason": "startup_timeout_or_zero_width",
            "requested_sec": requested_sec,
            "startup_sec": round(startup_sec, 2),
            "sample_count": len(samples),
            "thresholds": cfg,
            "start": samples[0],
            "end": samples[-1],
            "samples": samples,
        }
    if len(samples) < 2:
        return {"ok": False, "reason": "insufficient_samples", "thresholds": cfg}
    return None


def evaluate_browser_window(
    *,
    requested_sec: int,
    startup_sec: float,
    samples: list[dict[str, Any]],
    has_audio_track: bool = True,
    expect_unmuted: bool = True,
    thresholds: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Enforce frame-only periodic progress, FPS, tail stalls, transport, and audio."""
    cfg = {**BROWSER_THRESHOLDS, **(thresholds or {})}
    early = _startup_or_sample_failure(requested_sec, startup_sec, samples, cfg)
    if early is not None:
        return early
    start, end = samples[0], samples[-1]
    is_hls = "HLS" in str(end.get("telemetry", ""))
    stats = _window_stats(samples, is_hls=is_hls)
    reason = _check_window_failure(
        requested_sec, has_audio_track, expect_unmuted, startup_sec, samples, stats, cfg
    )
    span_wall = max(0.1, float(end["wall_sec"]) - float(start["wall_sec"]))
    frames_delta = int(end.get("frames", 0)) - int(start.get("frames", 0))
    return {
        "ok": reason is None,
        "reason": reason or "ok",
        "requested_sec": requested_sec,
        "startup_sec": round(startup_sec, 2),
        "sample_count": len(samples),
        "time_advance_sec": round(end["t"] - start["t"], 2),
        "frames_delta": frames_delta,
        "actual_fps": round(frames_delta / span_wall, 2),
        "vbytes_delta": end.get("vbytes", 0) - start.get("vbytes", 0),
        "abytes_delta": end.get("abytes", 0) - start.get("abytes", 0),
        **stats,
        "end_ws_ready_state": end.get("wsReadyState"),
        "end_muted": end.get("muted"),
        "thresholds": cfg,
        "start": start,
        "end": end,
        "samples": samples,
    }
