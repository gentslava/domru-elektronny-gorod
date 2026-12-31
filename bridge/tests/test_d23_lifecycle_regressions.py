"""Regressions for C23-01..03 startup 503 recovery, post-replace hooks, and late 401/catalog."""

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

from myhome_bridge.__main__ import BridgeApplication
from myhome_bridge.storage import BridgeStorage, DurabilitySyncError
import myhome_bridge.storage as storage_module

from ._operator_simulator import OperatorSimulator
from .test_d23_operator_provider import (
    _app_config,
    _login_password,
    _open_wired_env,
    _setup_operator_places,
)
from .test_d2_account_lifecycle import _StubProc, _start_stub_go2rtc_api


def _dir_fsync_failure(*, gate: tuple[threading.Event, threading.Event] | None = None) -> Any:
    original = os.fsync

    def _fail(fd: int) -> None:
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            if gate is not None:
                entered, release = gate
                entered.set()
                release.wait(5.0)
            raise OSError("owned-directory-fsync-failure")
        original(fd)

    return _fail


async def _wait_until(predicate: Any, *, timeout: float = 3.5) -> None:
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.02)


async def _prepare_restarted_two_cam_env(
    tmp_path: Path, *, num_restart_apps: int
) -> tuple[Any, OperatorSimulator, list[BridgeApplication]]:
    runner, port = await _start_stub_go2rtc_api()
    sim = OperatorSimulator()
    _setup_operator_places(sim, place_id=101, cam_ids=("9001", "9002"))
    url = await sim.start()
    cfg = _app_config(tmp_path, port)
    first = BridgeApplication(cfg, api_base_url=url)
    apps = [first, *(BridgeApplication(cfg, api_base_url=url) for _ in range(num_restart_apps))]
    with patch("asyncio.create_subprocess_exec", side_effect=lambda *a, **k: _StubProc()):
        await first.async_start()
        assert first.onboarding is not None and first.streams is not None
        await _login_password(first.onboarding, "9990000001", "ntk-pass-1")
        await first.streams.async_publish("9001")
        await first.streams.async_publish("9002")
        await first.async_stop()
    return runner, sim, apps


@pytest.mark.asyncio
async def test_c23_01_startup_single_camera_503_keeps_app_up_and_recovers_preload(
    tmp_path: Path,
) -> None:
    runner, sim, (first, second) = await _prepare_restarted_two_cam_env(
        tmp_path, num_restart_apps=1
    )
    try:
        # Disable CoreHTTP GET retries so the single injected 503 reaches BridgeStreamManager.
        with (
            patch("asyncio.create_subprocess_exec", side_effect=lambda *a, **k: _StubProc()),
            patch("myhome_core.http._GET_RETRY_DELAYS", ()),
        ):
            sim.state.video_faults["9001"] = [(503, {"error": "fixture-busy"})]
            await second.async_start()
            assert second.server is not None and second.session is not None
            assert second.streams is not None
            assert second.storage.state.published_cameras == ["9001", "9002"]
            assert second.streams.get_state("9002").preloaded is True
            assert second.streams.get_state("9002").status == "ready"
            assert second.streams.rtsp_url(
                "9002", rtsp_host="127.0.0.1", rtsp_port=18554, include_credentials=False
            )
            assert second.streams.get_state("9001").last_error == "provider_OperatorTransientError"
            assert "9001" in second.streams._refresh_handles

            # Default retry_delays=(2.0, ...) recovers 9001 + enables preload without restart.
            await _wait_until(
                lambda: second.streams is not None
                and second.streams.get_state("9001").preloaded is True,
                timeout=4.0,
            )
            st1 = second.streams.get_state("9001")
            assert st1.published is True and st1.status == "ready" and st1.last_error is None
    finally:
        await first.async_stop()
        await second.async_stop()
        await sim.stop()
        await runner.cleanup()


@pytest.mark.asyncio
async def test_c23_01_401_pauses_without_retry_and_preload_404_still_aborts(tmp_path: Path) -> None:
    runner, sim, (first, second, third) = await _prepare_restarted_two_cam_env(
        tmp_path, num_restart_apps=2
    )
    try:
        with patch("asyncio.create_subprocess_exec", side_effect=lambda *a, **k: _StubProc()):
            sim.state.video_faults["9001"] = [(401, {"errorCode": "401"})]
            await second.async_start()
            assert second.server is not None and second.streams is not None
            assert second.storage.state.account is not None
            assert second.storage.state.account.auth_status == "reauth_required"
            assert second.streams._reconcile_paused is True
            assert second.streams._refresh_handles == {}
            assert second.storage.state.published_cameras == ["9001", "9002"]
            await second.async_stop()

            await second.storage.async_load_or_init()
            await second.storage.async_set_account_auth_status("ok")

            async def _reject_preload(_self: Any, _name: str) -> None:
                from myhome_bridge.go2rtc_client import Go2RtcRequestError

                raise Go2RtcRequestError("preload_enable", "http_404")

            with patch(
                "myhome_bridge.go2rtc_client.Go2RtcClient.async_enable_preload", new=_reject_preload
            ):
                with pytest.raises(RuntimeError, match="go2rtc_preload_unsupported"):
                    await third.async_start()
            assert third.server is None and third.session is None
    finally:
        for app in (first, second, third):
            await app.async_stop()
        await sim.stop()
        await runner.cleanup()


async def _finish_login(svc: Any, *, mode: str, method: str) -> Any:
    if method == "password":
        step = await svc.start_login(mode=mode, phone="9990000001")
        return await svc.submit_password(step.flow_id, "ntk-pass-1")
    step = await svc.start_login(mode=mode, phone="9990000004")
    sms_step = await svc.select_contract(step.flow_id, step.contracts[1].key)
    return await svc.submit_sms(sms_step.flow_id, "2222")


async def _prepare_reauth_pause(env: dict[str, Any], method: str) -> None:
    svc, mgr, storage, sim = env["onboarding"], env["mgr"], env["stack"].storage, env["sim"]
    await _finish_login(svc, mode="connect", method=method)
    await mgr.async_publish("9001")
    sim.state.revoked_tokens.add(storage.state.account.access_token)
    await mgr.async_refresh_camera("9001")
    assert mgr._reconcile_paused is True and mgr._refresh_handles == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["password", "sms"])
@pytest.mark.parametrize("mode", ["connect", "reauth"])
async def test_c23_02_post_replace_durability_syncs_provider_and_early_error_does_not(
    tmp_path: Path, mode: str, method: str
) -> None:
    place_id = 101 if method == "password" else 402
    async with _open_wired_env(tmp_path / "post", place_id=place_id) as env:
        svc, mgr, media, storage = env["onboarding"], env["mgr"], env["media"], env["stack"].storage
        if mode == "reauth":
            await _prepare_reauth_pause(env, method)
        with patch("myhome_bridge.storage.os.fsync", side_effect=_dir_fsync_failure()):
            with pytest.raises(DurabilitySyncError):
                await _finish_login(svc, mode=mode, method=method)

        reloaded = await BridgeStorage(tmp_path / "post" / "data").async_load_or_init()
        assert storage.state.account is not None and reloaded.account is not None
        assert storage.state.account.auth_status == "ok" and reloaded.account.auth_status == "ok"
        assert len(media.catalog.list_cameras()) == 2 and len(mgr.list_cameras()) == 2
        assert mgr._reconcile_paused is False
        if mode == "reauth":
            assert mgr.get_state("9001").preloaded is True and set(mgr._refresh_handles) == {"9001"}

    async with _open_wired_env(tmp_path / "pre", place_id=place_id) as env:
        svc, mgr, media, storage = env["onboarding"], env["mgr"], env["media"], env["stack"].storage
        if mode == "reauth":
            await _prepare_reauth_pause(env, method)
        with patch.object(storage_module, "write_secret_file_atomic", side_effect=OSError("full")):
            with pytest.raises(OSError, match="full"):
                await _finish_login(svc, mode=mode, method=method)
        if mode == "connect":
            assert storage.state.account is None and media.catalog.list_cameras() == []
            assert mgr.list_cameras() == []
        else:
            assert storage.state.account is not None
            assert storage.state.account.auth_status == "reauth_required"
            assert mgr._reconcile_paused is True and mgr._refresh_handles == {}


@pytest.mark.asyncio
async def test_c23_02_post_replace_during_cancel_syncs_provider_consistently(
    tmp_path: Path,
) -> None:
    async with _open_wired_env(tmp_path, place_id=101) as env:
        svc, mgr, media, storage = env["onboarding"], env["mgr"], env["media"], env["stack"].storage
        entered, release = threading.Event(), threading.Event()
        step = await svc.start_login(mode="connect", phone="9990000001")
        submit_task = cancel_task = None
        try:
            fault = _dir_fsync_failure(gate=(entered, release))
            with patch("myhome_bridge.storage.os.fsync", side_effect=fault):
                submit_task = asyncio.create_task(svc.submit_password(step.flow_id, "ntk-pass-1"))
                assert await asyncio.to_thread(entered.wait, 2.0)
                cancel_task = asyncio.create_task(svc.cancel_onboarding(step.flow_id))
                await asyncio.sleep(0.02)
                assert not cancel_task.done()
                release.set()
                cancel_res, submit_res = await asyncio.wait_for(
                    asyncio.gather(cancel_task, submit_task, return_exceptions=True), 3.0
                )
        finally:
            release.set()
            for task in (cancel_task, submit_task):
                if task is not None and not task.done():
                    await asyncio.gather(task, return_exceptions=True)

        assert cancel_res is False
        assert isinstance(submit_res, DurabilitySyncError)
        assert storage.state.account is not None and storage.state.account.auth_status == "ok"
        assert len(media.catalog.list_cameras()) == 2 and len(mgr.list_cameras()) == 2
        assert mgr._reconcile_paused is False


@pytest.mark.asyncio
async def test_c23_03_late_old_401_preserves_reauth_while_current_401_and_disconnect_work(
    tmp_path: Path,
) -> None:
    entered, release = asyncio.Event(), asyncio.Event()
    orig_video = OperatorSimulator._handle_camera_video
    old_auth: str | None = None

    async def _delayed_old_video(self_sim: OperatorSimulator, request: web.Request) -> web.Response:
        if (
            old_auth is not None
            and request.headers.get("Authorization") == old_auth
            and request.match_info["camera_id"] == "9002"
        ):
            entered.set()
            await release.wait()
            return web.json_response({"errorCode": "401"}, status=401)
        return await orig_video(self_sim, request)

    with patch.object(OperatorSimulator, "_handle_camera_video", new=_delayed_old_video):
        async with _open_wired_env(tmp_path, place_id=101) as env:
            svc, mgr, media = env["onboarding"], env["mgr"], env["media"]
            storage, sim = env["stack"].storage, env["sim"]
            pending = None
            try:
                await _login_password(svc, "9990000001", "ntk-pass-1")
                await mgr.async_publish("9001")
                old_auth = "Bearer " + storage.state.account.access_token
                pending = asyncio.create_task(mgr.async_prepare_preview("9002"))
                await asyncio.wait_for(entered.wait(), 2.0)

                done = await _login_password(svc, "9990000001", "ntk-pass-1", mode="reauth")
                assert done.step == "done" and len(mgr._refresh_handles) == 1
                release.set()
                outcome = (await asyncio.gather(pending, return_exceptions=True))[0]
                assert isinstance(outcome, RuntimeError)
                assert storage.state.account is not None
                assert storage.state.account.auth_status == "ok"
                assert mgr._reconcile_paused is False and len(mgr._refresh_handles) == 1
                assert media.last_sync_error is None

                # Fresh preview on 9002 works with new credentials.
                _, pid = await mgr.async_prepare_preview("9002")
                await mgr.async_release_preview("9002", preview_id=pid)

                # Current 401 still triggers reauth pause cleanly.
                sim.state.revoked_tokens.add(storage.state.account.access_token)
                await mgr.async_refresh_camera("9001")
                assert storage.state.account.auth_status == "reauth_required"
                assert mgr._reconcile_paused is True and mgr._refresh_handles == {}

                # Clean disconnect clears account and preloads without late side effects.
                await svc.disconnect_account()
                assert storage.state.account is None and mgr.list_cameras() == []
                assert env["preloads"] == set() and mgr._refresh_handles == {}
            finally:
                release.set()
                if pending is not None:
                    await asyncio.gather(pending, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("reconcile_flag", [False, True])
async def test_c23_03_reverse_order_slow_catalog_does_not_unpause_actual_401(
    tmp_path: Path, reconcile_flag: bool
) -> None:
    entered, release = asyncio.Event(), asyncio.Event()
    orig_pub = OperatorSimulator._handle_public_cameras
    gate = False

    async def _slow_pub(self_sim: OperatorSimulator, request: web.Request) -> web.Response:
        resp = await orig_pub(self_sim, request)
        if gate:
            entered.set()
            await release.wait()
        return resp

    with patch.object(OperatorSimulator, "_handle_public_cameras", new=_slow_pub):
        async with _open_wired_env(tmp_path, place_id=101) as env:
            svc, mgr, media = env["onboarding"], env["mgr"], env["media"]
            storage, sim = env["stack"].storage, env["sim"]
            sync_task = None
            try:
                await _login_password(svc, "9990000001", "ntk-pass-1")
                await mgr.async_publish("9001")
                gate = True
                sync_task = asyncio.create_task(media.async_sync_catalog(reconcile=reconcile_flag))
                await asyncio.wait_for(entered.wait(), 2.0)

                sim.state.revoked_tokens.add(storage.state.account.access_token)
                sim.state.video_requests.clear()
                await mgr.async_refresh_camera("9001")
                assert storage.state.account.auth_status == "reauth_required"
                assert mgr._reconcile_paused is True and mgr._refresh_handles == {}

                gate = False
                release.set()
                assert await asyncio.wait_for(sync_task, 2.0) is None
                assert storage.state.account.auth_status == "reauth_required"
                assert mgr._reconcile_paused is True and mgr._refresh_handles == {}
                assert media._retry_handle is None and media.last_sync_error == "reauth_required"
                assert len(sim.state.video_requests) == 1

                # Direct reconcile while paused must not call /video either.
                await mgr.async_reconcile()
                assert len(sim.state.video_requests) == 1 and mgr._reconcile_paused is True

                # Subsequent reauth restores cameras and timers cleanly.
                env["preloads"].clear()
                await _login_password(svc, "9990000001", "ntk-pass-1", mode="reauth")
                assert storage.state.account.auth_status == "ok"
                assert mgr._reconcile_paused is False and set(mgr._refresh_handles) == {"9001"}
                assert mgr.stream_name("9001") in env["preloads"]
            finally:
                gate = False
                release.set()
                if sync_task is not None and not sync_task.done():
                    await asyncio.gather(sync_task, return_exceptions=True)


@pytest.mark.asyncio
async def test_qa23_01_late_refresh_401_same_camera_preserves_reauth_and_preview(
    tmp_path: Path,
) -> None:
    entered, release = asyncio.Event(), asyncio.Event()
    held_token: list[str | None] = [None]
    orig_video = OperatorSimulator._handle_camera_video

    async def _delayed_refresh(self_sim: OperatorSimulator, request: web.Request) -> web.Response:
        if held_token[0] and request.headers.get("Authorization") == f"Bearer {held_token[0]}":
            entered.set()
            await asyncio.wait_for(release.wait(), 3.0)
        return await orig_video(self_sim, request)

    with patch.object(OperatorSimulator, "_handle_camera_video", new=_delayed_refresh):
        async with _open_wired_env(tmp_path, place_id=101) as env:
            svc, mgr = env["onboarding"], env["mgr"]
            storage, sim = env["stack"].storage, env["sim"]
            old_task = reauth_task = None
            try:
                await _login_password(svc, "9990000001", "ntk-pass-1")
                await mgr.async_publish("9001")
                old_token = storage.state.account.access_token
                held_token[0] = old_token
                old_task = asyncio.create_task(mgr.async_refresh_camera("9001"))
                await asyncio.wait_for(entered.wait(), 2.0)
                sim.state.revoked_tokens.add(old_token)
                reauth_task = asyncio.create_task(
                    _login_password(svc, "9990000001", "ntk-pass-1", mode="reauth")
                )
                await _wait_until(lambda: storage.state.account.access_token != old_token)
                release.set()
                _, done = await asyncio.wait_for(asyncio.gather(old_task, reauth_task), 3.0)
                await _assert_reauthed_ok(
                    mgr, storage, tmp_path / "data", done, old_token=old_token, preview_cam="9001"
                )
                assert mgr.get_state("9001").status == "ready"
                sim.state.revoked_tokens.add(storage.state.account.access_token)
                await mgr.async_refresh_camera("9001")
                assert storage.state.account.auth_status == "reauth_required"
                assert mgr._reconcile_paused is True and mgr._refresh_handles == {}
            finally:
                release.set()
                await asyncio.gather(
                    *[t for t in (old_task, reauth_task) if t is not None], return_exceptions=True
                )


async def _assert_reauthed_ok(
    mgr: Any,
    storage: BridgeStorage,
    data_dir: Path,
    done: Any,
    *,
    old_token: str,
    preview_cam: str,
) -> None:
    reloaded = await BridgeStorage(data_dir).async_load_or_init()
    assert done.step == "done" and done.account is not None
    assert storage.state.account is not None and reloaded.account is not None
    assert done.account.auth_status == storage.state.account.auth_status == "ok"
    assert reloaded.account.auth_status == "ok"
    assert storage.state.account.access_token != old_token
    assert mgr._reconcile_paused is False and set(mgr._refresh_handles) == {"9001"}
    _, pid = await mgr.async_prepare_preview(preview_cam)
    await mgr.async_release_preview(preview_cam, preview_id=pid)


def _slow_fsync_gate(
    phase: str, gate: list[bool], entered: threading.Event, release: threading.Event
) -> Any:
    orig_fsync = os.fsync

    def _gate_fsync(fd: int) -> None:
        matched = (
            stat.S_ISDIR(os.fstat(fd).st_mode)
            if phase == "after_replace"
            else stat.S_ISREG(os.fstat(fd).st_mode)
        )
        if gate[0] and matched:
            entered.set()
            release.wait(5.0)
        orig_fsync(fd)

    return _gate_fsync


async def _run_write_overlap(
    env: dict[str, Any],
    cfg: tuple[str, str, bool],
    held: list[str | None],
    req_ent: asyncio.Event,
    req_rel: asyncio.Event,
) -> tuple[Any, str]:
    method, phase, late_401 = cfg
    svc, mgr, sim, storage = env["onboarding"], env["mgr"], env["sim"], env["stack"].storage
    await _finish_login(svc, mode="connect", method=method)
    await mgr.async_publish("9001")
    old_token = storage.state.account.access_token
    held[0] = old_token
    refresh = asyncio.create_task(mgr.async_refresh_camera("9001"))
    reauth = None
    queued, gate = asyncio.Event(), [False]
    wr_ent, wr_rel = threading.Event(), threading.Event()
    orig_set_status = storage.async_set_account_auth_status

    async def _obs_status(status: str, *args: Any, **kwargs: Any) -> Any:
        if status == "reauth_required":
            queued.set()
        return await orig_set_status(status, *args, **kwargs)

    try:
        await asyncio.wait_for(req_ent.wait(), 2.0)
        if late_401:
            sim.state.revoked_tokens.add(old_token)
        gate[0] = True
        fs_gate = _slow_fsync_gate(phase, gate, wr_ent, wr_rel)
        with (
            patch.object(storage_module.os, "fsync", side_effect=fs_gate),
            patch.object(storage, "async_set_account_auth_status", new=_obs_status),
        ):
            reauth = asyncio.create_task(_finish_login(svc, mode="reauth", method=method))
            assert await asyncio.to_thread(wr_ent.wait, 2.0)
            req_rel.set()
            if late_401:
                await asyncio.wait_for(queued.wait(), 2.0)
            else:
                await asyncio.wait_for(asyncio.shield(refresh), 2.0)
            gate[0] = False
            wr_rel.set()
            _, done = await asyncio.wait_for(asyncio.gather(refresh, reauth), 4.0)
        return done, old_token
    finally:
        gate[0] = False
        wr_rel.set()
        req_rel.set()
        tasks = [t for t in (refresh, reauth) if t is not None]
        await asyncio.gather(*tasks, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["password", "sms"])
@pytest.mark.parametrize("phase", ["before_replace", "after_replace"])
@pytest.mark.parametrize("late_401", [False, True])
async def test_qa23_02_queued_401_during_reauth_write_does_not_poison_new_account(
    tmp_path: Path, method: str, phase: str, late_401: bool
) -> None:
    req_ent, req_rel = asyncio.Event(), asyncio.Event()
    held: list[str | None] = [None]
    orig_video = OperatorSimulator._handle_camera_video

    async def _slow_video(self_sim: OperatorSimulator, request: web.Request) -> web.Response:
        if held[0] and request.headers.get("Authorization") == f"Bearer {held[0]}":
            req_ent.set()
            await asyncio.wait_for(req_rel.wait(), 4.0)
        return await orig_video(self_sim, request)

    with patch.object(OperatorSimulator, "_handle_camera_video", new=_slow_video):
        async with _open_wired_env(tmp_path, place_id=101 if method == "password" else 402) as env:
            done, old_token = await _run_write_overlap(
                env, (method, phase, late_401), held, req_ent, req_rel
            )
            await _assert_reauthed_ok(
                env["mgr"],
                env["stack"].storage,
                tmp_path / "data",
                done,
                old_token=old_token,
                preview_cam="9002",
            )


@pytest.mark.asyncio
async def test_qa23_02_failed_pre_replace_reauth_and_waf_status_guard(tmp_path: Path) -> None:
    async with _open_wired_env(tmp_path, place_id=101) as env:
        svc, mgr, storage, sim = env["onboarding"], env["mgr"], env["stack"].storage, env["sim"]
        await _login_password(svc, "9990000001", "ntk-pass-1")
        await mgr.async_publish("9001")
        old_tok = storage.state.account.access_token
        stale_epoch = storage.account_epoch
        sim.state.revoked_tokens.add(old_tok)
        with patch.object(storage_module, "write_secret_file_atomic", side_effect=OSError("io")):
            with pytest.raises(OSError, match="io"):
                await _login_password(svc, "9990000001", "ntk-pass-1", mode="reauth")
        # Failed pre-replace reauth keeps old token, so actual 401 pauses and persists status.
        await mgr.async_refresh_camera("9001")
        assert storage.state.account is not None
        assert storage.state.account.auth_status == "reauth_required"
        assert mgr._reconcile_paused is True and mgr._refresh_handles == {}

        # Successful reauth advances account_epoch; stale waf_blocked / epoch writes are ignored.
        await _login_password(svc, "9990000001", "ntk-pass-1", mode="reauth")
        assert storage.account_epoch > stale_epoch
        res = await storage.async_set_account_auth_status(
            "waf_blocked", expected_access_token=old_tok, expected_account_epoch=stale_epoch
        )
        assert res is not None and res.auth_status == "ok"
