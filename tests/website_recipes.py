"""Executable Home Assistant tests for public website automation recipes.

Loads YAML directly from `website/src/data/automations.ts` (pure Python, no Node
or npm needed) and runs real HA components (`automation`, `script`, `timer`,
`input_boolean`, `input_text`, `device_registry`, `entity_registry`) with local transport doubles.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import entity_sources
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util import yaml as ha_yaml
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.elektronny_gorod.const import DOMAIN

REPO_ROOT = Path(__file__).resolve().parents[1]
AUTOMATIONS_TS = REPO_ROOT / "website/src/data/automations.ts"
GUIDE_EN = REPO_ROOT / "docs/guides/en.md"


@dataclass(frozen=True)
class Recipe:
    recipe_id: str
    category: str
    kind: str
    yaml_text: str


def _load_recipes() -> dict[str, Recipe]:
    """Read only the catalog's literal fields. Reject computed YAML instead of guessing."""
    source = AUTOMATIONS_TS.read_text(encoding="utf-8")
    records: dict[str, Recipe] = {}
    fields = {}
    for name, literal, template in re.findall(
        r"""^\s*(id|category|kind|yaml):\s*(?:["']([^"'\n]+)["']|`((?:[^`\\]|\\.)*)`)""",
        source,
        re.MULTILINE,
    ):
        assert name not in fields, f"Repeated {name} in recipe {fields.get('id')}"
        if name != "yaml":
            fields[name] = literal
            continue
        rid = fields["id"]
        assert rid not in records and '${' not in template, rid
        # Only escaped backslashes and backticks occur in these literal recipes.
        assert not re.search(r"\\[^\\`]", template.replace("\\\\", "")), rid
        text = template.replace("\\\\", "\\").replace("\\`", "`")
        records[rid] = Recipe(rid, fields["category"], fields.get("kind", "automation"), text)
        fields.clear()
    assert records and not fields

    return records


RECIPES = _load_recipes()


def _substitute(yaml_text: str, mapping: dict[str, str | list[str]]) -> dict[str, Any]:
    """Replace placeholders the same way users / entity-fill do, then parse YAML."""
    lines = yaml_text.splitlines()
    out: list[str] = []
    for line in lines:
        expanded = False
        for placeholder, replacement in mapping.items():
            if isinstance(replacement, list):
                m = re.match(rf"^( *- ){re.escape(placeholder)}$", line)
                if m:
                    prefix = m.group(1)
                    out.extend(f"{prefix}{item}" for item in replacement)
                    expanded = True
                    break
        if not expanded:
            updated = line
            for placeholder, replacement in mapping.items():
                if isinstance(replacement, str):
                    updated = re.sub(
                        rf"(?<![\w.]){re.escape(placeholder)}(?!\w)",
                        replacement,
                        updated,
                    )
            out.append(updated)
    parsed = ha_yaml.parse_yaml("\n".join(out))
    assert isinstance(parsed, dict)
    return parsed


def _register_integration_door(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    slug: str,
    *,
    with_camera: bool = False,
    lock_object_id: str | None = None,
) -> dict[str, str]:
    """Register a realistic integration door device (event + lock + call_state [+ camera])."""
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    device = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, f"intercom_{slug}")},
        name=f"Door {slug}",
    )
    objects = {
        "event": ("event", f"{slug}_doorbell_call"),
        "lock": ("lock", lock_object_id or f"{slug}_lock"),
        "call_state": ("sensor", f"{slug}_call_state"),
    }
    if with_camera:
        objects["camera"] = ("camera", f"{slug}_camera")
    result = {
        key: ent_reg.async_get_or_create(
            domain, DOMAIN, object_id, config_entry=entry,
            device_id=device.id, suggested_object_id=object_id,
        ).entity_id
        for key, (domain, object_id) in objects.items()
    }
    sources = entity_sources(hass)
    for eid in result.values():
        sources[eid] = {"domain": DOMAIN}
    return result


async def _setup_recipe_components(hass: HomeAssistant, config: dict[str, Any]) -> None:
    """Load real HA components declared by a recipe config."""
    assert config.get("automation"), "Expected a non-empty automation list"
    for component in ("input_boolean", "input_text", "timer", "script", "automation"):
        if component in config:
            assert await async_setup_component(
                hass, component, {component: config[component]}
            ), f"Failed to set up {component}"
    await hass.async_block_till_done()
    loaded = hass.states.async_all("automation")
    assert len(loaded) == len(config["automation"])
    assert all(automation.state == "on" for automation in loaded), loaded


@pytest.fixture(autouse=True)
async def _cleanup_automations_and_timers(hass: HomeAssistant):
    """Turn off automations & cancel timers before teardown so time triggers do not linger."""
    yield
    if hass.services.has_service("automation", "turn_off"):
        await hass.services.async_call(
            "automation", "turn_off", {"entity_id": "all"}, blocking=True
        )
    if hass.services.has_service("timer", "cancel"):
        await hass.services.async_call(
            "timer", "cancel", {"entity_id": "all"}, blocking=True
        )
    await hass.async_block_till_done()


async def _advance(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float
) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
