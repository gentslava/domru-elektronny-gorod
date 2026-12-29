"""Tests for Milestone 3 Slice B1: intercom controls, snapshots, codes, balances, DND, snippets."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
import hashlib
import json
import logging
from pathlib import Path
from typing import Any
from unittest.mock import patch

from aiohttp import ClientSession, web
from myhome_core import CoreHTTP, OperatorResponseError, ServicePipeBlockError, UserAgent
import pytest

from myhome_bridge.auth import AuthContext, BridgeAuth
from myhome_bridge.catalog import CatalogLock, PlaceCameraMembership, PlaceInfo
from myhome_bridge.config import BridgeConfig
from myhome_bridge.frigate import (
    FrigateCameraEntry,
    render_frigate_yaml,
    render_generic_rtsp_entries,
    render_scrypted_snippet,
)
from myhome_bridge.intercom_routes import IntercomRouteHandler
from myhome_bridge.intercom_service import (
    SNAPSHOT_MAX_BYTES,
    IntercomService,
    IntercomServiceError,
)
from myhome_bridge.storage import AdminAccount, ApiTokenRecord, BridgeStorage, OperatorAccount
from myhome_bridge.streams import CameraDescriptor, CameraRuntimeState

from ._helpers import start_tcp_app

VALID_JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32 + b"\xff\xd9"
FALLBACK_JPEG = b"\xff\xd8\xff\xe1" + b"\x11" * 24 + b"\xff\xd9"
SECRET_TOKEN = "super-secret-bearer-token-value"
SECRET_CODE = "948271#"
_READ = {"Authorization": "Bearer tok-read"}
_CTRL = {"Authorization": "Bearer tok-ctrl"}


def _make_account() -> OperatorAccount:
    ua = {
        "phone_manufacturer": "Google",
        "phone_model": "Pixel 8",
        "android_ver": "14",
        "app_version": {"name": "9.13.0", "code": "91300"},
        "account_id": "ACC-1",
        "operator_id": "1",
        "uuid": "11111111-1111-1111-1111-111111111111",
        "place_id": "101",
    }
    return OperatorAccount("ACC-1", "SUB-1", "Alice", "1", "ntk", SECRET_TOKEN, "ref", ua)


class _FakeHttp:
    def __init__(self) -> None:
        self.user_agent = type("UA", (), {"place_id": "101"})()


class _FakeEventBus:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def emit(self, event_type: str, data: dict[str, Any]) -> None:
        self.events.append((event_type, data))


class _FakeCatalog:
    def __init__(self) -> None:
        self.places = [PlaceInfo("101", "Main St 1", "1"), PlaceInfo("202", "Oak Ave 2", "23")]
        self.locks = [
            CatalogLock(
                "101_10_20", "101", "Main St 1", "1", "10", "20", "Front", "AC1", True, "cam_door"
            ),
            CatalogLock("101_11_21", "101", "Main St 1", "1", "11", "21", "Gate", "AC2", False),
            CatalogLock(
                "101_12_22", "101", "Main St 1", "1", "12", "22", "Hid", "AC3", True, hidden=True
            ),
        ]
        self.memberships = {
            "cam_door": PlaceCameraMembership(
                "cam_door", "101", "Main St 1", "1", "intercom", "Door Cam", "10", "20"
            ),
            "cam_yard": PlaceCameraMembership(
                "cam_yard", "101", "Main St 1", "1", "public", "Yard Cam"
            ),
        }

    def list_places(self) -> list[PlaceInfo]:
        return list(self.places)

    def list_locks(self) -> list[CatalogLock]:
        return [lk for lk in self.locks if not lk.hidden]

    def get_lock(self, lock_id: str) -> CatalogLock | None:
        return next((lk for lk in self.locks if lk.lock_id == lock_id), None)

    def camera_membership(self, camera_id: str) -> PlaceCameraMembership | None:
        return self.memberships.get(camera_id)

    def has_camera(self, camera_id: str) -> bool:
        return camera_id in self.memberships


@dataclass
class _FakeOperatorClient:
    http: _FakeHttp = field(default_factory=_FakeHttp)
    open_calls: list[tuple[str, str, str | None]] = field(default_factory=list)
    open_error: Exception | None = None
    cam_snap_result: Any = VALID_JPEG
    cam_snap_calls: list[tuple[str, int | None, int | None]] = field(default_factory=list)
    intercom_snap_result: Any = FALLBACK_JPEG
    intercom_snap_calls: list[tuple[str, str, str | None, int, int]] = field(default_factory=list)
    balances: dict[str, Any] = field(default_factory=dict)
    dnd_by_place: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    dnd_posts: list[tuple[str, list[dict[str, Any]]]] = field(default_factory=list)
    dnd_post_ok: bool = True
    dnd_delay_sec: float = 0.0

    async def open_lock(self, place_id: str, ac_id: str, entrance_id: str | None) -> None:
        self.open_calls.append((place_id, ac_id, entrance_id))
        if self.open_error is not None:
            raise self.open_error

    async def query_camera_snapshot(
        self, camera_id: str, width: int | None, height: int | None
    ) -> bytes:
        self.cam_snap_calls.append((camera_id, width, height))
        if isinstance(self.cam_snap_result, Exception):
            raise self.cam_snap_result
        return self.cam_snap_result

    async def query_intercom_snapshot(
        self, place_id: str, ac_id: str, entrance_id: str | None = None,
        *, width: int = 320, height: int = 180,
    ) -> bytes:
        self.intercom_snap_calls.append((place_id, ac_id, entrance_id, width, height))
        if isinstance(self.intercom_snap_result, Exception):
            raise self.intercom_snap_result
        return self.intercom_snap_result

    async def query_balance(self, place_id: str) -> dict[str, Any]:
        return self.balances[place_id]

    async def query_dnd_settings(self, place_id: str) -> list[dict[str, Any]]:
        if self.dnd_delay_sec:
            await asyncio.sleep(self.dnd_delay_sec)
        return [dict(item) for item in self.dnd_by_place[place_id]]

    async def post_dnd_settings(self, place_id: str, items: list[dict[str, Any]]) -> bool:
        if self.dnd_delay_sec:
            await asyncio.sleep(self.dnd_delay_sec)
        self.dnd_posts.append((place_id, [dict(item) for item in items]))
        if not self.dnd_post_ok:
            return False
        self.dnd_by_place[place_id] = [dict(item) for item in items]
        return True


class _FakeStreams:
    def __init__(self) -> None:
        self._cams = [
            CameraDescriptor("cam_door", "Front\r\nDoor", True),
            CameraDescriptor("cam_yard", "Yard Cam", False),
        ]
        self._states = {
            "cam_door": CameraRuntimeState("cam_door", "mhb_door", published=True, has_audio=True),
            "cam_yard": CameraRuntimeState("cam_yard", "mhb_yard", has_audio=False),
        }

    def list_cameras(self) -> list[CameraDescriptor]:
        return list(self._cams)

    def get_state(self, camera_id: str) -> CameraRuntimeState:
        return self._states[camera_id]

    def rtsp_url(
        self, camera_id: str, *, rtsp_host: str | None, rtsp_port: int | None,
        include_credentials: bool,
    ) -> str | None:
        if not rtsp_host or rtsp_port is None:
            return None
        creds = "nvr_user:nvr_pass@" if include_credentials else ""
        return f"rtsp://{creds}{rtsp_host}:{rtsp_port}/{self._states[camera_id].stream_name}"


def _build_guards(auth: BridgeAuth) -> tuple[Callable[..., AuthContext], ...]:
    def _deny(status_cls: type[web.HTTPException], code: str) -> None:
        raise status_cls(text=json.dumps({"error": code}), content_type="application/json")

    def _require_access(request: web.Request, *, check_csrf: bool = False) -> AuthContext:
        ctx = auth.authenticate_request(request)
        if not ctx.authenticated:
            _deny(web.HTTPUnauthorized, "unauthorized")
        if check_csrf and ctx.csrf_token is not None and not auth.verify_csrf(request, ctx):
            _deny(web.HTTPForbidden, "csrf_invalid")
        return ctx

    def _require_control(request: web.Request, *, check_csrf: bool = False) -> AuthContext:
        ctx = _require_access(request)
        if ctx.role not in {"admin", "control"}:
            _deny(web.HTTPForbidden, "control_required")
        if check_csrf and ctx.csrf_token is not None and not auth.verify_csrf(request, ctx):
            _deny(web.HTTPForbidden, "csrf_invalid")
        return ctx

    return _require_access, _require_control


async def _read_json_dict(request: web.Request) -> dict[str, Any]:
    body = await request.json()
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(
            text=json.dumps({"error": "json_object_required"}), content_type="application/json"
        )
    return body


async def _make_env(tmp_path: Path, client: _FakeOperatorClient | None = None) -> dict[str, Any]:
    cfg = BridgeConfig.from_env({
        "BRIDGE_DATA_DIR": str(tmp_path / "data"),
        "BRIDGE_RUNTIME_DIR": str(tmp_path / "runtime"),
        "BRIDGE_HTTP_BIND": "127.0.0.1:0",
        "BRIDGE_RTSP_PUBLIC_PORT": "18554",
    })
    storage = BridgeStorage(cfg.data_dir)
    await storage.async_load_or_init()
    storage.state.account = _make_account()
    storage.state.rtsp_public_host = "bridge.local"
    storage.state.admin = AdminAccount("admin", "00" * 16, "11" * 32)
    storage.state.api_tokens = [
        ApiTokenRecord("t-r", "R", "read", hashlib.sha256(b"tok-read").hexdigest(), "now"),
        ApiTokenRecord("t-c", "C", "control", hashlib.sha256(b"tok-ctrl").hexdigest(), "now"),
    ]
    auth = BridgeAuth(cfg, storage)
    op = client or _FakeOperatorClient()
    op.dnd_by_place["101"] = [
        {"type": "DO_NOT_DISTURB_ROOT", "status": True},
        {"type": "INTERCOM_CALLS", "status": False},
        {"type": "MANAGEMENT_COMPANY_CALLS", "status": False},
    ]
    bus = _FakeEventBus()
    onboarding = type("OB", (), {"build_account_client": lambda _s: op})()
    service = IntercomService(
        onboarding=onboarding, catalog=_FakeCatalog(), storage=storage, event_bus=bus
    )
    req_acc, req_ctrl = _build_guards(auth)
    app = web.Application()
    IntercomRouteHandler(
        service=service, streams=_FakeStreams(), storage=storage, config=cfg,
        require_access=req_acc, require_control=req_ctrl, read_json_dict=_read_json_dict,
    ).register(app.router)
    return {
        "storage": storage, "client": op, "bus": bus, "service": service, "app": app,
        "cookie": {"Cookie": f"mhb_session={auth.issue_session_cookie('admin')}"},
        "csrf": {"X-Bridge-CSRF": auth.csrf_token_for("admin")},
    }


async def test_open_lock_roles_csrf_and_events(tmp_path: Path) -> None:
    env = await _make_env(tmp_path)
    runner, base = await start_tcp_app(env["app"])
    open_url = f"{base}/api/v1/locks/101_10_20/open"
    try:
        async with ClientSession() as s:
            locks = (await (await s.get(f"{base}/api/v1/locks", headers=_READ)).json())["locks"]
            assert [lk["lock_id"] for lk in locks] == ["101_10_20", "101_11_21"]
            assert (await s.post(open_url, headers=_READ)).status == 403
            no_csrf = await s.post(open_url, headers=env["cookie"])
            assert no_csrf.status == 403 and (await no_csrf.json())["error"] == "csrf_invalid"
            ok = await s.post(open_url, headers=_CTRL)
            assert ok.status == 200
            assert await ok.json() == {"ok": True, "lock_id": "101_10_20", "name": "Front"}
            assert env["client"].open_calls == [("101", "10", "20")]
            assert env["bus"].events == [(
                "door.opened",
                {"lock_id": "101_10_20", "place_id": "101", "access_control_id": "10",
                 "entrance_id": "20", "name": "Front"},
            )]
    finally:
        await runner.cleanup()


async def test_open_lock_error_mapping_and_no_retry(tmp_path: Path) -> None:
    env = await _make_env(tmp_path)
    runner, base = await start_tcp_app(env["app"])
    open_url = f"{base}/api/v1/locks/101_10_20/open"
    try:
        async with ClientSession() as s:
            for lid, exp in (("missing", 404), ("101_12_22", 404), ("101_11_21", 403)):
                r = await s.post(f"{base}/api/v1/locks/{lid}/open", headers=_CTRL)
                assert r.status == exp
            env["client"].open_error = RuntimeError(f"https://bad.local?t={SECRET_TOKEN}")
            r_502 = await s.post(open_url, headers=_CTRL)
            assert r_502.status == 502 and SECRET_TOKEN not in await r_502.text()
            assert len(env["client"].open_calls) == 1
            env["client"].open_error = OperatorResponseError(401, endpoint="/actions")
            r_401 = await s.post(open_url, headers=_CTRL)
            assert r_401.status == 401 and (await r_401.json())["error"] == "reauth_required"
            env["client"].open_error = ServicePipeBlockError(403)
            assert (await s.post(open_url, headers=_CTRL)).status == 503
            env["storage"].state.account = None
            r_409 = await s.post(open_url, headers=_CTRL)
            assert r_409.status == 409 and (await r_409.json())["error"] == "account_not_connected"
    finally:
        await runner.cleanup()


async def test_snapshots_cache_fresh_fallback_and_limits(tmp_path: Path) -> None:
    env = await _make_env(tmp_path)
    runner, base = await start_tcp_app(env["app"])
    cam_url = f"{base}/api/v1/cameras/cam_door/snapshot"
    try:
        async with ClientSession() as s:
            with patch("myhome_bridge.intercom_service.time.monotonic", return_value=100.0):
                r1 = await s.get(cam_url, headers=_READ)
                assert r1.status == 200 and r1.content_type == "image/jpeg"
                assert r1.headers["Cache-Control"] == "no-store" and await r1.read() == VALID_JPEG
            with patch("myhome_bridge.intercom_service.time.monotonic", return_value=104.0):
                assert (await s.get(cam_url, headers=_READ)).status == 200
            assert len(env["client"].cam_snap_calls) == 1
            env["client"].cam_snap_result = b"not-jpeg"
            r3 = await s.get(f"{cam_url}?fresh=1", headers=_READ)
            assert r3.status == 200 and await r3.read() == FALLBACK_JPEG
            assert env["client"].intercom_snap_calls == [("101", "10", "20", 640, 360)]
            env["client"].cam_snap_result = b"\xff\xd8" + b"\x00" * SNAPSHOT_MAX_BYTES
            r_big = await s.get(f"{base}/api/v1/cameras/cam_yard/snapshot?fresh=1", headers=_READ)
            assert r_big.status == 502 and (await r_big.json())["error"] == "invalid_snapshot"
            env["client"].intercom_snap_result = RuntimeError("down")
            env["client"].cam_snap_result = VALID_JPEG
            rl = await s.get(f"{base}/api/v1/locks/101_10_20/snapshot", headers=_READ)
            assert rl.status == 200 and await rl.read() == VALID_JPEG
    finally:
        await runner.cleanup()


async def _make_temporal_server() -> tuple[web.AppRunner, str, list[str]]:
    seen: list[str] = []

    async def _codes(request: web.Request) -> web.Response:
        seen.append(request.query["accessControlIds"])
        if len(seen) == 1:
            return web.json_response({"data": [
                {"accessControlId": 10, "code": SECRET_CODE, "type": "BEWARD", "updateDate": "d1"}
            ]})
        return web.json_response({"errorCode": "6000"}, status=500)

    op_app = web.Application()
    op_app.router.add_get("/rest/v1/temporal-codes", _codes)
    runner, base = await start_tcp_app(op_app)
    return runner, base, seen


async def test_emergency_code_ttl_roles_and_no_leak(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    op_runner, op_base, seen = await _make_temporal_server()
    mono = "myhome_bridge.intercom_service.time.monotonic"
    async with ClientSession() as op_session:
        http = CoreHTTP(lambda: op_session, UserAgent(), SECRET_TOKEN, None, "1")
        http._base_url = op_base
        env = await _make_env(tmp_path, _FakeOperatorClient(http=http))  # type: ignore[arg-type]
        runner, base = await start_tcp_app(env["app"])
        try:
            caplog.set_level(logging.DEBUG)
            url = f"{base}/api/v1/locks/101_10_20/emergency-code"
            assert (await op_session.get(url, headers=_READ)).status == 403
            with patch(mono, return_value=10.0):
                r1 = await op_session.get(url, headers=_CTRL)
                assert r1.status == 200 and r1.headers["Cache-Control"] == "no-store"
                assert (await r1.json())["code"] == SECRET_CODE
            with patch(mono, return_value=10.0 + 6 * 86400):
                assert (await (await op_session.get(url, headers=_CTRL)).json())["cached"] is True
            with patch(mono, return_value=10.0 + 7 * 86400 + 1):
                neg = await (await op_session.get(url, headers=_CTRL)).json()
                assert neg["unavailable"] is True and neg["code"] is None and neg["cached"] is False
            with patch(mono, return_value=10.0 + 7 * 86400 + 99):
                assert (await (await op_session.get(url, headers=_CTRL)).json())["cached"] is True
            assert seen == ["10", "10"] and SECRET_CODE not in caplog.text
            assert SECRET_CODE not in json.dumps(env["storage"].state.to_dict())
            env["service"].clear_caches()
        finally:
            await runner.cleanup()
            await op_runner.cleanup()


async def test_balances_null_amount_payment_link_and_transitions(tmp_path: Path) -> None:
    env = await _make_env(tmp_path)
    env["client"].balances = {
        "101": {"balance": 100.5, "amountSum": None, "blocked": False, "daysToBlock": 5,
                "paymentLink": "https://pay.example/101"},
        "202": {"balance": 0, "amountSum": 450, "isBlocked": False, "daysToBlock": 3,
                "paymentLink": "https://pay.example/202"},
    }
    runner, base = await start_tcp_app(env["app"])
    url = f"{base}/api/v1/balances"
    try:
        async with ClientSession() as s:
            r_items = (await (await s.get(url, headers=_READ)).json())["balances"]
            assert "payment_link" not in r_items[0] and r_items[0]["amount_sum"] is None
            assert r_items[1]["amount_sum"] == 450.0
            assert [(e, d["place_id"]) for e, d in env["bus"].events] == [("balance.low", "202")]
            env["bus"].events.clear()
            c_items = (await (await s.get(url, headers=_CTRL)).json())["balances"]
            assert c_items[0]["payment_link"] == "https://pay.example/101"
            assert env["bus"].events == []
            env["client"].balances["101"]["blocked"] = True
            env["client"].balances["202"]["daysToBlock"] = 1
            await env["service"].async_get_balances()
            assert [e for e, _ in env["bus"].events] == ["account.blocked", "balance.low"]
    finally:
        await runner.cleanup()


async def test_dnd_per_place_lock_and_routes(tmp_path: Path) -> None:
    env = await _make_env(tmp_path)
    env["client"].dnd_delay_sec = 0.02
    runner, base = await start_tcp_app(env["app"])
    try:
        await asyncio.gather(
            env["service"].async_set_dnd("101", {"INTERCOM_CALLS": True}),
            env["service"].async_set_dnd(
                "101", [{"type": "MANAGEMENT_COMPANY_CALLS", "enabled": True}]
            ),
        )
        assert [i["status"] for i in env["client"].dnd_by_place["101"]] == [True, True, True]
        assert all(len(items) == 3 for _, items in env["client"].dnd_posts)
        async with ClientSession() as s:
            url = f"{base}/api/v1/places/101/dnd"
            body = {"INTERCOM_CALLS": False}
            assert (await s.get(url, headers=_READ)).status == 200
            assert (await s.post(url, json=body, headers=_READ)).status == 403
            assert (await s.post(url, json=body, headers=env["cookie"])).status == 403
            ok = await s.post(url, json=body, headers={**env["cookie"], **env["csrf"]})
            assert ok.status == 200
        with pytest.raises(IntercomServiceError) as bad:
            await env["service"].async_set_dnd("101", {"UNKNOWN_KEY": True})
        assert bad.value.status == 400
        env["client"].dnd_post_ok = False
        with pytest.raises(IntercomServiceError) as rej:
            await env["service"].async_set_dnd("101", {"INTERCOM_CALLS": True})
        assert rej.value.status == 502
    finally:
        await runner.cleanup()


async def test_snippets_route_and_builders(tmp_path: Path) -> None:
    env = await _make_env(tmp_path)
    runner, base = await start_tcp_app(env["app"])
    url = f"{base}/api/v1/integrations/snippets"
    try:
        async with ClientSession() as s:
            d_read = await (await s.get(url, headers=_READ)).json()
            assert "nvr_pass" not in d_read["frigate_yaml"]
            assert "nvr_pass" not in d_read["scrypted"]
            assert d_read["generic_rtsp"][0]["name"] == "Front Door"
            assert json.loads(d_read["scrypted"])["plugin"] == "@scrypted/rtsp"
            d_adm = await (await s.get(url, headers=env["cookie"])).json()
            assert "nvr_user:nvr_pass@bridge.local:18554" in d_adm["frigate_yaml"]
        entry = FrigateCameraEntry("cam_1", "Gate\x00One", "mhb_1", "rtsp://h:8554/mhb_1", False)
        assert "myhome_cam_1:  # Gate One" in render_frigate_yaml([entry])
        assert render_generic_rtsp_entries([entry])[0]["name"] == "Gate One"
        assert json.loads(render_scrypted_snippet([entry]))["cameras"][0]["audio"] is False
    finally:
        await runner.cleanup()
