"""Home Assistant glue for app brand selection (pure types live in `_core.brand`)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
import json
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback

from ._core.brand import (
    BRANDS,
    MY_HOME,
    SMART_DOMRU,
    AppBrand,
    brand_for_operator,
    brand_for_places,
)
from .const import CONF_USER_AGENT

if TYPE_CHECKING:
    from .coordinator import ElektronnyGorodUpdateCoordinator


@callback
def async_settle_app_brand(
    hass: HomeAssistant,
    entry: ConfigEntry,
    coordinator: ElektronnyGorodUpdateCoordinator,
    credentials_snapshot: Callable[[Mapping[str, Any]], tuple[Any, ...]],
) -> None:
    """Определить и запомнить приложение, которым представляется запись (A-156)."""
    agent = coordinator.user_agent
    if agent.brand is None:
        agent.brand = brand_for_places((coordinator.data or {}).get("places"))
    if agent.brand is None:
        return
    stored = json.loads(entry.data[CONF_USER_AGENT])
    if stored.get("brand") == agent.brand.code:
        return
    stored["brand"] = agent.brand.code
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_USER_AGENT: json.dumps(stored)}
    )
    coordinator.credentials = credentials_snapshot(entry.data)


__all__ = [
    "BRANDS",
    "MY_HOME",
    "SMART_DOMRU",
    "AppBrand",
    "async_settle_app_brand",
    "brand_for_operator",
    "brand_for_places",
]
