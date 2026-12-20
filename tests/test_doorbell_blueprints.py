"""Run the public doorbell automations in HA with local service doubles."""

import asyncio
import sys
import types
from collections.abc import Iterator
from importlib import import_module
from pathlib import Path
from unittest.mock import MagicMock

import homeassistant as ha
import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import entity_sources
from homeassistant.setup import async_setup_component
from homeassistant.util import yaml
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.elektronny_gorod.const import DOMAIN

REPO_ROOT = Path(__file__).resolve().parents[1]
BLUEPRINTS = REPO_ROOT / "blueprints/automation" / DOMAIN
# Read fixtures during collection, before the HA event loop starts.
BLUEPRINT_CONFIGS = {
    name: yaml.load_yaml(BLUEPRINTS / f"{name}.yaml")
    for name in ("doorbell_screen_controller", "doorbell_call_notify")
}
GUIDE_TEXT = {
    name: (REPO_ROOT / name).read_text(encoding="utf-8")
    for name in ("docs/guides/ru.md", "docs/guides/en.md")
}
ACTIVE = "input_text.active_door"
SIP = "input_boolean.sip_active"


@pytest.fixture
def phone_id(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Exercise mobile_app's device step without loading optional cloud dependencies."""
    pkg = types.ModuleType("homeassistant.components.mobile_app")
    pkg.__path__ = [str(Path(ha.__file__).parent / "components/mobile_app")]
    monkeypatch.setitem(sys.modules, pkg.__name__, pkg)
    monkeypatch.setitem(sys.modules, f"{pkg.__name__}.util", MagicMock())
    # Newly imported children can retain a reference to the fake util module.
    temporary = [
        name
        for name in (f"{pkg.__name__}.const", f"{pkg.__name__}.device_action")
        if name not in sys.modules
    ]
    try:
        da = import_module(f"{pkg.__name__}.device_action")
        monkeypatch.setattr(da, "webhook_id_from_device_id", lambda *_: "testhook")
        monkeypatch.setattr(da, "get_notify_service", lambda *_: "test_phone")
        entry = MockConfigEntry(domain="mobile_app")
        entry.add_to_hass(hass)
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(entry.domain, "test_phone")},
        )
        yield device.id
    finally:
        for name in temporary:
            sys.modules.pop(name, None)


def _automation(door: str | None = None, notify_device: str = "test_phone") -> dict:
    inputs = {"active_lock_helper": ACTIVE, "sip_active_helper": SIP}
    name = "doorbell_screen_controller"
    if door:
        name = "doorbell_call_notify"
        inputs.update(
            doorbell_event=f"event.{door}",
            camera_entity=f"camera.{door}",
            lock_entity=f"lock.{door}",
            notify_device=notify_device,
            dashboard_path="/doorbell-call/call",
        )
    # substitute builds fresh dictionaries and lists for each automation.
    config = yaml.substitute(BLUEPRINT_CONFIGS[name], inputs)
    del config["blueprint"]
    config["alias"] = door or name
    return config


def _guide_station_yaml(filename: str, heading: str) -> str:
    text = GUIDE_TEXT[filename]
    section = text[text.index(heading) :]
    return section.split("```yaml\n", 1)[1].split("\n```", 1)[0]


async def _setup_station_recipe(
    hass: HomeAssistant,
    raw_yaml: str,
    *,
    doors: tuple[str, ...] = ("a", "b"),
    stations: tuple[str, ...] = ("media_player.station",),
) -> dict:
    """Load Example 3 (Yandex Station) YAML into real HA components."""
    events_yaml = "\n          ".join(f"- event.{door}" for door in doors)
    stations_yaml = "\n            ".join(f"- {station}" for station in stations)
    prepared = raw_yaml.replace(
        "- event.YOUR_INTERCOM_doorbell_call", events_yaml
    ).replace("- media_player.YOUR_STATION", stations_yaml)
    config = yaml.parse_yaml(prepared)
    assert isinstance(config, dict)
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    for door in doors:
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, door)},
        )
        for dom in ("event", "lock", "sensor"):
            eid = (
                er.async_get(hass)
                .async_get_or_create(
                    dom, DOMAIN, door, device_id=device.id, suggested_object_id=door
                )
                .entity_id
            )
            entity_sources(hass)[eid] = {"domain": DOMAIN}
            hass.states.async_set(
                eid, {"event": "old", "lock": "locked", "sensor": "idle"}[dom]
            )
    assert await async_setup_component(hass, "input_text", config)
    assert await async_setup_component(hass, "timer", config)
    assert await async_setup_component(hass, "script", config)
    assert await async_setup_component(hass, "automation", config)
    return config


async def _wait_for_runs(hass: HomeAssistant, entity_id: str) -> None:
    """Let an incoming state transition settle while another door is still ringing."""
    async with asyncio.timeout(2):
        await asyncio.sleep(0)
        while True:
            automation = hass.states.get(entity_id)
            assert automation is not None
            if automation.attributes["current"] == 0:
                return
            await asyncio.sleep(0)


async def test_call_screen(hass: HomeAssistant, phone_id: str) -> None:
    """A late end cannot erase another door. Answering dismisses only the push."""
    pushes = []
    photo = asyncio.Event()
    clear = asyncio.Event()

    async def handle(call: ServiceCall) -> None:
        if call.domain == "notify":
            pushes.append(call.data)
            if "image" in call.data["data"]:
                photo.set()
            if call.data["message"] == "clear_notification":
                clear.set()
        elif call.domain == "input_text":
            hass.states.async_set(ACTIVE, call.data["value"])
        else:
            hass.states.async_set(SIP, "on" if call.service == "turn_on" else "off")

    for domain, service in (
        ("notify", "test_phone"),
        ("input_text", "set_value"),
        ("input_boolean", "turn_on"),
        ("input_boolean", "turn_off"),
    ):
        hass.services.async_register(domain, service, handle)
    hass.states.async_set(ACTIVE, "")
    hass.states.async_set(SIP, "off")
    config = [
        _automation(),
        _automation("one", phone_id),
        _automation("two", phone_id),
    ]
    assert await async_setup_component(hass, "automation", {"automation": config})

    async def event(door: str, kind: str) -> None:
        hass.states.async_set(f"event.{door}", kind, {"event_type": kind})
        await hass.async_block_till_done()

    await event("one", "ring")
    await event("two", "ended")
    assert not pushes
    hass.states.async_set("event.one", "unavailable")
    await event("one", "ring")
    assert not pushes
    await event("one", "ended")
    hass.states.async_set("event.one", "ring", {"event_type": "ring"})
    await asyncio.wait_for(photo.wait(), 2)
    assert len(pushes) == 2
    first, second = [p["data"] for p in pushes]
    assert first["tag"] == second["tag"]
    assert first["url"] == first["clickAction"] == "/doorbell-call/call"
    assert "image" not in first and "alert_once" not in first
    assert second["image"] == "/api/camera_proxy/camera.one"
    assert second["alert_once"]
    photo.clear()
    hass.states.async_set("event.two", "ring", {"event_type": "ring"})
    await asyncio.wait_for(photo.wait(), 2)
    await asyncio.wait_for(clear.wait(), 2)
    assert hass.states.is_state(ACTIVE, "lock.two")
    count = len(pushes)
    hass.states.async_set(
        "event.one",
        "late",
        {"event_type": "ring", "call_invalidated": "2000-01-01T00:00:00Z"},
    )
    await _wait_for_runs(hass, "automation.one")
    assert hass.states.is_state(ACTIVE, "lock.two")
    assert len(pushes) == count
    hass.states.async_set("event.one", "ended", {"event_type": "ended"})
    await _wait_for_runs(hass, "automation.one")
    assert len(pushes) == count
    assert hass.states.is_state(ACTIVE, "lock.two")
    hass.bus.async_fire("elektronny_gorod_sip_call", {"active": True})
    await hass.async_block_till_done()
    assert pushes[-1]["message"] == "clear_notification"
    assert pushes[-1]["data"]["tag"] != first["tag"]
    after_answer = len(pushes)
    await event("one", "ring")
    await event("two", "ended")
    assert hass.states.is_state(ACTIVE, "lock.two")
    hass.bus.async_fire("elektronny_gorod_sip_call", {"active": False})
    await hass.async_block_till_done()
    assert hass.states.is_state(ACTIVE, "")
    assert len(pushes) == after_answer
    photo.clear()
    hass.states.async_set("event.two", "ring", {"event_type": "ring"})
    await asyncio.wait_for(photo.wait(), 2)
    await event("two", "ended")
    assert hass.states.is_state(ACTIVE, "")
    assert pushes[-1]["message"] == "clear_notification"


async def test_only_current_integration_door_can_open(hass: HomeAssistant) -> None:
    """Buttons cannot retarget a different door or unlock an unrelated lock."""
    opened = []

    async def unlock(call: ServiceCall) -> None:
        opened.extend(call.data["entity_id"])

    hass.services.async_register("lock", "unlock", unlock)
    for lock in ("lock.one", "lock.two"):
        entity_sources(hass)[lock] = {"domain": DOMAIN}
    assert await async_setup_component(
        hass, "automation", {"automation": [_automation()]}
    )
    hass.states.async_set(SIP, "off")
    for active, action in [
        ("lock.one", None),
        ("lock.two", "OPEN_lock.one"),
        ("", "OPEN_lock.one"),
        ("lock.other", "OPEN_lock.other"),
        ("lock.two", "OPEN_lock.two"),
    ]:
        hass.states.async_set(ACTIVE, active)
        hass.bus.async_fire("mobile_app_notification_action", {"action": action})
        await hass.async_block_till_done()
    assert opened == ["lock.two"]
    hass.states.async_set(SIP, "on")
    hass.bus.async_fire("mobile_app_notification_action", {"action": "OPEN_lock.two"})
    await hass.async_block_till_done()
    assert opened == ["lock.two"]


async def test_dismiss_during_initial_notification(
    hass: HomeAssistant, phone_id: str
) -> None:
    """An early dismiss on another device must not be followed by a photo push."""
    messages = []

    async def set_lock(call: ServiceCall) -> None:
        hass.states.async_set(ACTIVE, call.data["value"])

    async def notify(call: ServiceCall) -> None:
        messages.append(call.data)
        if len(messages) == 1:
            hass.states.async_set(ACTIVE, "")

    hass.services.async_register("notify", "test_phone", notify)
    hass.services.async_register("input_text", "set_value", set_lock)
    hass.states.async_set("event.one", "previous", {"event_type": "ended"})
    hass.states.async_set(ACTIVE, "")
    hass.states.async_set(SIP, "off")
    assert await async_setup_component(
        hass, "automation", {"automation": [_automation("one", phone_id)]}
    )
    hass.states.async_set("event.one", "next", {"event_type": "ring"})
    await hass.async_block_till_done()
    assert messages[0]["message"] != "clear_notification"
    assert all("image" not in m["data"] for m in messages)
    assert messages[-1]["message"] == "clear_notification"
    assert all(m["data"]["tag"] == messages[0]["data"]["tag"] for m in messages[1:])


@pytest.mark.parametrize("hold_photo", [False, True], ids=["initial", "photo"])
@pytest.mark.parametrize("switch_door", [False, True], ids=["ended", "successor"])
async def test_slow_device_notify(
    hass: HomeAssistant, phone_id: str, hold_photo: bool, switch_door: bool
) -> None:
    """Dismiss door one while its real mobile_app device step is still pending."""
    blocked, release = asyncio.Event(), asyncio.Event()
    cleared, successor_photo = asyncio.Event(), asyncio.Event()
    late_clear = asyncio.Event()
    delivered: list[tuple[str, str]] = []
    visible: set[str] = set()
    tags: dict[str, str] = {}
    slow_step = "photo" if hold_photo else "initial"

    async def notify(call: ServiceCall) -> None:
        data = call.data["data"]
        tag = data["tag"]
        if call.data["message"] == "clear_notification":
            step = "clear"
            visible.discard(tag)
            if tag == tags["one"]:
                if release.is_set():
                    late_clear.set()
                cleared.set()
        else:
            step = "photo" if "image" in data else "initial"
            door = data["actions"][0]["action"].split(".")[-1]
            tags.setdefault(door, tag)
            if door == "one" and step == slow_step:
                blocked.set()
                await release.wait()
            visible.add(tag)
            if door == "two" and step == "photo":
                successor_photo.set()
        delivered.append((tag, step))

    async def set_lock(call: ServiceCall) -> None:
        hass.states.async_set(ACTIVE, call.data["value"])

    hass.services.async_register("notify", "test_phone", notify)
    hass.services.async_register("input_text", "set_value", set_lock)
    hass.states.async_set(ACTIVE, "")
    hass.states.async_set(SIP, "off")
    for door in ("one", "two"):
        hass.states.async_set(f"event.{door}", "old", {"event_type": "ended"})
    configs = [_automation(door, phone_id) for door in ("one", "two")]
    assert await async_setup_component(hass, "automation", {"automation": configs})

    expected_lock = "lock.two" if switch_door else ""
    try:
        hass.states.async_set("event.one", "r1", {"event_type": "ring"})
        await asyncio.wait_for(blocked.wait(), timeout=2)
        assert hass.states.is_state(ACTIVE, "lock.one")
        if switch_door:
            hass.states.async_set("event.two", "r2", {"event_type": "ring"})
            await asyncio.wait_for(successor_photo.wait(), timeout=2)
        else:
            hass.states.async_set("event.one", "e1", {"event_type": "ended"})
        await asyncio.wait_for(cleared.wait(), timeout=2)
        assert hass.states.is_state(ACTIVE, expected_lock)
    finally:
        release.set()
    await asyncio.wait_for(late_clear.wait(), 2)

    first = tags["one"]
    second = tags.get("two")
    assert hass.states.is_state(ACTIVE, expected_lock)
    assert visible == ({second} if switch_door else set())
    assert (first, slow_step) in delivered
    if not hold_photo:
        assert (first, "photo") not in delivered
    else:
        assert (first, "initial") in delivered
    if switch_door:
        assert [step for tag, step in delivered if tag == second] == [
            "initial",
            "photo",
        ]

    # A duplicate or delayed end must not clear a successor or send extra clears.
    count = len(delivered)
    hass.states.async_set("event.one", "late", {"event_type": "ended"})
    await _wait_for_runs(hass, "automation.one")
    assert hass.states.is_state(ACTIVE, expected_lock)
    assert len(delivered) == count
    hass.states.async_set("event.two", "e2", {"event_type": "ended"})
    await hass.async_block_till_done()


async def test_late_clear_cannot_dismiss_next_call_at_same_door(
    hass: HomeAssistant, phone_id: str
) -> None:
    """Hold the old clear until both stages of a second call have arrived."""
    blocked, release = asyncio.Event(), asyncio.Event()
    cleared = asyncio.Event()
    photos: asyncio.Queue[str] = asyncio.Queue()
    visible: set[str] = set()
    tags: list[str] = []

    async def notify(call: ServiceCall) -> None:
        tag = call.data["data"]["tag"]
        if call.data["message"] == "clear_notification":
            blocked.set()
            await release.wait()
            visible.discard(tag)
            cleared.set()
        else:
            visible.add(tag)
            tags.append(tag)
            if "image" in call.data["data"]:
                photos.put_nowait(tag)

    async def set_lock(call: ServiceCall) -> None:
        hass.states.async_set(ACTIVE, call.data["value"])

    hass.services.async_register("notify", "test_phone", notify)
    hass.services.async_register("input_text", "set_value", set_lock)
    hass.states.async_set(ACTIVE, "")
    hass.states.async_set(SIP, "off")
    hass.states.async_set("event.one", "old", {"event_type": "ended"})
    assert await async_setup_component(
        hass, "automation", {"automation": [_automation("one", phone_id)]}
    )
    try:
        hass.states.async_set("event.one", "r1", {"event_type": "ring"})
        first = await asyncio.wait_for(photos.get(), 2)
        hass.states.async_set("event.one", "e1", {"event_type": "ended"})
        await asyncio.wait_for(blocked.wait(), 2)
        assert hass.states.is_state(ACTIVE, "")
        hass.states.async_set("event.one", "r2", {"event_type": "ring"})
        second = await asyncio.wait_for(photos.get(), 2)
        release.set()
        await asyncio.wait_for(cleared.wait(), 2)
        assert tags == [first, first, second, second]
        assert visible == {second}
        assert first != second
        assert hass.states.is_state(ACTIVE, "lock.one")
    finally:
        release.set()
        hass.states.async_set("event.one", "e2", {"event_type": "ended"})
        await hass.async_block_till_done()
    assert not visible


async def _wait_state(hass: HomeAssistant, entity: str, expected: str) -> None:
    """Wait for a specific transition without sleeping through a race."""
    from homeassistant.core import callback
    from homeassistant.helpers.event import async_track_state_change_event

    changed = asyncio.Event()

    @callback
    def check(_event):
        if hass.states.is_state(entity, expected):
            changed.set()

    cancel = async_track_state_change_event(hass, [entity], check)
    try:
        if not hass.states.is_state(entity, expected):
            await asyncio.wait_for(changed.wait(), timeout=2)
    finally:
        cancel()


@pytest.mark.parametrize(
    ("guide", "heading"),
    [
        ("docs/guides/ru.md", "### Пример 3. Яндекс Станция"),
        ("docs/guides/en.md", "### Example 3"),
    ],
)
async def test_voice_only_opens_announced_door(
    hass: HomeAssistant, guide: str, heading: str
) -> None:
    """A → B while Alice listens. Sending text to B does not mean B has spoken."""
    await _setup_station_recipe(hass, _guide_station_yaml(guide, heading))
    station = "media_player.station"
    last = "input_text.doorbell_last_lock"
    opened = []
    speech: asyncio.Queue[str] = asyncio.Queue()

    def alice(phase):
        hass.states.async_set(
            station, "idle", {"volume_level": 0.6, "alice_state": phase}
        )

    async def say(call: ServiceCall) -> None:
        if call.data["media_content_type"] == "text":
            speech.put_nowait(call.data["media_content_id"])

    async def unlock(call: ServiceCall) -> None:
        opened.extend(call.data["entity_id"])

    def ring(door):
        hass.states.async_set(f"sensor.{door}", "ringing")
        hass.states.async_set(
            f"event.{door}", "new", {"event_type": "ring", "gate_name": f"Gate-{door}"}
        )

    async def request_open():
        await hass.services.async_call(
            "script", "doorbell_open_and_confirm", {"speaker": station}, blocking=True
        )

    hass.services.async_register("media_player", "play_media", say)
    hass.services.async_register("lock", "unlock", unlock)
    alice("IDLE")
    ring("a")
    assert "Gate-a" in await asyncio.wait_for(speech.get(), timeout=2)
    alice("NONE")
    await _wait_state(hass, last, "lock.a")
    alice("LISTENING")
    hass.states.async_set("sensor.a", "idle")
    await _wait_state(hass, "timer.doorbell_voice_open", "active")
    ring("b")
    await _wait_state(hass, last, "")
    await _wait_state(hass, "timer.doorbell_voice_open", "idle")
    assert speech.empty()
    alice("BUSY")
    await request_open()
    assert opened == []

    alice("IDLE")
    assert "Gate-b" in await asyncio.wait_for(speech.get(), timeout=2)
    await request_open()
    assert opened == [] and speech.empty()
    alice("SPEAKING")
    await _wait_state(hass, last, "lock.b")
    hass.bus.async_fire(
        "yandex_scenario", {"scenario_name": "Домофон открыть", "entity_id": station}
    )
    await asyncio.wait_for(speech.get(), timeout=2)
    assert opened == ["lock.b"]
    hass.states.async_set("sensor.b", "idle")
    alice("IDLE")
    await hass.async_block_till_done()
    await hass.services.async_call(
        "timer", "cancel", {"entity_id": "timer.doorbell_voice_open"}, blocking=True
    )


async def test_yandex_station_failure_availability_and_music_restore(
    hass: HomeAssistant,
) -> None:
    """Unavailable speakers or failed TTS never arm the lock; music still restores."""
    raw_yaml = _guide_station_yaml("docs/guides/ru.md", "### Пример 3. Яндекс Станция")
    s1 = "media_player.station_1"
    s2 = "media_player.station_2"
    await _setup_station_recipe(hass, raw_yaml, doors=("a", "b"), stations=(s1, s2))

    ringtone = asyncio.Event()
    fail_stations: set[str] = {s1, s2}
    actions: list[tuple[str, object, object]] = []

    async def service(call: ServiceCall) -> None:
        targets = call.data["entity_id"]
        if call.domain == "media_player" and call.service == "media_pause":
            actions.append(("pause", targets, None))
            for eid in targets:
                st = hass.states.get(eid)
                assert st is not None
                hass.states.async_set(eid, "paused", dict(st.attributes))
        elif call.domain == "media_player" and call.service == "volume_set":
            actions.append(("volume", targets, call.data["volume_level"]))
            for eid in targets:
                st = hass.states.get(eid)
                assert st is not None
                attrs = {**st.attributes, "volume_level": call.data["volume_level"]}
                hass.states.async_set(eid, st.state, attrs)
        elif call.domain == "media_player" and call.service == "play_media":
            actions.append(("play_media", targets, call.data["media_content_id"]))
            for eid in targets:
                if call.data["media_content_type"] == "text" and eid in fail_stations:
                    raise HomeAssistantError("speaker unreachable")
                if call.data["media_content_type"] == "text":
                    hass.states.async_set(
                        eid,
                        "idle",
                        {
                            "volume_level": 0.5,
                            "alice_state": "NONE" if eid == s1 else "SPEAKING",
                        },
                    )
                else:
                    ringtone.set()

        elif call.domain == "yandex_station":
            actions.append(("send_command", targets, call.data["command"]))
        elif call.domain == "lock":
            actions.append(("unlock", list(targets), None))

    for domain, svc in (
        ("media_player", "play_media"),
        ("media_player", "media_stop"),
        ("media_player", "media_pause"),
        ("media_player", "volume_set"),
        ("yandex_station", "send_command"),
        ("lock", "unlock"),
    ):
        hass.services.async_register(domain, svc, service)

    # 1) All speakers unavailable: no announcement, lock stays empty.
    hass.states.async_set(s1, "unavailable")
    hass.states.async_set(s2, "unknown")
    hass.states.async_set("sensor.a", "ringing")
    hass.states.async_set(
        "event.a", "r_unavail", {"event_type": "ring", "gate_name": "a"}
    )
    await hass.async_block_till_done()
    assert hass.states.is_state("input_text.doorbell_last_lock", "")
    assert not actions

    # 2) s1 playing at vol 0.2, s2 idle at vol 0.6, BOTH fail TTS:
    #    lock must stay empty, s1 volume restores to 0.2, music resumes ONLY on s1.
    hass.states.async_set(s1, "playing", {"volume_level": 0.2, "alice_state": "IDLE"})
    hass.states.async_set(s2, "idle", {"volume_level": 0.6, "alice_state": "IDLE"})
    hass.states.async_set("event.a", "r_fail", {"event_type": "ring", "gate_name": "a"})
    await hass.async_block_till_done()
    assert hass.states.is_state("input_text.doorbell_last_lock", "")
    assert ("volume", [s1], 0.4) in actions
    assert ("volume", [s1], 0.2) in actions
    assert ("send_command", [s1], "play") in actions
    assert ("send_command", [s2], "play") not in actions

    # Voice open refuses because TTS failed on all speakers.
    hass.bus.async_fire(
        "yandex_scenario", {"scenario_name": "Домофон открыть", "entity_id": s2}
    )
    await hass.async_block_till_done()
    assert not any(kind == "unlock" for kind, _, _ in actions)

    # A partial delivery cannot authorize the station that missed the call.
    fail_stations.remove(s2)
    actions.clear()
    hass.states.async_set(s1, "idle", {"volume_level": 0.5, "alice_state": "IDLE"})
    hass.states.async_set(s2, "idle", {"volume_level": 0.5, "alice_state": "IDLE"})
    hass.states.async_set(
        "event.a", "r_partial", {"event_type": "ring", "gate_name": "a"}
    )
    await asyncio.wait_for(ringtone.wait(), timeout=5)
    assert hass.states.is_state("input_text.doorbell_last_lock", "")
    hass.states.async_set(s2, "idle", {"volume_level": 0.5, "alice_state": "IDLE"})
    hass.states.async_set("sensor.a", "idle")
    await hass.async_block_till_done()
    assert hass.states.is_state("input_text.doorbell_last_lock", "")

    fail_stations.clear()
    hass.states.async_set("sensor.a", "ringing")
    hass.states.async_set("event.a", "r_all", {"event_type": "ring", "gate_name": "a"})
    await _wait_state(hass, "input_text.doorbell_last_lock", "lock.a")

    for eid in (s1, s2):
        hass.states.async_set(eid, "idle", {"volume_level": 0.5, "alice_state": "IDLE"})
    # Expired B cannot replace the announced door.
    hass.states.async_set(
        "event.b",
        "r_expired",
        {
            "event_type": "ring",
            "gate_name": "b",
            "call_invalidated": "2000-01-01T00:00:00Z",
        },
    )
    hass.states.async_set("sensor.a", "active")
    await hass.async_block_till_done()
    assert hass.states.is_state("input_text.doorbell_last_lock", "lock.a")
    hass.states.async_set("sensor.b", "ringing")
    hass.states.async_set(
        "event.b", "r_during_sip", {"event_type": "ring", "gate_name": "b"}
    )
    await hass.async_block_till_done()
    assert hass.states.is_state("input_text.doorbell_last_lock", "lock.a")

    # 5) End calls -> two-minute timer allows voice open for announced lock.a.
    hass.states.async_set("sensor.a", "idle")
    hass.states.async_set("sensor.b", "idle")
    await hass.async_block_till_done()
    assert hass.states.is_state("timer.doorbell_voice_open", "active")
    hass.states.async_set(s2, "idle", {"volume_level": 0.5, "alice_state": "NONE"})
    hass.bus.async_fire(
        "yandex_scenario", {"scenario_name": "Домофон открыть", "entity_id": s2}
    )
    await hass.async_block_till_done()
    assert ("unlock", ["lock.a"], None) in actions
    await hass.services.async_call(
        "timer", "cancel", {"entity_id": "timer.doorbell_voice_open"}, blocking=True
    )


@pytest.mark.parametrize("old_state", ["NONE", "SPEAKING"])
async def test_stale_speech_never_authorizes_unlock(
    hass: HomeAssistant, old_state: str
) -> None:
    """An unchanged speech flag belongs to the previous utterance."""
    await _setup_station_recipe(
        hass, _guide_station_yaml("docs/guides/ru.md", "### Пример 3. Яндекс Станция")
    )
    station = "media_player.station"
    ringtone = asyncio.Event()
    unlocked = []

    async def media(call: ServiceCall) -> None:
        if call.data.get("media_content_type") == "music":
            ringtone.set()

    async def unlock(call: ServiceCall) -> None:
        unlocked.append(call.data["entity_id"])

    hass.services.async_register("lock", "unlock", unlock)
    hass.services.async_register("media_player", "play_media", media)
    hass.services.async_register("media_player", "media_stop", media)
    hass.states.async_set(
        station, "idle", {"volume_level": 0.6, "alice_state": old_state}
    )
    hass.states.async_set("sensor.a", "ringing")
    hass.states.async_set(
        "event.a", "new", {"event_type": "ring", "gate_name": "Gate-a"}
    )
    try:
        await asyncio.wait_for(ringtone.wait(), 8)
        await hass.services.async_call(
            "script", "doorbell_open_and_confirm", {"speaker": station}, blocking=True
        )
        assert unlocked == []
    finally:
        hass.states.async_set("sensor.a", "idle")
        hass.states.async_set(
            station, "idle", {"volume_level": 0.6, "alice_state": "IDLE"}
        )
        await hass.async_block_till_done()
        await hass.services.async_call(
            "timer", "cancel", {"entity_id": "timer.doorbell_voice_open"}, blocking=True
        )
