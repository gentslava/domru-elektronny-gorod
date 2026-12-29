"""Regressions for C23-04: current 401 pauses runtime across pre-replace failure and cancel."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
import stat
import threading
from typing import Any
from unittest.mock import patch

from aiohttp import web
import pytest

from myhome_bridge.operator_provider import OperatorAuthRequiredError, OperatorMediaService
from myhome_bridge.storage import BridgeStorage
from myhome_bridge.streams import BridgeStreamManager

from ._helpers import async_build_bridge_stack
from ._operator_simulator import OperatorSimulator
from .test_d23_lifecycle_regressions import _finish_login, _slow_fsync_gate
from .test_d23_operator_provider import _make_stub_go2rtc, _open_wired_env, _wire_services


def _failing_fsync(phase: str) -> Any:
    original = os.fsync

    def _fail(fd: int) -> None:
        st = os.fstat(fd).st_mode
        matched = stat.S_ISREG(st) if phase == "pre" else stat.S_ISDIR(st)
        if matched:
            raise OSError(f"injected-{phase}-fsync-failure")
        original(fd)

    return _fail


async def _assert_blocked_and_single_http_call(
    mgr: BridgeStreamManager, media: OperatorMediaService, sim: OperatorSimulator
) -> None:
    assert len(sim.state.video_requests) == 1
    assert mgr._reconcile_paused is True
    assert mgr._refresh_handles == {}
    assert media.last_sync_error == "reauth_required"
    await asyncio.sleep(0.08)
    assert len(sim.state.video_requests) == 1
    assert await media.async_sync_catalog(reconcile=True) is None
    assert mgr._reconcile_paused is True
    await media.async_on_go2rtc_restart()
    assert mgr._reconcile_paused is True
    with pytest.raises(OperatorAuthRequiredError, match="reauth_required"):
        await media.async_issue_source_url("9001")
    with pytest.raises(RuntimeError, match="provider_OperatorAuthRequiredError"):
        await mgr.async_prepare_preview("9002")


async def _verify_restart_after_pre_failure(tmp_path: Path, sim: OperatorSimulator) -> None:
    reloaded = await BridgeStorage(tmp_path / "data").async_load_or_init()
    assert reloaded.account is not None and reloaded.account.auth_status == "ok"
    client, _reg, _pre, _pat = _make_stub_go2rtc({})
    stack = await async_build_bridge_stack(
        tmp_path, "http://127.0.0.1:1984", admin_password="admin-pass-123", cameras=[]
    )
    restarted_mgr = BridgeStreamManager(
        storage=stack.storage,
        client=client,
        source_provider=lambda _cam: asyncio.sleep(0, result=""),
        retry_delays=(0.03, 0.03),
        refresh_interval=0.1,
    )
    _svc, restarted_media = _wire_services(sim.base_url, stack, restarted_mgr)
    await restarted_mgr.async_start()
    try:
        assert stack.storage.state.account is not None
        assert stack.storage.state.account.auth_status == "ok"
        await restarted_media.async_startup_sync()
        await restarted_mgr.async_reconcile()
        assert stack.storage.state.account.auth_status == "reauth_required"
        assert restarted_mgr._reconcile_paused is True
        assert restarted_mgr._refresh_handles == {}
    finally:
        await restarted_media.async_stop()
        await restarted_mgr.async_stop()
        await stack.session.close()


async def _prepare_revoked_env(
    env: dict[str, Any], *, method: str, clear_counters: bool
) -> tuple[Any, BridgeStreamManager, OperatorMediaService, OperatorSimulator, BridgeStorage]:
    svc, mgr, media, sim, storage = (
        env["onboarding"],
        env["mgr"],
        env["media"],
        env["sim"],
        env["stack"].storage,
    )
    await _finish_login(svc, mode="connect", method=method)
    await mgr.async_publish("9001")
    assert storage.state.account is not None
    sim.state.revoked_tokens.add(storage.state.account.access_token)
    if clear_counters:
        sim.state.requests.clear()
        sim.state.video_requests.clear()
    return svc, mgr, media, sim, storage


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["password", "sms"])
@pytest.mark.parametrize("phase", ["pre", "post"])
async def test_c23_04_current_401_status_save_failure_pauses_runtime(
    tmp_path: Path, method: str, phase: str
) -> None:
    place_id = 101 if method == "password" else 402
    async with _open_wired_env(tmp_path, place_id=place_id) as env:
        svc, mgr, media, sim, storage = await _prepare_revoked_env(
            env, method=method, clear_counters=True
        )

        with patch("myhome_bridge.storage.os.fsync", new=_failing_fsync(phase)):
            result = await mgr.async_refresh_camera("9001")

        expected_err = "provider_OSError" if phase == "pre" else "provider_DurabilitySyncError"
        assert result.last_error == expected_err
        await _assert_blocked_and_single_http_call(mgr, media, sim)

        disk = await BridgeStorage(tmp_path / "data").async_load_or_init()
        assert storage.state.account is not None and disk.account is not None
        expected_status = "ok" if phase == "pre" else "reauth_required"
        assert storage.state.account.auth_status == expected_status
        assert disk.account.auth_status == expected_status

        if phase == "pre":
            await _verify_restart_after_pre_failure(tmp_path, sim)

        await _finish_login(svc, mode="reauth", method=method)
        assert storage.state.account.auth_status == "ok"
        assert mgr._reconcile_paused is False
        assert "9001" in mgr._refresh_handles
        _, pid = await mgr.async_prepare_preview("9002")
        await mgr.async_release_preview("9002", preview_id=pid)


async def _exercise_held_write_action(
    env: dict[str, Any],
    data_dir: Path,
    method: str,
    action: str,
    gate: list[bool],
    entered: threading.Event,
    release: threading.Event,
) -> None:
    svc, mgr, media, sim, storage = await _prepare_revoked_env(
        env, method=method, clear_counters=True
    )
    assert storage.state.account is not None
    gate[0] = True
    refresh = asyncio.create_task(mgr.async_refresh_camera("9001"))
    assert await asyncio.to_thread(entered.wait, 3.0)
    if action == "cancel":
        refresh.cancel()
        with pytest.raises(asyncio.CancelledError):
            await refresh
        release.set()
        await asyncio.wait_for(storage.async_wait_pending(), 3.0)
        await _assert_blocked_and_single_http_call(mgr, media, sim)
        disk = await BridgeStorage(data_dir).async_load_or_init()
        assert storage.state.account is not None and disk.account is not None
        assert storage.state.account.auth_status == "reauth_required"
        assert disk.account.auth_status == "reauth_required"
        await _finish_login(svc, mode="reauth", method=method)
        assert mgr._reconcile_paused is False and "9001" in mgr._refresh_handles
        _, pid = await mgr.async_prepare_preview("9002")
        await mgr.async_release_preview("9002", preview_id=pid)
    else:
        disc = asyncio.create_task(svc.disconnect_account())
        await asyncio.sleep(0.03)
        release.set()
        await asyncio.gather(disc, refresh, return_exceptions=True)
        await asyncio.wait_for(storage.async_wait_pending(), 3.0)
        disk = await BridgeStorage(data_dir).async_load_or_init()
        assert storage.state.account is None and disk.account is None
        assert mgr._reconcile_paused is True and mgr._refresh_handles == {}
    assert storage.has_pending_write is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "phase", "action"),
    [
        ("password", "pre", "cancel"),
        ("sms", "pre", "cancel"),
        ("password", "post", "cancel"),
        ("sms", "post", "cancel"),
        ("password", "pre", "disconnect"),
        ("sms", "post", "disconnect"),
    ],
)
async def test_c23_04_status_write_cancel_and_disconnect_settle_lifecycle(
    tmp_path: Path, method: str, phase: str, action: str
) -> None:
    gate, entered, release = [False], threading.Event(), threading.Event()
    fsync_phase = "before_replace" if phase == "pre" else "after_replace"
    place_id = 101 if method == "password" else 402
    loop_errors: list[dict[str, Any]] = []
    loop = asyncio.get_running_loop()
    orig_handler = loop.get_exception_handler()
    loop.set_exception_handler(lambda _lp, ctx: loop_errors.append(ctx))
    try:
        with patch(
            "myhome_bridge.storage.os.fsync",
            new=_slow_fsync_gate(fsync_phase, gate, entered, release),
        ):
            async with _open_wired_env(tmp_path, place_id=place_id) as env:
                await _exercise_held_write_action(
                    env, tmp_path / "data", method, action, gate, entered, release
                )
        assert loop_errors == []
    finally:
        release.set()
        loop.set_exception_handler(orig_handler)


@pytest.mark.asyncio
async def test_c23_04_slow_catalog_cannot_unpause_pre_failed_401(tmp_path: Path) -> None:
    cat_ent, cat_rel = asyncio.Event(), asyncio.Event()
    orig_places = OperatorSimulator._handle_places

    async def _slow_places(self_sim: OperatorSimulator, request: web.Request) -> web.Response:
        if cat_ent.is_set() and not cat_rel.is_set():
            await asyncio.wait_for(cat_rel.wait(), 3.0)
        return await orig_places(self_sim, request)

    with patch.object(OperatorSimulator, "_handle_places", new=_slow_places):
        async with _open_wired_env(tmp_path, place_id=101) as env:
            svc, mgr, media, _sim, _storage = await _prepare_revoked_env(
                env, method="password", clear_counters=False
            )
            cat_ent.set()
            slow_cat = asyncio.create_task(media.async_sync_catalog(reconcile=True))
            await asyncio.sleep(0.03)
            with patch("myhome_bridge.storage.os.fsync", new=_failing_fsync("pre")):
                await mgr.async_refresh_camera("9001")
            cat_rel.set()
            assert await slow_cat is None
            assert mgr._reconcile_paused is True and mgr._refresh_handles == {}
            assert media.last_sync_error == "reauth_required"
            await _finish_login(svc, mode="reauth", method="password")
            assert mgr._reconcile_paused is False
            _, pid = await mgr.async_prepare_preview("9002")
            await mgr.async_release_preview("9002", preview_id=pid)
