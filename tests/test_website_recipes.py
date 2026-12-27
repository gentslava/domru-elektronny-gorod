"""Exercise the public recipes in Home Assistant with local transports."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.mqtt.models import ReceiveMessage
from homeassistant.core import HomeAssistant, ServiceCall, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util import yaml as ha_yaml
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    mock_restore_cache,
)
from website_recipes import (
    RECIPES,
    _advance,
    _cleanup_automations_and_timers,  # noqa: F401 - autouse fixture
    _register_integration_door,
    _setup_recipe_components,
    _substitute,
)

from custom_components.elektronny_gorod.const import DOMAIN

# ─── General validity across every recipe ────────────────────────────────────


@pytest.mark.parametrize("recipe_id", sorted(RECIPES))
async def test_every_website_recipe_parses_and_loads_in_ha(
    hass: HomeAssistant, recipe_id: str
) -> None:
    """Every YAML recipe on the website is valid YAML and loads in HA."""
    recipe = RECIPES[recipe_id]
    # HA rejects placeholders with uppercase letters in service names.
    example = re.sub(r"\b[\w]+\.[\w]*(?:YOUR|FAMILY)_\w+", lambda m: m[0].lower(), recipe.yaml_text)
    parsed = ha_yaml.parse_yaml(example)
    assert isinstance(parsed, dict)
    if recipe.kind == "dashboard":
        assert isinstance(parsed.get("cards"), list) and len(parsed["cards"]) > 0
        return

    if recipe_id == "face-known":
        # MQTT triggers need the mqtt component; dedicated test below exercises it.
        assert "automation" in parsed
        return

    await _setup_recipe_components(hass, parsed)


# ─── Restore / unavailable resilience across ring recipes & bedside button ───


async def test_ring_recipes_ignore_restore_from_unavailable_and_unknown(
    hass: HomeAssistant,
) -> None:
    """Restoring state after HA boot or reconnect must not trigger ring recipes."""
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    door = _register_integration_door(hass, entry, "front", with_camera=True)

    calls: list[tuple[str, str, dict[str, Any]]] = []

    async def record(call: ServiceCall) -> None:
        calls.append((call.domain, call.service, dict(call.data)))

    for domain, service in (
        ("notify", "mobile_app_phone"),
        ("notify", "mobile_app_family"),
        ("notify", "mobile_app_tablet"),
        ("light", "turn_on"),
        ("media_player", "volume_set"),
        ("media_player", "play_media"),
        ("media_player", "media_pause"),
        ("media_player", "media_stop"),
        ("yandex_station", "send_command"),
        ("logbook", "log"),
        ("lock", "unlock"),
    ):
        hass.services.async_register(domain, service, record)

    hass.states.async_set("media_player.speaker", "playing", {"volume_level": 0.8})
    hass.states.async_set(
        "media_player.station", "idle", {"volume_level": 0.2, "alice_state": "IDLE"}
    )
    hass.states.async_set(door["call_state"], "ringing")
    hass.states.async_set(door["lock"], "locked")
    hass.states.async_set("sun.sun", "below_horizon")

    ring_ids = [r.recipe_id for r in RECIPES.values() if r.category == "ring"]
    assert ring_ids

    automations: list[dict[str, Any]] = []
    for rid in ring_ids:
        cfg = _substitute(
            RECIPES[rid].yaml_text,
            {
                "event.YOUR_INTERCOM_doorbell_call": [door["event"]],
                "notify.mobile_app_YOUR_PHONE": "notify.mobile_app_phone",
                "notify.mobile_app_FAMILY_PHONE": "notify.mobile_app_family",
                "notify.mobile_app_YOUR_TABLET": "notify.mobile_app_tablet",
                "light.YOUR_HALLWAY": "light.hallway",
                "media_player.YOUR_SPEAKER": ["media_player.speaker"],
                "media_player.YOUR_STATION": ["media_player.station"],
            },
        )
        for comp in ("input_boolean", "input_text", "timer", "script"):
            if comp in cfg:
                assert await async_setup_component(hass, comp, {comp: cfg[comp]})
        automations.extend(cfg["automation"])

    assert await async_setup_component(hass, "automation", {"automation": automations})
    # Arm wait-courier so only its restore guards prevent unlocking on reconnect.
    await hass.services.async_call(
        "input_boolean", "turn_on", {"entity_id": "input_boolean.wait_courier"}, blocking=True
    )
    await hass.async_block_till_done()

    # 1. Initial state creation (from_state is None) -> ring
    hass.states.async_set(
        door["event"],
        "2026-12-19T10:00:00Z",
        {"event_type": "ring", "gate_name": "Подъезд 1"},
    )
    await hass.async_block_till_done()
    assert calls == []

    # 2. unavailable -> ring and unknown -> ring
    for prev, ts in (("unavailable", "10:00:01"), ("unknown", "10:00:02")):
        hass.states.async_set(door["event"], prev)
        await hass.async_block_till_done()
        hass.states.async_set(
            door["event"],
            f"2026-12-19T{ts}Z",
            {"event_type": "ring", "gate_name": "Подъезд 1"},
        )
        await hass.async_block_till_done()
    assert calls == []

    # 3. unavailable -> ended (timeout) and unknown -> ended (timeout) for missed-call
    for prev, ts in (("unavailable", "10:00:03"), ("unknown", "10:00:04")):
        hass.states.async_set(door["event"], prev)
        await hass.async_block_till_done()
        hass.states.async_set(
            door["event"],
            f"2026-12-19T{ts}Z",
            {"event_type": "ended", "reason": "timeout", "gate_name": "Подъезд 1"},
        )
        await hass.async_block_till_done()
    assert calls == []
    assert hass.states.get("input_boolean.wait_courier").state == "on"


async def test_bedside_button_unlocks_only_on_off_to_on(hass: HomeAssistant) -> None:
    """Restored 'on' state of a button must not unlock the door."""
    unlocked: list[str] = []

    async def unlock(call: ServiceCall) -> None:
        unlocked.extend(call.data["entity_id"])

    hass.services.async_register("lock", "unlock", unlock)
    cfg = _substitute(
        RECIPES["bedside-button"].yaml_text,
        {
            "binary_sensor.YOUR_BUTTON": "binary_sensor.bedside",
            "lock.YOUR_INTERCOM": "lock.intercom",
        },
    )
    await _setup_recipe_components(hass, cfg)

    for prev in (None, "unavailable", "unknown"):
        if prev is not None:
            hass.states.async_set("binary_sensor.bedside", prev)
            await hass.async_block_till_done()
        hass.states.async_set("binary_sensor.bedside", "on")
        await hass.async_block_till_done()
    assert unlocked == []

    hass.states.async_set("binary_sensor.bedside", "off")
    await hass.async_block_till_done()
    hass.states.async_set("binary_sensor.bedside", "on")
    await hass.async_block_till_done()
    assert unlocked == ["lock.intercom"]


# ─── Push with camera & action button security ───────────────────────────────


async def test_push_with_camera_handles_missing_camera_and_validates_action_lock(
    hass: HomeAssistant,
) -> None:
    """Works with or without camera on the door device; button unlocks only our locks."""
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    with_cam = _register_integration_door(hass, entry, "with_cam", with_camera=True)
    no_cam = _register_integration_door(hass, entry, "no_cam", with_camera=False)

    pushes: list[dict[str, Any]] = []
    unlocked: list[str] = []

    async def on_notify(call: ServiceCall) -> None:
        pushes.append(dict(call.data))

    async def on_unlock(call: ServiceCall) -> None:
        raw = call.data["entity_id"]
        unlocked.extend([raw] if isinstance(raw, str) else list(raw))

    hass.services.async_register("notify", "mobile_app_phone", on_notify)
    hass.services.async_register("lock", "unlock", on_unlock)

    for d in (with_cam, no_cam):
        hass.states.async_set(d["event"], "2026-12-19T11:59:00Z", {"event_type": "ended"})

    cfg = _substitute(
        RECIPES["push-with-camera"].yaml_text,
        {
            "event.YOUR_INTERCOM_doorbell_call": [with_cam["event"], no_cam["event"]],
            "notify.mobile_app_YOUR_PHONE": "notify.mobile_app_phone",
        },
    )
    await _setup_recipe_components(hass, cfg)

    # Door WITH camera -> camera proxy image + OPEN_DOOR_<lock>.
    hass.states.async_set(
        with_cam["event"],
        "2026-12-19T12:00:00Z",
        {"event_type": "ring", "gate_name": "Подъезд"},
    )
    await hass.async_block_till_done()
    assert len(pushes) == 1
    assert pushes[0]["data"]["image"] == f"/api/camera_proxy/{with_cam['camera']}"
    assert pushes[0]["data"]["actions"][0]["action"] == f"OPEN_DOOR_{with_cam['lock']}"

    # Door WITHOUT camera -> empty image string, still notifies with lock action.
    hass.states.async_set(
        no_cam["event"],
        "2026-12-19T12:00:01Z",
        {"event_type": "ring", "gate_name": "Калитка"},
    )
    await hass.async_block_till_done()
    assert len(pushes) == 2
    assert not pushes[1]["data"].get("image")
    assert pushes[1]["data"]["actions"][0]["action"] == f"OPEN_DOOR_{no_cam['lock']}"

    # Button actions: invalid / non-string / non-lock / foreign lock are rejected.
    for payload in (
        {},
        {"action": None},
        {"action": 123},
        {"action": "OTHER_ACTION"},
        {"action": "OPEN_DOOR_switch.kitchen"},
        {"action": "OPEN_DOOR_lock.foreign_door"},
        {"action": f"OPEN_DOOR_{no_cam['lock']}"},
    ):
        hass.bus.async_fire("mobile_app_notification_action", payload)
        await hass.async_block_till_done()

    assert unlocked == [no_cam["lock"]]


# ─── Mute media ──────────────────────────────────────────────────────────────


async def test_mute_media_lowers_only_playing_players_above_20_percent(
    hass: HomeAssistant,
) -> None:
    """Only playing players with numeric volume > 0.2 are lowered; no-op if none."""
    volume_calls: list[dict[str, Any]] = []

    async def on_volume(call: ServiceCall) -> None:
        volume_calls.append(dict(call.data))

    hass.services.async_register("media_player", "volume_set", on_volume)

    players = [
        "media_player.loud_playing",
        "media_player.exact_20",
        "media_player.quiet_playing",
        "media_player.loud_paused",
        "media_player.no_volume_attr",
    ]
    hass.states.async_set("media_player.loud_playing", "playing", {"volume_level": 0.55})
    hass.states.async_set("media_player.exact_20", "playing", {"volume_level": 0.2})
    hass.states.async_set("media_player.quiet_playing", "playing", {"volume_level": 0.1})
    hass.states.async_set("media_player.loud_paused", "paused", {"volume_level": 0.8})
    hass.states.async_set("media_player.no_volume_attr", "playing", {})
    hass.states.async_set("event.door", "2026-12-19T11:59:00Z", {"event_type": "ended"})

    cfg = _substitute(
        RECIPES["mute-media"].yaml_text,
        {
            "event.YOUR_INTERCOM_doorbell_call": ["event.door"],
            "media_player.YOUR_SPEAKER": players,
        },
    )
    await _setup_recipe_components(hass, cfg)

    hass.states.async_set("event.door", "2026-12-19T12:00:00Z", {"event_type": "ring"})
    await hass.async_block_till_done()
    assert volume_calls == [
        {"entity_id": ["media_player.loud_playing"], "volume_level": 0.2}
    ]

    # When no player qualifies, volume_set is not called at all.
    volume_calls.clear()
    hass.states.async_set("media_player.loud_playing", "playing", {"volume_level": 0.2})
    hass.states.async_set("event.door", "2026-12-19T12:00:05Z", {"event_type": "ring"})
    await hass.async_block_till_done()
    assert volume_calls == []


# ─── Night DND (dependent switch ordering & fault tolerance) ─────────────────


@pytest.mark.parametrize("fail_child_off", [False, True])
async def test_night_dnd_enables_root_before_dependent_and_tolerates_off_error(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, fail_child_off: bool
) -> None:
    """Dependent DND switch only works when root is already on; off survives child error."""
    root = "switch.home_dnd_root"
    child = "switch.home_dnd_intercom_calls"
    hass.states.async_set(root, "off")
    hass.states.async_set(child, "unavailable")

    off_attempts: list[str] = []

    async def on_switch(call: ServiceCall) -> None:
        raw = call.data["entity_id"]
        ids = [raw] if isinstance(raw, str) else list(raw)
        for eid in ids:
            if call.service == "turn_on":
                if eid == child and not hass.states.is_state(root, "on"):
                    # Mirrors switch.py availability: dependent switch cannot turn on before root.
                    raise RuntimeError("dependent DND switch unavailable while root is off")
                hass.states.async_set(eid, "on")
                if eid == root:
                    hass.states.async_set(child, "off")
            else:
                off_attempts.append(eid)
                if eid == child and fail_child_off:
                    raise RuntimeError("child already unavailable")
                hass.states.async_set(eid, "off")

    hass.services.async_register("switch", "turn_on", on_switch)
    hass.services.async_register("switch", "turn_off", on_switch)

    cfg = _substitute(
        RECIPES["night-dnd"].yaml_text,
        {
            "switch.YOUR_PLACE_dnd_root": root,
            "switch.YOUR_PLACE_dnd_intercom_calls": child,
        },
    )
    tz = dt_util.get_default_time_zone()
    freezer.move_to(datetime(2026, 12, 19, 22, 59, 59, tzinfo=tz))
    await _setup_recipe_components(hass, cfg)

    # 23:00 -> root turns on first, then intercom_calls turns on cleanly.
    await _advance(hass, freezer, 2)
    assert hass.states.is_state(root, "on")
    assert hass.states.is_state(child, "on")

    # 07:00 -> even if child turn_off fails, root still turns off.
    freezer.move_to(datetime(2026, 12, 20, 6, 59, 59, tzinfo=tz))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    await _advance(hass, freezer, 2)
    assert off_attempts == [child, root]
    assert hass.states.is_state(root, "off")
    if not fail_child_off:
        assert hass.states.is_state(child, "off")


# ─── Low balance & days to block ─────────────────────────────────────────────


async def test_low_balance_and_days_to_block_distinguish_restore_from_real_drop(
    hass: HomeAssistant,
) -> None:
    """low-balance ignores unavailable/unknown; days-to-block ignores unavailable but fires on unknown -> <3."""
    sent: list[dict[str, Any]] = []

    async def on_notify(call: ServiceCall) -> None:
        sent.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_phone", on_notify)

    bal_cfg = _substitute(
        RECIPES["low-balance"].yaml_text,
        {
            "sensor.YOUR_PLACE_account_balance": "sensor.balance",
            "notify.mobile_app_YOUR_PHONE": "notify.mobile_app_phone",
        },
    )
    days_cfg = _substitute(
        RECIPES["days-to-block"].yaml_text,
        {
            "sensor.YOUR_PLACE_days_to_block": "sensor.days_to_block",
            "notify.mobile_app_YOUR_PHONE": "notify.mobile_app_phone",
        },
    )
    assert await async_setup_component(
        hass,
        "automation",
        {"automation": bal_cfg["automation"] + days_cfg["automation"]},
    )
    await hass.async_block_till_done()

    # Balance: unavailable -> 50 and unknown -> 50 must NOT fire.
    for prev in ("unavailable", "unknown"):
        hass.states.async_set("sensor.balance", prev)
        await hass.async_block_till_done()
        hass.states.async_set("sensor.balance", "50")
        await hass.async_block_till_done()
    assert sent == []

    # Balance: 150 -> 80 fires once.
    hass.states.async_set("sensor.balance", "150")
    await hass.async_block_till_done()
    hass.states.async_set("sensor.balance", "80")
    await hass.async_block_till_done()
    assert len(sent) == 1
    assert sent[0]["message"]

    # Days to block: unavailable -> 2 must NOT fire.
    sent.clear()
    hass.states.async_set("sensor.days_to_block", "unavailable")
    await hass.async_block_till_done()
    hass.states.async_set("sensor.days_to_block", "2")
    await hass.async_block_till_done()
    assert sent == []

    # Days to block: unknown (no block scheduled) -> 2 DOES fire!
    hass.states.async_set("sensor.days_to_block", "unknown")
    await hass.async_block_till_done()
    hass.states.async_set("sensor.days_to_block", "2")
    await hass.async_block_till_done()
    assert len(sent) == 1
    assert "2" in sent[0]["message"]

    # Days to block: 5 -> 1 DOES fire.
    hass.states.async_set("sensor.days_to_block", "5")
    await hass.async_block_till_done()
    hass.states.async_set("sensor.days_to_block", "1")
    await hass.async_block_till_done()
    assert len(sent) == 2


# ─── Remaining recipes (push-on-ring, missed-call, family, logbook, tablet, light, snapshot, face-known) ─


async def test_secondary_ring_and_standalone_recipes(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Exercise observable effects + negative cases for the remaining recipes."""
    tz = dt_util.get_default_time_zone()
    freezer.move_to(datetime(2026, 12, 19, 20, 59, 59, tzinfo=tz))

    log: list[tuple[str, dict[str, Any]]] = []

    async def record(call: ServiceCall) -> None:
        log.append((f"{call.domain}.{call.service}", dict(call.data)))

    for domain, service in (
        ("notify", "mobile_app_phone"),
        ("notify", "mobile_app_family"),
        ("notify", "mobile_app_tablet"),
        ("logbook", "log"),
        ("light", "turn_on"),
        ("camera", "snapshot"),
    ):
        hass.services.async_register(domain, service, record)

    hass.states.async_set("event.door", "2026-12-19T20:59:00Z", {"event_type": "ended"})

    automations: list[dict[str, Any]] = []
    for rid in (
        "push-on-ring",
        "missed-call",
        "family-notify",
        "logbook-entry",
        "tablet-call-screen",
        "hallway-light",
        "evening-snapshot",
    ):
        cfg = _substitute(
            RECIPES[rid].yaml_text,
            {
                "event.YOUR_INTERCOM_doorbell_call": ["event.door"],
                "notify.mobile_app_YOUR_PHONE": "notify.mobile_app_phone",
                "notify.mobile_app_FAMILY_PHONE": "notify.mobile_app_family",
                "notify.mobile_app_YOUR_TABLET": "notify.mobile_app_tablet",
                "light.YOUR_HALLWAY": "light.hallway",
                "camera.YOUR_YARD_CAMERA": "camera.yard",
            },
        )
        automations.extend(cfg["automation"])

    assert await async_setup_component(hass, "automation", {"automation": automations})
    await hass.async_block_till_done()

    # Ring with apartment at 20:59 (after sunset in December) -> push-on-ring,
    # family-notify, logbook-entry, tablet-call-screen, hallway-light fire; missed-call does NOT.
    hass.states.async_set(
        "event.door",
        "2026-12-19T20:59:59Z",
        {"event_type": "ring", "gate_name": "Подъезд 2", "apartment": "42"},
    )
    await hass.async_block_till_done()

    by_svc = [svc for svc, _ in log]
    assert by_svc.count("notify.mobile_app_phone") == 2  # push-on-ring + family-notify
    assert by_svc.count("notify.mobile_app_family") == 1
    assert by_svc.count("notify.mobile_app_tablet") == 1
    assert by_svc.count("logbook.log") == 1
    assert by_svc.count("light.turn_on") == 1
    assert any("кв. 42" in d.get("message", "") for svc, d in log if svc == "notify.mobile_app_phone")
    assert any(
        d.get("message") == "command_webview" and d.get("data", {}).get("command") == "/doorbell-call/call"
        for svc, d in log
        if svc == "notify.mobile_app_tablet"
    )
    assert any("кв. 42" in d.get("message", "") for svc, d in log if svc == "logbook.log")

    # Answered call (ended, reason != timeout) does NOT trigger missed-call.
    log.clear()
    hass.states.async_set(
        "event.door",
        "2026-12-19T21:00:00Z",
        {"event_type": "ended", "reason": "answered", "gate_name": "Подъезд 2"},
    )
    await hass.async_block_till_done()
    assert log == []

    # Timed-out call triggers missed-call once.
    hass.states.async_set(
        "event.door",
        "2026-12-19T21:00:01Z",
        {"event_type": "ended", "reason": "timeout", "gate_name": "Подъезд 2"},
    )
    await hass.async_block_till_done()
    assert [svc for svc, _ in log] == ["notify.mobile_app_phone"]
    assert "Подъезд 2" in log[0][1]["message"]

    # 21:00:00 triggers evening-snapshot with dated /media/yard/YYYY-MM-DD.jpg.
    log.clear()
    await _advance(hass, freezer, 2)
    assert log == [
        (
            "camera.snapshot",
            {
                "entity_id": ["camera.yard"],
                "filename": "/media/yard/2026-12-19.jpg",
            },
        )
    ]

    # The night interval crosses midnight. A sunset-only condition misses this call.
    log.clear()
    freezer.move_to(datetime(2026, 12, 20, 2, 0, 0, tzinfo=tz))
    hass.states.async_set(
        "event.door",
        "2026-12-20T02:00:00Z",
        {"event_type": "ring", "gate_name": "Подъезд 2"},
    )
    await hass.async_block_till_done()
    assert [d["entity_id"] for svc, d in log if svc == "light.turn_on"] == [["light.hallway"]]

    # Daytime ring (12:00 local) must NOT turn on hallway-light.
    log.clear()
    freezer.move_to(datetime(2026, 12, 20, 12, 0, 0, tzinfo=tz))
    hass.states.async_set(
        "event.door",
        "2026-12-20T12:00:00Z",
        {"event_type": "ring", "gate_name": "Подъезд 2"},
    )
    await hass.async_block_till_done()
    assert not any(svc == "light.turn_on" for svc, _ in log)


async def test_face_known_notifies_only_when_match_present(
    hass: HomeAssistant,
) -> None:
    """Double Take MQTT match notifies with person name; unknown without match is ignored."""
    sent: list[dict[str, Any]] = []
    subscriptions: list[tuple[str, Any]] = []

    async def on_notify(call: ServiceCall) -> None:
        sent.append(dict(call.data))

    def fake_subscribe(_hass, topic, msg_callback, **_kwargs):
        subscriptions.append((topic, msg_callback))
        return lambda: None

    hass.services.async_register("notify", "mobile_app_phone", on_notify)

    cfg = _substitute(
        RECIPES["face-known"].yaml_text,
        {"notify.mobile_app_YOUR_PHONE": "notify.mobile_app_phone"},
    )
    with patch(
        "homeassistant.components.mqtt.trigger.async_subscribe_internal",
        fake_subscribe,
    ):
        await _setup_recipe_components(hass, cfg)

    assert len(subscriptions) == 1
    subscribed_topic, callback = subscriptions[0]
    assert subscribed_topic == "double-take/matches/+"

    # Unknown face (no `match` field) -> ignored.
    callback(
        ReceiveMessage(
            topic="double-take/matches/unknown",
            payload='{"unknown": {"score": 0.4}}',
            qos=0,
            retain=False,
            subscribed_topic=subscribed_topic,
            timestamp=0.0,
        )
    )
    await hass.async_block_till_done()
    assert sent == []

    # Known face -> notifies with name.
    callback(
        ReceiveMessage(
            topic="double-take/matches/ivan",
            payload='{"match": {"name": "Иван"}}',
            qos=0,
            retain=False,
            subscribed_topic=subscribed_topic,
            timestamp=1.0,
        )
    )
    await hass.async_block_till_done()
    assert len(sent) == 1
    assert "Иван" in sent[0]["message"]


async def test_wait_courier_unlocks_once_notifies_and_resets_toggle(
    hass: HomeAssistant,
) -> None:
    """Wait-courier unlocks only the ringing door, handles missing camera/lock, and resets."""
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    door_with_cam = _register_integration_door(hass, entry, "entrance", with_camera=True)
    door_no_cam = _register_integration_door(hass, entry, "gate", with_camera=False)

    # Device with an event entity but no lock entity (e.g. place-level history or disabled lock).
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    lockless_dev = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, "lockless_device")},
        name="Lockless",
    )
    lockless_event = ent_reg.async_get_or_create(
        "event",
        DOMAIN,
        "lockless_doorbell_call",
        config_entry=entry,
        device_id=lockless_dev.id,
        suggested_object_id="lockless_doorbell_call",
    ).entity_id

    unlocks: list[dict[str, Any]] = []
    pushes: list[dict[str, Any]] = []
    fail_next_unlock = False

    async def on_unlock(call: ServiceCall) -> None:
        nonlocal fail_next_unlock
        unlocks.append(dict(call.data))
        raw = call.data["entity_id"]
        ids = [raw] if isinstance(raw, str) else list(raw)
        if fail_next_unlock:
            fail_next_unlock = False
            for eid in ids:
                hass.states.async_set(eid, "jammed")
            raise HomeAssistantError("operator unavailable")
        for eid in ids:
            hass.states.async_set(eid, "unlocked")

    async def on_notify(call: ServiceCall) -> None:
        pushes.append(dict(call.data))

    hass.services.async_register("lock", "unlock", on_unlock)
    hass.services.async_register("notify", "mobile_app_phone", on_notify)

    for d in (door_with_cam, door_no_cam):
        hass.states.async_set(d["lock"], "locked")

    cfg = _substitute(
        RECIPES["wait-courier"].yaml_text,
        {
            "event.YOUR_INTERCOM_doorbell_call": [
                door_with_cam["event"],
                door_no_cam["event"],
                lockless_event,
            ],
            "notify.mobile_app_YOUR_PHONE": "notify.mobile_app_phone",
        },
    )
    await _setup_recipe_components(hass, cfg)

    for eid in (door_with_cam["event"], door_no_cam["event"], lockless_event):
        hass.states.async_set(eid, "2026-12-27T07:00:00Z", {"event_type": "ended"})
    await hass.async_block_till_done()

    # Toggle OFF: ring must not unlock or notify.
    hass.states.async_set(
        door_with_cam["event"],
        "2026-12-27T07:01:00Z",
        {"event_type": "ring", "gate_name": "Подъезд 2"},
    )
    await hass.async_block_till_done()
    assert unlocks == []
    assert pushes == []

    # Turn toggle ON; ended event must still be ignored.
    await hass.services.async_call(
        "input_boolean", "turn_on", {"entity_id": "input_boolean.wait_courier"}, blocking=True
    )
    hass.states.async_set(
        door_with_cam["event"],
        "2026-12-27T07:02:00Z",
        {"event_type": "ended", "gate_name": "Подъезд 2"},
    )
    await hass.async_block_till_done()
    assert unlocks == []
    assert pushes == []
    assert hass.states.get("input_boolean.wait_courier").state == "on"

    # Ring on a device without a lock: guard stops before unlock/reset/notify.
    hass.states.async_set(
        lockless_event,
        "2026-12-27T07:02:30Z",
        {"event_type": "ring", "gate_name": "Без замка"},
    )
    await hass.async_block_till_done()
    assert unlocks == []
    assert pushes == []
    assert hass.states.get("input_boolean.wait_courier").state == "on"

    # Ring on door without camera: unlocks ONLY that door, sends push with empty image, resets toggle.
    hass.states.async_set(
        door_no_cam["event"],
        "2026-12-27T07:03:00Z",
        {"event_type": "ring", "gate_name": "Калитка"},
    )
    await hass.async_block_till_done()
    assert unlocks == [{"entity_id": [door_no_cam["lock"]]}]
    assert hass.states.get("input_boolean.wait_courier").state == "off"
    assert len(pushes) == 1
    assert "Калитка" in pushes[0]["message"]
    assert pushes[0]["data"]["image"] == ""
    assert pushes[0]["data"]["tag"] == "doorbell_courier"

    # Subsequent ring on the other door after reset must not auto-unlock.
    hass.states.async_set(
        door_with_cam["event"],
        "2026-12-27T07:04:00Z",
        {"event_type": "ring", "gate_name": "Подъезд 2"},
    )
    await hass.async_block_till_done()
    assert len(unlocks) == 1
    assert len(pushes) == 1

    # Re-arm and simulate failed unlock (operator error): lock becomes jammed, toggle stays ON,
    # and user gets a failure alert with camera snapshot so they can open manually or retry.
    await hass.services.async_call(
        "input_boolean", "turn_on", {"entity_id": "input_boolean.wait_courier"}, blocking=True
    )
    fail_next_unlock = True
    hass.states.async_set(
        door_with_cam["event"],
        "2026-12-27T07:05:00Z",
        {"event_type": "ring", "gate_name": "Подъезд 2"},
    )
    await hass.async_block_till_done()
    assert unlocks[-1] == {"entity_id": [door_with_cam["lock"]]}
    assert hass.states.get("input_boolean.wait_courier").state == "on"
    assert len(pushes) == 2
    assert "Не удалось открыть" in pushes[-1]["title"]
    assert "Подъезд 2" in pushes[-1]["message"]
    assert pushes[-1]["data"]["image"] == f"/api/camera_proxy/{door_with_cam['camera']}"

    # Retry ring on the door with camera succeeds: unlocks ONLY its lock, resets toggle, notifies.
    hass.states.async_set(
        door_with_cam["event"],
        "2026-12-27T07:05:30Z",
        {"event_type": "ring", "gate_name": "Подъезд 2"},
    )
    await hass.async_block_till_done()
    assert unlocks[-1] == {"entity_id": [door_with_cam["lock"]]}
    assert hass.states.get("input_boolean.wait_courier").state == "off"
    assert len(pushes) == 3
    assert "Курьер" in pushes[-1]["title"]
    assert pushes[-1]["data"]["image"] == f"/api/camera_proxy/{door_with_cam['camera']}"


async def test_wait_courier_resets_to_off_on_ha_restart(
    hass: HomeAssistant,
) -> None:
    """`initial: false` prevents auto-unlock from staying armed after HA restart without timeout."""
    mock_restore_cache(hass, [State("input_boolean.wait_courier", "on")])
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    door = _register_integration_door(hass, entry, "entrance", with_camera=False)

    unlocks: list[dict[str, Any]] = []

    async def on_unlock(call: ServiceCall) -> None:
        unlocks.append(dict(call.data))

    hass.services.async_register("lock", "unlock", on_unlock)
    hass.services.async_register("notify", "mobile_app_phone", lambda _call: None)

    cfg = _substitute(
        RECIPES["wait-courier"].yaml_text,
        {
            "event.YOUR_INTERCOM_doorbell_call": [door["event"]],
            "notify.mobile_app_YOUR_PHONE": "notify.mobile_app_phone",
        },
    )
    await _setup_recipe_components(hass, cfg)

    assert hass.states.get("input_boolean.wait_courier").state == "off"

    hass.states.async_set(door["event"], "2026-12-27T07:00:00Z", {"event_type": "ended"})
    await hass.async_block_till_done()
    hass.states.async_set(
        door["event"],
        "2026-12-27T07:01:00Z",
        {"event_type": "ring", "gate_name": "Подъезд 2"},
    )
    await hass.async_block_till_done()
    assert unlocks == []


async def test_wait_courier_auto_disables_after_one_hour(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Toggle resets itself after 1 hour without a ring so it cannot stay armed overnight."""
    freezer.move_to(datetime(2026, 12, 27, 7, 0, tzinfo=dt_util.UTC))
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    door = _register_integration_door(hass, entry, "entrance", with_camera=False)

    unlocks: list[dict[str, Any]] = []

    async def on_unlock(call: ServiceCall) -> None:
        unlocks.append(dict(call.data))

    hass.services.async_register("lock", "unlock", on_unlock)
    hass.services.async_register("notify", "mobile_app_phone", lambda _call: None)

    cfg = _substitute(
        RECIPES["wait-courier"].yaml_text,
        {
            "event.YOUR_INTERCOM_doorbell_call": [door["event"]],
            "notify.mobile_app_YOUR_PHONE": "notify.mobile_app_phone",
        },
    )
    await _setup_recipe_components(hass, cfg)

    await hass.services.async_call(
        "input_boolean", "turn_on", {"entity_id": "input_boolean.wait_courier"}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get("input_boolean.wait_courier").state == "on"

    await _advance(hass, freezer, 59 * 60)
    assert hass.states.get("input_boolean.wait_courier").state == "on"

    await _advance(hass, freezer, 61)
    assert hass.states.get("input_boolean.wait_courier").state == "off"
    assert unlocks == []


async def test_wait_courier_enforces_one_hour_expiry_after_automation_reload(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Reloading automations cancels the `for` timer, so ring branch must enforce the 1h expiry."""
    freezer.move_to(datetime(2026, 12, 27, 7, 0, tzinfo=dt_util.UTC))
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    door = _register_integration_door(hass, entry, "entrance", with_camera=False)

    unlocks: list[dict[str, Any]] = []
    pushes: list[dict[str, Any]] = []

    async def on_unlock(call: ServiceCall) -> None:
        unlocks.append(dict(call.data))
        raw = call.data["entity_id"]
        for eid in ([raw] if isinstance(raw, str) else list(raw)):
            hass.states.async_set(eid, "unlocked")

    async def on_notify(call: ServiceCall) -> None:
        pushes.append(dict(call.data))

    hass.services.async_register("lock", "unlock", on_unlock)
    hass.services.async_register("notify", "mobile_app_phone", on_notify)
    hass.states.async_set(door["lock"], "locked")

    cfg = _substitute(
        RECIPES["wait-courier"].yaml_text,
        {
            "event.YOUR_INTERCOM_doorbell_call": [door["event"]],
            "notify.mobile_app_YOUR_PHONE": "notify.mobile_app_phone",
        },
    )
    await _setup_recipe_components(hass, cfg)
    hass.states.async_set(door["event"], "2026-12-27T07:00:00Z", {"event_type": "ended"})
    await hass.async_block_till_done()

    await hass.services.async_call(
        "input_boolean", "turn_on", {"entity_id": "input_boolean.wait_courier"}, blocking=True
    )
    await hass.async_block_till_done()

    # Reload a modified automation 30 minutes later: HA recreates the entity and drops `for`.
    await _advance(hass, freezer, 30 * 60)
    reloaded = [{**cfg["automation"][0], "description": "edited while armed"}]
    with patch(
        "homeassistant.config.async_hass_config_yaml",
        return_value={"automation": reloaded},
    ):
        await hass.services.async_call("automation", "reload", blocking=True)
        await hass.async_block_till_done()

    # Another 31 minutes pass (61m total): without the `for` timer, helper is still `on`.
    await _advance(hass, freezer, 31 * 60)
    assert hass.states.get("input_boolean.wait_courier").state == "on"

    # A ring after expiry must NOT unlock or notify, and must clear the stale toggle.
    hass.states.async_set(
        door["event"],
        "2026-12-27T08:01:00Z",
        {"event_type": "ring", "gate_name": "Подъезд 2"},
    )
    await hass.async_block_till_done()
    assert unlocks == []
    assert pushes == []
    assert hass.states.get("input_boolean.wait_courier").state == "off"
