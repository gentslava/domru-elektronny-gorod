"""Tests for D2.2 storage migration, reauth S-14/S-31, races, cancel, and disconnect."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from myhome_bridge.__main__ import BridgeApplication
from myhome_bridge.account import OnboardingError
from myhome_bridge.config import BridgeConfig
from myhome_bridge.onboarding import OperatorAccountService
from myhome_bridge.storage import BridgeState, BridgeStorage, StorageCorruptError
from myhome_bridge.streams import CameraDescriptor

from ._helpers import async_build_bridge_stack, start_tcp_app
from ._operator_simulator import OperatorSimulator, open_onboarding_env


async def _connect_ntk(svc: OperatorAccountService) -> None:
    step = await svc.start_login(phone="9990000001")
    assert step.flow_id is not None
    await svc.submit_password(step.flow_id, "ntk-pass-1")


@pytest.mark.asyncio
async def test_reauth_preserves_uuid_and_rejects_wrong_account_preserving_state(
    tmp_path: Path,
) -> None:
    async with open_onboarding_env(tmp_path) as (sim, storage, _session, svc):
        await _connect_ntk(svc)
        await storage.async_set_published("real_cam_1", True)
        await storage.async_set_account_auth_status("reauth_required")
        saved = storage.state.account
        assert saved is not None
        orig_uuid = saved.user_agent["uuid"]

        # Primary connect while connected is forbidden without explicit disconnect.
        with pytest.raises(OnboardingError) as blocked:
            await svc.start_login(phone="9990000002")
        assert blocked.value.code == "wrong_account_disconnect_first"

        # Wrong account during reauth leaves existing account & published cameras intact.
        r1 = await svc.start_login(mode="reauth", phone="9990000002")
        assert r1.flow_id is not None
        with pytest.raises(OnboardingError) as mismatch:
            await svc.submit_password(r1.flow_id, "erth-pass-2")
        assert mismatch.value.code == "wrong_account"
        assert storage.state.account == saved
        assert storage.state.published_cameras == ["real_cam_1"]

        # Same account reauth preserves UserAgent.uuid, published cameras, and clears auth_status.
        sim.state.requests.clear()
        r2 = await svc.start_login(mode="reauth", phone="9990000001")
        assert r2.flow_id is not None
        done = await svc.submit_password(r2.flow_id, "ntk-pass-1")
        assert done.account is not None and done.account.auth_status == "ok"
        updated = storage.state.account
        assert updated is not None and updated.user_agent["uuid"] == orig_uuid
        assert storage.state.published_cameras == ["real_cam_1"]

        # Verify client built from account preserves the same UA uuid.
        client = svc.build_account_client()
        assert client.http.user_agent.uuid == orig_uuid


@pytest.mark.asyncio
async def test_concurrent_completion_and_inflight_cancel_or_disconnect(
    tmp_path: Path,
) -> None:
    async with open_onboarding_env(tmp_path) as (sim, storage, _session, svc):
        # 1. Double submit on same flow_id yields deterministic busy error for loser.
        step = await svc.start_login(phone="9990000001")
        assert step.flow_id is not None
        sim.state.delay_sec = 0.08
        t1 = asyncio.create_task(svc.submit_password(step.flow_id, "ntk-pass-1"))
        await asyncio.sleep(0.01)
        with pytest.raises(OnboardingError) as busy:
            await svc.submit_password(step.flow_id, "ntk-pass-1")
        assert busy.value.code == "onboarding_busy"
        assert (await t1).step == "done"

        # 2. Cancel during slow reauth leaves existing account untouched.
        before = storage.state.account
        sim.state.delay_sec = 0.25
        reauth_task = asyncio.create_task(svc.start_login(mode="reauth", phone="9990000001"))
        await asyncio.sleep(0.02)
        assert await svc.cancel_onboarding() is True
        with pytest.raises(OnboardingError) as cancelled:
            await reauth_task
        assert cancelled.value.code == "onboarding_cancelled"
        assert storage.state.account == before

        # 3. Disconnect during slow reauth clears state cleanly and never resurrects account.
        r_task = asyncio.create_task(svc.start_login(mode="reauth", phone="9990000001"))
        await asyncio.sleep(0.02)
        await svc.disconnect_account()
        with pytest.raises(OnboardingError) as disc:
            await r_task
        assert disc.value.code == "account_disconnected"
        assert storage.state.account is None
        assert storage.state.published_cameras == []
        sim.state.delay_sec = 0.0


async def _start_stub_go2rtc_api() -> tuple[web.AppRunner, int]:
    async def _ok_json(request: web.Request) -> web.Response:
        return web.json_response({})

    async def _ok_empty(request: web.Request) -> web.Response:
        return web.Response(status=200)

    async def _ok_preload(request: web.Request) -> web.Response:
        return web.json_response({"cam_op_1": {}})

    app = web.Application()
    app.router.add_get("/api", _ok_json)
    app.router.add_get("/api/streams", _ok_json)
    app.router.add_patch("/api/streams", _ok_empty)
    app.router.add_delete("/api/streams", _ok_empty)
    app.router.add_get("/api/preload", _ok_preload)
    app.router.add_put("/api/preload", _ok_empty)
    app.router.add_delete("/api/preload", _ok_empty)
    runner, url = await start_tcp_app(app)
    return runner, int(url.rsplit(":", 1)[1])


class _StubProc:
    returncode: int | None = None

    def terminate(self) -> None:
        self.returncode = 0

    async def wait(self) -> int:
        return 0

    class _Pipe:
        async def readline(self) -> bytes:
            await asyncio.sleep(0.02)
            return b""

    stdout = _Pipe()
    stderr = _Pipe()


@pytest.mark.asyncio
async def test_disconnect_revokes_streams_restarts_go2rtc_and_preserves_admin(
    tmp_path: Path,
) -> None:
    runner, api_port = await _start_stub_go2rtc_api()
    go2rtc_url = f"http://127.0.0.1:{api_port}"
    sim = OperatorSimulator()
    sim_url = await sim.start()
    stack = await async_build_bridge_stack(
        tmp_path,
        go2rtc_url,
        admin_password="admin-pass-123",
        cameras=[CameraDescriptor("cam_op_1", "Door", True, provider="operator")],
    )
    media_reset = AsyncMock()
    svc = OperatorAccountService(
        storage=stack.storage,
        session=stack.session,
        streams=stack.streams,
        on_disconnect_media=media_reset,
        api_base_url=sim_url,
    )
    try:
        await stack.streams.async_start()
        await _connect_ntk(svc)
        await stack.streams.async_publish("cam_op_1")
        assert stack.storage.state.published_cameras == ["cam_op_1"]

        await svc.disconnect_account()

        assert stack.storage.state.account is None
        assert stack.storage.state.published_cameras == []
        assert stack.streams.list_cameras() == []
        media_reset.assert_awaited_once()
        async with TestClient(TestServer(stack.server.app)) as tc:
            login = await tc.post(
                "/api/v1/auth/login",
                json={"username": "admin", "password": "admin-pass-123"},
            )
            assert login.status == 200
    finally:
        await svc.async_stop()
        await stack.streams.async_stop()
        await stack.session.close()
        await sim.stop()
        await runner.cleanup()


@pytest.mark.asyncio
async def test_application_restart_persistence_and_d1_migration(tmp_path: Path) -> None:
    runner, api_port = await _start_stub_go2rtc_api()
    sim = OperatorSimulator()
    sim_url = await sim.start()
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    raw_d1 = BridgeState.create_initial().to_dict()
    raw_d1.pop("account", None)
    raw_d1["published_cameras"] = ["cam_door_audio"]
    (data_dir / "state.json").write_text(json.dumps(raw_d1), encoding="utf-8")
    cfg = BridgeConfig.from_env(
        {
            "BRIDGE_DATA_DIR": str(data_dir),
            "BRIDGE_RUNTIME_DIR": str(tmp_path / "runtime"),
            "BRIDGE_HTTP_BIND": "127.0.0.1:0",
            "BRIDGE_GO2RTC_API_PORT": str(api_port),
            "BRIDGE_FIXTURE_MODE": "0",
        }
    )
    app1 = BridgeApplication(cfg, api_base_url=sim_url)
    app2 = BridgeApplication(cfg, api_base_url=sim_url)
    try:
        with patch("asyncio.create_subprocess_exec", side_effect=lambda *a, **k: _StubProc()):
            await app1.async_start()
            assert app1.onboarding is not None
            assert app1.streams is not None and app1.streams.list_cameras() == []
            assert app1.storage.state.published_cameras == ["cam_door_audio"]
            pending = await app1.onboarding.start_login(phone="9990000001")
            assert pending.step == "password"
            await app1.async_stop()

            # Pending onboarding does not survive restart.
            await app2.async_start()
            assert app2.onboarding.get_account_snapshot().connected is False
            await _connect_ntk(app2.onboarding)
            assert app2.storage.state.published_cameras == []
            await app2.async_stop()

            # Confirmed account survives restart and disconnects cleanly with go2rtc restart.
            app3 = BridgeApplication(cfg, api_base_url=sim_url)
            await app3.async_start()
            assert app3.onboarding.get_account_snapshot().connected is True
            await app3.onboarding.disconnect_account()
            assert app3.storage.state.account is None
            await app3.async_stop()
    finally:
        await app1.async_stop()
        await app2.async_stop()
        await sim.stop()
        await runner.cleanup()


@pytest.mark.asyncio
async def test_corrupt_account_in_state_json_fails_closed(tmp_path: Path) -> None:
    async with open_onboarding_env(tmp_path) as (_sim, storage, _session, svc):
        await _connect_ntk(svc)
        assert storage.state.account is not None
        raw = json.loads(storage.state_path.read_text(encoding="utf-8"))
        raw["account"]["auth_status"] = "corrupted_status"
        bad_text = json.dumps(raw)
        storage.state_path.write_text(bad_text, encoding="utf-8")
        with pytest.raises(StorageCorruptError):
            await BridgeStorage(tmp_path / "data").async_load_or_init()
        assert storage.state_path.read_text(encoding="utf-8") == bad_text

        # Missing/corrupt user_agent metadata also fails closed.
        raw["account"]["auth_status"] = "ok"
        raw["account"]["user_agent"]["uuid"] = ""
        storage.state_path.write_text(json.dumps(raw), encoding="utf-8")
        with pytest.raises(StorageCorruptError):
            await BridgeStorage(tmp_path / "data").async_load_or_init()

        # Non-secret snapshots serialize without tokens or UA.
        snap = svc.get_account_snapshot().to_dict()
        assert snap["connected"] is True
        assert "access_token" not in snap and "user_agent" not in snap


@pytest.mark.asyncio
async def test_reauth_preserves_account_on_empty_300_and_401_unauthorized(
    tmp_path: Path,
) -> None:
    async with open_onboarding_env(tmp_path) as (sim, storage, _session, svc):
        await _connect_ntk(svc)
        await storage.async_set_published("real_cam_1", True)
        saved = storage.state.account
        assert saved is not None

        sim.state.next_fault = (300, [])
        with pytest.raises(OnboardingError) as no_c:
            await svc.start_login(mode="reauth", phone="9990000001")
        assert no_c.value.code == "no_contracts"
        assert svc.get_pending_snapshot() is None
        assert storage.state.account == saved
        assert storage.state.published_cameras == ["real_cam_1"]

        with pytest.raises(OnboardingError) as unauth:
            await svc.start_login(mode="reauth", access_token="expired-reauth-token")
        assert unauth.value.code == "unauthorized"
        assert storage.state.account == saved
        assert storage.state.published_cameras == ["real_cam_1"]
