"""Regressions for C22-01..03 / D22-SEC-01: commit boundary, storage atomicity, disconnect."""

from __future__ import annotations

import asyncio
import copy
from pathlib import Path
import threading
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from myhome_bridge.__main__ import BridgeApplication
from myhome_bridge.account import OnboardingError, OnboardingMode, OnboardingStepResult
from myhome_bridge.config import BridgeConfig
from myhome_bridge.go2rtc_client import Go2RtcClient, Go2RtcStreamInfo
from myhome_bridge.onboarding import OperatorAccountService
import myhome_bridge.storage as storage_module
from myhome_bridge.storage import BridgeStorage, write_secret_file_atomic
from myhome_bridge.streams import BridgeStreamManager, CameraDescriptor
from myhome_bridge.supervisor import Go2RtcSupervisor

from ._operator_simulator import open_onboarding_env


async def _yield_turn() -> None:
    event = asyncio.Event()
    asyncio.get_running_loop().call_soon(event.set)
    await asyncio.wait_for(event.wait(), 1.0)


def _make_gated_writer(
    *, fail_error: OSError | None = None
) -> tuple[threading.Event, threading.Event, list[Path], Any]:
    entered = threading.Event()
    release = threading.Event()
    calls: list[Path] = []

    def _gated(path: Path, content: str, *, mode: int = 0o600) -> None:
        calls.append(path)
        entered.set()
        if not release.wait(5.0):
            raise TimeoutError("Test write gate timeout")
        if fail_error is not None:
            raise fail_error
        write_secret_file_atomic(path, content, mode=mode)

    return entered, release, calls, _gated


async def _connect_password(svc: OperatorAccountService) -> None:
    step = await svc.start_login(phone="9990000001")
    assert step.flow_id is not None
    done = await svc.submit_password(step.flow_id, "ntk-pass-1")
    assert done.step == "done"


def _make_tracked_go2rtc_client() -> tuple[Any, set[str], set[str], list[str]]:
    client = AsyncMock(spec=Go2RtcClient)
    registered: set[str] = set()
    preloads: set[str] = set()
    events: list[str] = []

    async def patch_stream(name: str, _source: str) -> None:
        registered.add(name)
        events.append("PATCH")

    async def delete_stream(name: str) -> None:
        registered.discard(name)
        events.append("DELETE")

    async def enable_preload(name: str) -> None:
        preloads.add(name)
        events.append("PUT_PRELOAD")

    async def disable_preload(name: str) -> None:
        preloads.discard(name)
        events.append("DELETE_PRELOAD")

    client.async_list_preloads.side_effect = lambda: set(preloads)
    client.async_get_stream.return_value = Go2RtcStreamInfo((), 1, True)
    client.async_patch_stream.side_effect = patch_stream
    client.async_delete_stream.side_effect = delete_stream
    client.async_enable_preload.side_effect = enable_preload
    client.async_disable_preload.side_effect = disable_preload
    return client, registered, preloads, events


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["cancel", "stop", "supersede"])
async def test_c22_01_abort_before_write_leaves_disk_and_memory_clean(
    tmp_path: Path, action: str
) -> None:
    async with open_onboarding_env(tmp_path) as (_sim, storage, _session, svc):
        step = await svc.start_login(phone="9990000001")
        assert step.flow_id is not None
        entered, release, calls, gated = _make_gated_writer()
        t_pub: asyncio.Task[list[str]] | None = None
        t_submit: asyncio.Task[Any] | None = None
        try:
            with patch.object(storage_module, "write_secret_file_atomic", side_effect=gated):
                t_pub = asyncio.create_task(storage.async_set_published("cam_0", True))
                assert await asyncio.to_thread(entered.wait, 2.0)
                t_submit = asyncio.create_task(svc.submit_password(step.flow_id, "ntk-pass-1"))
                await _yield_turn()
                if action == "cancel":
                    assert await asyncio.wait_for(svc.cancel_onboarding(step.flow_id), 2.0) is True
                elif action == "stop":
                    await asyncio.wait_for(svc.async_stop(), 2.0)
                else:
                    s2 = await asyncio.wait_for(svc.start_login(phone="9990000001"), 2.0)
                    assert s2.flow_id is not None and s2.flow_id != step.flow_id
                    assert await svc.cancel_onboarding(s2.flow_id) is True

                assert t_submit.done()
                expected = (
                    "onboarding_cancelled"
                    if action == "cancel"
                    else "bridge_stopping"
                    if action == "stop"
                    else "onboarding_superseded"
                )
                with pytest.raises(OnboardingError) as err:
                    t_submit.result()
                assert err.value.code == expected
                assert len(calls) == 1
        finally:
            release.set()
            if t_pub is not None:
                await asyncio.wait_for(t_pub, 2.0)
            if t_submit is not None:
                await asyncio.gather(t_submit, return_exceptions=True)

        reloaded = await BridgeStorage(tmp_path / "data").async_load_or_init()
        assert storage.state.account is None and reloaded.account is None
        assert storage.state.published_cameras == ["cam_0"]
        assert reloaded.published_cameras == ["cam_0"]


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["cancel_ok", "stop_ok", "cancel_oserror"])
async def test_c22_01_irreversible_thread_write_blocks_action_until_settled(
    tmp_path: Path, case: str
) -> None:
    async with open_onboarding_env(tmp_path) as (_sim, storage, _session, svc):
        step = await svc.start_login(phone="9990000001")
        assert step.flow_id is not None
        fail = OSError("disk_io_err") if case == "cancel_oserror" else None
        entered, release, _calls, gated = _make_gated_writer(fail_error=fail)
        t_submit: asyncio.Task[Any] | None = None
        action_task: asyncio.Task[Any] | None = None
        try:
            with patch.object(storage_module, "write_secret_file_atomic", side_effect=gated):
                t_submit = asyncio.create_task(svc.submit_password(step.flow_id, "ntk-pass-1"))
                assert await asyncio.to_thread(entered.wait, 2.0)
                if case == "stop_ok":
                    action_task = asyncio.create_task(svc.async_stop())
                else:
                    action_task = asyncio.create_task(svc.cancel_onboarding(step.flow_id))
                await _yield_turn()
                assert not action_task.done()
                assert not t_submit.done()
                release.set()
                action_res = await asyncio.wait_for(action_task, 2.0)
                done_res = await asyncio.wait_for(
                    asyncio.gather(t_submit, return_exceptions=True), 2.0
                )
        finally:
            release.set()
            if action_task is not None:
                await asyncio.gather(action_task, return_exceptions=True)
            if t_submit is not None:
                await asyncio.gather(t_submit, return_exceptions=True)

        reloaded = await BridgeStorage(tmp_path / "data").async_load_or_init()
        if case == "cancel_oserror":
            assert action_res is True
            assert isinstance(done_res[0], OSError)
            assert svc.get_pending_snapshot() is None
            assert storage.state.account is None and reloaded.account is None
        else:
            if case == "cancel_ok":
                assert action_res is False
            assert t_submit is not None and t_submit.done()
            assert isinstance(done_res[0], OnboardingStepResult) and done_res[0].step == "done"
            assert storage.state.account is not None
            assert storage.state.account == reloaded.account


@pytest.mark.asyncio
@pytest.mark.parametrize("fail_write", [False, True])
async def test_c22_01_external_task_cancel_mid_write_stays_consistent(
    tmp_path: Path, fail_write: bool
) -> None:
    loop = asyncio.get_running_loop()
    loop_errors: list[str] = []
    prev_handler = loop.get_exception_handler()
    loop.set_exception_handler(lambda _l, ctx: loop_errors.append(str(ctx.get("message", ""))))
    try:
        async with open_onboarding_env(tmp_path) as (_sim, storage, _session, svc):
            step = await svc.start_login(phone="9990000001")
            assert step.flow_id is not None
            err = OSError("mid_write_err") if fail_write else None
            entered, release, _calls, gated = _make_gated_writer(fail_error=err)
            t_submit: asyncio.Task[Any] | None = None
            cancel_task: asyncio.Task[bool] | None = None
            try:
                with patch.object(storage_module, "write_secret_file_atomic", side_effect=gated):
                    t_submit = asyncio.create_task(svc.submit_password(step.flow_id, "ntk-pass-1"))
                    assert await asyncio.to_thread(entered.wait, 2.0)
                    t_submit.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await asyncio.wait_for(t_submit, 2.0)
                    cancel_task = asyncio.create_task(svc.cancel_onboarding(step.flow_id))
                    await _yield_turn()
                    assert not cancel_task.done()
                    release.set()
                    assert await asyncio.wait_for(cancel_task, 2.0) is fail_write
                    await asyncio.wait_for(svc.async_stop(), 2.0)
            finally:
                release.set()
                if cancel_task is not None:
                    await asyncio.gather(cancel_task, return_exceptions=True)

            await _yield_turn()
            reloaded = await BridgeStorage(tmp_path / "data").async_load_or_init()
            assert loop_errors == []
            assert svc.get_pending_snapshot() is None
            assert (storage.state.account is not None) is (not fail_write)
            assert storage.state.account == reloaded.account
    finally:
        loop.set_exception_handler(prev_handler)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["connect", "reauth"])
async def test_c22_02_save_failure_preserves_memory_disk_and_allows_retry(
    tmp_path: Path, mode: OnboardingMode
) -> None:
    async with open_onboarding_env(tmp_path) as (_sim, storage, _session, svc):
        if mode == "reauth":
            await _connect_password(svc)
        await storage.async_set_published("preserved-camera", True)
        before_account = copy.deepcopy(storage.state.account)
        before_snap = svc.get_account_snapshot()
        before_disk = storage.state_path.read_bytes()

        step = await svc.start_login(mode=mode, phone="9990000001")
        assert step.flow_id is not None
        with patch.object(
            storage_module, "write_secret_file_atomic", side_effect=OSError("disk_full")
        ):
            with pytest.raises(OSError, match="disk_full"):
                await svc.submit_password(step.flow_id, "ntk-pass-1")

        reloaded = await BridgeStorage(tmp_path / "data").async_load_or_init()
        assert storage.state.account == before_account
        assert storage.state.published_cameras == ["preserved-camera"]
        assert svc.get_account_snapshot() == before_snap
        assert storage.state_path.read_bytes() == before_disk
        assert reloaded.account == before_account
        assert reloaded.published_cameras == ["preserved-camera"]

        # Retry succeeds cleanly once persistence recovers.
        retry = await svc.start_login(mode=mode, phone="9990000001")
        assert retry.flow_id is not None
        done = await svc.submit_password(retry.flow_id, "ntk-pass-1")
        assert done.step == "done" and storage.state.account is not None
        expected_pubs = [] if mode == "connect" else ["preserved-camera"]
        assert storage.state.published_cameras == expected_pubs


@pytest.mark.asyncio
async def test_c22_02_adjacent_status_published_and_parallel_writes(tmp_path: Path) -> None:
    async with open_onboarding_env(tmp_path) as (_sim, storage, _session, svc):
        await _connect_password(svc)
        await storage.async_set_published("cam_1", True)
        before_disk = storage.state_path.read_bytes()
        with patch.object(
            storage_module, "write_secret_file_atomic", side_effect=OSError("io_err")
        ):
            with pytest.raises(OSError):
                await storage.async_set_account_auth_status("reauth_required")
            with pytest.raises(OSError):
                await storage.async_set_published("cam_2", True)
            with pytest.raises(OSError):
                await svc.disconnect_account()

        assert storage.state_path.read_bytes() == before_disk
        assert storage.state.account is not None and storage.state.account.auth_status == "ok"
        assert storage.state.published_cameras == ["cam_1"]

        # Parallel confirmed updates under storage._lock do not clobber each other.
        entered, release, _calls, gated = _make_gated_writer()
        t_pub: asyncio.Task[list[str]] | None = None
        t_status: asyncio.Task[Any] | None = None
        try:
            with patch.object(storage_module, "write_secret_file_atomic", side_effect=gated):
                t_pub = asyncio.create_task(storage.async_set_published("cam_parallel", True))
                assert await asyncio.to_thread(entered.wait, 2.0)
                t_status = asyncio.create_task(
                    storage.async_set_account_auth_status("reauth_required")
                )
                await _yield_turn()
                release.set()
                await asyncio.wait_for(asyncio.gather(t_pub, t_status), 2.0)
        finally:
            release.set()
        reloaded = await BridgeStorage(tmp_path / "data").async_load_or_init()
        assert reloaded.published_cameras == ["cam_1", "cam_parallel"]
        assert reloaded.account is not None and reloaded.account.auth_status == "reauth_required"


def _build_disconnect_harness(
    tmp_path: Path, storage: BridgeStorage, session: Any, svc: OperatorAccountService
) -> tuple[
    BridgeApplication,
    Go2RtcSupervisor,
    BridgeStreamManager,
    set[str],
    set[str],
    list[str],
]:
    client, registered, preloads, events = _make_tracked_go2rtc_client()
    mgr = BridgeStreamManager(
        storage=storage,
        client=client,
        source_provider=AsyncMock(return_value="http://fixture.local/flv"),
        refresh_interval=100.0,
    )
    mgr.register_cameras([CameraDescriptor("cam_door_audio", "Door", True)])
    app = BridgeApplication(
        BridgeConfig.from_env(
            {
                "BRIDGE_DATA_DIR": str(tmp_path / "data"),
                "BRIDGE_RUNTIME_DIR": str(tmp_path / "rt"),
            }
        )
    )
    app.storage, app.session, app.streams = storage, session, mgr
    sup = Go2RtcSupervisor(
        binary="unused",
        runtime_dir=tmp_path / "rt",
        api_port=1984,
        rtsp_listen=":8554",
        rtsp_username="u",
        rtsp_password="p",
        on_restart=app._on_go2rtc_restart,
    )
    app.supervisor = sup
    svc._streams = mgr
    svc._on_disconnect_media = app._restart_go2rtc_on_disconnect
    return app, sup, mgr, registered, preloads, events


@pytest.mark.asyncio
async def test_c22_03_sec01_disconnect_via_app_restart_reconcile_and_late_restart(
    tmp_path: Path,
) -> None:
    async with open_onboarding_env(tmp_path) as (_sim, storage, session, svc):
        app, sup, mgr, registered, preloads, events = _build_disconnect_harness(
            tmp_path, storage, session, svc
        )
        try:
            await mgr.async_start()
            await _connect_password(svc)
            await mgr.async_publish("cam_door_audio")
            assert len(registered) == 1 and len(preloads) == 1 and len(mgr._refresh_handles) == 1

            # Normal restart for a connected account restores published stream and timer.
            registered.clear()
            preloads.clear()
            await app._on_go2rtc_restart()
            assert len(registered) == 1 and len(preloads) == 1 and len(mgr._refresh_handles) == 1

            # Disconnect OSError keeps account, publications, streams, and timer intact.
            with patch.object(
                storage_module, "write_secret_file_atomic", side_effect=OSError("ro")
            ):
                with pytest.raises(OSError):
                    await svc.disconnect_account()
            assert storage.state.account is not None and len(registered) == 1

            # Real disconnect -> BridgeApplication._restart_go2rtc_on_disconnect -> reconcile.
            events.clear()
            with (
                patch.object(sup, "_start_child", new=AsyncMock()),
                patch.object(sup, "_stop_child", new=AsyncMock()),
            ):
                await svc.disconnect_account()
                await app._on_go2rtc_restart()  # Late restart notification after disconnect.
                await sup.async_stop()

            reloaded = await BridgeStorage(tmp_path / "data").async_load_or_init()
            assert storage.state.account is None and reloaded.account is None
            assert storage.state.published_cameras == [] and reloaded.published_cameras == []
            assert mgr.list_cameras() == []
            assert registered == set() and preloads == set()
            assert mgr._refresh_handles == {} and mgr._refresh_tasks == {}
            assert "PATCH" not in events and "PUT_PRELOAD" not in events
        finally:
            await mgr.async_stop()
