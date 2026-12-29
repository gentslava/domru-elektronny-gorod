"""Stream lifecycle: token-owned preview leases, NVR preloads, and owned refresh tasks."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
import logging

from ._stream_models import (
    AudioMode,
    CameraDescriptor,
    CameraRuntimeState,
    StreamLeaseTracker,
    StreamRefreshTracker,
    apply_stream_info,
    build_ffmpeg_source,
    failure_meta_for,
    reset_idle_state,
    retry_delay_for,
    resolve_rtsp_url,
    sync_camera_states,
    teardown_go2rtc_stream,
)
from .go2rtc_client import Go2RtcClient, Go2RtcRequestError
from .storage import BridgeStorage, DurabilitySyncError, WriteHooks

__all__ = [
    "AudioMode",
    "BridgeStreamManager",
    "CameraDescriptor",
    "CameraRuntimeState",
    "build_ffmpeg_source",
]

_LOGGER = logging.getLogger(__name__)
_SWEEP_INTERVAL = 5.0
_RETRY_DELAYS = (2.0, 5.0, 15.0, 30.0)


class BridgeStreamManager:
    """Own go2rtc streams, NVR preloads, token-based preview refs, and refresh tasks."""

    def __init__(
        self,
        *,
        storage: BridgeStorage,
        client: Go2RtcClient,
        source_provider: Callable[[str], Awaitable[str]],
        refresh_interval: float,
        retry_delays: tuple[float, ...] = _RETRY_DELAYS,
    ) -> None:
        self._storage = storage
        self._client = client
        self._source_provider = source_provider
        self._refresh_interval = refresh_interval
        self._retry_delays = retry_delays or _RETRY_DELAYS
        self._cameras: dict[str, CameraDescriptor] = {}
        self._states: dict[str, CameraRuntimeState] = {}
        self._leases = StreamLeaseTracker()
        self._refreshes = StreamRefreshTracker()
        self._refresh_handles = self._refreshes.handles
        self._refresh_tasks = self._refreshes.tasks
        self._camera_locks: dict[str, asyncio.Lock] = {}
        self._retry_attempts: dict[str, int] = {}
        self._last_failure_meta: dict[str, tuple[bool, float | None]] = {}
        self._reconcile_paused = False
        self._preload_supported = True
        self._started = False
        self._stopping = False
        self._generation = 0
        self._lifecycle_lock = asyncio.Lock()
        self._sweep_task: asyncio.Task[None] | None = None

    def register_cameras(self, cameras: list[CameraDescriptor]) -> None:
        """Register active cameras from provider (empty in default production D1)."""
        sync_camera_states(
            self._cameras,
            self._states,
            self._camera_locks,
            cameras,
            prefix=f"mhb_{self._storage.state.instance_id}_",
            published=set(self._storage.state.published_cameras),
        )

    def get_camera(self, camera_id: str) -> CameraDescriptor | None:
        return self._cameras.get(camera_id)

    def list_cameras(self) -> list[CameraDescriptor]:
        return list(self._cameras.values())

    def get_state(self, camera_id: str) -> CameraRuntimeState:
        return self._states[camera_id]

    def stream_name(self, camera_id: str) -> str:
        return self._states[camera_id].stream_name

    def rtsp_url(
        self,
        camera_id: str,
        *,
        rtsp_host: str | None,
        rtsp_port: int | None,
        include_credentials: bool,
    ) -> str | None:
        """Return RTSP URL only when public RTSP host & port are configured."""
        return resolve_rtsp_url(
            self._states[camera_id],
            self._storage.state.rtsp,
            rtsp_host=rtsp_host,
            rtsp_port=rtsp_port,
            include_credentials=include_credentials,
        )

    async def async_start(self) -> None:
        """Start periodic lease sweeper and reconcile published streams."""
        if self._started:
            return
        self._stopping, self._started = False, True
        self._sweep_task = asyncio.create_task(self._sweep_loop())
        await self.async_reconcile()

    async def _cancel_all_refreshes(self) -> None:
        await self._refreshes.cancel_all()

    async def async_stop(self) -> None:
        """Cancel timers, join all refresh/sweeper tasks, and clean go2rtc streams."""
        self._started, self._stopping = False, True
        self._generation += 1
        await self._cancel_all_refreshes()
        if self._sweep_task is not None:
            self._sweep_task.cancel()
            await asyncio.gather(self._sweep_task, return_exceptions=True)
            self._sweep_task = None
        async with self._lifecycle_lock:
            await self._cleanup_streams_locked(drop_published=False)

    def abort_pending_publishes(self) -> None:
        """Invalidate in-flight publish operations without tearing down active streams yet."""
        self._generation += 1

    def _is_active(self, camera_id: str, gen: int) -> bool:
        return not self._stopping and gen == self._generation and camera_id in self._cameras

    def _ensure_active(self, camera_id: str, gen: int) -> None:
        if self._stopping:
            raise RuntimeError("stream_manager_stopping")
        if gen != self._generation or camera_id not in self._cameras:
            raise RuntimeError("stream_manager_revoked")

    async def async_revoke_all(self, *, clear_cameras: bool = True) -> None:
        """Cancel timers/refresh tasks and drop active streams across generations."""
        self._generation += 1
        await self._cancel_all_refreshes()
        async with self._lifecycle_lock:
            self._generation += 1
            if clear_cameras:
                self._cameras.clear()
            await self._cleanup_streams_locked(drop_published=True)

    async def _cleanup_streams_locked(self, *, drop_published: bool) -> None:
        for cam_id, state in self._states.items():
            async with self._camera_locks[cam_id]:
                self._leases.clear_camera(cam_id)
                state.active_preview_clients = 0
                if drop_published:
                    state.published = False
                await teardown_go2rtc_stream(self._client, state.stream_name)
                state.preloaded = state.producer_active = False
                if drop_published:
                    state.status, state.last_error = "idle", None

    async def _drop_orphan_preloads(
        self, active_preloads: set[str], prefix: str, desired_streams: set[str]
    ) -> None:
        for name in active_preloads:
            if name.startswith(prefix) and name not in desired_streams:
                await teardown_go2rtc_stream(self._client, name)

    def set_reconcile_paused(self, paused: bool) -> None:
        """Pause or resume background stream reconciliation (e.g. during reauth_required)."""
        self._reconcile_paused = paused

    def pause_all_refreshes(self) -> None:
        """Cancel all pending background refresh timers without clearing NVR selections."""
        self._refreshes.pause_all()

    async def async_drop_camera(self, camera_id: str, *, unpersist: bool = True) -> None:
        """Remove a confirmed-lost camera, stopping its timers, streams, and persistence."""
        lock = self._camera_locks.setdefault(camera_id, asyncio.Lock())
        self._cancel_refresh(camera_id)
        await self._refreshes.cancel_camera_task(camera_id)
        async with lock:
            durability_err: DurabilitySyncError | None = None
            if unpersist and camera_id in self._storage.state.published_cameras:
                try:
                    await self._storage.async_set_published(camera_id, False)
                except DurabilitySyncError as err:
                    durability_err = err
            self._cancel_refresh(camera_id)
            self._cameras.pop(camera_id, None)
            self._leases.clear_camera(camera_id)
            self._retry_attempts.pop(camera_id, None)
            self._last_failure_meta.pop(camera_id, None)
            state = self._states.pop(camera_id, None)
            if state is not None:
                await teardown_go2rtc_stream(self._client, state.stream_name)
            if durability_err is not None:
                raise durability_err

    async def _reconcile_camera_locked(self, cam_id: str, gen: int) -> bool:
        try:
            await self.async_publish(cam_id, persist=False)
            return True
        except RuntimeError:
            if self._stopping or gen != self._generation or self._reconcile_paused:
                return False
            retryable, _ = self._last_failure_meta.get(cam_id, (False, None))
            if not retryable:
                raise
            async with self._camera_locks[cam_id]:
                if self._stopping or gen != self._generation or self._reconcile_paused:
                    return False
                if cam_id in self._cameras:
                    self._states[cam_id].published = True
                    self._schedule_retry_locked(cam_id)
            return True

    async def _reconcile_published_locked(self, published_ids: set[str], gen: int) -> None:
        if self._reconcile_paused:
            return
        for cam_id in self._storage.state.published_cameras:
            if self._stopping or gen != self._generation or self._reconcile_paused:
                return
            if cam_id in published_ids and cam_id in self._cameras:
                if not await self._reconcile_camera_locked(cam_id, gen):
                    return

    async def async_reconcile(self) -> None:
        """Restore persisted NVR published streams and drop orphaned instance preloads."""
        async with self._lifecycle_lock:
            gen = self._generation
            if self._stopping:
                return
            published_ids = set(self._storage.state.published_cameras)
            prefix = f"mhb_{self._storage.state.instance_id}_"
            desired = {f"{prefix}{cid}" for cid in published_ids if cid in self._cameras}
            try:
                active_preloads = await self._client.async_list_preloads()
                self._preload_supported = True
            except Go2RtcRequestError as err:
                if err.category == "http_404":
                    self._preload_supported = False
                return
            if self._stopping or gen != self._generation:
                return
            await self._drop_orphan_preloads(active_preloads, prefix, desired)
            await self._reconcile_published_locked(published_ids, gen)

    async def _cleanup_revoked_publish_locked(
        self, camera_id: str, gen: int, *, undo_preload: bool = False, raise_err: bool = True
    ) -> None:
        if self._is_active(camera_id, gen):
            return
        state = self._states[camera_id]
        state.published = state.preloaded = False
        if undo_preload:
            try:
                await self._client.async_disable_preload(state.stream_name)
            except Go2RtcRequestError:
                pass
        await self._cleanup_if_unused_locked(camera_id)
        if raise_err:
            raise RuntimeError("stream_manager_revoked")

    async def _enable_preload_locked(self, camera_id: str) -> None:
        state = self._states[camera_id]
        try:
            await self._client.async_enable_preload(state.stream_name)
        except Go2RtcRequestError as err:
            unsupported = err.category == "http_404"
            if unsupported:
                self._preload_supported = False
            self._last_failure_meta[camera_id] = (not unsupported, None)
            msg = "go2rtc_preload_unsupported" if unsupported else err.category
            state.status, state.last_error = (msg if unsupported else "error"), msg
            raise RuntimeError(msg) from err

    async def _persist_published_locked(self, camera_id: str, gen: int) -> None:
        hooks = WriteHooks(before_write=lambda: self._ensure_active(camera_id, gen))
        state = self._states[camera_id]
        try:
            await self._storage.async_set_published(camera_id, True, hooks=hooks)
        except BaseException as err:
            if isinstance(err, DurabilitySyncError) and self._is_active(camera_id, gen):
                state.published, state.preloaded, state.status = True, True, "ready"
                self._schedule_refresh(camera_id, self._refresh_interval)
            else:
                await self._cleanup_revoked_publish_locked(
                    camera_id, -1, undo_preload=True, raise_err=False
                )
            raise

    async def async_publish(self, camera_id: str, *, persist: bool = True) -> CameraRuntimeState:
        """Explicitly publish camera for NVR RTSP with mandatory go2rtc preload."""
        if camera_id not in self._cameras:
            raise KeyError(camera_id)
        gen = self._generation
        async with self._camera_locks[camera_id]:
            self._ensure_active(camera_id, gen)
            state = self._states[camera_id]
            if not await self._apply_source_locked(camera_id):
                await self._cleanup_revoked_publish_locked(camera_id, gen)
                raise RuntimeError(state.last_error or "source_apply_failed")
            await self._cleanup_revoked_publish_locked(camera_id, gen)
            await self._enable_preload_locked(camera_id)
            await self._cleanup_revoked_publish_locked(camera_id, gen, undo_preload=True)
            if persist:
                await self._persist_published_locked(camera_id, gen)
            await self._cleanup_revoked_publish_locked(camera_id, gen, undo_preload=True)
            state.published, state.preloaded, state.status = True, True, "ready"
            self._schedule_refresh(camera_id, self._refresh_interval)
            await self._sync_info_locked(camera_id)
            return state

    async def async_unpublish(self, camera_id: str) -> CameraRuntimeState:
        """Disable NVR preload for camera while preserving active preview if open."""
        if camera_id not in self._cameras:
            raise KeyError(camera_id)
        async with self._camera_locks[camera_id]:
            state = self._states[camera_id]
            durability_err: DurabilitySyncError | None = None
            try:
                await self._storage.async_set_published(camera_id, False)
            except DurabilitySyncError as err:
                durability_err = err
            self._cancel_refresh(camera_id)
            state.published = state.preloaded = False
            try:
                await self._client.async_disable_preload(state.stream_name)
                await self._cleanup_if_unused_locked(camera_id)
            except Go2RtcRequestError as err:
                state.last_error = err.category
            if durability_err is not None:
                raise durability_err
            return state

    def _update_preview_count(self, camera_id: str) -> None:
        self._states[camera_id].active_preview_clients = self._leases.preview_count(camera_id)

    async def _cleanup_if_unused_locked(self, camera_id: str) -> None:
        state = self._states[camera_id]
        self._update_preview_count(camera_id)
        if state.published or self._leases.has_active(camera_id):
            return
        self._leases.prep.pop(camera_id, None)
        try:
            await self._client.async_delete_stream(state.stream_name)
        except Go2RtcRequestError:
            pass
        reset_idle_state(state, self._cameras.get(camera_id))

    async def _ensure_preview_ready_locked(
        self, camera_id: str, gen: int, cleanup: Callable[[], object]
    ) -> CameraRuntimeState:
        state = self._states[camera_id]
        if not state.published and state.status != "ready":
            if not await self._apply_source_locked(camera_id):
                cleanup()
                self._ensure_active(camera_id, gen)
                raise RuntimeError(state.last_error or "preview_source_failed")
        return state

    async def async_prepare_preview(self, camera_id: str) -> tuple[CameraRuntimeState, str]:
        """Prepare stream under a unique per-preview HTTP lease without sticky refcount."""
        if camera_id not in self._cameras:
            raise KeyError(camera_id)
        gen = self._generation
        async with self._camera_locks[camera_id]:
            self._ensure_active(camera_id, gen)
            preview_id = self._leases.add_prep(camera_id)
            state = await self._ensure_preview_ready_locked(
                camera_id, gen, lambda: self._leases.drop_prep(camera_id, preview_id)
            )
            await self._sync_info_locked(camera_id)
            return state, preview_id

    async def async_acquire_transport(
        self, camera_id: str, *, preview_id: str | None = None
    ) -> str:
        """Acquire a unique preview transport lease token (WS or MP4)."""
        if camera_id not in self._cameras:
            raise KeyError(camera_id)
        gen = self._generation
        async with self._camera_locks[camera_id]:
            self._ensure_active(camera_id, gen)
            lease_id = self._leases.add_transport(camera_id, preview_id=preview_id)
            try:
                await self._ensure_preview_ready_locked(
                    camera_id, gen, lambda: self._leases.remove_transport(camera_id, lease_id)
                )
            finally:
                self._update_preview_count(camera_id)
            await self._sync_info_locked(camera_id)
            return lease_id

    async def async_release_transport(self, camera_id: str, lease_id: str) -> None:
        """Release one transport lease token; clean up stream only if no consumer remains."""
        if camera_id not in self._cameras:
            return
        async with self._camera_locks[camera_id]:
            self._leases.remove_transport(camera_id, lease_id)
            await self._cleanup_if_unused_locked(camera_id)

    async def async_touch_hls_session(
        self, camera_id: str, session_id: str, *, preview_id: str | None = None
    ) -> None:
        """Ensure stream exists and bump short-lived HLS session lease."""
        if camera_id not in self._cameras:
            raise KeyError(camera_id)
        gen = self._generation
        async with self._camera_locks[camera_id]:
            self._ensure_active(camera_id, gen)
            self._leases.touch_hls(camera_id, session_id, preview_id=preview_id)
            try:
                await self._ensure_preview_ready_locked(
                    camera_id, gen, lambda: self._leases.remove_hls(camera_id, (session_id,))
                )
            finally:
                self._update_preview_count(camera_id)

    async def async_release_preview(
        self,
        camera_id: str,
        *,
        preview_id: str | None = None,
        hls_session_ids: tuple[str, ...] = (),
    ) -> None:
        """Drop only the specified preview lease and its HLS sessions."""
        if camera_id not in self._cameras:
            return
        async with self._camera_locks[camera_id]:
            self._leases.drop_prep(camera_id, preview_id)
            self._leases.remove_hls(camera_id, hls_session_ids)
            await self._cleanup_if_unused_locked(camera_id)

    def _schedule_retry_locked(self, camera_id: str) -> None:
        retryable, min_delay = self._last_failure_meta.get(camera_id, (True, None))
        if not retryable or self._reconcile_paused:
            self._cancel_refresh(camera_id)
            return
        attempt = self._retry_attempts.get(camera_id, 0)
        self._retry_attempts[camera_id] = attempt + 1
        delay = retry_delay_for(attempt, self._retry_delays, min_delay=min_delay)
        self._schedule_refresh(camera_id, delay)

    async def _revoke_failed_preload_locked(self, camera_id: str, gen: int) -> bool:
        await self._cleanup_revoked_publish_locked(
            camera_id, gen, undo_preload=True, raise_err=False
        )
        return False

    async def _restore_refresh_preload_locked(self, camera_id: str, gen: int) -> bool:
        state = self._states[camera_id]
        if state.preloaded:
            return True
        ok = False
        try:
            await self._enable_preload_locked(camera_id)
            ok = True
        except RuntimeError:
            ok = False
        if not self._is_active(camera_id, gen):
            return await self._revoke_failed_preload_locked(camera_id, gen)
        if ok:
            state.preloaded = True
        return ok

    async def async_refresh_camera(self, camera_id: str) -> CameraRuntimeState:
        """Rotate upstream source URL via PATCH without changing client RTSP address."""
        if camera_id not in self._cameras:
            raise KeyError(camera_id)
        gen = self._generation
        async with self._camera_locks[camera_id]:
            if not self._is_active(camera_id, gen):
                return self._states[camera_id]
            state = self._states[camera_id]
            ok = await self._apply_source_locked(camera_id)
            if ok and state.published and self._is_active(camera_id, gen):
                ok = await self._restore_refresh_preload_locked(camera_id, gen)
            if not self._is_active(camera_id, gen):
                return state
            if ok and state.published:
                self._retry_attempts.pop(camera_id, None)
                self._schedule_refresh(camera_id, self._refresh_interval)
            elif not ok and state.published:
                self._schedule_retry_locked(camera_id)
            await self._sync_info_locked(camera_id)
            return state

    async def async_snapshot_camera(self, camera_id: str) -> CameraRuntimeState:
        """Refresh runtime metrics for status reporting."""
        async with self._camera_locks[camera_id]:
            await self._sync_info_locked(camera_id)
            return self._states[camera_id]

    async def _apply_source_locked(self, camera_id: str) -> bool:
        gen = self._generation
        if self._stopping:
            return False
        cam = self._cameras[camera_id]
        state = self._states[camera_id]
        try:
            upstream_url = await self._source_provider(camera_id)
        except Exception as err:
            state.status = "error"
            state.last_error = f"provider_{type(err).__name__}"
            self._last_failure_meta[camera_id] = failure_meta_for(err)
            return False
        if not isinstance(upstream_url, str) or not upstream_url.strip():
            state.status = "error"
            state.last_error = "provider_EmptyStreamUrlError"
            self._last_failure_meta[camera_id] = (True, None)
            return False
        if self._stopping or gen != self._generation:
            return False
        mode = cam.resolved_audio_mode()
        source = build_ffmpeg_source(upstream_url, has_audio=cam.has_audio, audio_mode=mode)
        try:
            await self._client.async_patch_stream(state.stream_name, source)
        except Go2RtcRequestError as err:
            state.status, state.last_error = "error", err.category
            self._last_failure_meta[camera_id] = (True, None)
            return False
        if self._stopping or gen != self._generation:
            return False
        self._last_failure_meta.pop(camera_id, None)
        state.refresh_count += 1
        state.last_refresh_at = datetime.now(UTC).isoformat()
        state.last_error, state.status = None, "ready"
        if mode == "auto":
            state.has_audio, state.audio_mode = None, "auto"
        return True

    async def _sync_info_locked(self, camera_id: str) -> None:
        if self._stopping:
            return
        state = self._states[camera_id]
        try:
            info = await self._client.async_get_stream(state.stream_name)
        except Go2RtcRequestError:
            return
        apply_stream_info(state, self._cameras.get(camera_id), info)

    def _spawn_refresh(self, camera_id: str) -> None:
        if self._started and not self._stopping:
            self._refreshes.spawn(camera_id, self.async_refresh_camera)

    def _schedule_refresh(self, camera_id: str, delay: float) -> None:
        self._cancel_refresh(camera_id)
        if self._started and not self._stopping and camera_id in self._cameras:
            self._refreshes.schedule(camera_id, delay, self._spawn_refresh)

    def _cancel_refresh(self, camera_id: str) -> None:
        self._refreshes.cancel_handle(camera_id)

    async def _sweep_loop(self) -> None:
        while self._started and not self._stopping:
            await asyncio.sleep(_SWEEP_INTERVAL)
            for cid in list(self._cameras):
                async with self._camera_locks[cid]:
                    if cid in self._cameras and not self._leases.has_active(cid):
                        await self._cleanup_if_unused_locked(cid)
