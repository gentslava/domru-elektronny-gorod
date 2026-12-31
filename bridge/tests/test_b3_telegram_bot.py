"""Tests for B3 built-in Telegram bot service and admin HTTP routes."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import logging
from pathlib import Path
import re
import time
import types
from typing import Any

from aiohttp import ClientSession, web
import pytest

from myhome_bridge._storage_models import TelegramState, clone_state
from myhome_bridge.storage import BridgeStorage
from myhome_bridge.telegram_bot import TelegramBotService, _scrub
from myhome_bridge.telegram_routes import TelegramRouteHandler

from ._helpers import start_tcp_app

TOKEN = "12345678:AABBCCDDEEFFGGHHIIJJKKLLMMNNOO_1234"
TOKEN_2 = "87654321:ZZYYXXWWVVUUTTSSRRQQPPOONNMMLL_5678"
BOT_URL_TOKEN_RE = re.compile(r"/bot\d+:[^\s/]+")
OPEN_CB_RE = re.compile(r"^open:[0-9a-f]{16}$")
ALLOWED_CHAT, OTHER_CHAT = 10001, 99999


@dataclass
class FakeLock:
    lock_id: str
    name: str
    place_address: str = "ул. Ленина, 1"
    openable: bool = True
    camera_id: str | None = None
    place_id: str | None = "p1"
    entrance_id: str | None = None


@dataclass
class _QueueSub:
    queue: asyncio.Queue[Any]


class FakeEventBus:
    def __init__(self, *, wrap_queue: bool = False) -> None:
        self.wrap_queue, self.subs, self.unsubscribed = wrap_queue, [], 0

    def subscribe(self) -> Any:
        q: asyncio.Queue[Any] = asyncio.Queue()
        sub = _QueueSub(q) if self.wrap_queue else q
        self.subs.append(sub)
        return sub

    def unsubscribe(self, sub: Any) -> None:
        self.unsubscribed += 1
        if sub in self.subs:
            self.subs.remove(sub)

    async def publish(self, event_type: str, data: dict[str, Any]) -> None:
        for sub in list(self.subs):
            ev = {
                "event_id": "e1",
                "event": event_type,
                "ts": "2026-12-29T00:00:00+00:00",
                "data": data,
            }
            await (sub.queue if hasattr(sub, "queue") else sub).put(ev)


class FakeIntercom:
    def __init__(self, locks: list[FakeLock] | None = None) -> None:
        self.locks = locks if locks is not None else [FakeLock("l1", "Подъезд 1", camera_id="c1")]
        self.opened: list[str] = []
        self.snap_calls: list[tuple[str, str, bool]] = []
        self.code_calls: list[str] = []
        self.dnd_updates: list[tuple[str, Any]] = []
        self.snap_bytes, self.snap_delay = b"\xff\xd8\xff\xe0fakejpeg", 0.0
        self.snap_error: Exception | None = None
        self.open_error: Exception | None = None
        self.emergency_code = "4242#99"
        self.balances: list[dict[str, Any]] = [
            {"place_id": "p1", "place_address": "ул. Ленина, 1", "amount_sum": None,
             "blocked": False, "days_to_block": 4},
            {"place_id": "p2", "place_address": "пр. Мира, 2", "amount_sum": 150.5,
             "blocked": True, "days_to_block": 0},
        ]
        self.dnd_state = {
            "p1": [{"type": "INTERCOM_CALLS", "status": True}],
            "p2": [{"type": "MANAGEMENT_COMPANY_CALLS", "status": False}],
        }

    def list_locks(self) -> list[FakeLock]:
        return list(self.locks)

    def list_places(self) -> list[Any]:
        return [
            types.SimpleNamespace(place_id="p1", address="ул. Ленина, 1"),
            types.SimpleNamespace(place_id="p2", address="пр. Мира, 2"),
        ]

    async def async_open_lock(self, lock_id: str) -> dict[str, Any]:
        if self.open_error is not None:
            raise self.open_error
        self.opened.append(lock_id)
        return {"ok": True}

    async def _snap(self, kind: str, target_id: str, fresh: bool) -> bytes:
        self.snap_calls.append((kind, target_id, fresh))
        if self.snap_delay:
            await asyncio.sleep(self.snap_delay)
        if self.snap_error is not None:
            raise self.snap_error
        return self.snap_bytes

    async def async_get_camera_snapshot(self, camera_id: str, *, fresh: bool = False) -> bytes:
        return await self._snap("camera", camera_id, fresh)

    async def async_get_lock_snapshot(self, lock_id: str, *, fresh: bool = False) -> bytes:
        return await self._snap("lock", lock_id, fresh)

    async def async_get_emergency_code(self, lock_id: str) -> dict[str, Any]:
        self.code_calls.append(lock_id)
        return {"code": self.emergency_code}

    async def async_get_balances(self, *, include_payment_link: bool = False) -> list[dict]:
        return list(self.balances)

    async def async_get_dnd(self, place_id: str) -> list[dict[str, Any]]:
        return [dict(item) for item in self.dnd_state.get(place_id, [])]

    async def async_set_dnd(self, place_id: str, updates: Any) -> list[dict[str, Any]]:
        self.dnd_updates.append((place_id, updates))
        return await self.async_get_dnd(place_id)


class MockTelegramServer:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.updates: asyncio.Queue[list[dict[str, Any]]] = asyncio.Queue()
        self.fail_methods: dict[str, tuple[int, dict[str, Any]]] = {}
        self.app = web.Application()
        self.app.router.add_post(r"/bot{token}/{method}", self._handle)
        self.runner: web.AppRunner | None = None
        self.base_url = ""

    async def start(self) -> None:
        self.runner, self.base_url = await start_tcp_app(self.app)

    async def close(self) -> None:
        if self.runner is not None:
            await self.runner.cleanup()

    def by_method(self, method: str) -> list[dict[str, Any]]:
        return [c for c in self.calls if c["method"] == method]

    async def _handle(self, request: web.Request) -> web.Response:
        token, method = request.match_info["token"], request.match_info["method"]
        if method == "sendPhoto":
            body: Any = {}
            async for part in await request.multipart():
                val = await part.read()
                if part.name == "photo":
                    body["photo"], body["photo_ctype"] = val, part.headers.get("Content-Type", "")
                elif part.name is not None:
                    body[part.name] = val.decode("utf-8")
        else:
            body = await request.json()
        self.calls.append({"token": token, "method": method, "body": body})
        if method in self.fail_methods:
            status, resp_body = self.fail_methods[method]
            return web.json_response(resp_body, status=status)
        if method == "getUpdates":
            try:
                batch = await asyncio.wait_for(self.updates.get(), timeout=0.05)
            except TimeoutError:
                batch = []
            return web.json_response({"ok": True, "result": batch})
        return web.json_response({"ok": True, "result": {"message_id": 1}})


async def _wait_until(predicate: Any, timeout: float = 1.5) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.01)
    assert predicate(), "Timed out waiting for condition"


async def _init_storage(tmp_path: Path, tg: TelegramState) -> BridgeStorage:
    storage = BridgeStorage(tmp_path / "data")
    await storage.async_load_or_init()
    await storage.async_mutate(lambda st: clone_state(st, telegram=tg))
    return storage


async def _start_route_app(
    tmp_path: Path, mock_tg: MockTelegramServer
) -> tuple[BridgeStorage, TelegramBotService, web.AppRunner, str, list[bool]]:
    storage = await _init_storage(tmp_path, TelegramState())
    svc = TelegramBotService(storage=storage, api_base=mock_tg.base_url, poll_timeout_sec=1)
    csrf_calls: list[bool] = []

    def require_admin(request: web.Request, *, check_csrf: bool = False) -> None:
        csrf_calls.append(check_csrf)
        if request.headers.get("X-Role") != "admin":
            raise web.HTTPForbidden(text='{"error":"admin"}', content_type="application/json")
        if check_csrf and request.headers.get("X-CSRF") != "ok":
            raise web.HTTPForbidden(text='{"error":"csrf"}', content_type="application/json")

    async def read_json_dict(request: web.Request) -> dict[str, Any]:
        return await request.json()

    app = web.Application()
    TelegramRouteHandler(svc, storage, require_admin, read_json_dict).register(app.router)
    runner, url = await start_tcp_app(app)
    return storage, svc, runner, url, csrf_calls


def _cb(cb_id: str, data: str, chat_id: int | bool = ALLOWED_CHAT, uid: int = 1) -> dict:
    return {"update_id": uid, "callback_query": {
        "id": cb_id, "data": data, "message": {"chat": {"id": chat_id}},
    }}


def _msg(text: str, chat_id: int | bool = ALLOWED_CHAT, uid: int = 1) -> dict:
    return {"update_id": uid, "message": {"chat": {"id": chat_id}, "text": text}}


async def test_scrub_helper() -> None:
    cleaned = _scrub(f"POST https://api.telegram.org/bot{TOKEN}/getUpdates failed")
    assert TOKEN not in cleaned and "/bot<REDACTED>/getUpdates" in cleaned
    assert not BOT_URL_TOKEN_RE.search(cleaned)


async def test_routes_token_lifecycle_and_auth(tmp_path: Path) -> None:
    mock_tg = MockTelegramServer()
    await mock_tg.start()
    storage, svc, runner, url, csrf_calls = await _start_route_app(tmp_path, mock_tg)
    hdr = {"X-Role": "admin", "X-CSRF": "ok"}
    try:
        async with ClientSession() as s:
            assert (await s.get(f"{url}/api/v1/telegram")).status == 403
            r = await s.post(f"{url}/api/v1/telegram", headers={"X-Role": "admin"}, json={})
            assert r.status == 403
            r = await s.post(f"{url}/api/v1/telegram", headers=hdr, json={
                "enabled": True, "bot_token": TOKEN,
                "allowed_chat_ids": [ALLOWED_CHAT, ALLOWED_CHAT],
            })
            data = await r.json()
            assert r.status == 200 and data["has_token"] and data["running"]
            assert data["allowed_chat_ids"] == [ALLOWED_CHAT] and "bot_token" not in data
            r = await s.post(f"{url}/api/v1/telegram", headers=hdr, json={"notify_doorbell": False})
            assert r.status == 200 and storage.state.telegram.bot_token == TOKEN
            r = await s.get(f"{url}/api/v1/telegram", headers={"X-Role": "admin"})
            txt = await r.text()
            assert r.status == 200 and "bot_token" not in txt and TOKEN not in txt
            r = await s.post(f"{url}/api/v1/telegram", headers=hdr, json={"clear_token": True})
            data = await r.json()
            assert r.status == 200 and not data["has_token"] and not data["running"]
        assert csrf_calls[0] is False
    finally:
        await svc.async_stop()
        await runner.cleanup()
        await mock_tg.close()


async def test_routes_validation_and_test_endpoint_scrubbing(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    mock_tg = MockTelegramServer()
    await mock_tg.start()
    storage, svc, runner, url, _ = await _start_route_app(tmp_path, mock_tg)
    hdr = {"X-Role": "admin", "X-CSRF": "ok"}
    try:
        async with ClientSession() as s:
            await s.post(f"{url}/api/v1/telegram", headers=hdr, json={
                "enabled": True, "bot_token": TOKEN, "allowed_chat_ids": [ALLOWED_CHAT],
            })
            bad_tok = "123456:BAD_SECRET_SHORT"
            r = await s.post(f"{url}/api/v1/telegram", headers=hdr, json={"bot_token": bad_tok})
            assert r.status == 400 and bad_tok not in await r.text()
            for bad_ids in ([True], ["123"], list(range(1, 34))):
                r = await s.post(
                    f"{url}/api/v1/telegram", headers=hdr, json={"allowed_chat_ids": bad_ids}
                )
                assert r.status == 400
            r = await s.post(f"{url}/api/v1/telegram/test", headers=hdr)
            assert r.status == 200 and await r.json() == {"ok": True}
            mock_tg.fail_methods["sendMessage"] = (
                502, {"ok": False, "description": f"boom /bot{TOKEN}/sendMessage {TOKEN}"}
            )
            r = await s.post(
                f"{url}/api/v1/telegram/test", headers=hdr, json={"chat_id": ALLOWED_CHAT}
            )
            body = await r.json()
            assert r.status == 502 and body["ok"] is False
            assert TOKEN not in body["error"] and not BOT_URL_TOKEN_RE.search(body["error"])
            r = await s.post(
                f"{url}/api/v1/telegram/test", headers=hdr, json={"chat_id": OTHER_CHAT}
            )
            assert r.status == 502
            assert storage.state.telegram.bot_token == TOKEN
        assert TOKEN not in caplog.text and not BOT_URL_TOKEN_RE.search(caplog.text)
    finally:
        await svc.async_stop()
        await runner.cleanup()
        await mock_tg.close()


async def test_unauthorized_chat_completely_ignored(tmp_path: Path) -> None:
    mock_tg = MockTelegramServer()
    await mock_tg.start()
    bus, intercom = FakeEventBus(), FakeIntercom()
    tg = TelegramState(enabled=True, bot_token=TOKEN, allowed_chat_ids=[ALLOWED_CHAT])
    svc = TelegramBotService(
        storage=await _init_storage(tmp_path, tg), event_bus=bus,
        intercom=intercom, api_base=mock_tg.base_url,
    )
    await svc.async_start()
    try:
        cb_data = svc._open_markup("l1")["inline_keyboard"][0][0]["callback_data"]
        await mock_tg.updates.put([
            _msg("/open", OTHER_CHAT, 1), _msg("/code", True, 2),
            _cb("c1", cb_data, OTHER_CHAT, 3), _cb("c2", "dnd:p1:intercom:0", OTHER_CHAT, 4),
        ])
        await _wait_until(lambda: svc._offset == 5)
        await asyncio.sleep(0.05)
        assert intercom.opened == [] and intercom.code_calls == [] and intercom.dnd_updates == []
        assert mock_tg.by_method("sendMessage") == []
        assert mock_tg.by_method("answerCallbackQuery") == []
    finally:
        await svc.async_stop()
        await mock_tg.close()


async def test_doorbell_fast_and_slow_snapshot_fallback(tmp_path: Path) -> None:
    mock_tg = MockTelegramServer()
    await mock_tg.start()
    bus = FakeEventBus(wrap_queue=True)
    intercom = FakeIntercom([
        FakeLock("l1", "Подъезд 1", camera_id="c1", entrance_id="ent-1"),
        FakeLock("l2", "Подъезд 2", camera_id="c2", entrance_id="ent-2"),
    ])
    tg = TelegramState(
        enabled=True, bot_token=TOKEN, allowed_chat_ids=[ALLOWED_CHAT], notify_doorbell=True
    )
    svc = TelegramBotService(
        storage=await _init_storage(tmp_path, tg), event_bus=bus,
        intercom=intercom, api_base=mock_tg.base_url, snapshot_budget_sec=0.1,
    )
    await svc.async_start()
    try:
        await bus.publish("doorbell.ring", {"entrance_id": "ent-2"})
        await _wait_until(lambda: len(mock_tg.by_method("sendPhoto")) == 1)
        photo_body = mock_tg.by_method("sendPhoto")[0]["body"]
        assert photo_body["photo"] == intercom.snap_bytes
        assert photo_body["photo_ctype"] == "image/jpeg"
        btn = json.loads(photo_body["reply_markup"])["inline_keyboard"][0][0]
        assert btn["text"] == "🔓 Открыть дверь" and OPEN_CB_RE.fullmatch(btn["callback_data"])
        assert intercom.snap_calls[-1] == ("camera", "c2", True)

        intercom.snap_delay = 0.5
        t0 = time.monotonic()
        await bus.publish("doorbell.ring", {"lock_id": "l1"})
        await _wait_until(lambda: len(mock_tg.by_method("sendMessage")) == 1)
        assert (time.monotonic() - t0) < 0.35 and len(mock_tg.by_method("sendPhoto")) == 1
        btn2 = mock_tg.by_method("sendMessage")[0]["body"]["reply_markup"]["inline_keyboard"][0][0]
        assert OPEN_CB_RE.fullmatch(btn2["callback_data"])
    finally:
        await svc.async_stop()
        await mock_tg.close()


async def test_callback_single_use_unknown_and_cooldown(tmp_path: Path) -> None:
    mock_tg = MockTelegramServer()
    await mock_tg.start()
    intercom = FakeIntercom()
    tg = TelegramState(enabled=True, bot_token=TOKEN, allowed_chat_ids=[ALLOWED_CHAT])
    svc = TelegramBotService(
        storage=await _init_storage(tmp_path, tg), intercom=intercom,
        api_base=mock_tg.base_url, callback_ttl_sec=0.5, open_cooldown_sec=0.2,
    )
    await svc.async_start()
    try:
        tok1 = svc._open_markup("l1")["inline_keyboard"][0][0]["callback_data"]
        tok2 = svc._open_markup("l1")["inline_keyboard"][0][0]["callback_data"]
        await mock_tg.updates.put([
            _cb("cb1", tok1, uid=1), _cb("cb2", tok1, uid=2),
            _cb("cb3", tok2, uid=3), _cb("cb4", "open:0011223344556677", uid=4),
        ])
        await _wait_until(lambda: len(mock_tg.by_method("answerCallbackQuery")) == 4)
        ans = {c["body"]["callback_query_id"]: c["body"]["text"]
               for c in mock_tg.by_method("answerCallbackQuery")}
        assert intercom.opened == ["l1"] and "открыта" in ans["cb1"]
        assert "использована" in ans["cb2"] and "недавно" in ans["cb3"]
        assert "устарела" in ans["cb4"] or "недействительна" in ans["cb4"]
        await asyncio.sleep(0.25)
        tok3 = svc._open_markup("l1")["inline_keyboard"][0][0]["callback_data"]
        await mock_tg.updates.put([_cb("cb5", tok3, uid=5)])
        await _wait_until(lambda: len(intercom.opened) == 2)
    finally:
        await svc.async_stop()
        await mock_tg.close()


async def test_callback_token_expiry(tmp_path: Path) -> None:
    mock_tg = MockTelegramServer()
    await mock_tg.start()
    intercom = FakeIntercom()
    tg = TelegramState(enabled=True, bot_token=TOKEN, allowed_chat_ids=[ALLOWED_CHAT])
    svc = TelegramBotService(
        storage=await _init_storage(tmp_path, tg), intercom=intercom,
        api_base=mock_tg.base_url, callback_ttl_sec=0.05, open_cooldown_sec=0.0,
    )
    await svc.async_start()
    try:
        tok_exp = svc._open_markup("l1")["inline_keyboard"][0][0]["callback_data"]
        await asyncio.sleep(0.08)
        await mock_tg.updates.put([_cb("cb1", tok_exp, uid=1)])
        await _wait_until(lambda: len(mock_tg.by_method("answerCallbackQuery")) == 1)
        assert "устарела" in mock_tg.by_method("answerCallbackQuery")[0]["body"]["text"]
        assert intercom.opened == []
    finally:
        await svc.async_stop()
        await mock_tg.close()


async def test_code_command_gating_and_no_secret_logs(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    mock_tg = MockTelegramServer()
    await mock_tg.start()
    intercom = FakeIntercom()
    tg = TelegramState(
        enabled=True, bot_token=TOKEN, allowed_chat_ids=[ALLOWED_CHAT], allow_emergency_code=False
    )
    storage = await _init_storage(tmp_path, tg)
    svc = TelegramBotService(storage=storage, intercom=intercom, api_base=mock_tg.base_url)
    await svc.async_start()
    try:
        await mock_tg.updates.put([_msg("/code", uid=1)])
        await _wait_until(lambda: len(mock_tg.by_method("sendMessage")) == 1)
        assert intercom.code_calls == []
        assert "отключён" in mock_tg.by_method("sendMessage")[0]["body"]["text"]
        await storage.async_mutate(lambda st: clone_state(st, telegram=TelegramState(
            enabled=True, bot_token=TOKEN, allowed_chat_ids=[ALLOWED_CHAT],
            allow_emergency_code=True,
        )))
        await mock_tg.updates.put([_msg("/code", uid=2)])
        await _wait_until(lambda: len(mock_tg.by_method("sendMessage")) == 2)
        assert intercom.code_calls == ["l1"]
        assert intercom.emergency_code in mock_tg.by_method("sendMessage")[1]["body"]["text"]
        mock_tg.fail_methods["sendMessage"] = (
            500, {"ok": False, "description": f"err {intercom.emergency_code} /bot{TOKEN}/x"}
        )
        await mock_tg.updates.put([_msg("/code", uid=3)])
        await _wait_until(lambda: svc._offset == 4)
        await asyncio.sleep(0.05)
        assert intercom.emergency_code not in caplog.text
        assert intercom.emergency_code not in (svc.status()["last_error"] or "")
        assert TOKEN not in caplog.text
        assert not BOT_URL_TOKEN_RE.search(svc.status()["last_error"] or "")
    finally:
        await svc.async_stop()
        await mock_tg.close()


async def test_commands_and_dnd_callback(tmp_path: Path) -> None:
    mock_tg = MockTelegramServer()
    await mock_tg.start()
    intercom = FakeIntercom([
        FakeLock("l1", "Дверь 1", camera_id="c1", place_id="p1"),
        FakeLock("l2", "Дверь 2", camera_id="c2", place_id="p2"),
    ])
    tg = TelegramState(enabled=True, bot_token=TOKEN, allowed_chat_ids=[ALLOWED_CHAT])
    svc = TelegramBotService(
        storage=await _init_storage(tmp_path, tg), intercom=intercom,
        api_base=mock_tg.base_url, open_cooldown_sec=0.0,
    )
    await svc.async_start()
    try:
        await mock_tg.updates.put([
            _msg("/help", uid=1), _msg("/open", uid=2), _msg("/open@Bot l2", uid=3),
            _msg("/snap l1", uid=4), _msg("/balance", uid=5), _msg("/dnd", uid=6),
        ])
        await _wait_until(lambda: len(mock_tg.by_method("sendMessage")) == 5)
        await _wait_until(lambda: len(mock_tg.by_method("sendPhoto")) == 1)
        msgs = [c["body"] for c in mock_tg.by_method("sendMessage")]
        assert "/open" in msgs[0]["text"] and len(msgs[1]["reply_markup"]["inline_keyboard"]) == 2
        assert intercom.opened == ["l2"] and intercom.snap_calls == [("lock", "l1", True)]
        assert "недоступно" in msgs[3]["text"] and "150.5 ₽" in msgs[3]["text"]
        dnd_cb = msgs[4]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        assert dnd_cb == "dnd:p1:INTERCOM_CALLS:0"
        assert "Звонки домофона" in msgs[4]["text"]
        await mock_tg.updates.put([_cb("d1", dnd_cb, uid=7)])
        await _wait_until(lambda: intercom.dnd_updates == [("p1", {"INTERCOM_CALLS": False})])
    finally:
        await svc.async_stop()
        await mock_tg.close()


async def test_multidoor_unmatched_ring_omits_open_button_and_dnd_skips_balances(
    tmp_path: Path,
) -> None:
    """Unmatched doorbell on multi-door accounts never attaches locks[0]; /dnd skips finance."""
    mock_tg = MockTelegramServer()
    await mock_tg.start()
    bus = FakeEventBus()
    intercom = FakeIntercom([
        FakeLock("l1", "Door 1", camera_id="c1", place_id="p1"),
        FakeLock("l2", "Door 2", camera_id="c2", place_id="p2"),
    ])
    intercom.async_get_balances = lambda **_k: (_ for _ in ()).throw(AssertionError("balance hit"))
    tg = TelegramState(enabled=True, bot_token=TOKEN, allowed_chat_ids=[ALLOWED_CHAT])
    svc = TelegramBotService(
        storage=await _init_storage(tmp_path, tg), event_bus=bus, intercom=intercom,
        api_base=mock_tg.base_url,
    )
    await svc.async_start()
    try:
        await bus.publish("doorbell.ring", {"entrance_id": "unknown-99"})
        await _wait_until(lambda: len(mock_tg.by_method("sendMessage")) == 1)
        alert = mock_tg.by_method("sendMessage")[0]["body"]
        assert "reply_markup" not in alert
        await mock_tg.updates.put([_msg("/dnd", uid=10)])
        await _wait_until(lambda: len(mock_tg.by_method("sendMessage")) == 2)
        assert "Звонки домофона" in mock_tg.by_method("sendMessage")[1]["body"]["text"]
    finally:
        await svc.async_stop()
        await mock_tg.close()


async def test_balance_alerts_and_notify_flag(tmp_path: Path) -> None:
    mock_tg = MockTelegramServer()
    await mock_tg.start()
    bus = FakeEventBus()
    tg = TelegramState(
        enabled=True, bot_token=TOKEN, allowed_chat_ids=[ALLOWED_CHAT], notify_balance=True
    )
    storage = await _init_storage(tmp_path, tg)
    svc = TelegramBotService(storage=storage, event_bus=bus, api_base=mock_tg.base_url)
    await svc.async_start()
    try:
        await bus.publish("account.blocked", {"address": "ул. Ленина, 1"})
        await bus.publish("balance.low", {"address": "пр. Мира, 2", "amount_sum": None,
                                          "days_to_block": 2})
        await _wait_until(lambda: len(mock_tg.by_method("sendMessage")) == 2)
        texts = [c["body"]["text"] for c in mock_tg.by_method("sendMessage")]
        assert "заблокирован" in texts[0] and "недоступно" in texts[1] and "2 дн." in texts[1]
        await storage.async_mutate(lambda st: clone_state(st, telegram=TelegramState(
            enabled=True, bot_token=TOKEN, allowed_chat_ids=[ALLOWED_CHAT], notify_balance=False
        )))
        await bus.publish("balance.low", {"address": "x", "amount_sum": 10})
        await asyncio.sleep(0.05)
        assert len(mock_tg.by_method("sendMessage")) == 2
    finally:
        await svc.async_stop()
        await mock_tg.close()


async def test_reload_token_change_disable_and_scrubbing(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    mock_tg = MockTelegramServer()
    await mock_tg.start()
    bus = FakeEventBus()
    tg = TelegramState(enabled=True, bot_token=TOKEN, allowed_chat_ids=[ALLOWED_CHAT])
    storage = await _init_storage(tmp_path, tg)
    svc = TelegramBotService(storage=storage, event_bus=bus, api_base=mock_tg.base_url)
    await svc.async_start()
    try:
        mock_tg.fail_methods["getUpdates"] = (
            500, {"ok": False, "description": f"bad /bot{TOKEN_2}/getUpdates"}
        )
        await storage.async_mutate(lambda st: clone_state(st, telegram=TelegramState(
            enabled=True, bot_token=TOKEN_2, allowed_chat_ids=[ALLOWED_CHAT]
        )))
        await svc.async_reload()
        await _wait_until(lambda: svc.status()["last_error"] is not None)
        err = svc.status()["last_error"] or ""
        assert TOKEN_2 not in err and not BOT_URL_TOKEN_RE.search(err)
        assert TOKEN_2 not in caplog.text and not BOT_URL_TOKEN_RE.search(caplog.text)
        await storage.async_mutate(
            lambda st: clone_state(st, telegram=TelegramState(enabled=False))
        )
        await svc.async_reload()
        assert svc.status()["running"] is False and bus.unsubscribed >= 1
    finally:
        await svc.async_stop()
        await mock_tg.close()
