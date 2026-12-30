"""Exercise the published Yandex Station YAML through HA with local devices."""

from __future__ import annotations

import asyncio
import re
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant, ServiceCall, State, callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util import yaml as ha_yaml
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    mock_restore_cache,
)
from website_recipes import (
    GUIDE_EN,
    RECIPES,
    _advance,
    _register_integration_door,
    _setup_recipe_components,
    _substitute,
)
from website_recipes import (
    _cleanup_automations_and_timers as _cleanup_automations_and_timers,  # noqa: PLC0414
)

from custom_components.elektronny_gorod.const import CALL_STATE_IDLE, DOMAIN
from custom_components.elektronny_gorod.event import ElektronnyGorodDoorbellEvent
from custom_components.elektronny_gorod.lock import ElektronnyGorodLock
from custom_components.elektronny_gorod.sensor import ElektronnyGorodCallStateSensor

LAST = "input_text.doorbell_last_lock"
WINDOW = "timer.doorbell_voice_open"
KITCHEN = "media_player.kitchen"
BEDROOM = "media_player.bedroom"
LIVING = "media_player.living"
LONG_LOCK = "lock." + "x" * 150


def _shorten_waits(node: Any) -> None:
    """Speed up bounded script waits in the parsed copy. Leave the voice timer intact."""
    if isinstance(node, list):
        for item in node:
            _shorten_waits(item)
    elif isinstance(node, dict):
        if "wait_template" in node and "timeout" in node:
            node["timeout"] = {"milliseconds": 150}
        for value in node.values():
            _shorten_waits(value)


async def _wait_state(hass: HomeAssistant, entity_id: str, expected: str) -> None:
    """Wait deterministically for an entity to reach the expected state."""
    changed = asyncio.Event()

    @callback
    def check(_event: Any) -> None:
        if hass.states.is_state(entity_id, expected):
            changed.set()

    cancel = async_track_state_change_event(hass, [entity_id], check)
    try:
        if not hass.states.is_state(entity_id, expected):
            await asyncio.wait_for(changed.wait(), timeout=2)
    finally:
        cancel()


class Station:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.calls: list[tuple[str, str, Any]] = []
        self.refuse_pause: set[str] = set()
        self.defer_stop = False
        self.defer_speech: set[str] = set()
        self.speech_phase: dict[str, str] = {}
        self.announced: set[str] = set()
        self.announcement = asyncio.Event()
        self.ringtone = asyncio.Event()
        self.stop = asyncio.Event()
        self.volume_phases: list[str] = []
        for name in (
            "media_player.media_pause",
            "media_player.volume_set",
            "media_player.play_media",
            "media_player.media_stop",
            "media_player.media_play",
            "yandex_station.send_command",
            "lock.unlock",
            "elektronny_gorod.hangup",
        ):
            domain, service = name.split(".")
            hass.services.async_register(domain, service, self.handle)

    def set(self, station: str, state: str, volume: float, alice: str = "IDLE") -> None:
        self.hass.states.async_set(
            station, state, {"volume_level": volume, "alice_state": alice}
        )

    def set_alice(
        self, station: str, alice: str, *, state: str | None = None
    ) -> None:
        current = self.hass.states.get(station)
        assert current is not None
        self.set(
            station,
            current.state if state is None else state,
            current.attributes["volume_level"],
            alice,
        )

    def finish_speech(self, *stations: str) -> None:
        for station in stations or tuple(self.announced):
            self.set_alice(station, "IDLE")

    async def wait_announced(self, *stations: str) -> None:
        expected = set(stations)
        async with asyncio.timeout(2):
            while not expected <= self.announced:
                self.announcement.clear()
                await self.announcement.wait()

    def values(self, action: str) -> list[tuple[str, Any]]:
        return [(target, value) for name, target, value in self.calls if name == action]

    async def handle(self, call: ServiceCall) -> None:
        data = call.data
        action = call.service
        if action == "hangup":
            self.calls.append((action, "", None))
            return
        ids = data["entity_id"]
        targets = [ids] if isinstance(ids, str) else list(ids)
        for target in targets:
            if action == "unlock":
                self.calls.append((action, target, None))
                self.hass.states.async_set(target, "unlocked")
                continue
            current = self.hass.states.get(target)
            assert current is not None
            volume = current.attributes["volume_level"]
            alice = current.attributes["alice_state"]
            if action == "play_media":
                kind = data["media_content_type"]
                content_id = data["media_content_id"]
                self.calls.append((kind, target, content_id))
                if kind == "music":
                    self.set(target, "playing", volume)
                else:
                    self.announced.add(target)
                    self.announcement.set()
                    if target not in self.defer_speech:
                        phase = self.speech_phase.get(target, "NONE")
                        self.set(target, current.state, volume, phase)
            elif action == "send_command":
                self.calls.append(
                    (data["command"], target, (volume, alice, current.state))
                )
                self.set(target, "playing", volume)
            else:
                self.calls.append((action, target, data.get("volume_level")))
                if action == "volume_set":
                    self.volume_phases.append(alice)
                    self.set(target, current.state, data["volume_level"], alice)
                elif action == "media_pause" and target not in self.refuse_pause or action == "media_stop" and not self.defer_stop:
                    self.set(target, "paused", volume, alice)
        if action == "play_media" and data["media_content_type"] == "music":
            self.ringtone.set()
        elif action == "media_stop":
            self.stop.set()


async def _setup(hass: HomeAssistant, *stations: str) -> tuple[Station, dict, dict]:
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    front = _register_integration_door(hass, entry, "front")
    back = _register_integration_door(hass, entry, "back", lock_object_id=LONG_LOCK[5:])
    for door in (front, back):
        hass.states.async_set(door["lock"], "locked")
        hass.states.async_set(door["call_state"], "idle")
        hass.states.async_set(door["event"], "old", {"event_type": "ended"})
    transport = Station(hass)
    for station in stations:
        transport.set(station, "idle", 0.5)
    cfg = _substitute(
        RECIPES["yandex-station"].yaml_text,
        {
            "event.YOUR_INTERCOM_doorbell_call": [front["event"], back["event"]],
            "media_player.YOUR_STATION": list(stations),
        },
    )
    _shorten_waits(cfg)
    await _setup_recipe_components(hass, cfg)
    return transport, front, back


def _ring(hass: HomeAssistant, door: dict) -> None:
    hass.states.async_set(door["call_state"], "ringing")
    hass.states.async_set(
        door["event"], "new", {"event_type": "ring", "gate_name": "Подъезд 1"}
    )


async def _voice(hass: HomeAssistant, scenario: str = "Домофон открыть") -> None:
    hass.bus.async_fire(
        "yandex_scenario", {"scenario_name": scenario, "entity_id": KITCHEN}
    )
    await hass.async_block_till_done()


async def test_station_pause_and_restore(hass: HomeAssistant) -> None:
    devices, door, _ = await _setup(hass, KITCHEN, BEDROOM, LIVING)
    devices.set(KITCHEN, "playing", 0.2)
    devices.set(BEDROOM, "idle", 0.15)
    devices.set(LIVING, "playing", 0.6)
    devices.speech_phase[BEDROOM] = "SPEAKING"
    _ring(hass, door)
    await asyncio.wait_for(devices.ringtone.wait(), 2)
    assert hass.states.is_state(LAST, door["lock"])
    assert set(devices.values("media_pause")) == {(KITCHEN, None), (LIVING, None)}
    assert sorted(devices.values("volume_set")) == sorted(
        [(KITCHEN, 0.4), (BEDROOM, 0.4)]
    )
    assert [k for k, t, _ in devices.calls if t == KITCHEN] == [
        "media_pause",
        "volume_set",
        "text",
        "music",
    ]
    assert sorted(
        t for t, msg in devices.values("text") if "Подъезд 1" in msg
    ) == sorted([KITCHEN, BEDROOM, LIVING])
    assert sorted(devices.values("music")) == sorted(
        (s, "media-source://media_source/local/doorbell_ring.mp3")
        for s in (KITCHEN, BEDROOM, LIVING)
    )
    hass.states.async_set(door["call_state"], "idle")
    await hass.async_block_till_done()
    assert sorted(devices.values("media_stop")) == sorted(
        (s, None) for s in (KITCHEN, BEDROOM, LIVING)
    )
    assert sorted(devices.values("play")) == sorted(
        [(KITCHEN, (0.2, "IDLE", "paused")), (LIVING, (0.6, "IDLE", "paused"))]
    )
    bedroom = hass.states.get(BEDROOM)
    assert bedroom is not None and bedroom.attributes["volume_level"] == 0.15
    assert not devices.values("media_play")


async def test_idle_station_early_unlock(hass: HomeAssistant) -> None:
    devices, door, _ = await _setup(hass, KITCHEN)
    devices.set(KITCHEN, "idle", 0.2)
    _ring(hass, door)
    await devices.wait_announced(KITCHEN)
    await _wait_state(hass, LAST, door["lock"])
    hass.states.async_set(door["lock"], "unlocked")
    devices.finish_speech(KITCHEN)
    await hass.async_block_till_done()
    assert [k for k, _, _ in devices.calls] == ["volume_set", "text", "volume_set"]
    assert devices.values("volume_set") == [(KITCHEN, 0.4), (KITCHEN, 0.2)]
    assert devices.volume_phases == ["IDLE", "IDLE"]


async def test_delayed_stop_and_alice_reply(hass: HomeAssistant) -> None:
    devices, door, _ = await _setup(hass, KITCHEN)
    devices.set(KITCHEN, "playing", 0.2)
    devices.defer_stop = True
    _ring(hass, door)
    await asyncio.wait_for(devices.ringtone.wait(), 2)
    assert hass.states.is_state(LAST, door["lock"])
    devices.announcement.clear()
    devices.defer_speech.add(KITCHEN)
    devices.set_alice(KITCHEN, "BUSY")
    hass.bus.async_fire(
        "yandex_scenario", {"scenario_name": "Домофон открыть", "entity_id": KITCHEN}
    )
    await asyncio.wait_for(devices.stop.wait(), 2)
    await asyncio.wait_for(devices.announcement.wait(), 2)
    # Preserve HA's current volume so an early restore cannot be hidden.
    devices.set_alice(KITCHEN, "BUSY", state="paused")
    devices.set_alice(KITCHEN, "NONE")
    await _wait_state(hass, "script.doorbell_open_and_confirm", "off")
    assert devices.values("volume_set") == [(KITCHEN, 0.4)]
    devices.finish_speech(KITCHEN)
    await hass.async_block_till_done()
    assert devices.volume_phases == ["IDLE", "IDLE"]
    assert devices.values("play") == [(KITCHEN, (0.2, "IDLE", "paused"))]


async def test_unconfirmed_pause_and_alice_timeout(hass: HomeAssistant) -> None:
    devices, door, _ = await _setup(hass, KITCHEN, BEDROOM)
    devices.set(KITCHEN, "playing", 0.15)
    devices.set(BEDROOM, "playing", 0.2)
    devices.refuse_pause.add(KITCHEN)
    _ring(hass, door)
    await asyncio.wait_for(devices.ringtone.wait(), 2)
    devices.set(BEDROOM, "playing", 0.4, "BUSY")
    hass.states.async_set(door["call_state"], "idle")
    await hass.async_block_till_done()
    assert devices.values("volume_set") == [(BEDROOM, 0.4), (BEDROOM, 0.2)]
    assert not devices.values("play")


@pytest.mark.parametrize("phase", ["connecting", "active"])
async def test_incoming_ring_does_not_replace_conversation(
    hass: HomeAssistant, phase: str
) -> None:
    devices, door, other = await _setup(hass, KITCHEN, BEDROOM)
    devices.speech_phase[BEDROOM] = "SPEAKING"
    _ring(hass, door)
    await devices.wait_announced(KITCHEN, BEDROOM)
    await _wait_state(hass, LAST, door["lock"])
    hass.states.async_set(door["call_state"], phase)
    devices.finish_speech(KITCHEN, BEDROOM)
    await hass.async_block_till_done()
    hass.states.async_set(other["event"], "late", {"event_type": "ring"})
    await hass.async_block_till_done()
    assert hass.states.is_state(WINDOW, "idle")
    assert hass.states.is_state(LAST, door["lock"])
    devices.calls.clear()
    await _voice(hass)
    assert devices.values("unlock") == [(door["lock"], None)]
    assert [s for s, _ in devices.values("text")] == [KITCHEN]


async def test_window_and_stale_ring(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    # HA truncates the start to whole seconds. PHC advances timers with a
    # 0.5 s margin, so a random starting fraction can expire a 120 s timer at 119.
    freezer.move_to(dt_util.utcnow().replace(microsecond=0))
    devices, door, other = await _setup(hass, KITCHEN)
    _ring(hass, door)
    await devices.wait_announced(KITCHEN)
    await _wait_state(hass, LAST, door["lock"])
    hass.states.async_set(
        other["event"],
        "late",
        {"event_type": "ring", "call_invalidated": "2001-01-01T00:00:00Z"},
    )
    hass.states.async_set(door["call_state"], "idle")
    devices.finish_speech(KITCHEN)
    await hass.async_block_till_done()
    assert hass.states.is_state(LAST, door["lock"])
    devices.announced.clear()
    _ring(hass, other)
    await devices.wait_announced(KITCHEN)
    await _wait_state(hass, LAST, LONG_LOCK)
    hass.states.async_set(other["call_state"], "idle")
    devices.finish_speech(KITCHEN)
    await hass.async_block_till_done()
    await _advance(hass, freezer, 119)
    assert hass.states.is_state(WINDOW, "active")
    await _voice(hass)
    assert devices.values("unlock") == [(LONG_LOCK, None)]
    await _advance(hass, freezer, 1)
    assert hass.states.is_state(WINDOW, "idle")
    await _voice(hass)
    assert devices.values("unlock") == [(LONG_LOCK, None)]


async def test_foreign_lock_and_hangup(hass: HomeAssistant) -> None:
    devices, door, _ = await _setup(hass, KITCHEN)
    _ring(hass, door)
    await devices.wait_announced(KITCHEN)
    await _wait_state(hass, LAST, door["lock"])
    hass.states.async_set(door["call_state"], "idle")
    devices.finish_speech(KITCHEN)
    await hass.async_block_till_done()
    assert hass.states.is_state(WINDOW, "active")
    await hass.services.async_call(
        "input_text",
        "set_value",
        {"entity_id": LAST, "value": "lock.foreign"},
        blocking=True,
    )
    hass.states.async_set("lock.foreign", "locked")
    devices.calls.clear()
    await _voice(hass)
    assert not devices.values("unlock")
    assert [s for s, _ in devices.values("text")] == [KITCHEN]
    await _voice(hass, "Домофон отбой")
    assert devices.values("hangup") == [("", None)]
    assert not devices.values("media_stop")


async def test_voice_window_not_restored(hass: HomeAssistant) -> None:
    future = (dt_util.utcnow() + timedelta(seconds=90)).isoformat()
    mock_restore_cache(
        hass,
        [
            State(
                WINDOW,
                "active",
                {"duration": "0:02:00", "finishes_at": future, "remaining": "0:01:30"},
            ),
            State(LAST, "lock.front_lock"),
        ],
    )
    devices, door, _ = await _setup(hass, KITCHEN)
    assert hass.states.is_state(WINDOW, "idle")
    assert hass.states.is_state(LAST, "")
    await hass.services.async_call(
        "input_text",
        "set_value",
        {"entity_id": LAST, "value": door["lock"]},
        blocking=True,
    )
    await _voice(hass)
    assert not devices.values("unlock")


def test_doorbell_and_lock_share_device() -> None:
    lock_meta = {
        "place_id": "P1",
        "access_control_id": "AC1",
        "entrance_id": "E1",
        "name": "Подъезд 1",
    }
    call_sensor = ElektronnyGorodCallStateSensor(lock_meta, "Оператор", None)
    assert call_sensor.device_info is not None
    assert call_sensor.native_value == CALL_STATE_IDLE
    fake_coordinator = SimpleNamespace(data={"places": []})
    doorbell_event = ElektronnyGorodDoorbellEvent(
        fake_coordinator, lock_meta, entry_id="test-entry"  # type: ignore[arg-type]
    )
    door_lock = ElektronnyGorodLock(fake_coordinator, lock_meta, None)  # type: ignore[arg-type]
    assert doorbell_event.device_info is not None and door_lock.device_info is not None
    assert (
        doorbell_event.device_info.identifiers
        == door_lock.device_info.identifiers
        == call_sensor.device_info.identifiers
    )


async def test_guide_en_yandex_station_helper_accepts_long_lock_id(
    hass: HomeAssistant,
) -> None:
    """English guide Example 3 helper accepts entity_ids longer than 100 chars."""
    text = GUIDE_EN.read_text(encoding="utf-8")
    section = text[text.index("### Example 3") :]
    block = re.search(r"```yaml\n([\s\S]*?)\n```", section)
    assert block is not None
    parsed = ha_yaml.parse_yaml(block.group(1))
    assert isinstance(parsed, dict) and "input_text" in parsed
    assert await async_setup_component(
        hass, "input_text", {"input_text": parsed["input_text"]}
    )
    long_lock = "lock." + "x" * 150
    await hass.services.async_call(
        "input_text",
        "set_value",
        {"entity_id": "input_text.doorbell_last_lock", "value": long_lock},
        blocking=True,
    )
    assert hass.states.is_state("input_text.doorbell_last_lock", long_lock)
