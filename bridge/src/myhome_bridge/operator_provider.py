"""Operator stream URL provider, lifecycle synchronization, and auth/WAF pause control."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
import logging
from typing import Any, NoReturn

from aiohttp import ClientError
from myhome_core import ServicePipeBlockError, is_unauthorized

from .account import OnboardingMode
from .catalog import CatalogSyncResult, OperatorCameraCatalog, sanitize_id
from .onboarding import OperatorAccountService
from .storage import BridgeStorage, DurabilitySyncError, OperatorAccount, WriteHooks
from .streams import BridgeStreamManager

_LOGGER = logging.getLogger(__name__)
_DEFAULT_CATALOG_RETRY_DELAYS = (5.0, 15.0, 30.0)


class OperatorAuthRequiredError(RuntimeError):
    """Non-retryable 401 failure pausing background retries until reauth completes."""

    retryable = False
    retry_delay: float | None = None


class OperatorStreamRevokedError(RuntimeError):
    """Non-retryable failure raised when account disconnects during stream fetch."""

    retryable = False
    retry_delay: float | None = None


class OperatorWafBlockedError(RuntimeError):
    """Retryable ServicePipe WAF block enforcing slow backoff."""

    retryable = True
    retry_delay = 30.0


class EmptyStreamUrlError(RuntimeError):
    """Raised when operator returns None, empty, or malformed stream URL."""

    retryable = True
    retry_delay: float | None = None


class OperatorTransientError(RuntimeError):
    """Sanitized temporary transport or server failure without URL leakage."""

    retryable = True
    retry_delay: float | None = None


_AccountIdentity = tuple[str | None, str | None, str]


def _account_identity(account: OperatorAccount | None) -> _AccountIdentity | None:
    if account is None:
        return None
    return (account.account_id, account.subscriber_id, account.access_token)


def _validate_stream_url(raw_url: object) -> str:
    if not isinstance(raw_url, str):
        raise EmptyStreamUrlError("empty_stream_url")
    url = raw_url.strip()
    if not url or not url.startswith(("http://", "https://")):
        raise EmptyStreamUrlError("empty_stream_url")
    if any(ord(ch) <= 32 or ord(ch) == 127 for ch in url):
        raise EmptyStreamUrlError("empty_stream_url")
    return url


class OperatorMediaService:
    """Coordinate operator camera catalog sync, stream URL issuance, and auth pauses."""

    def __init__(
        self,
        *,
        storage: BridgeStorage,
        streams: BridgeStreamManager,
        onboarding: OperatorAccountService,
        catalog_retry_delays: tuple[float, ...] = _DEFAULT_CATALOG_RETRY_DELAYS,
    ) -> None:
        self._storage = storage
        self._streams = streams
        self._onboarding = onboarding
        self._catalog_retry_delays = catalog_retry_delays or _DEFAULT_CATALOG_RETRY_DELAYS
        self.catalog = OperatorCameraCatalog()
        self._generation = 0
        self._sync_lock = asyncio.Lock()
        self._status_lock = asyncio.Lock()
        self._sync_tasks: set[asyncio.Task[Any]] = set()
        self._retry_handle: asyncio.TimerHandle | None = None
        self._retry_attempt = 0
        self._stopping = False
        self._auth_paused = False
        self.last_sync_error: str | None = None
        self._sync_in_progress = False
        self._last_partial_failure = False

    @property
    def sync_in_progress(self) -> bool:
        """True while a catalog refresh is actively running."""
        return self._sync_in_progress

    @property
    def last_partial_failure(self) -> bool:
        """True if the most recent catalog sync completed with partial failures."""
        return self._last_partial_failure

    def _cancel_retry(self) -> None:
        if self._retry_handle is not None:
            self._retry_handle.cancel()
            self._retry_handle = None

    def _schedule_catalog_retry(self, *, min_delay: float | None = None) -> None:
        self._cancel_retry()
        if self._stopping or self._auth_paused or self._storage.state.account is None:
            return
        if self._storage.state.account.auth_status == "reauth_required":
            return
        idx = min(self._retry_attempt, len(self._catalog_retry_delays) - 1)
        delay = self._catalog_retry_delays[idx]
        if min_delay is not None and min_delay > delay:
            delay = min_delay
        self._retry_attempt += 1
        gen = self._generation
        self._retry_handle = asyncio.get_running_loop().call_later(
            delay, self._spawn_retry_sync, gen
        )

    def _spawn_retry_sync(self, gen: int) -> None:
        self._retry_handle = None
        if self._stopping or gen != self._generation:
            return
        task = asyncio.create_task(self.async_sync_catalog(reconcile=True))
        task.add_done_callback(self._consume_background_error)

    @staticmethod
    def _consume_background_error(task: asyncio.Task[Any]) -> None:
        if not task.cancelled():
            err = task.exception()
            if err is not None:
                LOGGER = _LOGGER
                LOGGER.warning("Background catalog sync failed: %s", type(err).__name__)

    async def _cancel_sync_tasks(self) -> None:
        current = asyncio.current_task()
        tasks = [t for t in list(self._sync_tasks) if t is not current and not t.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def _apply_auth_pause_runtime(self) -> None:
        self._auth_paused = True
        self._generation += 1
        self.last_sync_error = "reauth_required"
        self._cancel_retry()
        self._streams.set_reconcile_paused(True)
        self._streams.pause_all_refreshes()

    async def _mark_reauth_required(
        self, gen: int, identity: _AccountIdentity, account_epoch: int
    ) -> None:
        async with self._status_lock:
            current = self._storage.state.account
            if self._is_stale(gen, identity, account_epoch) or current is None:
                return
            if current.auth_status == "reauth_required":
                self._apply_auth_pause_runtime()
                return
            write_started = False

            def _on_started() -> None:
                nonlocal write_started
                write_started = True

            def _on_finished(_err: BaseException | None) -> None:
                if not self._is_stale(gen, identity, account_epoch):
                    self._apply_auth_pause_runtime()

            hooks = WriteHooks(on_write_started=_on_started, on_finished=_on_finished)
            try:
                updated = await self._storage.async_set_account_auth_status(
                    "reauth_required",
                    expected_access_token=identity[2],
                    expected_account_epoch=account_epoch,
                    hooks=hooks,
                )
            except BaseException:
                if write_started and not self._is_stale(gen, identity, account_epoch):
                    self._apply_auth_pause_runtime()
                raise
            if (
                self._is_stale(gen, identity, account_epoch)
                or updated is None
                or updated.auth_status != "reauth_required"
            ):
                return
            self._apply_auth_pause_runtime()

    async def _set_auth_status_if(
        self,
        gen: int,
        identity: _AccountIdentity,
        account_epoch: int,
        *,
        allowed_from: frozenset[str],
        target: str,
    ) -> None:
        async with self._status_lock:
            current = self._storage.state.account
            if self._is_stale(gen, identity, account_epoch) or current is None:
                return
            if current.auth_status in allowed_from and current.auth_status != target:
                await self._storage.async_set_account_auth_status(
                    target,
                    expected_access_token=identity[2],
                    expected_account_epoch=account_epoch,
                    expected_from=allowed_from,
                )

    def _is_stale(
        self, gen: int, identity: _AccountIdentity, account_epoch: int | None = None
    ) -> bool:
        return (
            self._stopping
            or gen != self._generation
            or _account_identity(self._storage.state.account) != identity
            or (account_epoch is not None and self._storage.account_epoch != account_epoch)
        )

    async def _drop_removed_cameras(
        self,
        removed_ids: tuple[str, ...],
        *,
        gen: int,
        identity: _AccountIdentity,
    ) -> DurabilitySyncError | None:
        durability_err: DurabilitySyncError | None = None
        for removed_id in removed_ids:
            if self._is_stale(gen, identity):
                return durability_err
            try:
                await self._streams.async_drop_camera(removed_id, unpersist=True)
            except DurabilitySyncError as err:
                durability_err = err
        return durability_err

    def _is_auth_blocked(self, account: OperatorAccount | None) -> bool:
        return self._auth_paused or (
            account is not None and account.auth_status == "reauth_required"
        )

    async def _apply_sync_result_locked(
        self,
        result: CatalogSyncResult,
        *,
        gen: int,
        identity: _AccountIdentity,
        account_epoch: int,
        reconcile: bool,
    ) -> CatalogSyncResult | None:
        current = self._storage.state.account
        if self._is_stale(gen, identity, account_epoch):
            if self._stopping or _account_identity(current) != identity:
                self.catalog.clear()
            return None
        if self._is_auth_blocked(current):
            return None
        durability_err = await self._drop_removed_cameras(
            result.removed_camera_ids, gen=gen, identity=identity
        )
        available_ids = {cam.camera_id for cam in result.cameras}
        if not result.partial_failure:
            durability_err = await self._prune_missing_published(
                available_ids, gen=gen, identity=identity, prior_err=durability_err
            )
        current = self._storage.state.account
        if self._is_stale(gen, identity, account_epoch) or self._is_auth_blocked(current):
            return None
        self._streams.register_cameras([cam.to_descriptor() for cam in result.cameras])
        self._streams.set_reconcile_paused(False)
        if result.partial_failure:
            self._last_partial_failure = True
            self.last_sync_error = "catalog_partial_failure"
            self._schedule_catalog_retry()
        else:
            self._last_partial_failure = False
            self._cancel_retry()
            self._retry_attempt = 0
            self.last_sync_error = None
            await self._set_auth_status_if(
                gen,
                identity,
                account_epoch,
                allowed_from=frozenset({"waf_blocked"}),
                target="ok",
            )
        if reconcile and not self._is_stale(gen, identity, account_epoch):
            await self._streams.async_reconcile()
        if durability_err is not None:
            raise durability_err
        return result

    async def _prune_missing_published(
        self,
        available_ids: Iterable[str],
        *,
        gen: int,
        identity: _AccountIdentity,
        prior_err: DurabilitySyncError | None,
    ) -> DurabilitySyncError | None:
        avail = set(available_ids)
        durability_err = prior_err
        for cid in list(self._storage.state.published_cameras):
            if cid in avail or self._is_stale(gen, identity):
                continue
            try:
                await self._storage.async_set_published(cid, False)
            except DurabilitySyncError as err:
                durability_err = err
        return durability_err

    async def _handle_catalog_sync_error(
        self, err: Exception, gen: int, identity: _AccountIdentity, account_epoch: int
    ) -> None:
        current = self._storage.state.account
        if self._is_stale(gen, identity, account_epoch):
            return
        if isinstance(err, ServicePipeBlockError):
            if self._is_auth_blocked(current):
                return
            self.last_sync_error = "waf_blocked"
            await self._set_auth_status_if(
                gen, identity, account_epoch, allowed_from=frozenset({"ok"}), target="waf_blocked"
            )
            self._schedule_catalog_retry(min_delay=30.0)
            return
        if is_unauthorized(err):
            await self._mark_reauth_required(gen, identity, account_epoch)
            return
        raise err

    async def async_sync_catalog(self, *, reconcile: bool = True) -> CatalogSyncResult | None:
        """Refresh operator places and visible cameras, discarding stale post-disconnect results."""
        task = asyncio.current_task()
        if task is not None:
            self._sync_tasks.add(task)
        try:
            async with self._sync_lock:
                gen = self._generation
                account_epoch = self._storage.account_epoch
                account = self._storage.state.account
                if self._stopping or account is None or self._is_auth_blocked(account):
                    return None
                identity = _account_identity(account)
                assert identity is not None
                client = self._onboarding.build_account_client()
                self._sync_in_progress = True
                try:
                    result = await self.catalog.async_refresh(
                        client,
                        expected_account_id=account.account_id,
                        expected_subscriber_id=account.subscriber_id,
                    )
                except Exception as err:
                    await self._handle_catalog_sync_error(err, gen, identity, account_epoch)
                    return None
                finally:
                    self._sync_in_progress = False
                return await self._apply_sync_result_locked(
                    result,
                    gen=gen,
                    identity=identity,
                    account_epoch=account_epoch,
                    reconcile=reconcile,
                )
        finally:
            if task is not None:
                self._sync_tasks.discard(task)

    async def async_startup_sync(self) -> CatalogSyncResult | None:
        """Verify available cameras for persisted account before restoring NVR preloads."""
        account = self._storage.state.account
        if account is None:
            self._streams.register_cameras([])
            return None
        if account.auth_status == "reauth_required":
            self._streams.set_reconcile_paused(True)
            self._streams.register_cameras([])
            return None
        return await self.async_sync_catalog(reconcile=False)

    async def async_on_account_connected(
        self, mode: OnboardingMode, _account: OperatorAccount
    ) -> None:
        """Sync catalog after confirmed connect or S-31 reauth and restore allowed streams."""
        self._auth_paused = False
        self._generation += 1
        self._retry_attempt = 0
        self._cancel_retry()
        await self._cancel_sync_tasks()
        if mode == "connect":
            self.catalog.clear()
        self._streams.set_reconcile_paused(False)
        try:
            await self.async_sync_catalog(reconcile=True)
        except Exception as err:
            if isinstance(err, asyncio.CancelledError):
                raise
            LOGGER = _LOGGER
            LOGGER.warning("Initial catalog sync failed after %s: %s", mode, type(err).__name__)
            self.last_sync_error = f"sync_{type(err).__name__}"

    async def async_prepare_disconnect(self) -> None:
        """Abort pending catalog syncs and clear cached operator membership state."""
        self._auth_paused = False
        self._generation += 1
        self._cancel_retry()
        self._retry_attempt = 0
        self.last_sync_error = None
        await self._cancel_sync_tasks()
        self.catalog.clear()
        self._streams.set_reconcile_paused(True)
        self._streams.pause_all_refreshes()

    async def async_on_go2rtc_restart(self) -> None:
        """Restore published streams after child crash unless disconnected or auth paused."""
        account = self._storage.state.account
        if self._stopping or account is None or self._is_auth_blocked(account):
            return
        await self._streams.async_reconcile()

    async def _raise_source_error(
        self, err: Exception, gen: int, identity: _AccountIdentity, account_epoch: int
    ) -> NoReturn:
        if self._is_stale(gen, identity, account_epoch):
            raise OperatorStreamRevokedError("account_changed") from None
        if isinstance(err, ServicePipeBlockError):
            if self._is_auth_blocked(self._storage.state.account):
                raise OperatorAuthRequiredError("reauth_required") from None
            await self._set_auth_status_if(
                gen,
                identity,
                account_epoch,
                allowed_from=frozenset({"ok"}),
                target="waf_blocked",
            )
            raise OperatorWafBlockedError("waf_blocked") from None
        if is_unauthorized(err):
            await self._mark_reauth_required(gen, identity, account_epoch)
            if self._is_stale(gen, identity, account_epoch):
                raise OperatorStreamRevokedError("account_changed") from None
            raise OperatorAuthRequiredError("reauth_required") from None
        if isinstance(err, (TimeoutError, OSError, ClientError)):
            raise OperatorTransientError("operator_transport_error") from None
        raise OperatorTransientError(type(err).__name__) from None

    async def async_issue_source_url(self, camera_id: str) -> str:
        """Fetch one single-use FLV URL from myhome_core without logging or leaking it."""
        if sanitize_id(camera_id) != camera_id or not self.catalog.has_camera(camera_id):
            raise KeyError(camera_id)
        gen = self._generation
        account_epoch = self._storage.account_epoch
        account = self._storage.state.account
        if self._stopping or account is None:
            raise OperatorStreamRevokedError("account_not_connected")
        if self._is_auth_blocked(account):
            raise OperatorAuthRequiredError("reauth_required")
        identity = _account_identity(account)
        assert identity is not None
        client = self._onboarding.build_account_client()
        try:
            raw_url = await client.fetch_camera_stream(camera_id)
        except Exception as err:
            await self._raise_source_error(err, gen, identity, account_epoch)
        if self._is_stale(gen, identity, account_epoch):
            raise OperatorStreamRevokedError("account_changed")
        if self._is_auth_blocked(self._storage.state.account):
            raise OperatorAuthRequiredError("reauth_required")
        url = _validate_stream_url(raw_url)
        await self._set_auth_status_if(
            gen, identity, account_epoch, allowed_from=frozenset({"waf_blocked"}), target="ok"
        )
        return url

    async def async_stop(self) -> None:
        """Stop background retries and in-flight catalog sync tasks cleanly."""
        self._stopping = True
        self._generation += 1
        self._cancel_retry()
        await self._cancel_sync_tasks()
