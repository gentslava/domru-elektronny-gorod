"""Real headless Google Chrome CDP verification behind LAN and mock Ingress prefix."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import time
from typing import Any

from aiohttp import ClientSession

from browser_eval import BROWSER_THRESHOLDS, evaluate_browser_window
from cdp_client import CdpPage, free_port, launch_chrome, wait_for_cdp
from ingress_proxy import start_mock_ingress_proxy
from rtsp_decoder import ContinuousRtspDecoder

_SAMPLE_JS = """
const v = document.getElementById('live-video');
const q = typeof v.getVideoPlaybackQuality === 'function' ? v.getVideoPlaybackQuality() : null;
const st = window.__myhomePreview && window.__myhomePreview.getState
  ? window.__myhomePreview.getState() : { wsReadyState: null, telemetry: '' };
return {
  width: v.videoWidth || 0,
  height: v.videoHeight || 0,
  muted: Boolean(v.muted),
  paused: Boolean(v.paused),
  readyState: Number(v.readyState || 0),
  t: Number(v.currentTime || 0),
  frames: Number((q && q.totalVideoFrames) || v.webkitDecodedFrameCount || 0),
  vbytes: Number(v.webkitVideoDecodedByteCount || 0),
  abytes: Number(v.webkitAudioDecodedByteCount || 0),
  telemetry:
    st.telemetry || ((document.getElementById('preview-telemetry') || {}).textContent || ''),
  wsReadyState: st.wsReadyState
};
"""


async def _wait_for_video_ready(
    page: CdpPage, timeout_sec: float = 15.0
) -> tuple[float, dict[str, Any]]:
    t0 = time.monotonic()
    last: dict[str, Any] = {}
    while time.monotonic() < t0 + timeout_sec:
        last = await page.eval_js(_SAMPLE_JS)
        if last["width"] > 0 and (last["t"] > 0.05 or last["frames"] >= 1):
            last["wall_sec"] = 0.0
            return time.monotonic() - t0, last
        await asyncio.sleep(0.25)
    last["wall_sec"] = round(time.monotonic() - t0, 2)
    return timeout_sec + 1.0, last


async def _wait_camera_active(page: CdpPage, camera_idx: int, timeout_sec: float = 10.0) -> None:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        matched = await page.eval_js(
            f"""
            const cards = [...document.querySelectorAll('.camera-card')];
            const card = cards[{camera_idx}];
            const nameEl = card ? card.querySelector('strong') : null;
            const expectedName = nameEl ? nameEl.textContent || '' : '';
            const title = (document.getElementById('preview-title') || {{}}).textContent || '';
            const visible = !document.getElementById('preview-panel').classList.contains('hidden');
            return Boolean(visible && expectedName && title.includes(expectedName));
            """
        )
        if matched:
            return
        await asyncio.sleep(0.15)
    raise RuntimeError(f"Camera {camera_idx} preview UI did not switch within {timeout_sec}s")


async def _collect_browser_window(
    page: CdpPage,
    *,
    requested_sec: int,
    has_audio_track: bool,
    expect_unmuted: bool,
    drop_ws_after_sec: float | None = None,
) -> dict[str, Any]:
    startup_sec, first = await _wait_for_video_ready(page, 15.0)
    if startup_sec > BROWSER_THRESHOLDS["max_startup_sec"] or first.get("width", 0) <= 0:
        return evaluate_browser_window(
            requested_sec=requested_sec,
            startup_sec=startup_sec,
            samples=[first],
            has_audio_track=has_audio_track,
            expect_unmuted=expect_unmuted,
        )
    if expect_unmuted:
        await page.eval_js("document.getElementById('unmute-btn').click();", user_gesture=True)
        await asyncio.sleep(0.3)
        first = await page.eval_js(_SAMPLE_JS)
    first["wall_sec"] = 0.0
    samples: list[dict[str, Any]] = [first]
    t_start = time.monotonic()
    dropped = False
    while time.monotonic() - t_start < requested_sec:
        await asyncio.sleep(1.0)
        elapsed = time.monotonic() - t_start
        if drop_ws_after_sec is not None and not dropped and elapsed >= drop_ws_after_sec:
            dropped = True
            await page.eval_js("(window.__mhbWsSockets || []).forEach((w) => w.close());")
        snap = await page.eval_js(_SAMPLE_JS)
        snap["wall_sec"] = round(elapsed, 2)
        samples.append(snap)
    return evaluate_browser_window(
        requested_sec=requested_sec,
        startup_sec=startup_sec,
        samples=samples,
        has_audio_track=has_audio_track,
        expect_unmuted=expect_unmuted,
    )


async def _authenticate_ui(
    page: CdpPage, *, url: str, username: str, password: str, bootstrap_secret: str
) -> str:
    await page.call("Page.enable")
    await page.call("Runtime.enable")
    await page.call("Page.navigate", {"url": url})
    for _ in range(30):
        ready = await page.eval_js(
            "return document.readyState === 'complete' "
            "&& Boolean(document.getElementById('setup-panel')) "
            "&& document.getElementById('status-line').textContent !== 'Проверка состояния…';"
        )
        if ready:
            break
        await asyncio.sleep(0.25)
    needs_auth = await page.eval_js(
        "return !document.getElementById('dashboard-panel') || "
        "document.getElementById('dashboard-panel').classList.contains('hidden');"
    )
    if needs_auth:
        is_setup = await page.eval_js(
            "return !document.getElementById('setup-panel').classList.contains('hidden');"
        )
        if is_setup and bootstrap_secret:
            await page.eval_js(
                f"document.getElementById('setup-secret').value = {json.dumps(bootstrap_secret)};"
                f"document.getElementById('setup-user').value = {json.dumps(username)};"
                f"document.getElementById('setup-pass').value = {json.dumps(password)};"
                "document.querySelector('#setup-form button[type=submit]').click();"
            )
        else:
            await page.eval_js(
                f"document.getElementById('login-user').value = {json.dumps(username)};"
                f"document.getElementById('login-pass').value = {json.dumps(password)};"
                "document.querySelector('#login-form button[type=submit]').click();"
            )
        await asyncio.sleep(1.5)
    return str(await page.eval_js("return document.getElementById('status-line').textContent;"))


async def _verify_rtsp_redacted_and_reveal(page: CdpPage) -> dict[str, Any]:
    return dict(
        await page.eval_js(
            """
            const card = document.querySelector('.camera-card');
            const initText = card ? card.textContent : '';
            const initRawPwd = initText.includes('@') && !initText.includes('<redacted>@');
            const copyBtn = card ? card.querySelector('.copy-rtsp-btn') : null;
            let revealedHasCreds = false;
            let hiddenAgain = true;
            if (copyBtn) {
              copyBtn.click();
              await new Promise((r) => setTimeout(r, 400));
              const box = card.querySelector('.rtsp-secret-box');
              revealedHasCreds = Boolean(
                box
                && box.value.includes('rtsp://')
                && box.value.includes('@')
                && !box.value.includes('<redacted>')
              );
              const hideBtn = [...card.querySelectorAll('button')].find(
                (b) => b.textContent === 'Скрыть'
              );
              if (hideBtn) hideBtn.click();
              hiddenAgain = !card.querySelector('.rtsp-secret-box');
            }
            return {
              initialHasPasswordAt: initRawPwd,
              hasCopyButton: Boolean(copyBtn),
              revealedHasCreds,
              hiddenAgain,
            };
            """
        )
    )


async def _probe_camera_slot(
    page: CdpPage,
    camera_index: int,
    *,
    requested_sec: int,
    has_audio_track: bool,
    expect_unmuted: bool,
    pause_after: float = 0.0,
) -> dict[str, Any]:
    await page.eval_js(
        f"document.querySelectorAll('.camera-card')[{camera_index}].querySelector('button').click();"
    )
    await _wait_camera_active(page, camera_index)
    win = await _collect_browser_window(
        page,
        requested_sec=requested_sec,
        has_audio_track=has_audio_track,
        expect_unmuted=expect_unmuted,
    )
    if pause_after >= 0:
        await page.eval_js("document.getElementById('close-preview-btn').click();")
        if pause_after > 0:
            await asyncio.sleep(pause_after)
    return win


async def _probe_video_only_slot(
    page: CdpPage, video_only_sec: int
) -> tuple[dict[str, Any], dict[str, Any]]:
    await page.eval_js(
        "document.querySelectorAll('.camera-card')[1].querySelector('button').click();"
    )
    await _wait_camera_active(page, 1)
    vo_meta = await page.eval_js(
        "return {badge: document.getElementById('preview-badge').textContent, "
        "unmuteHidden: document.getElementById('unmute-btn').classList.contains('hidden')};"
    )
    vo_win = await _collect_browser_window(
        page, requested_sec=max(2, video_only_sec), has_audio_track=False, expect_unmuted=False
    )
    await page.eval_js("document.getElementById('close-preview-btn').click();")
    await asyncio.sleep(0.5)
    return vo_meta, vo_win


async def _exercise_ui(
    page: CdpPage,
    *,
    url: str,
    username: str,
    password: str,
    bootstrap_secret: str,
    audio_sec: int,
    video_only_sec: int,
) -> dict[str, Any]:
    status_line = await _authenticate_ui(
        page, url=url, username=username, password=password, bootstrap_secret=bootstrap_secret
    )
    cred_check = await _verify_rtsp_redacted_and_reveal(page)
    audio_win = await _probe_camera_slot(
        page,
        0,
        requested_sec=max(2, audio_sec),
        has_audio_track=True,
        expect_unmuted=True,
        pause_after=1.0,
    )
    vo_meta, vo_win = await _probe_video_only_slot(page, video_only_sec)
    reopen_win = await _probe_camera_slot(
        page, 0, requested_sec=3, has_audio_track=True, expect_unmuted=False
    )
    ok = (
        not cred_check["initialHasPasswordAt"]
        and cred_check["hiddenAgain"]
        and audio_win["ok"]
        and vo_meta["unmuteHidden"] is True
        and vo_win["ok"]
        and reopen_win["ok"]
    )
    return {
        "ok": ok,
        "url": url,
        "status_line": status_line,
        "rtsp_redaction": cred_check,
        "audio_window": audio_win,
        "video_only_meta": vo_meta,
        "video_only_window": vo_win,
        "reopen_window": reopen_win,
    }


async def _run_negative_ws_drop(
    page: CdpPage, *, url: str, username: str, password: str, bootstrap_secret: str
) -> dict[str, Any]:
    await page.call(
        "Page.addScriptToEvaluateOnNewDocument",
        {
            "source": (
                "window.__mhbWsSockets = []; const OrigWS = window.WebSocket; "
                "window.WebSocket = function(u, p) { "
                "const w = p ? new OrigWS(u, p) : new OrigWS(u); "
                "window.__mhbWsSockets.push(w); return w; }; "
                "window.WebSocket.prototype = OrigWS.prototype;"
            )
        },
    )
    await _authenticate_ui(
        page, url=url, username=username, password=password, bootstrap_secret=bootstrap_secret
    )
    await page.eval_js(
        "document.querySelectorAll('.camera-card')[0].querySelector('button').click();"
    )
    await _wait_camera_active(page, 0)
    win = await _collect_browser_window(
        page, requested_sec=8, has_audio_track=True, expect_unmuted=True, drop_ws_after_sec=1.5
    )
    await page.eval_js("document.getElementById('close-preview-btn').click();")
    return {"caught_ws_drop": not win["ok"], "window": win}


async def _run_in_fresh_chrome(
    chrome_bin: Path,
    session: ClientSession,
    coro_fn: Any,
) -> dict[str, Any]:
    cdp_port = free_port()
    with tempfile.TemporaryDirectory() as profile_dir:
        proc = launch_chrome(chrome_bin, cdp_port, profile_dir)
        try:
            ws_url = await wait_for_cdp(session, cdp_port)
            async with session.ws_connect(ws_url, max_msg_size=8 * 1024 * 1024) as ws:
                return dict(await coro_fn(CdpPage(ws)))
        finally:
            proc.terminate()
            proc.wait(timeout=5)


async def _execute_chrome_scenarios(
    args: argparse.Namespace, chrome_bin: Path, session: ClientSession, ingress_url: str
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any] | None]:
    if args.negative_ws_drop:
        neg = await _run_in_fresh_chrome(
            chrome_bin,
            session,
            lambda p: _run_negative_ws_drop(
                p,
                url=args.base_url + "/",
                username=args.username,
                password=args.password,
                bootstrap_secret=args.bootstrap_secret,
            ),
        )
        return {"ok": neg["caught_ws_drop"]}, {"ok": True}, neg
    lan_res = await _run_in_fresh_chrome(
        chrome_bin,
        session,
        lambda p: _exercise_ui(
            p,
            url=args.base_url + "/",
            username=args.username,
            password=args.password,
            bootstrap_secret=args.bootstrap_secret,
            audio_sec=args.audio_seconds,
            video_only_sec=args.video_only_seconds,
        ),
    )
    ing_res = await _run_in_fresh_chrome(
        chrome_bin,
        session,
        lambda p: _exercise_ui(
            p,
            url=ingress_url,
            username=args.username,
            password=args.password,
            bootstrap_secret="",
            audio_sec=args.audio_seconds,
            video_only_sec=args.video_only_seconds,
        ),
    )
    return lan_res, ing_res, None


async def run_browser_probe(args: argparse.Namespace) -> int:
    chrome_bin = Path(args.chrome_bin)
    if not chrome_bin.exists():
        print(json.dumps({"ok": False, "error": f"Chrome not found at {chrome_bin}"}))
        return 1
    rtsp_summary = None
    async with ClientSession() as session:
        rtsp_dec = (
            ContinuousRtspDecoder(args.parallel_rtsp_url, expect_audio=True, duration_sec=None)
            if args.parallel_rtsp_url
            else None
        )
        if rtsp_dec is not None:
            await rtsp_dec.start()
        runner, ingress_url = await start_mock_ingress_proxy(session, target_base=args.base_url)
        try:
            lan_res, ing_res, neg_res = await _execute_chrome_scenarios(
                args, chrome_bin, session, ingress_url
            )
        finally:
            await runner.cleanup()
            if rtsp_dec is not None:
                rtsp_summary = await rtsp_dec.stop_and_collect()
                rtsp_summary.pop("timeline", None)
    rtsp_ok = rtsp_summary is None or (
        rtsp_summary["frames"] > 0
        and rtsp_summary["non_empty"]
        and rtsp_summary["error_lines"] == 0
    )
    report: dict[str, Any] = {
        "ok": lan_res["ok"] and ing_res["ok"] and rtsp_ok,
        "lan": lan_res,
        "ingress": ing_res,
        "negative_ws_drop": neg_res,
        "parallel_rtsp": rtsp_summary,
    }
    if args.report_out:
        Path(args.report_out).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Real Chrome MSE/HLS LAN + Ingress browser probe")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--username", default="admin")
    parser.add_argument("--password", default="password123")
    parser.add_argument("--bootstrap-secret", default="")
    parser.add_argument("--audio-seconds", type=int, default=10)
    parser.add_argument("--video-only-seconds", type=int, default=5)
    parser.add_argument("--parallel-rtsp-url", default="")
    parser.add_argument("--negative-ws-drop", action="store_true")
    parser.add_argument(
        "--chrome-bin",
        default="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    )
    parser.add_argument("--report-out", default="")
    return asyncio.run(run_browser_probe(parser.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
