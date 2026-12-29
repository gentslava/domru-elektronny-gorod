"""Atomic fail-closed storage manager for Bridge configuration, credentials, and NVR state."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace
import json
from pathlib import Path
import os
import secrets

from ._storage_models import (
    AdminAccount,
    ApiTokenRecord,
    BridgeState,
    DurabilitySyncError,
    FcmState,
    OperatorAccount,
    RtspCredentials,
    StorageCorruptError,
    TelegramState,
    VALID_AUTH_STATUSES,
    VALID_BRAND_HINTS,
    VALID_TOKEN_SCOPES,
    WebhookRecord,
    WriteHooks,
    await_shielded_task,
    clone_state,
)

__all__ = [
    "AdminAccount",
    "ApiTokenRecord",
    "BridgeState",
    "BridgeStorage",
    "DurabilitySyncError",
    "FcmState",
    "OperatorAccount",
    "RtspCredentials",
    "StorageCorruptError",
    "TelegramState",
    "VALID_AUTH_STATUSES",
    "VALID_BRAND_HINTS",
    "VALID_TOKEN_SCOPES",
    "WebhookRecord",
    "WriteHooks",
    "await_shielded_task",
    "write_secret_file_atomic",
]


def write_secret_file_atomic(path: Path, content: str, *, mode: int = 0o600) -> None:
    """Atomically write sensitive file contents with strict permissions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{secrets.token_hex(6)}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open(tmp_path, flags, mode)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    os.replace(tmp_path, path)
    try:
        dir_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except OSError as err:
        raise DurabilitySyncError(*(err.args or (str(err),))) from err


def _consume_task_exception(task: asyncio.Task[None]) -> None:
    if not task.cancelled():
        task.exception()


class BridgeStorage:
    """Serialized async state manager with fail-closed loading and atomic commits."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.state_path = data_dir / "state.json"
        self.bootstrap_path = data_dir / "bootstrap.secret"
        self._lock = asyncio.Lock()
        self._state: BridgeState | None = None
        self._active_write: asyncio.Task[None] | None = None
        self._account_epoch = 0

    @property
    def account_epoch(self) -> int:
        """In-memory monotonic counter incremented on committed account mutations."""
        return self._account_epoch

    @property
    def state(self) -> BridgeState:
        """Return loaded state or raise if load() has not completed."""
        if self._state is None:
            raise RuntimeError("Storage not loaded yet")
        return self._state

    @property
    def has_pending_write(self) -> bool:
        """Return True while a background atomic state write has not settled."""
        return self._active_write is not None and not self._active_write.done()

    async def _await_active_write_locked(self) -> None:
        while self._active_write is not None and not self._active_write.done():
            try:
                await await_shielded_task(self._active_write)
            except Exception:
                pass
        self._active_write = None

    async def async_wait_pending(self) -> None:
        """Wait for any already-started background write to finish cleanly."""
        write = self._active_write
        if write is not None and not write.done():
            try:
                await await_shielded_task(write)
            except Exception:
                pass

    async def async_load_or_init(self) -> BridgeState:
        """Load existing valid state fail-closed or initialize a fresh state.json."""
        async with self._lock:
            await self._await_active_write_locked()
            loaded = await asyncio.to_thread(self._load_or_init_sync)
            self._state = loaded
            self._account_epoch += 1
            return loaded

    def _load_or_init_sync(self) -> BridgeState:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if not self.state_path.exists():
            initial = BridgeState.create_initial()
            payload = json.dumps(initial.to_dict(), indent=2) + "\n"
            write_secret_file_atomic(self.state_path, payload, mode=0o600)
            return initial
        try:
            parsed = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as err:
            raise StorageCorruptError("Corrupt state.json cannot be read") from err
        return BridgeState.from_dict(parsed)

    async def _commit_write_task(
        self,
        candidate: BridgeState,
        payload: str,
        hooks: WriteHooks | None,
        *,
        bump_account_epoch: bool = False,
    ) -> None:
        err: BaseException | None = None
        committed = False
        try:
            try:
                await asyncio.to_thread(
                    write_secret_file_atomic, self.state_path, payload, mode=0o600
                )
                committed = True
            except DurabilitySyncError as sync_err:
                committed = True
                err = sync_err
                raise
            finally:
                if committed:
                    self._state = candidate
                    if bump_account_epoch:
                        self._account_epoch += 1
                    if hooks is not None and hooks.on_committed is not None:
                        hooks.on_committed(candidate)
        except BaseException as exc:
            err = exc
            raise
        finally:
            if hooks is not None and hooks.on_finished is not None:
                hooks.on_finished(err)

    async def _async_persist_locked(
        self,
        candidate: BridgeState,
        hooks: WriteHooks | None = None,
        *,
        bump_epoch: bool = False,
    ) -> None:
        payload = json.dumps(candidate.to_dict(), indent=2) + "\n"
        write_task = asyncio.create_task(
            self._commit_write_task(candidate, payload, hooks, bump_account_epoch=bump_epoch)
        )
        write_task.add_done_callback(_consume_task_exception)
        self._active_write = write_task
        try:
            await await_shielded_task(write_task)
        finally:
            if self._active_write is write_task and write_task.done():
                self._active_write = None

    async def async_mutate(
        self,
        mutator: Callable[[BridgeState], BridgeState | None],
        *,
        hooks: WriteHooks | None = None,
        bump_epoch: bool = False,
    ) -> BridgeState:
        """Apply a serialized atomic state mutation (copy-on-write)."""
        async with self._lock:
            await self._await_active_write_locked()
            current = self.state
            candidate = mutator(current)
            if candidate is None:
                return current
            if hooks is not None and hooks.before_write is not None:
                hooks.before_write()
            if hooks is not None and hooks.on_write_started is not None:
                hooks.on_write_started()
            await self._async_persist_locked(candidate, hooks, bump_epoch=bump_epoch)
            return candidate

    async def async_save(self) -> None:
        """Persist current state atomically, shielded against caller cancellation."""
        async with self._lock:
            await self._await_active_write_locked()
            if self._state is None:
                return
            await self._async_persist_locked(self._state)

    async def async_set_admin(self, admin: AdminAccount) -> AdminAccount:
        """Atomically persist the admin account (fails closed on duplicate setup)."""

        def _mutate(state: BridgeState) -> BridgeState:
            return clone_state(state, admin=admin)

        await self.async_mutate(_mutate)
        return admin

    async def async_set_published(
        self, camera_id: str, published: bool, *, hooks: WriteHooks | None = None
    ) -> list[str]:
        """Toggle published camera membership and persist cleanly."""

        def _mutate(state: BridgeState) -> BridgeState:
            current = list(state.published_cameras)
            if published and camera_id not in current:
                current.append(camera_id)
            elif not published and camera_id in current:
                current.remove(camera_id)
            return clone_state(state, published_cameras=current)

        return list((await self.async_mutate(_mutate, hooks=hooks)).published_cameras)

    async def async_set_rtsp_public_host(self, host: str | None) -> str | None:
        """Persist optional public RTSP hostname override."""
        updated = await self.async_mutate(
            lambda state: clone_state(state, rtsp_public_host=host)
        )
        return updated.rtsp_public_host

    async def async_rotate_rtsp_password(self) -> RtspCredentials:
        """Rotate dedicated RTSP password and persist before child restart."""
        updated = await self.async_mutate(
            lambda state: clone_state(
                state,
                rtsp=RtspCredentials(
                    username=state.rtsp.username,
                    password=secrets.token_urlsafe(18),
                ),
            )
        )
        return updated.rtsp

    async def async_bump_session_epoch(self) -> int:
        """Invalidate all existing session cookies across restarts."""
        updated = await self.async_mutate(
            lambda state: clone_state(state, session_epoch=state.session_epoch + 1)
        )
        return updated.session_epoch

    async def async_set_account(
        self,
        account: OperatorAccount | None,
        *,
        clear_published: bool = False,
        hooks: WriteHooks | None = None,
    ) -> None:
        """Persist confirmed operator account changes atomically."""

        def _mutate(state: BridgeState) -> BridgeState:
            return clone_state(
                state,
                account=account,
                published_cameras=[] if clear_published else list(state.published_cameras),
            )

        await self.async_mutate(_mutate, hooks=hooks, bump_epoch=True)

    async def async_set_account_auth_status(
        self,
        auth_status: str,
        *,
        expected_access_token: str | None = None,
        expected_account_epoch: int | None = None,
        expected_from: frozenset[str] | None = None,
        hooks: WriteHooks | None = None,
    ) -> OperatorAccount | None:
        """Update persisted auth_status only when serialized state still matches expectation."""
        if auth_status not in VALID_AUTH_STATUSES:
            raise ValueError(f"Unsupported auth_status: {auth_status!r}")

        def _mutate(state: BridgeState) -> BridgeState | None:
            current = state.account
            if current is None:
                return None
            if expected_account_epoch is not None and self._account_epoch != expected_account_epoch:
                return None
            if expected_access_token is not None and current.access_token != expected_access_token:
                return None
            if expected_from is not None and current.auth_status not in expected_from:
                return None
            updated = replace(current, user_agent=dict(current.user_agent), auth_status=auth_status)
            return clone_state(state, account=updated)

        return (await self.async_mutate(_mutate, hooks=hooks)).account
