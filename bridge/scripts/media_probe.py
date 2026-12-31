"""Reproducible D1 media decoding, same-client isolation, and soak probe."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import sys
import time
from typing import Any

from aiohttp import ClientSession, ClientTimeout, CookieJar

from rtsp_decoder import (
    ContinuousRtspDecoder,
    evaluate_decode_result,
    probe_streams_json,
)


def _build_decode_report(
    *,
    collected: dict[str, Any],
    duration_sec: int,
    expect_audio: bool,
    probe: dict[str, Any],
    probe_duration_sec: float,
) -> dict[str, Any]:
    stats = {
        "frames_decoded": collected["frames"],
        "decoded_media_sec": collected["media_sec"],
        "raw_out_time_sec": collected["raw_out_time_sec"],
        "max_stall_sec": collected["max_stall_sec"],
        "error_lines": collected["error_lines"],
    }
    audio = {
        "audio_samples": collected["audio_samples"],
        "rms": collected["rms"],
        "peak": collected["peak"],
        "non_empty": collected["non_empty"],
    }
    ok, reason = evaluate_decode_result(
        exit_code=collected["exit_code"],
        requested_sec=duration_sec,
        expect_audio=expect_audio,
        probe=probe,
        stats=stats,
        audio=audio,
        max_stall_bound=15.0,
    )
    return {
        "ok": ok,
        "reason": reason,
        "exit_code": collected["exit_code"],
        "probe_duration_sec": probe_duration_sec,
        "first_frame_sec": collected["first_frame_sec"],
        "requested_sec": duration_sec,
        "elapsed_sec": collected["wall_sec"],
        "tail_stall_sec": collected["tail_stall_sec"],
        "probe": probe,
        **stats,
        "audio": audio,
    }


async def decode_media_sample(
    url: str,
    *,
    duration_sec: int,
    expect_audio: bool,
) -> dict[str, Any]:
    """Decode live RTSP media for duration_sec with strict duration/frame/PCM validation."""
    t_probe = time.monotonic()
    probe = await probe_streams_json(url)
    probe_duration_sec = round(time.monotonic() - t_probe, 2)
    if not probe.get("ok"):
        return {
            "ok": False,
            "reason": "probe_failed",
            "probe_duration_sec": probe_duration_sec,
            "first_frame_sec": None,
            "probe": probe,
        }

    dec = ContinuousRtspDecoder(url, expect_audio=expect_audio, duration_sec=duration_sec)
    await dec.start()
    assert dec.proc is not None
    await asyncio.wait_for(dec.proc.wait(), timeout=float(duration_sec) + 60.0)
    collected = await dec.stop_and_collect()
    return _build_decode_report(
        collected=collected,
        duration_sec=duration_sec,
        expect_audio=expect_audio,
        probe=probe,
        probe_duration_sec=probe_duration_sec,
    )


async def verify_same_client_preview_close(
    *, session: ClientSession, base_url: str, csrf: str, rtsp_url: str
) -> dict[str, Any]:
    """Open RTSP decoder before preview, stream preview, close it, verify SAME client."""
    dec = ContinuousRtspDecoder(rtsp_url, expect_audio=True, duration_sec=None)
    await dec.start()
    try:
        for _ in range(30):
            if dec.frames >= 25:
                break
            await asyncio.sleep(0.5)
        before_preview = dec.snapshot()

        async with session.post(
            f"{base_url}/api/v1/cameras/cam_door_audio/preview",
            headers={"X-Bridge-CSRF": csrf},
        ) as p_resp:
            assert p_resp.status == 200
            p_info = await p_resp.json()

        preview_bytes = 0
        async with session.get(f"{base_url}/{p_info['mp4_path'].lstrip('./')}") as mp4:
            async for chunk in mp4.content.iter_chunked(8192):
                preview_bytes += len(chunk)
                if preview_bytes >= 32768:
                    break

        await session.delete(
            f"{base_url}/api/v1/cameras/cam_door_audio/preview",
            headers={"X-Bridge-CSRF": csrf},
        )
        await asyncio.sleep(8.0)
        after_close = dec.snapshot()
        alive_after = dec.proc is not None and dec.proc.returncode is None
    finally:
        final = await dec.stop_and_collect()

    ok = (
        alive_after
        and preview_bytes >= 32768
        and before_preview["frames"] >= 20
        and after_close["frames"] > before_preview["frames"] + 40
        and after_close["audio_samples"] > before_preview["audio_samples"] + 200000
        and final["rms"] > 10.0
    )
    return {
        "ok": ok,
        "same_client_survived": alive_after,
        "preview_bytes_read": preview_bytes,
        "before_preview": before_preview,
        "after_close": after_close,
        "final": {k: v for k, v in final.items() if k != "timeline"},
    }


async def _fetch_camera_refresh_count(session: ClientSession, base_url: str, camera_id: str) -> int:
    async with session.get(f"{base_url}/api/v1/cameras") as resp:
        cams = (await resp.json())["cameras"]
        cam = next(c for c in cams if c["camera_id"] == camera_id)
        return int(cam["refresh_count"])


async def run_normal_cadence_soak(
    *,
    session: ClientSession,
    base_url: str,
    rtsp_url: str,
    soak_seconds: int,
    max_stall_bound: float = 15.0,
) -> dict[str, Any]:
    """Run real-time continuous decode with zero manual refresh or fault injection."""
    async with session.get(f"{base_url}/api/v1/health") as h_resp:
        health = await h_resp.json()
    refresh_before = await _fetch_camera_refresh_count(session, base_url, "cam_door_audio")

    dec = ContinuousRtspDecoder(rtsp_url, expect_audio=True, duration_sec=None)
    await dec.start()
    premature_exit: int | None = None
    start_t = time.monotonic()
    try:
        while time.monotonic() - start_t < soak_seconds:
            if dec.proc is not None and dec.proc.returncode is not None:
                premature_exit = dec.proc.returncode
                break
            await asyncio.sleep(2.0)
    finally:
        final = await dec.stop_and_collect()

    refresh_after = await _fetch_camera_refresh_count(session, base_url, "cam_door_audio")
    async with session.get(f"{base_url}/api/v1/fixture/cam_door_audio/status") as f_resp:
        fixture_status = await f_resp.json()
    ok = (
        premature_exit is None
        and final["frames"] >= int(soak_seconds * 8)
        and final["audio_samples"] >= int(soak_seconds * 44100 * 0.80)
        and final["non_empty"]
        and final["max_stall_sec"] <= max_stall_bound
        and refresh_after > refresh_before
        and fixture_status.get("previous_probe_status") == 410
    )
    return {
        "mode": "normal_cadence",
        "ok": ok,
        "soak_seconds": soak_seconds,
        "fixture_token_ttl": health.get("fixture_token_ttl"),
        "refresh_interval": health.get("refresh_interval"),
        "premature_exit": premature_exit,
        "refresh_count_before": refresh_before,
        "refresh_count_after": refresh_after,
        "fixture_expiry_proof": fixture_status,
        "decoder_summary": {k: v for k, v in final.items() if k != "timeline"},
        "timeline": final["timeline"],
    }


async def _wait_upstream_eof_recovery(
    session: ClientSession,
    base_url: str,
    dec: ContinuousRtspDecoder,
    served_before: int,
    t_drop: float,
    timeout_sec: float = 20.0,
) -> dict[str, Any]:
    deadline = t_drop + timeout_sec
    get_sec: float | None = None
    frames_at_get = 0
    samples_at_get = 0
    served_now = served_before
    while time.monotonic() < deadline:
        async with session.get(f"{base_url}/api/v1/fixture/cam_door_audio/status") as st:
            served_now = int((await st.json()).get("served_requests", 0))
        if get_sec is None and served_now > served_before:
            get_sec = round(time.monotonic() - t_drop, 2)
            frames_at_get = dec.frames
            samples_at_get = dec.total_samples
        if (
            get_sec is not None
            and dec.frames >= frames_at_get + 5
            and dec.total_samples >= samples_at_get + 22050
        ):
            return {
                "recovered": True,
                "served_after": served_now,
                "drop_to_new_get_sec": get_sec,
                "drop_to_first_resumed_frame_sec": round(time.monotonic() - t_drop, 2),
                "frames_at_get": frames_at_get,
                "samples_at_get": samples_at_get,
            }
        await asyncio.sleep(0.1)
    return {
        "recovered": False,
        "served_after": served_now,
        "drop_to_new_get_sec": get_sec,
        "drop_to_first_resumed_frame_sec": None,
        "frames_at_get": frames_at_get,
        "samples_at_get": samples_at_get,
    }


async def _trigger_refresh_and_eof(
    session: ClientSession, base_url: str, csrf: str
) -> tuple[int, int, dict[str, Any], float]:
    await session.post(
        f"{base_url}/api/v1/fixture/cam_door_audio/expire",
        headers={"X-Bridge-CSRF": csrf},
    )
    async with session.post(
        f"{base_url}/api/v1/cameras/cam_door_audio/refresh",
        headers={"X-Bridge-CSRF": csrf},
    ) as ref_resp:
        ref_status = ref_resp.status
    await asyncio.sleep(1.0)
    async with session.get(f"{base_url}/api/v1/fixture/cam_door_audio/status") as s_mid:
        stat_mid = await s_mid.json()
    t_drop = time.monotonic()
    async with session.post(
        f"{base_url}/api/v1/fixture/cam_door_audio/drop-upstream",
        headers={"X-Bridge-CSRF": csrf},
    ) as drop_resp:
        dropped = int((await drop_resp.json()).get("dropped", 0))
    return ref_status, dropped, stat_mid, t_drop


def _build_eof_recovery_report(
    *,
    served_before: int,
    ref_status: int,
    dropped: int,
    stat_mid: dict[str, Any],
    rec: dict[str, Any],
    alive_after: bool,
    resumed_wall_sec: float,
    final: dict[str, Any],
    late_client: dict[str, Any],
) -> dict[str, Any]:
    frames_delta = final["frames"] - rec["frames_at_get"]
    samples_delta = final["audio_samples"] - rec["samples_at_get"]
    ok = (
        ref_status == 200
        and stat_mid.get("previous_probe_status") == 410
        and dropped >= 1
        and rec["recovered"]
        and alive_after
        and frames_delta >= 30
        and samples_delta >= 132300
        and late_client["ok"]
    )
    return {
        "mode": "upstream_eof_recovery",
        "ok": ok,
        "ttl_new_request_behavior": "enforced_410_on_new_http_get",
        "open_upstream_behavior": "kept_alive_until_upstream_eof",
        "upstream_requests_before": served_before,
        "upstream_requests_after": rec["served_after"],
        "dropped_upstream_procs": dropped,
        "drop_to_new_upstream_get_sec": rec["drop_to_new_get_sec"],
        "drop_to_first_resumed_frame_sec": rec["drop_to_first_resumed_frame_sec"],
        "same_client_survived": alive_after,
        "resumed_wall_sec": resumed_wall_sec,
        "resumed_frames_delta": frames_delta,
        "resumed_audio_samples_delta": samples_delta,
        "same_client_max_stall_sec": final["max_stall_sec"],
        "same_client_error_lines": final["error_lines"],
        "fixture_expiry_proof": stat_mid,
        "late_client": late_client,
    }


async def run_upstream_eof_recovery_probe(
    *, session: ClientSession, base_url: str, csrf: str, rtsp_url: str
) -> dict[str, Any]:
    """Prove expired-URL HTTP 410, real EOF switch to refreshed URL, and Client #1/#2."""
    dec = ContinuousRtspDecoder(rtsp_url, expect_audio=True, duration_sec=None)
    await dec.start()
    try:
        for _ in range(40):
            if dec.frames >= 30 and dec.total_samples >= 44100:
                break
            await asyncio.sleep(0.25)
        async with session.get(f"{base_url}/api/v1/fixture/cam_door_audio/status") as s0:
            served_before = int((await s0.json()).get("served_requests", 0))
        ref_status, dropped, stat_mid, t_drop = await _trigger_refresh_and_eof(
            session, base_url, csrf
        )
        rec = await _wait_upstream_eof_recovery(session, base_url, dec, served_before, t_drop)
        await asyncio.sleep(5.0)
        resumed_wall_sec = round(time.monotonic() - t_drop, 2)
        alive_after = dec.proc is not None and dec.proc.returncode is None
    finally:
        final = await dec.stop_and_collect()

    late_client = await decode_media_sample(rtsp_url, duration_sec=4, expect_audio=True)
    return _build_eof_recovery_report(
        served_before=served_before,
        ref_status=ref_status,
        dropped=dropped,
        stat_mid=stat_mid,
        rec=rec,
        alive_after=alive_after,
        resumed_wall_sec=resumed_wall_sec,
        final=final,
        late_client=late_client,
    )


async def _prepare_published_urls(
    session: ClientSession, args: argparse.Namespace
) -> tuple[str, str, str]:
    if args.bootstrap_secret:
        await session.post(
            f"{args.base_url}/api/v1/setup",
            json={
                "bootstrap_secret": args.bootstrap_secret,
                "username": args.username,
                "password": args.password,
            },
        )
    async with session.post(
        f"{args.base_url}/api/v1/auth/login",
        json={"username": args.username, "password": args.password},
    ) as login_resp:
        csrf = (await login_resp.json())["csrf_token"]
    for cid in ("cam_door_audio", "cam_lift_video_only"):
        async with session.post(
            f"{args.base_url}/api/v1/cameras/{cid}/publish",
            headers={"X-Bridge-CSRF": csrf},
        ) as pub_resp:
            if pub_resp.status != 200:
                raise RuntimeError(f"Failed publish {cid}: {pub_resp.status}")
    async with session.get(
        f"{args.base_url}/api/v1/cameras?include_credentials=1&rtsp_host={args.rtsp_host}"
    ) as cams_resp:
        cams = {c["camera_id"]: c for c in (await cams_resp.json())["cameras"]}
    audio_rtsp = cams["cam_door_audio"]["rtsp_url"]
    video_rtsp = cams["cam_lift_video_only"]["rtsp_url"]
    if args.rtsp_port_override:
        audio_rtsp = audio_rtsp.replace(":8554/", f":{args.rtsp_port_override}/")
        video_rtsp = video_rtsp.replace(":8554/", f":{args.rtsp_port_override}/")
    return csrf, audio_rtsp, video_rtsp


async def run_probe(args: argparse.Namespace) -> int:
    """Execute full configured D1 verification suite and emit JSON report."""
    report: dict[str, Any] = {"base_url": args.base_url, "arch_label": args.arch_label}
    timeout = ClientTimeout(total=30.0)
    async with ClientSession(timeout=timeout, cookie_jar=CookieJar(unsafe=True)) as session:
        csrf, audio_rtsp, video_rtsp = await _prepare_published_urls(session, args)
        if args.audio_seconds > 0:
            report["audio_rtsp"] = await decode_media_sample(
                audio_rtsp, duration_sec=args.audio_seconds, expect_audio=True
            )
        if args.video_only_seconds > 0:
            report["video_only_rtsp"] = await decode_media_sample(
                video_rtsp, duration_sec=args.video_only_seconds, expect_audio=False
            )
        if not args.skip_preview_isolation:
            report["same_client_preview_close"] = await verify_same_client_preview_close(
                session=session, base_url=args.base_url, csrf=csrf, rtsp_url=audio_rtsp
            )
        if args.rotation_seconds > 0:
            report["normal_cadence_soak"] = await run_normal_cadence_soak(
                session=session,
                base_url=args.base_url,
                rtsp_url=audio_rtsp,
                soak_seconds=args.rotation_seconds,
            )
        if args.run_fault_probe:
            report["upstream_eof_recovery"] = await run_upstream_eof_recovery_probe(
                session=session, base_url=args.base_url, csrf=csrf, rtsp_url=audio_rtsp
            )

    out_text = json.dumps(report, indent=2)
    if args.report_out:
        Path(args.report_out).write_text(out_text, encoding="utf-8")
    print(out_text)
    keys = (
        "audio_rtsp",
        "video_only_rtsp",
        "same_client_preview_close",
        "normal_cadence_soak",
        "upstream_eof_recovery",
    )
    checks = [report[k]["ok"] for k in keys if k in report]
    return 0 if all(checks) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="MyHome Bridge D1 media & soak probe")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--rtsp-host", default="127.0.0.1")
    parser.add_argument("--rtsp-port-override", type=int, default=0)
    parser.add_argument("--username", default="admin")
    parser.add_argument("--password", default="password123")
    parser.add_argument("--bootstrap-secret", default="")
    parser.add_argument("--audio-seconds", type=int, default=300)
    parser.add_argument("--video-only-seconds", type=int, default=300)
    parser.add_argument("--rotation-seconds", type=int, default=0)
    parser.add_argument("--skip-preview-isolation", action="store_true")
    parser.add_argument("--run-fault-probe", action="store_true")
    parser.add_argument("--arch-label", default="local")
    parser.add_argument("--report-out", default="")
    args = parser.parse_args()
    return asyncio.run(run_probe(args))


if __name__ == "__main__":
    sys.exit(main())
