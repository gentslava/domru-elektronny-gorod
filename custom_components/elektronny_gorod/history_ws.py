"""Authenticated, read-only WebSocket browser for previous call history."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

import probatio as vol

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er

from .access_keys import HistoryEvent, get_key_cache
from .coordinator import async_get_coordinator
from .const import (
    CONF_ACCOUNT_ID,
    CONF_SUBSCRIBER_ID,
    DOMAIN,
    EVENT_KEY_ACTIVATED,
    LOGGER,
)
from .device import place_display_name
from .history import (
    access_history_unique_id,
    account_history_unique_id,
    place_history_unique_id,
    resolve_history_event_type,
)


_WS_REGISTERED = f"{DOMAIN}_history_ws_registered"


@dataclass(frozen=True, slots=True)
class HistoryBrowseTarget:
    """Resolved entity-scoped history source."""

    coordinator: Any
    place_ids: tuple[str, ...]
    sources: dict[tuple[str, str], str]
    source_name: str
    aggregate: bool
    sole_intercom: bool = False
    entry_id: str | None = None


def _is_sole_intercom(
    source_locks: dict[tuple[str, str], dict[str, Any]],
    place_id: str,
) -> bool:
    """Return True when `place_id` has exactly one known access control."""
    return sum(1 for key_place_id, _ in source_locks if key_place_id == place_id) == 1


def _resolve_entry_target(
    entry: Any,
    coordinator: Any,
    source_locks: dict[tuple[str, str], dict[str, Any]],
    unique_id: str,
) -> HistoryBrowseTarget | None:
    """Resolve an account-level or place-level aggregate history entity."""
    account_id = str(entry.data.get(CONF_ACCOUNT_ID) or "")
    subscriber_id = str(entry.data.get(CONF_SUBSCRIBER_ID) or "")
    if not (account_id and subscriber_id):
        return None
    if unique_id == account_history_unique_id(account_id, subscriber_id):
        return HistoryBrowseTarget(
            coordinator=coordinator,
            place_ids=tuple(sorted({key[0] for key in source_locks})),
            sources={
                key: str(lock.get("name") or key[1])
                for key, lock in source_locks.items()
            },
            source_name=entry.title,
            aggregate=True,
            entry_id=entry.entry_id,
        )
    for place_id in sorted({key[0] for key in source_locks}):
        if unique_id != place_history_unique_id(account_id, subscriber_id, place_id):
            continue
        place_sources = {
            key: str(lock.get("name") or key[1])
            for key, lock in source_locks.items()
            if key[0] == place_id
        }
        return HistoryBrowseTarget(
            coordinator=coordinator,
            place_ids=(place_id,),
            sources=place_sources,
            source_name=place_display_name(coordinator.data, place_id),
            aggregate=True,
            entry_id=entry.entry_id,
        )
    return None


def _access_control_sources(
    coordinator: Any,
) -> dict[tuple[str, str], dict[str, Any]]:
    """Return one stable representative per place/access-control pair."""
    sources: dict[tuple[str, str], dict[str, Any]] = {}
    for lock_info in (coordinator.data or {}).get("locks") or []:
        place_id = str(lock_info.get("place_id") or "")
        access_control_id = str(lock_info.get("access_control_id") or "")
        if not place_id or not access_control_id:
            continue
        key = (place_id, access_control_id)
        current = sources.get(key)
        if current is None or str(lock_info.get("entrance_id") or "") < str(
            current.get("entrance_id") or ""
        ):
            sources[key] = lock_info
    return sources


def _resolve_target(
    hass: HomeAssistant,
    entity_id: str,
) -> HistoryBrowseTarget | None:
    """Resolve a registered account/place/access history entity by stable ID."""
    registry_entry = er.async_get(hass).async_get(entity_id)
    if (
        registry_entry is None
        or registry_entry.platform != DOMAIN
        or not registry_entry.config_entry_id
    ):
        return None
    coordinator = async_get_coordinator(hass, registry_entry.config_entry_id)
    if coordinator is None:
        return None
    source_locks = _access_control_sources(coordinator)
    entry = hass.config_entries.async_get_entry(registry_entry.config_entry_id)
    if entry is not None:
        entry_target = _resolve_entry_target(
            entry, coordinator, source_locks, registry_entry.unique_id
        )
        if entry_target is not None:
            return entry_target

    for (place_id, access_control_id), lock_info in source_locks.items():
        expected_unique_id = access_history_unique_id(place_id, access_control_id)
        if registry_entry.unique_id == expected_unique_id:
            return HistoryBrowseTarget(
                coordinator=coordinator,
                place_ids=(place_id,),
                sources={
                    (place_id, access_control_id): str(
                        lock_info.get("name") or access_control_id
                    )
                },
                source_name=str(lock_info.get("name") or access_control_id),
                aggregate=False,
                sole_intercom=_is_sole_intercom(source_locks, place_id),
                entry_id=registry_entry.config_entry_id,
            )
    return None


def _serialize_history_row(
    event: HistoryEvent,
    event_type: str,
    target: HistoryBrowseTarget,
) -> dict[str, Any] | None:
    """Serialize one matched history event row or return None if filtered out."""
    source_key = (event.place_id, event.source_id)
    is_ac_match = (
        event.source_type == "accessControl" and source_key in target.sources
    )
    is_place_key_match = (
        event.source_type != "accessControl"
        and event_type == EVENT_KEY_ACTIVATED
        and event.place_id in target.place_ids
        and (target.aggregate or target.sole_intercom)
    )
    if not (is_ac_match or is_place_key_match):
        return None
    result: dict[str, Any] = {
        "event_id": event.id,
        "event_type": event_type,
        "occurred_at": event.timestamp,
    }
    if event.key_name is not None:
        result["key_name"] = event.key_name
    if event.key_service_id is not None:
        result["key_service_id"] = event.key_service_id
    if target.aggregate:
        result["place_id"] = event.place_id
        if is_ac_match:
            result["source_id"] = event.source_id
            result["source_name"] = target.sources[source_key]
    return result


def _serialize_history_events(
    events: Iterable[HistoryEvent],
    target: HistoryBrowseTarget,
) -> list[dict[str, Any]]:
    """Filter and serialize one history page for the resolved target."""
    rows: list[dict[str, Any]] = []
    for event in events:
        event_type = resolve_history_event_type(event)
        if event_type is None:
            continue
        row = _serialize_history_row(event, event_type, target)
        if row is not None:
            rows.append(row)
    return rows


async def _async_fetch_history_page(
    hass: HomeAssistant,
    target: HistoryBrowseTarget,
    place_ids: list[int],
    page_num: int,
) -> Any:
    """Query one page, attaching the warm access-key cache when populated."""
    entry_id = getattr(target, "entry_id", None)
    key_cache = get_key_cache(hass, entry_id) if entry_id else None
    if key_cache and key_cache.has_any(target.place_ids):
        return await target.coordinator.api.query_events(
            place_ids,
            page=page_num,
            key_resolver=key_cache,
        )
    return await target.coordinator.api.query_events(place_ids, page=page_num)


async def async_handle_history(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return one sanitized backend page for an authorized history entity."""
    entity_id = msg["entity_id"]
    user = connection.user
    if user is None or (
        not user.is_admin
        and not user.permissions.check_entity(entity_id, POLICY_READ)
    ):
        raise Unauthorized

    target = _resolve_target(hass, entity_id)
    if target is None:
        connection.send_error(
            msg["id"],
            "history_entity_not_found",
            "History entity is not available",
        )
        return
    try:
        place_ids = [int(place_id) for place_id in target.place_ids]
    except ValueError:
        connection.send_error(
            msg["id"],
            "history_entity_invalid",
            "History entity has an invalid place identifier",
        )
        return
    if not place_ids:
        connection.send_error(
            msg["id"],
            "history_entity_invalid",
            "History entity has no places",
        )
        return

    try:
        page = await _async_fetch_history_page(hass, target, place_ids, msg["page"])
    except Exception as ex:  # noqa: BLE001 - optional feature degradation
        LOGGER.debug("History browse fetch failed (%s)", type(ex).__name__)
        connection.send_error(
            msg["id"],
            "history_unavailable",
            "History is temporarily unavailable",
        )
        return

    connection.send_result(
        msg["id"],
        {
            "entity_id": entity_id,
            "source_name": target.source_name,
            "events": _serialize_history_events(page.events, target),
            "page": page.number,
            "last": page.last,
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/history",
        vol.Required("entity_id"): cv.entity_id,
        vol.Optional("page", default=0): vol.All(
            int,
            vol.Range(min=0, max=100),
        ),
    }
)
@websocket_api.async_response
async def ws_history(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Handle a browser request without mutating EventEntity state."""
    await async_handle_history(hass, connection, msg)


@callback
def async_register_history_ws_command(hass: HomeAssistant) -> None:
    """Register the global history command once for all config entries."""
    if hass.data.get(_WS_REGISTERED):
        return
    websocket_api.async_register_command(hass, ws_history)
    hass.data[_WS_REGISTERED] = True
