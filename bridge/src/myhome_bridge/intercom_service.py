"""Intercom door control, snapshots, emergency codes, balances, and DND service."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from aiohttp import ClientError
from myhome_core import (
    ServicePipeBlockError,
    async_query_temporal_code,
    is_temporal_code_unavailable_error,
    is_unauthorized,
    parse_temporal_code_payload,
)

from .account import OnboardingError
from .catalog import CatalogLock, PlaceInfo

LOGGER = logging.getLogger(__name__)

SNAPSHOT_TTL_SEC = 5.0
SNAPSHOT_MAX_BYTES = 10 * 1024 * 1024
SNAPSHOT_WIDTH = 640
SNAPSHOT_HEIGHT = 360
TEMPORAL_CODE_POSITIVE_TTL_SEC = 7 * 24 * 3600.0
TEMPORAL_CODE_NEGATIVE_TTL_SEC = 3600.0
BALANCE_LOW_DAYS_THRESHOLD = 3
_MAX_SNAPSHOT_CACHE_ENTRIES = 256
_JPEG_SOI = b"\xff\xd8"
_DND_BOOL_KEYS = ("status", "allowCalls", "enabled", "active", "value")
_OPERATOR_ERRORS = (
    TimeoutError,
    OSError,
    ClientError,
    ValueError,
    TypeError,
    RuntimeError,
)


class IntercomServiceError(RuntimeError):
    """Sanitized intercom domain error carrying only code and HTTP status."""

    def __init__(self, code: str, status: int) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


def _validate_jpeg(raw: Any) -> bytes | None:
    if not isinstance(raw, (bytes, bytearray)):
        return None
    data = bytes(raw)
    if not data or len(data) > SNAPSHOT_MAX_BYTES or not data.startswith(_JPEG_SOI):
        return None
    return data


def _map_operator_error(err: Exception, fallback_code: str) -> IntercomServiceError:
    if isinstance(err, IntercomServiceError):
        return err
    if isinstance(err, OnboardingError):
        if err.code == "account_not_connected":
            return IntercomServiceError("account_not_connected", 409)
        return IntercomServiceError(err.code, 502)
    if is_unauthorized(err):
        return IntercomServiceError("reauth_required", 401)
    if isinstance(err, ServicePipeBlockError):
        return IntercomServiceError("waf_blocked", 503)
    return IntercomServiceError(fallback_code, 502)


def _opt_float(raw: Any) -> float | None:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    return float(raw)


def _opt_int(raw: Any) -> int | None:
    if isinstance(raw, bool) or not isinstance(raw, int):
        return None
    return raw


def _parse_blocked(finance: dict[str, Any]) -> bool:
    if finance.get("blocked") is not None:
        return bool(finance.get("blocked"))
    return bool(finance.get("isBlocked"))


def _item_key(item: dict[str, Any]) -> str | None:
    for field in ("type", "id"):
        val = item.get(field)
        if val is not None and not isinstance(val, bool):
            text = str(val).strip()
            if text:
                return text
    return None


def _item_bool_field(item: dict[str, Any]) -> str:
    for field in _DND_BOOL_KEYS:
        if field in item and isinstance(item[field], bool):
            return field
    for field in _DND_BOOL_KEYS:
        if field in item:
            return field
    return "status"


def _parse_dnd_dict(updates: dict[Any, Any]) -> list[tuple[str, bool]]:
    if not updates:
        raise IntercomServiceError("invalid_dnd_updates", 400)
    parsed: list[tuple[str, bool]] = []
    for raw_key, raw_val in updates.items():
        if not isinstance(raw_key, str) or not raw_key.strip() or not isinstance(raw_val, bool):
            raise IntercomServiceError("invalid_dnd_updates", 400)
        parsed.append((raw_key.strip(), raw_val))
    return parsed


def _parse_dnd_list(updates: list[Any]) -> list[tuple[str, bool]]:
    if not updates:
        raise IntercomServiceError("invalid_dnd_updates", 400)
    parsed: list[tuple[str, bool]] = []
    for row in updates:
        if not isinstance(row, dict):
            raise IntercomServiceError("invalid_dnd_updates", 400)
        key = _item_key(row)
        bool_vals = [row[f] for f in _DND_BOOL_KEYS if f in row]
        if key is None or len(bool_vals) != 1 or not isinstance(bool_vals[0], bool):
            raise IntercomServiceError("invalid_dnd_updates", 400)
        parsed.append((key, bool_vals[0]))
    return parsed


def _normalize_dnd_updates(updates: Any) -> list[tuple[str, bool]]:
    if isinstance(updates, dict):
        return _parse_dnd_dict(updates)
    if isinstance(updates, list):
        return _parse_dnd_list(updates)
    raise IntercomServiceError("invalid_dnd_updates", 400)


def _merge_dnd_items(
    existing: Any, updates: list[tuple[str, bool]]
) -> list[dict[str, Any]]:
    if not isinstance(existing, list):
        raise IntercomServiceError("dnd_unavailable", 502)
    merged = [dict(item) for item in existing if isinstance(item, dict)]
    if not merged:
        raise IntercomServiceError("dnd_unavailable", 502)
    index: dict[str, int] = {}
    for idx, item in enumerate(merged):
        key = _item_key(item)
        if key is not None:
            index[key] = idx
    for target_key, enabled in updates:
        pos = index.get(target_key)
        if pos is None:
            raise IntercomServiceError("unknown_dnd_setting", 400)
        target = merged[pos]
        target[_item_bool_field(target)] = enabled
    return merged


class IntercomService:
    """Coordinate lock open, snapshot fallback, temporal codes, balances, and DND."""

    def __init__(
        self,
        *,
        onboarding: Any,
        catalog: Any,
        storage: Any,
        event_bus: Any | None = None,
    ) -> None:
        self._onboarding = onboarding
        self._catalog = catalog
        self._storage = storage
        self._event_bus = event_bus
        self._snapshot_cache: dict[str, tuple[float, bytes]] = {}
        self._code_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._balance_state: dict[str, tuple[bool, int | None]] = {}
        self._dnd_locks: dict[str, asyncio.Lock] = {}

    def list_locks(self) -> list[CatalogLock]:
        """Return visible intercom locks from the current catalog."""
        return self._catalog.list_locks()

    def clear_caches(self) -> None:
        """Clear snapshot, emergency-code, and balance transition caches."""
        self._snapshot_cache.clear()
        self._code_cache.clear()
        self._balance_state.clear()

    def _emit(self, event_type: str, data: dict[str, Any]) -> None:
        if self._event_bus is not None:
            self._event_bus.emit(event_type, data)

    def _build_client(self) -> Any:
        account = self._storage.state.account
        if account is None:
            raise IntercomServiceError("account_not_connected", 409)
        if account.auth_status == "reauth_required":
            raise IntercomServiceError("reauth_required", 401)
        try:
            return self._onboarding.build_account_client()
        except Exception as err:
            raise _map_operator_error(err, "account_client_failed") from None

    def _resolve_lock(self, lock_id: str) -> CatalogLock:
        lock = self._catalog.get_lock(lock_id)
        if lock is None or lock.hidden:
            raise IntercomServiceError("lock_not_found", 404)
        return lock

    def _require_place(self, place_id: str) -> PlaceInfo:
        for place in self._catalog.list_places():
            if place.place_id == place_id:
                return place
        raise IntercomServiceError("place_not_found", 404)

    def _get_cached_snapshot(self, key: str) -> bytes | None:
        entry = self._snapshot_cache.get(key)
        if entry is None:
            return None
        expires_at, data = entry
        if time.monotonic() >= expires_at:
            self._snapshot_cache.pop(key, None)
            return None
        return data

    def list_places(self) -> list[Any]:
        """Return catalog places without hitting operator finance endpoints."""
        return list(self._catalog.list_places())

    def _store_snapshot(self, key: str, data: bytes) -> None:
        now = time.monotonic()
        if len(self._snapshot_cache) >= _MAX_SNAPSHOT_CACHE_ENTRIES:
            expired = [k for k, (exp, _) in self._snapshot_cache.items() if now >= exp]
            for k in expired:
                self._snapshot_cache.pop(k, None)
        while len(self._snapshot_cache) >= _MAX_SNAPSHOT_CACHE_ENTRIES:
            oldest = min(self._snapshot_cache, key=lambda k: self._snapshot_cache[k][0])
            self._snapshot_cache.pop(oldest, None)
        self._snapshot_cache[key] = (now + SNAPSHOT_TTL_SEC, data)

    async def _try_snapshot_fetch(self, coro: Any) -> tuple[bytes | None, bool]:
        """Return `(valid_jpeg, saw_invalid_bytes)`; propagate 401/WAF immediately."""
        try:
            raw = await coro
        except _OPERATOR_ERRORS as err:
            if is_unauthorized(err) or isinstance(err, ServicePipeBlockError):
                raise _map_operator_error(err, "snapshot_unavailable") from None
            return None, False
        valid = _validate_jpeg(raw)
        return valid, valid is None

    async def async_open_lock(self, lock_id: str) -> dict[str, Any]:
        """Send a single `accessControlOpen` command without automatic retry."""
        client = self._build_client()
        lock = self._resolve_lock(lock_id)
        if not lock.openable:
            raise IntercomServiceError("lock_not_openable", 403)
        client.http.user_agent.place_id = lock.place_id
        try:
            await client.open_lock(lock.place_id, lock.access_control_id, lock.entrance_id)
        except _OPERATOR_ERRORS as err:
            raise _map_operator_error(err, "lock_open_failed") from None
        LOGGER.info("Door opened: lock_id=%s", lock.lock_id)
        self._emit(
            "door.opened",
            {
                "lock_id": lock.lock_id,
                "place_id": lock.place_id,
                "access_control_id": lock.access_control_id,
                "entrance_id": lock.entrance_id,
                "name": lock.name,
            },
        )
        return {"ok": True, "lock_id": lock.lock_id, "name": lock.name}

    async def async_get_camera_snapshot(
        self, camera_id: str, *, fresh: bool = False
    ) -> bytes:
        """Fetch camera JPEG snapshot with 5s TTL cache and A-48 intercom fallback."""
        client = self._build_client()
        membership = self._catalog.camera_membership(camera_id)
        if membership is None and not self._catalog.has_camera(camera_id):
            raise IntercomServiceError("camera_not_found", 404)
        cache_key = f"cam:{camera_id}"
        if not fresh and (cached := self._get_cached_snapshot(cache_key)) is not None:
            return cached
        data, saw_invalid = await self._try_snapshot_fetch(
            client.query_camera_snapshot(camera_id, SNAPSHOT_WIDTH, SNAPSHOT_HEIGHT)
        )
        if data is None and membership is not None and membership.access_control_id is not None:
            client.http.user_agent.place_id = membership.place_id
            data, fb_invalid = await self._try_snapshot_fetch(
                client.query_intercom_snapshot(
                    membership.place_id,
                    membership.access_control_id,
                    membership.entrance_id,
                    width=SNAPSHOT_WIDTH,
                    height=SNAPSHOT_HEIGHT,
                )
            )
            saw_invalid = saw_invalid or fb_invalid
        if data is None:
            code = "invalid_snapshot" if saw_invalid else "snapshot_unavailable"
            raise IntercomServiceError(code, 502)
        self._store_snapshot(cache_key, data)
        return data

    async def async_get_lock_snapshot(self, lock_id: str, *, fresh: bool = False) -> bytes:
        """Fetch intercom door JPEG snapshot with 5s TTL cache and camera fallback."""
        client = self._build_client()
        lock = self._resolve_lock(lock_id)
        cache_key = f"lock:{lock.lock_id}"
        if not fresh and (cached := self._get_cached_snapshot(cache_key)) is not None:
            return cached
        client.http.user_agent.place_id = lock.place_id
        data, saw_invalid = await self._try_snapshot_fetch(
            client.query_intercom_snapshot(
                lock.place_id,
                lock.access_control_id,
                lock.entrance_id,
                width=SNAPSHOT_WIDTH,
                height=SNAPSHOT_HEIGHT,
            )
        )
        if data is None and lock.camera_id is not None:
            data, fb_invalid = await self._try_snapshot_fetch(
                client.query_camera_snapshot(lock.camera_id, SNAPSHOT_WIDTH, SNAPSHOT_HEIGHT)
            )
            saw_invalid = saw_invalid or fb_invalid
        if data is None:
            code = "invalid_snapshot" if saw_invalid else "snapshot_unavailable"
            raise IntercomServiceError(code, 502)
        self._store_snapshot(cache_key, data)
        return data

    def _format_code_result(
        self, lock: CatalogLock, entry: dict[str, Any], *, cached: bool
    ) -> dict[str, Any]:
        return {
            "lock_id": lock.lock_id,
            "access_control_id": lock.access_control_id,
            "code": entry["code"],
            "type": entry["type"],
            "update_date": entry["update_date"],
            "unavailable": entry["unavailable"],
            "cached": cached,
        }

    def _cache_code_entry(
        self, access_control_id: str, entry: dict[str, Any], ttl_sec: float
    ) -> None:
        self._code_cache[access_control_id] = (time.monotonic() + ttl_sec, entry)

    def _get_cached_code(self, access_control_id: str) -> dict[str, Any] | None:
        cached = self._code_cache.get(access_control_id)
        if cached is None:
            return None
        expires_at, entry = cached
        if time.monotonic() >= expires_at:
            self._code_cache.pop(access_control_id, None)
            return None
        return entry

    async def async_get_emergency_code(self, lock_id: str) -> dict[str, Any]:
        """Fetch emergency keypad code with 7d positive / 1h negative RAM cache."""
        client = self._build_client()
        lock = self._resolve_lock(lock_id)
        cached = self._get_cached_code(lock.access_control_id)
        if cached is not None:
            return self._format_code_result(lock, cached, cached=True)
        client.http.user_agent.place_id = lock.place_id
        try:
            raw = await async_query_temporal_code(client.http, lock.access_control_id)
        except _OPERATOR_ERRORS as err:
            if is_temporal_code_unavailable_error(err):
                neg = {"code": None, "type": None, "update_date": None, "unavailable": True}
                self._cache_code_entry(
                    lock.access_control_id, neg, TEMPORAL_CODE_NEGATIVE_TTL_SEC
                )
                return self._format_code_result(lock, neg, cached=False)
            raise _map_operator_error(err, "emergency_code_failed") from None
        parsed = parse_temporal_code_payload(raw)
        if parsed is None:
            neg = {"code": None, "type": None, "update_date": None, "unavailable": True}
            self._cache_code_entry(lock.access_control_id, neg, TEMPORAL_CODE_NEGATIVE_TTL_SEC)
            return self._format_code_result(lock, neg, cached=False)
        entry = {
            "code": parsed["code"],
            "type": parsed["type"],
            "update_date": parsed["update_date"],
            "unavailable": False,
        }
        self._cache_code_entry(lock.access_control_id, entry, TEMPORAL_CODE_POSITIVE_TTL_SEC)
        return self._format_code_result(lock, entry, cached=False)

    def _record_balance_transitions(
        self,
        place: PlaceInfo,
        *,
        blocked: bool,
        amount_sum: float | None,
        days_to_block: int | None,
    ) -> None:
        prev_blocked, prev_low = self._balance_state.get(place.place_id, (False, None))
        if blocked and not prev_blocked:
            self._emit(
                "account.blocked",
                {
                    "place_id": place.place_id,
                    "place_address": place.address,
                    "blocked": True,
                    "amount_sum": amount_sum,
                    "days_to_block": days_to_block,
                },
            )
        new_low: int | None = None
        if days_to_block is not None and days_to_block <= BALANCE_LOW_DAYS_THRESHOLD:
            new_low = days_to_block
            if prev_low is None or days_to_block < prev_low:
                self._emit(
                    "balance.low",
                    {
                        "place_id": place.place_id,
                        "place_address": place.address,
                        "amount_sum": amount_sum,
                        "days_to_block": days_to_block,
                    },
                )
        self._balance_state[place.place_id] = (blocked, new_low)

    async def async_get_balances(
        self, *, include_payment_link: bool = False
    ) -> list[dict[str, Any]]:
        """Query balance per catalog place and emit blocked/low transition events."""
        client = self._build_client()
        results: list[dict[str, Any]] = []
        for place in self._catalog.list_places():
            client.http.user_agent.place_id = place.place_id
            try:
                raw = await client.query_balance(place.place_id)
            except _OPERATOR_ERRORS as err:
                raise _map_operator_error(err, "balance_query_failed") from None
            finance = raw if isinstance(raw, dict) else {}
            amount_sum = _opt_float(finance.get("amountSum"))
            blocked = _parse_blocked(finance)
            days_to_block = _opt_int(finance.get("daysToBlock"))
            self._record_balance_transitions(
                place,
                blocked=blocked,
                amount_sum=amount_sum,
                days_to_block=days_to_block,
            )
            item: dict[str, Any] = {
                "place_id": place.place_id,
                "place_address": place.address,
                "balance": _opt_float(finance.get("balance")),
                "amount_sum": amount_sum,
                "blocked": blocked,
                "days_to_block": days_to_block,
            }
            if include_payment_link:
                raw_link = finance.get("paymentLink")
                item["payment_link"] = raw_link if isinstance(raw_link, str) else None
            results.append(item)
        return results

    async def async_get_dnd(self, place_id: str) -> list[dict[str, Any]]:
        """Return full DND settings list for a catalog place."""
        client = self._build_client()
        place = self._require_place(place_id)
        client.http.user_agent.place_id = place.place_id
        try:
            items = await client.query_dnd_settings(place.place_id)
        except _OPERATOR_ERRORS as err:
            raise _map_operator_error(err, "dnd_query_failed") from None
        if not isinstance(items, list):
            return []
        return [dict(item) for item in items if isinstance(item, dict)]

    async def async_set_dnd(self, place_id: str, updates: Any) -> list[dict[str, Any]]:
        """Serialize per-place DND read-modify-write preserving untouched items."""
        place = self._require_place(place_id)
        normalized = _normalize_dnd_updates(updates)
        lock = self._dnd_locks.setdefault(place.place_id, asyncio.Lock())
        async with lock:
            client = self._build_client()
            client.http.user_agent.place_id = place.place_id
            try:
                current = await client.query_dnd_settings(place.place_id)
            except _OPERATOR_ERRORS as err:
                raise _map_operator_error(err, "dnd_query_failed") from None
            merged = _merge_dnd_items(current, normalized)
            try:
                ok = await client.post_dnd_settings(place.place_id, merged)
            except _OPERATOR_ERRORS as err:
                raise _map_operator_error(err, "dnd_update_rejected") from None
            if not ok:
                raise IntercomServiceError("dnd_update_rejected", 502)
            return merged
