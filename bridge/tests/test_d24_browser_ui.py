"""Real headless browser UI regressions for C24-01 / HA-D24-01 and C24-02."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import json
from pathlib import Path
import shutil
import tempfile
from typing import TYPE_CHECKING, Any

from aiohttp import ClientSession, web
import myhome_bridge
import pytest

from ._helpers import load_script_module
from .test_d24_routes_and_ui import _bridge_with_sim

if TYPE_CHECKING:
    from cdp_client import CdpPage, free_port, launch_chrome, wait_for_cdp
    from ingress_proxy import start_mock_ingress_proxy
else:
    _cdp = load_script_module("bridge_cdp_client", "cdp_client.py")
    CdpPage = _cdp.CdpPage
    free_port = _cdp.free_port
    launch_chrome = _cdp.launch_chrome
    wait_for_cdp = _cdp.wait_for_cdp
    _ingress = load_script_module("bridge_ingress_proxy", "ingress_proxy.py")
    start_mock_ingress_proxy = _ingress.start_mock_ingress_proxy

_UI_DIR = Path(myhome_bridge.__file__).resolve().parent / "ui"


def _find_chrome() -> Path | None:
    bins = ("google-chrome", "chromium", "chromium-browser")
    candidates = [
        Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        *(Path(p) for n in bins if (p := shutil.which(n))),
    ]
    return next((p for p in candidates if p.exists()), None)


async def _wait_js(page: CdpPage, expr: str, timeout: float = 10.0) -> Any:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        val = await page.eval_js(expr)
        if val:
            return val
        await asyncio.sleep(0.12)
    raise AssertionError(f"Timed out waiting for JS: {expr}")


async def _hit_test(page: CdpPage, selector: str) -> dict[str, Any]:
    res = await page.eval_js(
        f"""
        const el = document.querySelector({json.dumps(selector)});
        if (!el) return null;
        el.scrollIntoView({{block: 'center', behavior: 'instant'}});
        const r = el.getBoundingClientRect();
        const st = getComputedStyle(el);
        const cx = r.left + r.width / 2;
        const cy = r.top + r.height / 2;
        const hit = document.elementFromPoint(cx, cy);
        const lbl = el.closest('label');
        const vis = typeof el.checkVisibility === 'function' ? el.checkVisibility() : true;
        return {{
          x: cx, y: cy, w: r.width, h: r.height,
          display: st.display, visibility: st.visibility,
          disabled: Boolean(el.disabled), visible: vis,
          hitOk: Boolean(hit && (hit === el || el.contains(hit) || (lbl && lbl.contains(hit)))),
        }};
        """
    )
    assert isinstance(res, dict) and res["w"] > 0 and res["h"] > 0, (
        f"Not visible: {selector} -> {res}"
    )
    assert res["display"] != "none" and res["visibility"] != "hidden" and res["visible"]
    assert not res["disabled"] and res["hitOk"], (
        f"Not interactive/hit-testable: {selector} -> {res}"
    )
    return res


async def _click(page: CdpPage, selector: str) -> None:
    pt = await _hit_test(page, selector)
    for ev_type in ("mousePressed", "mouseReleased"):
        await page.call(
            "Input.dispatchMouseEvent",
            {"type": ev_type, "x": pt["x"], "y": pt["y"], "button": "left", "clickCount": 1},
        )


async def _press_key(
    page: CdpPage, key: str, code: str, vk: int, *, text: str | None = None
) -> None:
    down: dict[str, Any] = {
        "type": "keyDown",
        "key": key,
        "code": code,
        "windowsVirtualKeyCode": vk,
    }
    if text is not None:
        down["text"] = text
    await page.call("Input.dispatchKeyEvent", down)
    await page.call(
        "Input.dispatchKeyEvent",
        {"type": "keyUp", "key": key, "code": code, "windowsVirtualKeyCode": vk},
    )


async def _replace_and_type(page: CdpPage, selector: str, text: str) -> None:
    await _click(page, selector)
    cur_len = int(
        await page.eval_js(
            f"return document.querySelector({json.dumps(selector)}).value.length;"
        )
    )
    for _ in range(cur_len):
        await _press_key(page, "Backspace", "Backspace", 8)
    await page.call("Input.insertText", {"text": text})


async def _check_step_visibility_and_tab(
    page: CdpPage, form_sel: str, input_sel: str, hidden_forms: tuple[str, ...]
) -> None:
    await _hit_test(page, form_sel)
    await _hit_test(page, input_sel)
    for hid in hidden_forms:
        disp = await page.eval_js(
            f"return getComputedStyle(document.querySelector({json.dumps(hid)})).display;"
        )
        assert disp == "none", f"Unexpected visible form {hid}: {disp}"
    for _ in range(4):
        await _press_key(page, "Tab", "Tab", 9)
        in_hidden = await page.eval_js(
            f"""
            const active = document.activeElement;
            const hiddenSels = {json.dumps(list(hidden_forms))};
            return hiddenSels.some(s => active && document.querySelector(s).contains(active));
            """
        )
        assert not in_hidden, f"Tab reached hidden form from {form_sel}"


@asynccontextmanager
async def _open_chrome_page(
    url: str, width: int = 1280, height: int = 900
) -> AsyncIterator[CdpPage]:
    chrome = _find_chrome()
    if chrome is None:
        pytest.skip("Chrome/Chromium binary not available")
    assert chrome is not None
    cdp_port = free_port()
    with tempfile.TemporaryDirectory(prefix="d24-ui-test-", ignore_cleanup_errors=True) as prof:
        proc = launch_chrome(chrome, cdp_port, prof)
        try:
            async with ClientSession() as session:
                ws_url = await wait_for_cdp(session, cdp_port)
                async with session.ws_connect(ws_url, max_msg_size=8 * 1024 * 1024) as ws:
                    page = CdpPage(ws)
                    await page.call("Page.enable")
                    await page.call("Runtime.enable")
                    await page.call(
                        "Emulation.setDeviceMetricsOverride",
                        {
                            "width": width,
                            "height": height,
                            "deviceScaleFactor": 1,
                            "mobile": width < 600,
                        },
                    )
                    await page.call("Page.navigate", {"url": url})
                    yield page
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)


async def _exercise_ntk_lan(page: CdpPage, secret: str) -> None:
    await _wait_js(
        page, "return !document.getElementById('setup-panel').classList.contains('hidden');"
    )
    await _replace_and_type(page, "#setup-secret", secret)
    await _replace_and_type(page, "#setup-user", "admin")
    await _replace_and_type(page, "#setup-pass", "admin-pass-123")
    await _press_key(page, "Enter", "Enter", 13, text="\r")
    await _wait_js(
        page, "return !document.getElementById('dashboard-panel').classList.contains('hidden');"
    )

    await _replace_and_type(page, "#op-phone", "9990000001")
    await _click(page, "#op-start-btn")
    await _wait_js(
        page,
        "return !document.getElementById('op-password-form').classList.contains('hidden');",
    )
    assert await page.eval_js("return document.activeElement.id;") == "op-password"
    await _check_step_visibility_and_tab(
        page,
        "#op-password-form",
        "#op-password",
        ("#op-contract-form", "#op-sms-form", "#op-step-start"),
    )

    await _click(page, "#op-back-btn")
    await _wait_js(
        page, "return !document.getElementById('op-step-start').classList.contains('hidden');"
    )
    assert await page.eval_js("return document.getElementById('op-phone').value;") == "9990000001"
    await _click(page, "#op-start-btn")
    await _wait_js(
        page,
        "return !document.getElementById('op-password-form').classList.contains('hidden');",
    )

    await _replace_and_type(page, "#op-password", "wrong-pass")
    await _press_key(page, "Enter", "Enter", 13, text="\r")
    await _wait_js(
        page, "return !document.getElementById('op-error').classList.contains('hidden');"
    )
    assert await page.eval_js("return document.activeElement.id;") == "op-password"
    await _replace_and_type(page, "#op-password", "ntk-pass-1")
    await _press_key(page, "Enter", "Enter", 13, text="\r")
    await _wait_js(page, "return document.querySelectorAll('.camera-card').length === 2;")
    cards_text = await page.eval_js("return document.getElementById('cameras-list').textContent;")
    assert "Смотреть live" not in cards_text
    assert "idle" not in cards_text and "ready" not in cards_text


async def _exercise_erth_contract(page: CdpPage, ingress_url: str) -> None:
    await _click(page, "#op-disconnect-btn")
    await _wait_js(page, "return document.getElementById('confirm-dialog').open === true;")
    await _click(page, "#confirm-ok-btn")
    await _wait_js(
        page, "return !document.getElementById('op-wizard-box').classList.contains('hidden');"
    )
    await page.call(
        "Emulation.setDeviceMetricsOverride",
        {"width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": True},
    )
    await page.call("Page.navigate", {"url": ingress_url})
    await _wait_js(
        page, "return !document.getElementById('op-step-start').classList.contains('hidden');"
    )
    assert await page.eval_js("return document.documentElement.scrollWidth <= window.innerWidth;")
    await _replace_and_type(page, "#op-phone", "9990000004")
    await _click(page, "#op-start-btn")
    await _wait_js(
        page,
        "return !document.getElementById('op-contract-form').classList.contains('hidden');",
    )
    await _check_step_visibility_and_tab(
        page,
        "#op-contract-form",
        "#op-contract-submit",
        ("#op-password-form", "#op-sms-form", "#op-step-start"),
    )
    erth_idx = await page.eval_js(
        "return [...document.querySelectorAll('.contract-option')]"
        ".findIndex(l => l.textContent.includes('Дом.ру'));"
    )
    await _click(page, f"#op-contract-{erth_idx}")
    await _click(page, "#op-contract-submit")


async def _exercise_erth_sms(page: CdpPage) -> None:
    await _wait_js(
        page, "return !document.getElementById('op-sms-form').classList.contains('hidden');"
    )
    assert await page.eval_js("return document.activeElement.id;") == "op-sms"
    await _check_step_visibility_and_tab(
        page,
        "#op-sms-form",
        "#op-sms",
        ("#op-password-form", "#op-contract-form", "#op-step-start"),
    )
    await _replace_and_type(page, "#op-sms", "0000")
    await _press_key(page, "Enter", "Enter", 13, text="\r")
    await _wait_js(
        page, "return !document.getElementById('op-error').classList.contains('hidden');"
    )
    assert await page.eval_js("return document.activeElement.id;") == "op-sms"
    await _replace_and_type(page, "#op-sms", "2222")
    await _press_key(page, "Enter", "Enter", 13, text="\r")
    await _wait_js(
        page,
        "return !document.getElementById('op-connected-box').classList.contains('hidden');",
    )
    assert await page.eval_js("return document.documentElement.scrollWidth <= window.innerWidth;")


@pytest.mark.asyncio
async def test_real_browser_onboarding_visibility_and_flows(tmp_path: Path) -> None:
    """Regression for C24-01 / HA-D24-01 via real CDP pointer/keyboard interactions."""
    if _find_chrome() is None:
        pytest.skip("Chrome/Chromium binary not available")
    async with _bridge_with_sim(tmp_path, ingress=True) as (_sim, app, base):
        secret = (app.config.data_dir / "bootstrap.secret").read_text(encoding="utf-8").strip()
        async with ClientSession() as session:
            runner, ingress_url = await start_mock_ingress_proxy(session, target_base=base)
            try:
                async with _open_chrome_page(f"{base}/") as page:
                    await _exercise_ntk_lan(page, secret)
                    await _click(page, "#op-reauth-btn")
                    await _wait_js(
                        page,
                        "return !document.getElementById('op-step-start')"
                        ".classList.contains('hidden');",
                    )
                    await _replace_and_type(page, "#op-phone", "9990000001")
                    await _click(page, "#op-start-btn")
                    await _wait_js(
                        page,
                        "return !document.getElementById('op-password-form')"
                        ".classList.contains('hidden');",
                    )
                    await _click(page, "#op-cancel-btn")
                    await _wait_js(
                        page,
                        "return !document.getElementById('op-connected-box')"
                        ".classList.contains('hidden');",
                    )
                    await _exercise_erth_contract(page, ingress_url)
                    await _exercise_erth_sms(page)
            finally:
                await runner.cleanup()


_RACE_SHIM = """<script>
window.MediaSource = undefined;
HTMLMediaElement.prototype.play = () => Promise.resolve();
HTMLMediaElement.prototype.pause = () => {};
HTMLMediaElement.prototype.load = () => {};
window.__pending = {}; window.__releases = [];
window.fetch = async (url, opts = {}) => {
  const mk = (d) => ({ ok: true, status: 200, json: async () => d });
  if (url.includes('/auth/session')) {
    return mk({
      authenticated: true, username: 'admin', setup_required: false,
      operator_available: true, csrf_token: 'c1',
    });
  }
  if (url.includes('/account')) {
    return mk({
      available: true,
      account: {
        connected: true, auth_status: 'ok', brand_hint: 'ntk', name: 'N', account_id: 'A1',
      },
    });
  }
  if (url.endsWith('/cameras')) {
    return mk({
      cameras: [
        {
          camera_id: 'camA', name: 'Cam A', has_audio: true,
          status: 'idle', published: true, places: [],
        },
        {
          camera_id: 'camB', name: 'Cam B', has_audio: false,
          status: 'idle', published: false, places: [],
        },
        {
          camera_id: 'camC', name: 'Cam C', has_audio: null,
          status: 'idle', published: false, places: [],
        },
      ],
      places: [],
      sync: {},
    });
  }
  if (opts.method === 'POST' && url.includes('/preview')) {
    const camId = url.split('/cameras/')[1].split('/')[0];
    const hasAudio = camId === 'camA' ? true : (camId === 'camB' ? false : null);
    return new Promise((resolve) => {
      window.__pending[camId] = () => resolve(mk({
        camera_id: camId,
        preview_id: 'p_' + camId,
        has_audio: hasAudio,
        ws_path: './api/v1/cameras/' + camId + '/live/ws?preview_id=p_' + camId,
        mp4_path: './api/v1/cameras/' + camId + '/live.mp4?preview_id=p_' + camId,
      }));
    });
  }
  if (opts.method === 'DELETE' && url.includes('/preview')) {
    window.__releases.push(url);
    return mk({ released: true });
  }
  return mk({});
};
</script>"""


def _build_race_html() -> str:
    raw = (_UI_DIR / "index.html").read_text(encoding="utf-8")
    return raw.replace(
        '<script src="./onboarding.js" defer></script>',
        f'{_RACE_SHIM}<script src="./onboarding.js" defer></script>',
    )


async def _verify_reverse_order_race(page: CdpPage) -> None:
    await _wait_js(page, "return document.querySelectorAll('.camera-card').length === 3;")
    await _click(page, ".camera-card:nth-child(1) button")
    await _wait_js(page, "return Boolean(window.__pending.camA);")
    await _click(page, ".camera-card:nth-child(2) button")
    await _wait_js(page, "return Boolean(window.__pending.camB);")
    await page.eval_js("window.__pending.camB();")
    await _wait_js(
        page, "return window.__myhomePreview.getState().activeCameraId === 'camB';"
    )
    await page.eval_js("window.__pending.camA();")
    await _wait_js(
        page, "return window.__releases.some(u => u.includes('preview_id=p_camA'));"
    )
    st_after = await page.eval_js("return window.__myhomePreview.getState();")
    assert st_after["activeCameraId"] == "camB" and st_after["activePreviewId"] == "p_camB"
    assert st_after["muted"] is True
    assert await page.eval_js(
        "return document.getElementById('unmute-btn').classList.contains('hidden');"
    )
    assert await page.eval_js(
        "return document.getElementById('preview-badge').textContent;"
    ) == "Источник не передаёт звук (только видео)"
    title = await page.eval_js("return document.getElementById('preview-title').textContent;")
    assert "Cam B" in title
    await _click(page, "#close-preview-btn")
    await _wait_js(
        page, "return window.__releases.some(u => u.includes('preview_id=p_camB'));"
    )


async def _verify_cancel_during_inflight(page: CdpPage) -> None:
    await page.eval_js("window.__pending = {}; window.__releases = [];")
    await _click(page, ".camera-card:nth-child(1) button")
    await _wait_js(page, "return Boolean(window.__pending.camA);")
    await _click(page, "#close-preview-btn")
    await page.eval_js("window.__pending.camA();")
    await _wait_js(
        page, "return window.__releases.some(u => u.includes('preview_id=p_camA'));"
    )
    final_st = await page.eval_js("return window.__myhomePreview.getState();")
    assert final_st["activeCameraId"] is None and final_st["activePreviewId"] is None
    assert final_st["muted"] is True
    assert await page.eval_js(
        "return document.getElementById('preview-panel').classList.contains('hidden');"
    )


async def _read_audio_ui(page: CdpPage) -> dict[str, Any]:
    return await page.eval_js(
        "return (function() {"
        "  var btn = document.getElementById('unmute-btn');"
        "  var badge = document.getElementById('preview-badge');"
        "  var video = document.getElementById('live-video');"
        "  return {"
        "    buttonText: btn ? btn.textContent : '',"
        "    ariaPressed: btn ? btn.getAttribute('aria-pressed') : null,"
        "    hidden: btn ? btn.classList.contains('hidden') : true,"
        "    badgeText: badge ? badge.textContent : '',"
        "    muted: video ? Boolean(video.muted) : true"
        "  };"
        "})();"
    )


async def _verify_audio_toggle_labels(page: CdpPage) -> None:
    await page.eval_js("window.__pending = {}; window.__releases = [];")
    await _click(page, ".camera-card:nth-child(3) button")
    await _wait_js(page, "return Boolean(window.__pending.camC);")
    await page.eval_js("window.__pending.camC();")
    await _wait_js(
        page, "return window.__myhomePreview.getState().activeCameraId === 'camC';"
    )
    unknown = await _read_audio_ui(page)
    assert unknown["hidden"] is True and unknown["muted"] is True
    assert unknown["badgeText"] == "Определяем наличие звука в потоке…"
    await _click(page, ".camera-card:nth-child(1) button")
    await _wait_js(page, "return Boolean(window.__pending.camA);")
    await page.eval_js("window.__pending.camA();")
    await _wait_js(
        page,
        "return window.__myhomePreview.getState().activeCameraId === 'camA'"
        " && !document.getElementById('unmute-btn').classList.contains('hidden');",
    )
    muted_before = await _read_audio_ui(page)
    assert muted_before == {
        "buttonText": "Включить звук", "ariaPressed": "false", "hidden": False,
        "badgeText": "Звук: MP3 → AAC (выключен)", "muted": True,
    }
    await _click(page, "#unmute-btn")
    await _wait_js(page, "return !document.getElementById('live-video').muted;")
    assert await _read_audio_ui(page) == {
        "buttonText": "Выключить звук", "ariaPressed": "true", "hidden": False,
        "badgeText": "Звук: MP3 → AAC (включён)", "muted": False,
    }
    await _click(page, "#unmute-btn")
    await _wait_js(page, "return document.getElementById('live-video').muted;")
    assert await _read_audio_ui(page) == muted_before
    await _click(page, "#close-preview-btn")
    await _wait_js(
        page, "return window.__releases.some(u => u.includes('preview_id=p_camA'));"
    )


@pytest.mark.asyncio
async def test_real_browser_preview_race_and_cancel() -> None:
    """Regression for C24-02 and QA24-03: race, cancel, and audio badge sync."""
    if _find_chrome() is None:
        pytest.skip("Chrome/Chromium binary not available")
    http_app = web.Application()
    for asset in ("styles.css", "player.js", "controls.js", "onboarding.js", "app.js"):
        async def _serve_asset(
            _req: web.Request, name: str = asset
        ) -> web.StreamResponse:
            return web.FileResponse(_UI_DIR / name)

        http_app.router.add_get(f"/{asset}", _serve_asset)

    async def _serve_index(_req: web.Request) -> web.Response:
        return web.Response(text=_build_race_html(), content_type="text/html")

    http_app.router.add_get("/", _serve_index)
    runner = web.AppRunner(http_app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    try:
        async with _open_chrome_page(f"http://127.0.0.1:{site.port}/") as page:
            await _verify_reverse_order_race(page)
            await _verify_cancel_during_inflight(page)
            await _verify_audio_toggle_labels(page)
    finally:
        await runner.cleanup()
