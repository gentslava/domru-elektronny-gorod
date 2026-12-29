"""Operator onboarding state machine, reauth verification, and safe disconnect."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import secrets
import time
from typing import Any

from aiohttp import ClientSession
from myhome_core import UserAgent, normalize_login

from .account import (
    AccountSnapshot,
    BridgeOperatorClient,
    OnboardingError,
    OnboardingMode,
    OnboardingStep,
    OnboardingStepResult,
    PendingOnboarding,
    PendingStep,
    apply_auth_to_client,
    build_contract_choices,
    build_new_account_from_subscriber,
    build_operator_client,
    build_password_hashes,
    build_pending_client,
    clone_user_agent,
    make_pending_onboarding,
    map_auth_exception,
    snapshot_from_account,
    validate_access_token,
    validate_commit_target,
    validate_mode_entry,
)
from .storage import (
    BridgeStorage,
    DurabilitySyncError,
    OperatorAccount,
    WriteHooks,
    await_shielded_task,
)
from .streams import BridgeStreamManager

_AsyncVoidHook = Callable[[], Awaitable[None]]
_AccountReadyHook = Callable[[OnboardingMode, OperatorAccount], Awaitable[None]]
_PendingStep = PendingStep
__all__ = [
    "OnboardingMode", "OnboardingStep", "OnboardingStepResult",
    "OperatorAccountService", "PendingOnboarding",
]


class OperatorAccountService:
    """Manage single-account operator onboarding, reauth, disconnect, and client creation."""

    def __init__(
        self, *, storage: BridgeStorage, session: ClientSession,
        streams: BridgeStreamManager | None = None,
        on_disconnect_media: _AsyncVoidHook | None = None,
        on_account_connected: _AccountReadyHook | None = None,
        on_disconnect_prepare: _AsyncVoidHook | None = None,
        pending_ttl_sec: float = 600.0, api_base_url: str | None = None,
    ) -> None:
        self._storage = storage
        self._session = session
        self._streams = streams
        self._on_disconnect_media = on_disconnect_media
        self._on_account_connected = on_account_connected
        self._on_disconnect_prepare = on_disconnect_prepare
        self._pending_ttl_sec = pending_ttl_sec
        self._api_base_url = api_base_url
        self._pending: PendingOnboarding | None = None
        self._active_flow_id: str | None = None
        self._epoch = 0
        self._epoch_reason = "onboarding_cancelled"
        self._commit_lock = asyncio.Lock()
        self._inflight_tasks: set[asyncio.Task[Any]] = set()
        self._commit_task: asyncio.Task[Any] | None = None
        self._commit_flow_id: str | None = None
        self._write_flow_id: str | None = None
        self._write_committed = False

    def get_account_snapshot(self) -> AccountSnapshot:
        """Return safe non-secret operator account status."""
        return snapshot_from_account(self._storage.state.account)

    def get_pending_snapshot(self) -> OnboardingStepResult | None:
        """Return active in-memory onboarding step if present and unexpired."""
        pending = self._pending
        if pending is None:
            return None
        if time.monotonic() >= pending.expires_at:
            self._pending = None
            self._active_flow_id = None
            return None
        return OnboardingStepResult(
            flow_id=pending.flow_id,
            mode=pending.mode,
            step=pending.step,
            contracts=pending.contract_choices,
        )

    def build_account_client(self) -> BridgeOperatorClient:
        """Construct a CoreOperatorClient bound to the persisted account and UA."""
        account = self._storage.state.account
        if account is None:
            raise OnboardingError("account_not_connected")
        ua = clone_user_agent(account.user_agent)
        return build_operator_client(
            self._session,
            ua,
            access_token=account.access_token,
            refresh_token=account.refresh_token,
            operator=account.operator_id,
            api_base_url=self._api_base_url,
        )

    def _bump_epoch(self, reason: str) -> int:
        self._epoch += 1
        self._epoch_reason = reason
        self._pending = None
        self._active_flow_id = None
        for task in list(self._inflight_tasks):
            if task is not asyncio.current_task():
                task.cancel()
        return self._epoch

    async def _cancel_inflight_tasks(self) -> None:
        current = asyncio.current_task()
        tasks = [t for t in list(self._inflight_tasks) if t is not current]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _await_commit_settled(self) -> BaseException | None:
        commit_task = self._commit_task
        if commit_task is None or commit_task is asyncio.current_task():
            return None
        try:
            await await_shielded_task(commit_task)
        except Exception as err:
            return err
        except asyncio.CancelledError as err:
            if not commit_task.done():
                raise
            return err
        return None

    def _translate_tracked_error(
        self, epoch: int, err: Exception, *, map_errors: bool
    ) -> OnboardingError | Exception:
        if not map_errors:
            return err
        if epoch != self._epoch:
            return OnboardingError(self._epoch_reason)
        return map_auth_exception(err)

    async def _run_tracked(
        self, epoch: int, coro: Awaitable[Any], *, map_errors: bool = True
    ) -> Any:
        task = asyncio.current_task()
        if task is not None:
            self._inflight_tasks.add(task)
        try:
            result = await coro
        except asyncio.CancelledError as err:
            if epoch != self._epoch:
                raise OnboardingError(self._epoch_reason) from err
            raise
        except OnboardingError:
            raise
        except Exception as err:
            raise self._translate_tracked_error(epoch, err, map_errors=map_errors) from err
        finally:
            if task is not None:
                self._inflight_tasks.discard(task)
        if map_errors and epoch != self._epoch:
            raise OnboardingError(self._epoch_reason)
        return result

    def _validate_mode_entry(self, mode: OnboardingMode) -> OperatorAccount | None:
        return validate_mode_entry(self._storage.state.account, mode)

    def _require_pending(self, flow_id: str, *, expected_step: _PendingStep) -> PendingOnboarding:
        pending = self._pending
        if pending is None or pending.flow_id != flow_id:
            raise OnboardingError("flow_not_found")
        if time.monotonic() >= pending.expires_at:
            self._pending = None
            self._active_flow_id = None
            raise OnboardingError("flow_expired")
        if pending.in_flight:
            raise OnboardingError("onboarding_busy")
        if pending.step != expected_step:
            raise OnboardingError("invalid_step")
        return pending

    async def _begin_flow(
        self, mode: OnboardingMode
    ) -> tuple[int, str, UserAgent, str, OperatorAccount | None]:
        await self._await_commit_settled()
        self._validate_mode_entry(mode)
        epoch = self._bump_epoch("onboarding_superseded")
        await self._cancel_inflight_tasks()
        if epoch != self._epoch:
            raise OnboardingError(self._epoch_reason)
        existing = self._validate_mode_entry(mode)
        flow_id = secrets.token_hex(12)
        self._active_flow_id = flow_id
        ua = clone_user_agent(existing.user_agent if existing is not None else None)
        operator_id = existing.operator_id if existing is not None else "null"
        return epoch, flow_id, ua, operator_id, existing

    async def start_login(
        self,
        *,
        mode: OnboardingMode = "connect",
        phone: str | None = None,
        access_token: str | None = None,
    ) -> OnboardingStepResult:
        """Start primary connect or S-14/S-31 reauth via phone/contract or fallback token."""
        await self._await_commit_settled()
        self._validate_mode_entry(mode)
        if access_token is not None and access_token.strip():
            token = validate_access_token(access_token)
            return await self._start_token_login(mode=mode, token=token)
        raw_phone = (phone or "").strip()
        if not raw_phone:
            raise OnboardingError("invalid_login")

        login = normalize_login(raw_phone)
        epoch, flow_id, ua, operator_id, _ = await self._begin_flow(mode)
        client = build_operator_client(
            self._session, ua, operator=operator_id, api_base_url=self._api_base_url
        )
        result = await self._run_tracked(epoch, client.query_contracts(login))
        base = make_pending_onboarding(
            flow_id=flow_id,
            mode=mode,
            epoch=epoch,
            expires_at=time.monotonic() + self._pending_ttl_sec,
            user_agent=ua,
            phone=login,
            operator_id=operator_id,
        )
        return await self._handle_contracts_result(base, client, result)

    async def _handle_contracts_result(
        self, base: PendingOnboarding, client: BridgeOperatorClient, result: dict[str, Any]
    ) -> OnboardingStepResult:
        if result.get("password"):
            return await self._store_pending(base)
        contracts = result.get("contracts") or []
        if result.get("single") and len(contracts) == 1:
            contract = contracts[0]
            await self._run_tracked(base.epoch, client.request_sms_code(contract))
            base.step = "sms"
            base.selected_contract = contract
            return await self._store_pending(base)
        if not contracts:
            self._pending = None
            self._active_flow_id = None
            raise OnboardingError("no_contracts")
        base.contracts_by_key, base.contract_choices = build_contract_choices(contracts)
        base.step = "contract"
        return await self._store_pending(base)

    async def _store_pending(self, pending: PendingOnboarding) -> OnboardingStepResult:
        async with self._commit_lock:
            if pending.epoch != self._epoch:
                raise OnboardingError(self._epoch_reason)
            self._validate_mode_entry(pending.mode)
            self._pending = pending
            self._active_flow_id = pending.flow_id
            return OnboardingStepResult(
                flow_id=pending.flow_id,
                mode=pending.mode,
                step=pending.step,
                contracts=pending.contract_choices,
            )

    async def _start_token_login(self, *, mode: OnboardingMode, token: str) -> OnboardingStepResult:
        epoch, flow_id, ua, operator_id, existing = await self._begin_flow(mode)
        client = build_operator_client(
            self._session,
            ua,
            access_token=token,
            operator=operator_id,
            api_base_url=self._api_base_url,
        )
        return await self._finalize_account(
            client=client,
            epoch=epoch,
            flow_id=flow_id,
            mode=mode,
            operator_id=operator_id,
            reauth_account=existing,
        )

    async def select_contract(self, flow_id: str, contract_key: str) -> OnboardingStepResult:
        """Select a contract by server-side key and request its SMS confirmation code."""
        pending = self._require_pending(flow_id, expected_step="contract")
        contract = pending.contracts_by_key.get(contract_key)
        if contract is None:
            raise OnboardingError("invalid_contract")
        pending.in_flight = True
        try:
            client = build_pending_client(self._session, pending, api_base_url=self._api_base_url)
            await self._run_tracked(pending.epoch, client.request_sms_code(contract))
            async with self._commit_lock:
                if pending.epoch != self._epoch:
                    raise OnboardingError(self._epoch_reason)
                pending.selected_contract = contract
                pending.step = "sms"
                return OnboardingStepResult(flow_id=pending.flow_id, mode=pending.mode, step="sms")
        finally:
            pending.in_flight = False

    async def submit_password(self, flow_id: str, password: str) -> OnboardingStepResult:
        """Verify password for a password-step flow and persist confirmed account."""
        pending = self._require_pending(flow_id, expected_step="password")
        if not password:
            raise OnboardingError("invalid_password")
        pending.in_flight = True
        try:
            ts_str, hash1, hash2 = build_password_hashes(pending.phone, password)
            client = build_pending_client(self._session, pending, api_base_url=self._api_base_url)
            auth = await self._run_tracked(
                pending.epoch, client.verify_password(ts_str, hash1, hash2)
            )
            return await self._complete_with_auth_payload(pending, client, auth)
        finally:
            pending.in_flight = False

    async def submit_sms(self, flow_id: str, code: str) -> OnboardingStepResult:
        """Verify SMS code for an sms-step flow and persist confirmed account."""
        pending = self._require_pending(flow_id, expected_step="sms")
        cleaned = code.strip()
        if not cleaned or pending.selected_contract is None:
            raise OnboardingError("invalid_code")
        pending.in_flight = True
        try:
            client = build_pending_client(self._session, pending, api_base_url=self._api_base_url)
            auth = await self._run_tracked(
                pending.epoch, client.verify_sms_code(pending.selected_contract, cleaned)
            )
            return await self._complete_with_auth_payload(pending, client, auth)
        finally:
            pending.in_flight = False

    async def _complete_with_auth_payload(
        self, pending: PendingOnboarding, client: BridgeOperatorClient, auth: dict[str, Any]
    ) -> OnboardingStepResult:
        operator_id = apply_auth_to_client(pending, client, auth)
        reauth_account = self._storage.state.account if pending.mode == "reauth" else None
        return await self._finalize_account(
            client=client,
            epoch=pending.epoch,
            flow_id=pending.flow_id,
            mode=pending.mode,
            operator_id=operator_id,
            contract=pending.selected_contract,
            reauth_account=reauth_account,
        )

    async def _finalize_account(
        self,
        *,
        client: BridgeOperatorClient,
        epoch: int,
        flow_id: str | None,
        mode: OnboardingMode,
        operator_id: str,
        contract: dict[str, Any] | None = None,
        reauth_account: OperatorAccount | None = None,
    ) -> OnboardingStepResult:
        try:
            subscriber = await self._run_tracked(epoch, client.query_login_subscriber())
            new_account = build_new_account_from_subscriber(
                subscriber,
                contract=contract,
                reauth_account=reauth_account,
                operator_id=operator_id,
                last_places=client.last_places,
                http=client.http,
            )
        except OnboardingError as err:
            if err.code == "wrong_account":
                self._pending = None
                self._active_flow_id = None
            raise
        return await self._commit_account(
            epoch=epoch, flow_id=flow_id, mode=mode, account=new_account
        )

    def _make_commit_hooks(
        self,
        task: asyncio.Task[Any] | None,
        epoch: int,
        flow_id: str | None,
        mode: OnboardingMode,
        account: OperatorAccount,
        on_committed_cb: Callable[[], None] | None = None,
    ) -> WriteHooks:
        def _before_write() -> None:
            if epoch != self._epoch:
                raise OnboardingError(self._epoch_reason)
            validate_commit_target(self._storage.state.account, mode, account)

        def _on_write_started() -> None:
            self._write_flow_id, self._write_committed = flow_id, False
            if task is not None:
                self._inflight_tasks.discard(task)
                self._commit_task, self._commit_flow_id = task, flow_id

        def _on_committed(_state: Any) -> None:
            self._write_committed = True
            self._pending = self._active_flow_id = None
            if on_committed_cb is not None:
                on_committed_cb()

        def _on_finished(_err: BaseException | None) -> None:
            if self._write_flow_id == flow_id:
                self._write_flow_id = None

        return WriteHooks(_before_write, _on_write_started, _on_committed, _on_finished)

    async def _commit_account_locked(
        self,
        epoch: int,
        flow_id: str | None,
        mode: OnboardingMode,
        account: OperatorAccount,
        on_committed_cb: Callable[[], None] | None = None,
    ) -> OnboardingStepResult:
        task = asyncio.current_task()
        hooks = self._make_commit_hooks(task, epoch, flow_id, mode, account, on_committed_cb)
        async with self._commit_lock:
            assert hooks.before_write is not None
            hooks.before_write()
            try:
                await self._storage.async_set_account(
                    account, clear_published=(mode == "connect"), hooks=hooks
                )
            finally:
                if self._commit_task is task:
                    self._commit_task = self._commit_flow_id = None
            return OnboardingStepResult(
                flow_id=None, mode=mode, step="done", account=snapshot_from_account(account)
            )

    async def _notify_account_connected(
        self, epoch: int, mode: OnboardingMode, account: OperatorAccount
    ) -> None:
        if self._on_account_connected is None:
            return
        if epoch != self._epoch:
            raise OnboardingError(self._epoch_reason)
        try:
            await self._on_account_connected(mode, account)
        except asyncio.CancelledError as err:
            if epoch != self._epoch:
                raise OnboardingError(self._epoch_reason) from err
            raise

    async def _commit_account(
        self, *, epoch: int, flow_id: str | None, mode: OnboardingMode, account: OperatorAccount
    ) -> OnboardingStepResult:
        committed = False

        def _mark_committed() -> None:
            nonlocal committed
            committed = True

        coro = self._commit_account_locked(epoch, flow_id, mode, account, _mark_committed)
        try:
            result = await self._run_tracked(epoch, coro, map_errors=False)
        except DurabilitySyncError:
            if committed and epoch == self._epoch:
                await self._notify_account_connected(epoch, mode, account)
            raise
        await self._notify_account_connected(epoch, mode, account)
        return result

    def _matches_flow(self, flow_id: str | None) -> bool:
        if flow_id is None:
            return True
        pending_id = self._pending.flow_id if self._pending is not None else None
        ids = {self._active_flow_id, self._commit_flow_id, self._write_flow_id, pending_id}
        return flow_id in ids

    async def cancel_onboarding(self, flow_id: str | None = None) -> bool:
        """Abort in-memory onboarding without altering any confirmed account."""
        if not self._matches_flow(flow_id):
            return False
        if (self._commit_task is not None and not self._commit_task.done()) or (
            self._write_flow_id is not None and self._storage.has_pending_write
        ):
            await self._await_commit_settled()
            await self._storage.async_wait_pending()
            if self._write_committed:
                return False
            self._bump_epoch("onboarding_cancelled")
            await self._cancel_inflight_tasks()
            return True
        had_flow = (
            self._pending is not None
            or self._active_flow_id is not None
            or bool(self._inflight_tasks)
        )
        self._bump_epoch("onboarding_cancelled")
        await self._cancel_inflight_tasks()
        return had_flow

    async def disconnect_account(self) -> None:
        """Stop onboarding, clear persisted account atomically, then revoke streams."""
        self._bump_epoch("account_disconnected")
        if self._on_disconnect_prepare is not None:
            await self._on_disconnect_prepare()
        await self._cancel_inflight_tasks()
        await self._await_commit_settled()
        async with self._commit_lock:
            if self._streams is not None:
                self._streams.abort_pending_publishes()
            durability_err: DurabilitySyncError | None = None
            try:
                await self._storage.async_set_account(None, clear_published=True)
            except DurabilitySyncError as err:
                durability_err = err
            if self._streams is not None:
                await self._streams.async_revoke_all(clear_cameras=True)
            if self._on_disconnect_media is not None:
                await self._on_disconnect_media()
            if durability_err is not None:
                raise durability_err

    async def async_stop(self) -> None:
        """Cancel inflight onboarding and wait for any active persistence to finish."""
        self._bump_epoch("bridge_stopping")
        await self._cancel_inflight_tasks()
        await self._await_commit_settled()
        if self._write_flow_id is not None:
            await self._storage.async_wait_pending()
