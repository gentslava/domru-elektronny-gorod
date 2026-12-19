"""Run the public doorbell automations in HA with local service doubles."""

from pathlib import Path

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers.entity import entity_sources
from homeassistant.setup import async_setup_component
from homeassistant.util import yaml

from custom_components.elektronny_gorod.const import DOMAIN

BLUEPRINTS = Path(__file__).resolve().parents[1] / "blueprints/automation" / DOMAIN
ACTIVE = "input_text.active_door"
SIP = "input_boolean.sip_active"


def _automation(door: str | None = None) -> dict:
    inputs = {"active_lock_helper": ACTIVE, "sip_active_helper": SIP}
    name = "doorbell_screen_controller"
    if door:
        name = "doorbell_call_notify"
        inputs.update(
            doorbell_event=f"event.{door}",
            camera_entity=f"camera.{door}",
            lock_entity=f"lock.{door}",
            notify_device="test_phone",
            dashboard_path="/doorbell-call/call",
        )
    config = yaml.substitute(yaml.load_yaml(BLUEPRINTS / f"{name}.yaml"), inputs)
    del config["blueprint"]
    config["alias"] = door or name
    if door:
        # Replace only the Companion App transport, keeping the original payload.
        branch = config["actions"][0]
        for step in branch["default"] + branch["choose"][0]["sequence"]:
            if step.get("domain") == "mobile_app":
                assert step.pop("device_id") == "test_phone"
                assert step.pop("type") == "notify"
                del step["domain"]
                payload = {
                    k: step.pop(k) for k in ("message", "title", "data") if k in step
                }
                step.update(action="notify.test_phone", data=payload)
    return config


async def test_call_screen(hass: HomeAssistant) -> None:
    """A late end cannot erase another door. Answering dismisses only the push."""
    pushes = []

    async def handle(call: ServiceCall) -> None:
        if call.domain == "notify":
            pushes.append(call.data)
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
    config = [_automation(), _automation("one"), _automation("two")]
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
    await event("one", "ring")
    assert len(pushes) == 2
    first, second = [p["data"] for p in pushes]
    assert first["tag"] == second["tag"]
    assert first["url"] == first["clickAction"] == "/doorbell-call/call"
    assert "image" not in first and "alert_once" not in first
    assert second["image"] == "/api/camera_proxy/camera.one"
    assert second["alert_once"]
    await event("two", "ring")
    assert hass.states.is_state(ACTIVE, "lock.two")
    count = len(pushes)
    hass.states.async_set(
        "event.one",
        "late",
        {"event_type": "ring", "call_invalidated": "2000-01-01T00:00:00Z"},
    )
    await hass.async_block_till_done()
    assert hass.states.is_state(ACTIVE, "lock.two")
    assert len(pushes) == count
    await event("one", "ended")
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
    await event("two", "ring")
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


async def test_dismiss_during_initial_notification(hass: HomeAssistant) -> None:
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
        hass, "automation", {"automation": [_automation("one")]}
    )
    hass.states.async_set("event.one", "next", {"event_type": "ring"})
    await hass.async_block_till_done()
    assert [m["message"] for m in messages] == ["Кто-то у двери", "clear_notification"]
    assert messages[0]["data"]["tag"] == messages[1]["data"]["tag"]
