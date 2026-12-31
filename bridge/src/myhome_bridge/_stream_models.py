"""Shared stream descriptors, runtime state models, and pure lease/retry helpers."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
import secrets
import time
from typing import Any, Literal

from .go2rtc_client import Go2RtcClient, Go2RtcRequestError, build_rtsp_url
from .storage import RtspCredentials

AudioMode = Literal["auto", "aac", "none"]
_PREP_LEASE_TTL = 15.0
_HLS_LEASE_TTL = 30.0


@dataclass(frozen=True)
class CameraDescriptor:
    """Static metadata describing one camera exposed by the bridge."""

    camera_id: str
    name: str
    has_audio: bool | None = None
    provider: str = "fixture"
    audio_mode: AudioMode | None = None

    def resolved_audio_mode(self) -> AudioMode:
        """Return explicit audio mode or auto when upstream tracks are unknown."""
        if self.audio_mode is not None:
            return self.audio_mode
        if self.has_audio is True:
            return "aac"
        if self.has_audio is False:
            return "none"
        return "auto"


@dataclass
class CameraRuntimeState:
    """Mutable per-camera runtime status without upstream URL secrets."""

    camera_id: str
    stream_name: str
    published: bool = False
    preloaded: bool = False
    producer_active: bool = False
    consumer_count: int = 0
    status: str = "idle"
    last_error: str | None = None
    refresh_count: int = 0
    last_refresh_at: str | None = None
    active_preview_clients: int = 0
    has_audio: bool | None = None
    audio_mode: AudioMode = "auto"


def build_ffmpeg_source(
    upstream_url: str,
    *,
    has_audio: bool | None = None,
    audio_mode: AudioMode | None = None,
) -> str:
    """Format go2rtc ffmpeg source honoring explicit or auto-detected audio mode."""
    if audio_mode == "none" or (audio_mode is None and has_audio is False):
        return f"ffmpeg:{upstream_url}#video=copy"
    return f"ffmpeg:{upstream_url}#video=copy#audio=aac"


def has_unexpired(bucket: dict[str, dict[str, float]], camera_id: str, t_now: float) -> bool:
    """Drop expired lease keys and return whether any active lease remains."""
    leases = bucket.get(camera_id)
    if not leases:
        return False
    for key, exp in list(leases.items()):
        if exp <= t_now:
            leases.pop(key, None)
    return bool(leases)


def drop_lease_keys(
    bucket: dict[str, dict[str, float]], camera_id: str, keys: tuple[str, ...]
) -> None:
    """Remove specified lease keys for camera_id, pruning empty buckets."""
    entry = bucket.get(camera_id)
    if entry is None:
        return
    for key in keys:
        entry.pop(key, None)
    if not entry:
        bucket.pop(camera_id, None)


def retry_delay_for(
    attempt: int, delays: tuple[float, ...], *, min_delay: float | None = None
) -> float:
    """Return bounded retry delay for failure attempt, honoring any minimum floor."""
    idx = min(max(attempt, 0), len(delays) - 1)
    base = delays[idx]
    if min_delay is None or min_delay <= base:
        return base
    return min_delay


def failure_meta_for(err: Exception) -> tuple[bool, float | None]:
    """Extract (retryable, min_delay) classification metadata from a provider error."""
    retryable = bool(getattr(err, "retryable", True))
    raw_delay = getattr(err, "retry_delay", None)
    min_delay = float(raw_delay) if isinstance(raw_delay, (int, float)) else None
    return retryable, min_delay


def sync_camera_states(
    cameras_map: dict[str, CameraDescriptor],
    states_map: dict[str, CameraRuntimeState],
    locks_map: dict[str, asyncio.Lock],
    cameras: list[CameraDescriptor],
    *,
    prefix: str,
    published: set[str],
) -> None:
    """Update active camera registry and runtime state descriptors in place."""
    cameras_map.clear()
    for cam in cameras:
        cameras_map[cam.camera_id] = cam
        mode = cam.resolved_audio_mode()
        state = states_map.get(cam.camera_id)
        if state is None:
            states_map[cam.camera_id] = CameraRuntimeState(
                cam.camera_id,
                f"{prefix}{cam.camera_id}",
                published=cam.camera_id in published,
                has_audio=cam.has_audio,
                audio_mode=mode,
            )
        else:
            state.published = cam.camera_id in published
            if mode != "auto":
                state.has_audio, state.audio_mode = cam.has_audio, mode
        locks_map.setdefault(cam.camera_id, asyncio.Lock())


def resolve_rtsp_url(
    state: CameraRuntimeState,
    rtsp: RtspCredentials,
    *,
    rtsp_host: str | None,
    rtsp_port: int | None,
    include_credentials: bool,
) -> str | None:
    """Format RTSP URL when public host and port are configured."""
    if not rtsp_host or rtsp_port is None:
        return None
    return build_rtsp_url(
        stream_name=state.stream_name,
        rtsp_host=rtsp_host,
        rtsp_port=rtsp_port,
        username=rtsp.username,
        password=rtsp.password,
        include_credentials=include_credentials,
    )


async def teardown_go2rtc_stream(client: Go2RtcClient, stream_name: str) -> None:
    """Disable preload and delete a stream from go2rtc, ignoring missing/request errors."""
    try:
        await client.async_disable_preload(stream_name)
        await client.async_delete_stream(stream_name)
    except Go2RtcRequestError:
        pass


def reset_idle_state(state: CameraRuntimeState, cam: CameraDescriptor | None) -> None:
    """Reset producer and auto-detected audio flags once a stream has no consumers."""
    state.producer_active, state.status = False, "idle"
    if cam is not None and cam.resolved_audio_mode() == "auto":
        state.has_audio, state.audio_mode = None, "auto"


def apply_stream_info(
    state: CameraRuntimeState, cam: CameraDescriptor | None, info: Any
) -> None:
    """Project fetched go2rtc producer/consumer/audio info into runtime state."""
    if info is None:
        state.producer_active, state.consumer_count = False, 0
        return
    state.producer_active, state.consumer_count = info.producer_active, info.consumer_count
    if cam is not None and cam.resolved_audio_mode() == "auto" and info.has_audio is not None:
        state.has_audio = info.has_audio
        state.audio_mode = "aac" if info.has_audio else "none"


@dataclass
class StreamLeaseTracker:
    """Track per-camera preview prep, transport, and HLS consumer leases."""

    prep: dict[str, dict[str, float]] = field(default_factory=dict)
    transports: dict[str, set[str]] = field(default_factory=dict)
    hls: dict[str, dict[str, float]] = field(default_factory=dict)

    def clear_camera(self, camera_id: str) -> None:
        self.transports.pop(camera_id, None)
        self.hls.pop(camera_id, None)
        self.prep.pop(camera_id, None)

    def has_active(self, camera_id: str, *, now: float | None = None) -> bool:
        t_now = time.monotonic() if now is None else now
        return bool(
            self.transports.get(camera_id)
            or has_unexpired(self.hls, camera_id, t_now)
            or has_unexpired(self.prep, camera_id, t_now)
        )

    def preview_count(self, camera_id: str) -> int:
        return len(self.transports.get(camera_id, ())) + len(self.hls.get(camera_id, ()))

    def add_prep(self, camera_id: str) -> str:
        preview_id = secrets.token_hex(12)
        self.prep.setdefault(camera_id, {})[preview_id] = time.monotonic() + _PREP_LEASE_TTL
        return preview_id

    def drop_prep(self, camera_id: str, preview_id: str | None) -> None:
        if preview_id:
            drop_lease_keys(self.prep, camera_id, (preview_id,))

    def add_transport(self, camera_id: str, *, preview_id: str | None = None) -> str:
        lease_id = secrets.token_hex(8)
        self.transports.setdefault(camera_id, set()).add(lease_id)
        self.drop_prep(camera_id, preview_id)
        return lease_id

    def remove_transport(self, camera_id: str, lease_id: str) -> None:
        leases = self.transports.get(camera_id)
        if leases is not None:
            leases.discard(lease_id)
            if not leases:
                self.transports.pop(camera_id, None)

    def touch_hls(
        self, camera_id: str, session_id: str, *, preview_id: str | None = None
    ) -> None:
        self.hls.setdefault(camera_id, {})[session_id] = time.monotonic() + _HLS_LEASE_TTL
        self.drop_prep(camera_id, preview_id)

    def remove_hls(self, camera_id: str, session_ids: tuple[str, ...]) -> None:
        if session_ids:
            drop_lease_keys(self.hls, camera_id, session_ids)


@dataclass
class StreamRefreshTracker:
    """Manage per-camera asyncio refresh timer handles and active tasks."""

    handles: dict[str, asyncio.TimerHandle] = field(default_factory=dict)
    tasks: dict[str, asyncio.Task[Any]] = field(default_factory=dict)

    def cancel_handle(self, camera_id: str) -> None:
        handle = self.handles.pop(camera_id, None)
        if handle is not None:
            handle.cancel()

    def pause_all(self) -> None:
        for handle in self.handles.values():
            handle.cancel()
        self.handles.clear()

    def schedule(
        self, camera_id: str, delay: float, callback: Callable[[str], None]
    ) -> None:
        self.cancel_handle(camera_id)
        self.handles[camera_id] = asyncio.get_running_loop().call_later(
            delay, callback, camera_id
        )

    def spawn(
        self, camera_id: str, coro_fn: Callable[[str], Coroutine[Any, Any, Any]]
    ) -> None:
        existing = self.tasks.get(camera_id)
        if existing is not None and not existing.done():
            return
        task = asyncio.create_task(coro_fn(camera_id))
        self.tasks[camera_id] = task
        task.add_done_callback(
            lambda d, cid=camera_id: (
                self.tasks.pop(cid, None) if self.tasks.get(cid) is d else None
            )
        )

    async def cancel_camera_task(self, camera_id: str) -> None:
        task = self.tasks.get(camera_id)
        if task is not None and task is not asyncio.current_task() and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def cancel_all(self) -> None:
        self.pause_all()
        running = list(self.tasks.values())
        for task in running:
            task.cancel()
        if running:
            await asyncio.gather(*running, return_exceptions=True)
        self.tasks.clear()
