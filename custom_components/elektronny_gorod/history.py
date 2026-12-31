"""Durable, privacy-safe event-history polling primitives."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store

from .access_keys import (
    EXPLICIT_KEY_EVENT_TYPES,
    INFO_NOTIFICATION_EVENT_TYPE,
    AccessKeyIndexCache,
    HistoryEvent,
    KeyMatch,
    KeyResolver,
    register_key_cache,
    unregister_key_cache,
)
from .const import DOMAIN, EVENT_KEY_ACTIVATED, LOGGER


_GENERAL_EVENT_TYPES: dict[str, str] = {
    "accessControlCallAccepted": "call_accepted",
    "accessControlCallMissed": "call_missed",
    **dict.fromkeys(EXPLICIT_KEY_EVENT_TYPES, EVENT_KEY_ACTIVATED),
}
_CAMERA_MOTION_EVENT_SUBJECT_ID = 126
_CAMERA_LOOKBACK = timedelta(days=1)
_STORAGE_VERSION = 1
_MAX_STORED_IDS = 200
_KEY_CACHE_REFRESH_EVERY_POLLS = 6

HISTORY_POLL_INTERVAL = timedelta(minutes=5)
SIGNAL_HISTORY_EVENT = f"{DOMAIN}_history_event"


def history_signal(entry_id: str) -> str:
    """Return the durable-history dispatcher signal for one config entry."""
    return f"{SIGNAL_HISTORY_EVENT}_{entry_id}"


def account_history_unique_id(account_id: str, subscriber_id: str) -> str:
    """Return the stable registry ID for the legacy account history stream."""
    return f"{DOMAIN}_event_history_account_{account_id}_{subscriber_id}"


def place_history_unique_id(account_id: str, subscriber_id: str, place_id: str) -> str:
    """Return the stable registry ID for one place-history stream."""
    return f"{DOMAIN}_event_history_place_{account_id}_{subscriber_id}_{place_id}"


def access_history_unique_id(place_id: str, access_control_id: str) -> str:
    """Return the stable registry ID for one intercom-history stream."""
    return f"{DOMAIN}_event_history_access_{place_id}_{access_control_id}"


def camera_history_unique_id(camera_id: str) -> str:
    """Return the stable registry ID for one camera-history stream."""
    return f"{DOMAIN}_event_history_camera_{camera_id}"


def _general_stream_key(event: Any) -> str:
    """Return the watermark stream for one general-history source."""
    return (
        f"general:{event.place_id}:"
        f"{event.source_type}:{event.source_id}"
    )


def map_general_event_type(event_type: str) -> str | None:
    """Map one runtime-verified backend event type to its HA event type."""
    return _GENERAL_EVENT_TYPES.get(event_type)


def resolve_history_event_type(event: HistoryEvent) -> str | None:
    """Resolve HA event type for a sanitized HistoryEvent, including key fallback."""
    mapped = map_general_event_type(event.event_type)
    if mapped is not None:
        return mapped
    if event.event_type == INFO_NOTIFICATION_EVENT_TYPE and (
        event.key_name is not None or event.key_service_id is not None
    ):
        return EVENT_KEY_ACTIVATED
    return None


class HistoryWatermark:
    """Bounded per-stream event-ID watermark with a silent first baseline."""

    def __init__(
        self,
        seen: Mapping[str, Iterable[str]] | None = None,
        *,
        max_ids: int = 200,
    ) -> None:
        self._max_ids = max_ids
        self._seen: dict[str, list[str]] = {
            stream: list(dict.fromkeys(str(event_id) for event_id in event_ids))[
                :max_ids
            ]
            for stream, event_ids in (seen or {}).items()
        }

    def ingest(self, stream: str, event_ids: Iterable[str]) -> tuple[str, ...]:
        """Record newest-first IDs and return unseen IDs after baseline."""
        incoming = list(dict.fromkeys(str(event_id) for event_id in event_ids))
        previous = self._seen.get(stream)
        if previous is None:
            self._seen[stream] = incoming[: self._max_ids]
            return ()

        previous_ids = set(previous)
        new_ids = tuple(
            event_id for event_id in incoming if event_id not in previous_ids
        )
        incoming_ids = set(incoming)
        self._seen[stream] = (
            incoming
            + [event_id for event_id in previous if event_id not in incoming_ids]
        )[: self._max_ids]
        return new_ids

    def as_dict(self) -> dict[str, list[str]]:
        """Return the versionable, JSON-serializable storage payload."""
        return {stream: list(event_ids) for stream, event_ids in self._seen.items()}


class HistoryPoller:
    """Fetch sanitized history and emit only new, verified event types."""

    def __init__(
        self,
        coordinator: Any,
        watermark: HistoryWatermark,
        emit: Callable[[dict[str, Any]], None],
        *,
        camera_enabled: Callable[[str], bool] | None = None,
        key_resolver: KeyResolver | None = None,
    ) -> None:
        self._coordinator = coordinator
        self._watermark = watermark
        self._emit = emit
        self._camera_enabled = camera_enabled or (lambda _camera_id: False)
        self._key_resolver = key_resolver

    def _collect_place_ids(self) -> list[int]:
        """Extract integer place IDs from the current coordinator snapshot."""
        place_ids: list[int] = []
        for subscriber_place in (self._coordinator.data or {}).get("places") or []:
            place_id = (subscriber_place.get("place") or {}).get("id")
            if place_id is None:
                continue
            try:
                place_ids.append(int(place_id))
            except (TypeError, ValueError):
                continue
        return place_ids

    async def _async_poll_general(self) -> bool:
        """Poll place-wide access/call history events and emit unseen whitelisted types."""
        place_ids = self._collect_place_ids()
        if not place_ids:
            return False
        try:
            if self._key_resolver:
                page = await self._coordinator.api.query_events(
                    place_ids,
                    page=0,
                    key_resolver=self._key_resolver,
                )
            else:
                page = await self._coordinator.api.query_events(place_ids, page=0)
        except Exception as ex:  # noqa: BLE001
            LOGGER.debug("General history fetch failed (%s)", type(ex).__name__)
            return False

        by_source: dict[str, list[str]] = {}
        for event in page.events:
            stream = _general_stream_key(event)
            by_source.setdefault(stream, []).append(event.id)
        new_events = {
            (stream, event_id)
            for stream, event_ids in by_source.items()
            for event_id in self._watermark.ingest(stream, event_ids)
        }
        for event in reversed(page.events):
            mapped_type = resolve_history_event_type(event)
            if (
                (_general_stream_key(event), event.id) not in new_events
                or mapped_type is None
            ):
                continue
            payload: dict[str, Any] = {
                "event_type": mapped_type,
                "event_id": event.id,
                "occurred_at": event.timestamp,
                "place_id": event.place_id,
                "source_type": event.source_type,
                "source_id": event.source_id,
            }
            if event.key_name is not None:
                payload["key_name"] = event.key_name
            if event.key_service_id is not None:
                payload["key_service_id"] = event.key_service_id
            self._emit(payload)
        return True

    async def _async_poll_camera(
        self, camera_id: str, *, lower_date: str, upper_date: str
    ) -> bool:
        """Poll one camera's forpost motion events and emit unseen detections."""
        try:
            camera_events = await self._coordinator.api.query_camera_events(
                camera_id,
                lower_date=lower_date,
                upper_date=upper_date,
            )
        except Exception as ex:  # noqa: BLE001
            LOGGER.debug(
                "Camera history fetch failed for camera_id=%s (%s)",
                camera_id,
                type(ex).__name__,
            )
            return False

        new_camera_ids = set(
            self._watermark.ingest(
                f"camera:{camera_id}",
                (event.id for event in camera_events),
            )
        )
        for event in reversed(camera_events):
            if (
                event.id not in new_camera_ids
                or event.event_subject_id != _CAMERA_MOTION_EVENT_SUBJECT_ID
            ):
                continue
            self._emit(
                {
                    "event_type": "motion",
                    "event_id": event.id,
                    "occurred_at": event.timestamp,
                    "camera_id": event.camera_id,
                    "duration": event.duration,
                    "recording_available": (
                        event.available and event.goto_enabled
                    ),
                }
            )
        return True

    async def _async_poll_cameras(self) -> bool:
        """Poll enabled intercom/public cameras in sequence; return True if any succeeded."""
        upper = datetime.now(UTC).replace(microsecond=0)
        lower = upper - _CAMERA_LOOKBACK
        lower_date = lower.isoformat().replace("+00:00", "Z")
        upper_date = upper.isoformat().replace("+00:00", "Z")
        any_success = False
        for camera in (self._coordinator.data or {}).get("cameras") or []:
            camera_id = camera.get("id")
            # Камеры соседних подъездов (`neighbor`, #117) в фоновый опрос не
            # входят намеренно: приложение события чужих подъездов в фоне не
            # запрашивает, а каждый сосед добавил бы запрос в каждый цикл
            # истории (ADR-0006). Их архив открывается по запросу в media source.
            if not camera_id or camera.get("source") not in ("intercom", "public"):
                continue
            cid = str(camera_id)
            if not self._camera_enabled(cid):
                continue
            if await self._async_poll_camera(
                cid, lower_date=lower_date, upper_date=upper_date
            ):
                any_success = True
        return any_success

    async def async_poll(self) -> bool:
        """Poll page zero and emit unseen whitelisted events chronologically."""
        general_ok = await self._async_poll_general()
        cameras_ok = await self._async_poll_cameras()
        return general_ok or cameras_ok


class HistoryManager:
    """Own storage and timer lifecycle for one config entry's history poller."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        coordinator: Any,
    ) -> None:
        self._hass = hass
        self._entry_id = entry_id
        self._store: Store[dict[str, Any]] = Store(
            hass,
            _STORAGE_VERSION,
            f"{DOMAIN}.history.{entry_id}",
        )
        self._coordinator = coordinator
        self._watermark = HistoryWatermark(max_ids=_MAX_STORED_IDS)
        self._key_cache = AccessKeyIndexCache()
        self._polls_since_key_refresh = 0
        self._poller: HistoryPoller | None = None
        self._unsub_interval: CALLBACK_TYPE | None = None
        self._poll_lock = asyncio.Lock()
        self._stopped = False

    def resolve_access_key(self, place_id: str, message: object) -> KeyMatch | None:
        """Resolve an access key from the entry's cached per-place index."""
        return self._key_cache.resolve(place_id, message)

    async def _async_refresh_key_cache(self) -> None:
        """Refresh the entry's per-place access-key index when API exists."""
        api = getattr(self._coordinator, "api", None)
        places = (getattr(self._coordinator, "data", None) or {}).get("places") or []
        if api is None or not places:
            return
        client = api if hasattr(api, "query_access_keys") else getattr(api, "http", None)
        if client is None:
            return
        await self._key_cache.async_refresh(client, places)

    @callback
    def _emit_event(self, payload: dict[str, Any]) -> None:
        """Dispatch one sanitized history event unless this manager is stopped."""
        if not self._stopped:
            async_dispatcher_send(
                self._hass,
                history_signal(self._entry_id),
                payload,
            )

    async def async_start(self) -> None:
        """Restore opaque IDs, warm access keys, baseline, then schedule polling."""
        if self._stopped:
            return
        register_key_cache(self._hass, self._entry_id, self._key_cache)
        stored = await self._store.async_load()
        if self._stopped:
            return
        streams = (stored or {}).get("streams") or {}
        if not isinstance(streams, Mapping):
            streams = {}
        self._watermark = HistoryWatermark(
            streams,
            max_ids=_MAX_STORED_IDS,
        )
        self._poller = HistoryPoller(
            self._coordinator,
            self._watermark,
            self._emit_event,
            camera_enabled=self._camera_enabled,
            key_resolver=self._key_cache,
        )
        await self._async_refresh_key_cache()
        if self._stopped:
            return
        self._polls_since_key_refresh = 0
        await self.async_poll()
        if self._stopped:
            return
        self._unsub_interval = async_track_time_interval(
            self._hass,
            self._async_interval,
            HISTORY_POLL_INTERVAL,
        )

    @callback
    def _camera_enabled(self, camera_id: str) -> bool:
        """Return whether this entry's motion-history entity is enabled."""
        registry = er.async_get(self._hass)
        entity_id = registry.async_get_entity_id(
            "event",
            DOMAIN,
            camera_history_unique_id(camera_id),
        )
        if entity_id is None:
            return False
        entry = registry.async_get(entity_id)
        return (
            entry is not None
            and entry.config_entry_id == self._entry_id
            and entry.disabled_by is None
        )

    async def _async_run_locked_poll(self, *, refresh_keys: bool) -> bool:
        """Execute one locked poll cycle with stop guards at every await point."""
        if self._stopped or self._poller is None:
            return False
        if refresh_keys:
            self._polls_since_key_refresh = 0
            await self._async_refresh_key_cache()
            if self._stopped:
                return False
        success = await self._poller.async_poll()
        if not success or self._stopped:
            return False
        await self._store.async_save({"streams": self._watermark.as_dict()})
        return True

    async def async_poll(self, *, refresh_keys: bool = False) -> bool:
        """Run at most one poll and persist only bounded opaque event IDs."""
        if self._stopped or self._poller is None:
            return False
        if self._poll_lock.locked():
            LOGGER.debug("History poll skipped: previous poll still running")
            return False
        async with self._poll_lock:
            return await self._async_run_locked_poll(refresh_keys=refresh_keys)

    async def _async_interval(self, _now: datetime) -> None:
        """Handle one HA interval callback."""
        if self._stopped:
            return
        self._polls_since_key_refresh += 1
        refresh_keys = (
            self._polls_since_key_refresh >= _KEY_CACHE_REFRESH_EVERY_POLLS
        )
        await self.async_poll(refresh_keys=refresh_keys)

    @callback
    def async_stop(self) -> None:
        """Cancel future polls and unregister key cache on config-entry unload."""
        self._stopped = True
        unregister_key_cache(self._hass, self._entry_id)
        if self._unsub_interval is not None:
            self._unsub_interval()
            self._unsub_interval = None
