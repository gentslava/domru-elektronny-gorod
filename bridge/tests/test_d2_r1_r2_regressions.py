"""Regressions for D2.2 R1 (publish vs disconnect) and R2 (post-replace dir fsync)."""

from __future__ import annotations

import asyncio
import errno
import os
from pathlib import Path
import stat
import threading
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from myhome_bridge.account import OnboardingError
import myhome_bridge.storage as storage_module
from myhome_bridge.storage import BridgeStorage, DurabilitySyncError
from myhome_bridge.streams import CameraDescriptor

from ._operator_simulator import open_onboarding_env
from .test_d2_commit_and_disconnect import (
    _build_disconnect_harness,
    _connect_password,
    _make_gated_writer,
    _yield_turn,
)


async def _wait_until(predicate: Any) -> None:
    async with asyncio.timeout(2.0):
        while not predicate():
            await _yield_turn()


def _make_dir_fsync_fault(
    *, gate: tuple[threading.Event, threading.Event] | None = None
) -> Any:
    real_fsync = os.fsync

    def _fsync(fd: int) -> None:
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            if gate is not None:
                entered, release = gate
                entered.set()
                if not release.wait(5.0):
                    raise TimeoutError("Dir fsync gate timeout")
            raise OSError(errno.EIO, "dir_fsync_io_error")
        real_fsync(fd)

    return _fsync


async def _trigger_r1_barrier(
    barrier: str,
    mgr: Any,
    storage: BridgeStorage,
    entered: asyncio.Event,
    release: asyncio.Event,
) -> tuple[asyncio.Task[Any], asyncio.Task[Any] | None]:
    client_any: Any = mgr._client
    orig_enable = client_any.async_enable_preload.side_effect
    orig_set_pub = storage.async_set_published

    async def _gated_enable(name: str) -> None:
        entered.set()
        await asyncio.wait_for(release.wait(), 2.0)
        await orig_enable(name)

    async def _gated_set_pub(cid: str, flag: bool, **kw: Any) -> list[str]:
        entered.set()
        await asyncio.wait_for(release.wait(), 2.0)
        return await orig_set_pub(cid, flag, **kw)

    async def _hold_cam_lock() -> None:
        async with mgr._camera_locks["cam_door_audio"]:
            entered.set()
            await asyncio.wait_for(release.wait(), 2.0)

    if barrier == "preload":
        client_any.async_enable_preload.side_effect = _gated_enable
        return asyncio.create_task(mgr.async_publish("cam_door_audio")), None
    if barrier == "camera_lock":
        holder = asyncio.create_task(_hold_cam_lock())
        await asyncio.wait_for(entered.wait(), 2.0)
        pub = asyncio.create_task(mgr.async_publish("cam_door_audio"))
        await _yield_turn()
        return pub, holder
    storage.async_set_published = _gated_set_pub  # type: ignore[method-assign]
    return asyncio.create_task(mgr.async_publish("cam_door_audio")), None


async def _assert_r1_cleared(
    data_dir: Path,
    storage: BridgeStorage,
    mgr: Any,
    registered: set[str],
    preloads: set[str],
    events: list[str],
    pub_res: object,
) -> None:
    reloaded = await BridgeStorage(data_dir).async_load_or_init()
    assert isinstance(pub_res, RuntimeError)
    assert storage.state.account is None and reloaded.account is None
    assert storage.state.published_cameras == [] and reloaded.published_cameras == []
    assert mgr.list_cameras() == [] and not registered and not preloads
    assert not mgr._refresh_handles and not mgr._refresh_tasks
    assert "PATCH" not in events and "PUT_PRELOAD" not in events


async def _disconnect_across_barrier(
    barrier: str,
    svc: Any,
    mgr: Any,
    release: asyncio.Event,
    fs_entered: threading.Event,
    fs_release: threading.Event,
    gated: Any,
) -> asyncio.Task[None]:
    if barrier == "save_lock":
        with patch.object(storage_module, "write_secret_file_atomic", side_effect=gated):
            disconnect = asyncio.create_task(svc.disconnect_account())
            assert await asyncio.to_thread(fs_entered.wait, 2.0)
            release.set()
            fs_release.set()
            return disconnect
    disconnect = asyncio.create_task(svc.disconnect_account())
    await _wait_until(lambda: mgr._generation > 0)
    release.set()
    return disconnect


@pytest.mark.asyncio
@pytest.mark.parametrize("barrier", ["preload", "camera_lock", "save_lock"])
async def test_r1_disconnect_during_publish_never_resurrects_publication_or_timer(
    tmp_path: Path, barrier: str
) -> None:
    async with open_onboarding_env(tmp_path) as (_sim, storage, session, svc):
        app, sup, mgr, registered, preloads, events = _build_disconnect_harness(
            tmp_path, storage, session, svc
        )
        entered, release = asyncio.Event(), asyncio.Event()
        fs_entered, fs_release, _calls, gated = _make_gated_writer()
        publish = disconnect = holder = None
        orig_set_pub = storage.async_set_published
        try:
            await mgr.async_start()
            await _connect_password(svc)
            with patch.object(sup, "_start_child", new=AsyncMock()), patch.object(
                sup, "_stop_child", new=AsyncMock()
            ):
                publish, holder = await _trigger_r1_barrier(barrier, mgr, storage, entered, release)
                await asyncio.wait_for(entered.wait(), 2.0)
                disconnect = await _disconnect_across_barrier(
                    barrier, svc, mgr, release, fs_entered, fs_release, gated
                )
                pub_res, _ = await asyncio.wait_for(
                    asyncio.gather(publish, disconnect, return_exceptions=True), 2.0
                )
                events.clear()
                await app._on_go2rtc_restart()
                await sup.async_stop()
            await _assert_r1_cleared(
                tmp_path / "data", storage, mgr, registered, preloads, events, pub_res
            )
        finally:
            release.set()
            fs_release.set()
            storage.async_set_published = orig_set_pub  # type: ignore[method-assign]
            tasks = [t for t in (holder, publish, disconnect) if t is not None]
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            await mgr.async_stop()


@pytest.mark.asyncio
async def test_r1_connected_multi_camera_normal_restart_keeps_both(tmp_path: Path) -> None:
    async with open_onboarding_env(tmp_path) as (_sim, storage, session, svc):
        app, sup, mgr, registered, preloads, _events = _build_disconnect_harness(
            tmp_path, storage, session, svc
        )
        mgr.register_cameras(
            [
                CameraDescriptor("cam_a", "Cam A", True),
                CameraDescriptor("cam_b", "Cam B", False),
            ]
        )
        try:
            await mgr.async_start()
            await _connect_password(svc)
            await asyncio.gather(mgr.async_publish("cam_a"), mgr.async_publish("cam_b"))
            assert sorted(storage.state.published_cameras) == ["cam_a", "cam_b"]
            registered.clear()
            preloads.clear()
            await app._on_go2rtc_restart()
            assert len(registered) == 2 and len(preloads) == 2
            assert set(mgr._refresh_handles) == {"cam_a", "cam_b"}
            await sup.async_stop()
        finally:
            await mgr.async_stop()


@pytest.mark.asyncio
async def test_r2_dir_fsync_failure_after_replace_syncs_published_connect_reauth(
    tmp_path: Path,
) -> None:
    async with open_onboarding_env(tmp_path) as (_sim, storage, _session, svc):
        fault = _make_dir_fsync_fault()
        with patch.object(storage_module.os, "fsync", side_effect=fault):
            with pytest.raises(DurabilitySyncError) as pub_err:
                await storage.async_set_published("cam_post_replace", True)
            assert isinstance(pub_err.value, OSError)

        reloaded_pub = await BridgeStorage(tmp_path / "data").async_load_or_init()
        assert storage.state.published_cameras == ["cam_post_replace"]
        assert storage.state.to_dict() == reloaded_pub.to_dict()

        step = await svc.start_login(phone="9990000001")
        assert step.flow_id is not None
        with patch.object(storage_module.os, "fsync", side_effect=fault):
            with pytest.raises(DurabilitySyncError):
                await svc.submit_password(step.flow_id, "ntk-pass-1")

        reloaded_conn = await BridgeStorage(tmp_path / "data").async_load_or_init()
        assert svc.get_account_snapshot().connected is True
        assert svc.get_pending_snapshot() is None
        assert storage.state.to_dict() == reloaded_conn.to_dict()
        with pytest.raises(OnboardingError) as blocked:
            await svc.start_login(mode="connect", phone="9990000001")
        assert blocked.value.code == "wrong_account_disconnect_first"

        await storage.async_set_published("keep_on_reauth", True)
        reauth = await svc.start_login(mode="reauth", phone="9990000001")
        assert reauth.flow_id is not None
        with patch.object(storage_module.os, "fsync", side_effect=fault):
            with pytest.raises(DurabilitySyncError):
                await svc.submit_password(reauth.flow_id, "ntk-pass-1")

        reloaded_reauth = await BridgeStorage(tmp_path / "data").async_load_or_init()
        assert storage.state.published_cameras == ["keep_on_reauth"]
        assert storage.state.to_dict() == reloaded_reauth.to_dict()


@pytest.mark.asyncio
async def test_r2_dir_fsync_failure_during_cancel_and_disconnect(tmp_path: Path) -> None:
    async with open_onboarding_env(tmp_path) as (_sim, storage, session, svc):
        entered, release = threading.Event(), threading.Event()
        gated_fault = _make_dir_fsync_fault(gate=(entered, release))
        step = await svc.start_login(phone="9990000001")
        assert step.flow_id is not None
        t_submit: asyncio.Task[Any] | None = None
        cancel_task: asyncio.Task[bool] | None = None
        try:
            with patch.object(storage_module.os, "fsync", side_effect=gated_fault):
                t_submit = asyncio.create_task(svc.submit_password(step.flow_id, "ntk-pass-1"))
                assert await asyncio.to_thread(entered.wait, 2.0)
                cancel_task = asyncio.create_task(svc.cancel_onboarding(step.flow_id))
                await _yield_turn()
                assert not cancel_task.done()
                release.set()
                cancel_res, submit_res = await asyncio.wait_for(
                    asyncio.gather(cancel_task, t_submit, return_exceptions=True), 2.0
                )
        finally:
            release.set()

        reloaded = await BridgeStorage(tmp_path / "data").async_load_or_init()
        assert cancel_res is False
        assert isinstance(submit_res, DurabilitySyncError)
        assert storage.state.account is not None
        assert storage.state.to_dict() == reloaded.to_dict()

        app, sup, mgr, registered, preloads, events = _build_disconnect_harness(
            tmp_path, storage, session, svc
        )
        try:
            await mgr.async_start()
            await mgr.async_publish("cam_door_audio")
            events.clear()
            with (
                patch.object(sup, "_start_child", new=AsyncMock()),
                patch.object(sup, "_stop_child", new=AsyncMock()),
                patch.object(storage_module.os, "fsync", side_effect=_make_dir_fsync_fault()),
            ):
                with pytest.raises(DurabilitySyncError):
                    await svc.disconnect_account()
            await app._on_go2rtc_restart()
            await sup.async_stop()
            reloaded_disc = await BridgeStorage(tmp_path / "data").async_load_or_init()
            assert storage.state.account is None and reloaded_disc.account is None
            assert storage.state.published_cameras == [] and reloaded_disc.published_cameras == []
            assert not registered and not preloads and not mgr._refresh_handles
            assert "PATCH" not in events and "PUT_PRELOAD" not in events
        finally:
            await mgr.async_stop()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("post_replace_err", "with_preview"),
    [(False, False), (False, True), (True, False), (True, True)],
)
async def test_r3_unpublish_normal_and_post_replace_with_or_without_preview(
    tmp_path: Path, post_replace_err: bool, with_preview: bool
) -> None:
    async with open_onboarding_env(tmp_path) as (_sim, storage, session, svc):
        _app, _sup, mgr, registered, preloads, events = _build_disconnect_harness(
            tmp_path, storage, session, svc
        )
        try:
            await mgr.async_start()
            await _connect_password(svc)
            await mgr.async_publish("cam_door_audio")
            lease_id = await mgr.async_acquire_transport("cam_door_audio") if with_preview else None
            events.clear()
            if post_replace_err:
                with patch.object(storage_module.os, "fsync", side_effect=_make_dir_fsync_fault()):
                    with pytest.raises(DurabilitySyncError):
                        await mgr.async_unpublish("cam_door_audio")
            else:
                await mgr.async_unpublish("cam_door_audio")
            reloaded = await BridgeStorage(tmp_path / "data").async_load_or_init()
            state = mgr.get_state("cam_door_audio")
            assert storage.state.published_cameras == [] and reloaded.published_cameras == []
            assert storage.state.to_dict() == reloaded.to_dict()
            assert state.published is False and state.preloaded is False
            assert preloads == set() and mgr._refresh_handles == {}
            assert "DELETE_PRELOAD" in events
            if lease_id is not None:
                assert len(registered) == 1
                await mgr.async_release_transport("cam_door_audio", lease_id)
            assert registered == set()
        finally:
            await mgr.async_stop()


@pytest.mark.asyncio
async def test_r3_unpublish_pre_replace_error_preserves_publication_and_timer(
    tmp_path: Path,
) -> None:
    async with open_onboarding_env(tmp_path) as (_sim, storage, session, svc):
        _app, _sup, mgr, registered, preloads, _events = _build_disconnect_harness(
            tmp_path, storage, session, svc
        )
        try:
            await mgr.async_start()
            await _connect_password(svc)
            await mgr.async_publish("cam_door_audio")
            with patch.object(
                storage_module, "write_secret_file_atomic", side_effect=OSError("disk_full")
            ):
                with pytest.raises(OSError) as err:
                    await mgr.async_unpublish("cam_door_audio")
                assert not isinstance(err.value, DurabilitySyncError)
            reloaded = await BridgeStorage(tmp_path / "data").async_load_or_init()
            state = mgr.get_state("cam_door_audio")
            assert storage.state.published_cameras == ["cam_door_audio"]
            assert reloaded.published_cameras == ["cam_door_audio"]
            assert state.published is True and state.preloaded is True
            assert len(preloads) == 1 and len(registered) == 1 and len(mgr._refresh_handles) == 1
        finally:
            await mgr.async_stop()
