"""Tests for D2.4 onboarding routes, UI assets, AuthZ/CSRF, place filtering, and privacy."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import hashlib
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

from aiohttp import ClientSession, CookieJar
import pytest

from myhome_bridge.__main__ import BridgeApplication
from myhome_bridge.catalog import sanitize_id
from myhome_bridge.storage import BridgeStorage

from ._helpers import BridgeTestStack, async_build_bridge_stack
from ._operator_simulator import OperatorSimulator
from .test_d23_lifecycle_regressions import _wait_until
from .test_d23_operator_provider import _app_config, _setup_operator_places
from .test_d2_account_lifecycle import _StubProc, _start_stub_go2rtc_api


async def _api(
    session: ClientSession,
    base: str,
    method: str,
    path: str,
    *,
    json_body: dict[str, Any] | None = None,
    csrf: str | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any], str]:
    req_headers = dict(headers or {})
    if csrf:
        req_headers["X-Bridge-CSRF"] = csrf
    async with session.request(
        method, f"{base}{path}", json=json_body, headers=req_headers
    ) as resp:
        text = await resp.text()
        try:
            data = json.loads(text)
        except ValueError:
            data = {}
        return resp.status, data if isinstance(data, dict) else {}, text


@asynccontextmanager
async def _bridge_with_sim(
    tmp_path: Path, *, ingress: bool = False
) -> AsyncIterator[tuple[OperatorSimulator, BridgeApplication, str]]:
    runner, port = await _start_stub_go2rtc_api()
    sim = OperatorSimulator()
    _setup_operator_places(sim, place_id=101, cam_ids=("9001", "9002"))
    sim.state.place_data["102"] = {
        "screens": {"screens": [{"type": "PUBLIC_CAMERAS", "hidden": [{"id": "9003"}]}]},
        "accesscontrols": {
            "data": [
                {
                    "id": 10,
                    "name": "Door AC 102",
                    "entrances": [{"id": 20, "name": "Intercom 9001", "externalCameraId": "9001"}],
                }
            ]
        },
        "sections": {"sections": []},
        "cameras": {"data": []},
        "public_cameras": {"data": [{"id": "9003", "name": "Hidden Yard"}]},
    }
    sim.state.password_accounts["9990000001"]["places"] = [101, 102]
    sim.state.multi_contracts["9990000004"]["by_subscriber"]["SUB-M2"]["places"] = [101, 102]
    sim_url = await sim.start()
    cfg = _app_config(tmp_path, port)
    if ingress:
        cfg = type(cfg)(
            **{
                **cfg.__dict__,
                "ingress_enabled": True,
                "trusted_proxy_ip": "127.0.0.1",
            }
        )
    app = BridgeApplication(cfg, api_base_url=sim_url)
    with patch("asyncio.create_subprocess_exec", side_effect=lambda *a, **k: _StubProc()):
        await app.async_start()
        try:
            assert app.server is not None
            yield sim, app, f"http://127.0.0.1:{app.server.bound_port}"
        finally:
            await app.async_stop()
            await sim.stop()
            await runner.cleanup()


async def _setup_admin(
    session: ClientSession, base: str, app: BridgeApplication
) -> str:
    secret = (app.config.data_dir / "bootstrap.secret").read_text(encoding="utf-8").strip()
    st, data, _ = await _api(
        session,
        base,
        "POST",
        "/api/v1/setup",
        json_body={"bootstrap_secret": secret, "username": "admin", "password": "admin-pass-123"},
    )
    assert st == 200 and data["authenticated"] is True
    return str(data["csrf_token"])


def test_sanitize_id_rejects_dots_and_traversal() -> None:
    assert sanitize_id(".") is None
    assert sanitize_id("..") is None
    assert sanitize_id(" .. ") is None
    assert sanitize_id("../9001") is None
    assert sanitize_id("9001/stream") is None
    assert sanitize_id("cam_9001.main-1") == "cam_9001.main-1"
    assert sanitize_id(9001) == "9001"


@pytest.mark.asyncio
async def test_d1_without_operator_service_preserves_ui_and_reports_503(tmp_path: Path) -> None:
    stack: BridgeTestStack = await async_build_bridge_stack(
        tmp_path, "http://127.0.0.1:1984", admin_password="admin-pass-123"
    )
    await stack.streams.async_start()
    await stack.server.async_start()
    try:
        async with ClientSession(cookie_jar=CookieJar(unsafe=True)) as client:
            base = f"http://127.0.0.1:{stack.server.bound_port}"
            st, sess, _ = await _api(client, base, "GET", "/api/v1/auth/session")
            assert st == 200 and sess["operator_available"] is False

            async with client.get(f"{base}/onboarding.js") as js_resp:
                assert js_resp.status == 200
                assert "MyHomeOnboarding" in await js_resp.text()
                assert js_resp.headers.get("Cache-Control") == "no-store"

            st, login, _ = await _api(
                client,
                base,
                "POST",
                "/api/v1/auth/login",
                json_body={"username": "admin", "password": "admin-pass-123"},
            )
            assert st == 200
            csrf = str(login["csrf_token"])
            st, acc, _ = await _api(client, base, "GET", "/api/v1/account")
            assert st == 200 and acc["available"] is False and acc["account"]["connected"] is False

            for method, path, body in (
                ("POST", "/api/v1/onboarding/start", {"phone": "9990000001"}),
                ("POST", "/api/v1/onboarding/cancel", {}),
                ("DELETE", "/api/v1/account", None),
                ("POST", "/api/v1/catalog/sync", {}),
            ):
                code, err, _ = await _api(client, base, method, path, json_body=body, csrf=csrf)
                assert code == 503 and err["error"] == "operator_module_unavailable"
    finally:
        await stack.server.async_stop()
        await stack.streams.async_stop()
        await stack.session.close()


async def _assert_protected_routes(
    anon_cli: ClientSession, admin_cli: ClientSession, base: str, read_hdr: dict[str, str]
) -> None:
    protected: tuple[tuple[str, str, dict[str, Any] | None], ...] = (
        ("GET", "/api/v1/account", None),
        ("POST", "/api/v1/onboarding/start", {"phone": "9990000001"}),
        ("POST", "/api/v1/onboarding/contract", {"flow_id": "x", "contract_key": "0"}),
        ("POST", "/api/v1/onboarding/password", {"flow_id": "x", "password": "p"}),
        ("POST", "/api/v1/onboarding/sms", {"flow_id": "x", "code": "1"}),
        ("POST", "/api/v1/onboarding/cancel", {}),
        ("DELETE", "/api/v1/account", None),
        ("POST", "/api/v1/catalog/sync", {}),
    )
    for method, path, body in protected:
        c1, e1, _ = await _api(anon_cli, base, method, path, json_body=body)
        assert c1 == 401 and e1["error"] == "unauthorized"
        c2, e2, _ = await _api(
            anon_cli, base, method, path, json_body=body, headers=read_hdr
        )
        assert c2 == 403 and e2["error"] == "admin_required"
        if method != "GET":
            c3, e3, _ = await _api(admin_cli, base, method, path, json_body=body)
            assert c3 == 403 and e3["error"] == "csrf_invalid"


@pytest.mark.asyncio
async def test_onboarding_routes_authz_csrf_and_preauth_privacy(tmp_path: Path) -> None:
    async with _bridge_with_sim(tmp_path) as (_sim, app, base):
        async with ClientSession(cookie_jar=CookieJar(unsafe=True)) as admin_cli, ClientSession(
            cookie_jar=CookieJar(unsafe=True)
        ) as anon_cli:
            csrf = await _setup_admin(admin_cli, base, app)
            st, start, _ = await _api(
                admin_cli, base, "POST", "/api/v1/onboarding/start",
                json_body={"phone": "9990000001"}, csrf=csrf,
            )
            assert st == 200 and start["step"] == "password"
            st, done, _ = await _api(
                admin_cli, base, "POST", "/api/v1/onboarding/password",
                json_body={"flow_id": start["flow_id"], "password": "ntk-pass-1"}, csrf=csrf,
            )
            assert st == 200 and done["step"] == "done"
            for path in ("/api/v1/health", "/api/v1/auth/session"):
                code, payload, raw = await _api(anon_cli, base, "GET", path)
                assert code == 200 and "account" not in payload
                for pii in ("ACC-NTK-1", "SUB-NTK-1", "NTK Password User", "9001", "Addr 101"):
                    assert pii not in raw
            read_tok = "viewer-readonly-token"
            app.storage.state.read_tokens["viewer"] = hashlib.sha256(
                read_tok.encode("utf-8")
            ).hexdigest()
            await _assert_protected_routes(
                anon_cli, admin_cli, base, {"Authorization": f"Bearer {read_tok}"}
            )


async def _run_ntk_logout_and_reauth_check(
    client: ClientSession, base: str, app: BridgeApplication, csrf: str
) -> str:
    st, s1, _ = await _api(
        client, base, "POST", "/api/v1/onboarding/start",
        json_body={"phone": "9990000001"}, csrf=csrf,
    )
    assert st == 200 and s1["step"] == "password"
    st, bad, _ = await _api(
        client, base, "POST", "/api/v1/onboarding/password",
        json_body={"flow_id": s1["flow_id"], "password": "wrong-password"}, csrf=csrf,
    )
    assert st == 401 and bad["error"] == "invalid_password"
    st, ok1, _ = await _api(
        client, base, "POST", "/api/v1/onboarding/password",
        json_body={"flow_id": s1["flow_id"], "password": "ntk-pass-1"}, csrf=csrf,
    )
    assert st == 200 and ok1["step"] == "done" and ok1["account"]["brand_hint"] == "ntk"
    assert {p["place_id"] for p in ok1["places"]} == {"101", "102"}

    # Panel logout leaves operator connected; panel login resumes cleanly.
    st, _, _ = await _api(client, base, "POST", "/api/v1/auth/logout", csrf=csrf)
    assert st == 200 and app.storage.state.account is not None
    st, login2, _ = await _api(
        client, base, "POST", "/api/v1/auth/login",
        json_body={"username": "admin", "password": "admin-pass-123"},
    )
    csrf = str(login2["csrf_token"])
    st, acc, _ = await _api(client, base, "GET", "/api/v1/account")
    assert st == 200 and acc["account"]["connected"] is True

    # Wrong-account reauth attempt stays rejected (409) without altering current account.
    st, s_bad, _ = await _api(
        client, base, "POST", "/api/v1/onboarding/start",
        json_body={"mode": "reauth", "phone": "1000001"}, csrf=csrf,
    )
    assert st == 200
    st, err_wa, _ = await _api(
        client, base, "POST", "/api/v1/onboarding/password",
        json_body={"flow_id": s_bad["flow_id"], "password": "ntk-contract-pass"}, csrf=csrf,
    )
    assert st == 409 and err_wa["error"] == "wrong_account"
    assert app.storage.state.account.account_id == "ACC-NTK-1"
    return csrf


async def _verify_places_and_frigate(
    client: ClientSession, base: str, csrf: str
) -> tuple[str, str]:
    st, all_cams, raw_all = await _api(client, base, "GET", "/api/v1/cameras")
    assert st == 200
    ids = [c["camera_id"] for c in all_cams["cameras"]]
    assert ids == ["9001", "9002"] and "9003" not in ids
    st, p102, _ = await _api(client, base, "GET", "/api/v1/cameras?place_id=102")
    assert st == 200 and [c["camera_id"] for c in p102["cameras"]] == ["9001"]
    assert p102["cameras"][0]["name"] == "Intercom 9001"
    st, _, _ = await _api(client, base, "POST", "/api/v1/cameras/9001/publish", csrf=csrf)
    assert st == 200
    st, fg, raw_fg = await _api(
        client, base, "GET",
        "/api/v1/nvr/frigate-config?include_credentials=1&rtsp_host=192.168.1.50",
    )
    assert st == 200 and "9001" in fg["yaml"] and "9002" not in fg["yaml"]
    return raw_all, raw_fg


async def _run_erth_places_and_frigate(
    client: ClientSession, base: str, app: BridgeApplication, csrf: str
) -> tuple[str, str]:
    st, _, _ = await _api(client, base, "DELETE", "/api/v1/account", csrf=csrf)
    assert st == 200 and app.storage.state.account is None
    st, cams_empty, _ = await _api(client, base, "GET", "/api/v1/cameras")
    assert st == 200 and cams_empty["cameras"] == []
    st, tok_bad, _ = await _api(
        client, base, "POST", "/api/v1/onboarding/start",
        json_body={"access_token": "tok\r\ninject"}, csrf=csrf,
    )
    assert st == 400 and tok_bad["error"] == "invalid_token"
    st, s2, _ = await _api(
        client, base, "POST", "/api/v1/onboarding/start",
        json_body={"phone": "9990000004"}, csrf=csrf,
    )
    assert st == 200 and s2["step"] == "contract" and len(s2["contracts"]) == 2
    erth_key = next(c["key"] for c in s2["contracts"] if c["brand_hint"] == "erth")
    st, bad_c, _ = await _api(
        client, base, "POST", "/api/v1/onboarding/contract",
        json_body={"flow_id": s2["flow_id"], "contract_key": "999"}, csrf=csrf,
    )
    assert st == 400 and bad_c["error"] == "invalid_contract"
    st, s2_sms, _ = await _api(
        client, base, "POST", "/api/v1/onboarding/contract",
        json_body={"flow_id": s2["flow_id"], "contract_key": erth_key}, csrf=csrf,
    )
    assert st == 200 and s2_sms["step"] == "sms"
    st, bad_sms, _ = await _api(
        client, base, "POST", "/api/v1/onboarding/sms",
        json_body={"flow_id": s2["flow_id"], "code": "0000"}, csrf=csrf,
    )
    assert st == 401 and bad_sms["error"] == "invalid_code"
    st, ok2, _ = await _api(
        client, base, "POST", "/api/v1/onboarding/sms",
        json_body={"flow_id": s2["flow_id"], "code": "2222"}, csrf=csrf,
    )
    assert st == 200 and ok2["step"] == "done" and ok2["account"]["brand_hint"] == "erth"
    return await _verify_places_and_frigate(client, base, csrf)


@pytest.mark.asyncio
async def test_e2e_ntk_erth_onboarding_places_logout_isolation_and_no_leak(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async with _bridge_with_sim(tmp_path) as (_sim, app, base):
        async with ClientSession(cookie_jar=CookieJar(unsafe=True)) as client:
            csrf = await _setup_admin(client, base, app)
            csrf = await _run_ntk_logout_and_reauth_check(client, base, app, csrf)
            raw_all, raw_fg = await _run_erth_places_and_frigate(client, base, app, csrf)
            assert app.storage.state.account is not None
            secrets = (
                app.storage.state.account.access_token,
                app.storage.state.account.refresh_token or "",
                "ntk-pass-1",
                "wrong-password",
                "forpost.local",
            )
            for sec in secrets:
                if sec:
                    assert sec not in raw_all and sec not in raw_fg and sec not in caplog.text


@pytest.mark.asyncio
async def test_ingress_routes_and_d1_migration_rollback_compatibility(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    d1_storage = BridgeStorage(data_dir)
    await d1_storage.async_load_or_init()
    await d1_storage.async_set_published("cam_door_audio", True)
    raw = json.loads((data_dir / "state.json").read_text(encoding="utf-8"))
    raw.pop("account", None)
    (data_dir / "state.json").write_text(json.dumps(raw), encoding="utf-8")

    async with _bridge_with_sim(tmp_path, ingress=True) as (sim, app, base):
        assert app.storage.state.account is None
        assert sim.state.video_requests == []
        async with ClientSession() as ingress_cli:
            hdrs = {
                "X-Ingress-Path": "/api/hassio_ingress/testprefix",
                "X-Remote-User-Id": "ha-user",
                "X-Remote-User-Name": "HA Admin",
            }
            st, sess, _ = await _api(ingress_cli, base, "GET", "/api/v1/auth/session", headers=hdrs)
            assert st == 200 and sess["via_ingress"] is True
            assert sess["ingress_prefix"] == "/api/hassio_ingress/testprefix"
            csrf = str(sess["csrf_token"])
            st, s1, _ = await _api(
                ingress_cli, base, "POST", "/api/v1/onboarding/start",
                json_body={"phone": "9990000001"}, csrf=csrf, headers=hdrs,
            )
            assert st == 200 and s1["step"] == "password"
            st, ok, _ = await _api(
                ingress_cli, base, "POST", "/api/v1/onboarding/password",
                json_body={"flow_id": s1["flow_id"], "password": "ntk-pass-1"},
                csrf=csrf, headers=hdrs,
            )
            assert st == 200 and ok["step"] == "done"
            assert "cam_door_audio" not in app.storage.state.published_cameras
            await _wait_until(lambda: app.streams is not None and bool(app.streams.list_cameras()))


@pytest.mark.asyncio
async def test_onboarding_start_rejects_non_string_mode_with_400(tmp_path: Path) -> None:
    """Regression for C24-03: non-string mode must return 400 invalid_mode instead of 500."""
    async with _bridge_with_sim(tmp_path) as (_sim, app, base):
        async with ClientSession(cookie_jar=CookieJar(unsafe=True)) as cli:
            csrf = await _setup_admin(cli, base, app)
            for bad_mode in ([], {}, 123, True, None, "unknown"):
                st, payload, _ = await _api(
                    cli,
                    base,
                    "POST",
                    "/api/v1/onboarding/start",
                    json_body={"mode": bad_mode, "phone": "9990000001"},
                    csrf=csrf,
                )
                assert st == 400 and payload == {"error": "invalid_mode"}
                assert app.storage.state.account is None
            st_ok, ok_payload, _ = await _api(
                cli,
                base,
                "POST",
                "/api/v1/onboarding/start",
                json_body={"phone": "9990000001"},
                csrf=csrf,
            )
            assert st_ok == 200
            assert ok_payload["mode"] == "connect" and ok_payload["step"] == "password"
