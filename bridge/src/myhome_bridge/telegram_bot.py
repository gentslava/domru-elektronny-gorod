"""Zero-dependency Telegram Bot service using aiohttp long-polling and EventBus alerts."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from dataclasses import dataclass
from datetime import UTC, datetime
import json
import logging
import re
import secrets
import time
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout, FormData
from myhome_core._logging import redact_secrets_in_text

from ._storage_models import TelegramState
from .storage import BridgeStorage

_LOGGER = logging.getLogger(__name__)
BOT_TOKEN_RE = re.compile(r"^\d{5,}:[A-Za-z0-9_-]{20,}$")
_CALLBACK_OPEN_RE = re.compile(r"^open:([0-9a-f]{16})$")
_CALLBACK_DND_RE = re.compile(r"^dnd:([^:]+):([^:]+):(0|1)$")
_MAX_CALLBACK_TOKENS = 256
_MAX_CALLBACK_DATA_BYTES = 64
_DND_LABELS = {
    "root": "Не беспокоить",
    "intercom": "Домофон",
    "management": "УК",
    "DO_NOT_DISTURB_ROOT": "Не беспокоить (все)",
    "INTERCOM_CALLS": "Звонки домофона",
    "MANAGEMENT_COMPANY_CALLS": "Звонки УК",
}
_HELP_TEXT = (
    "Команды бота:\n/open [lock_id] — открыть дверь\n"
    "/snap [id] — снимок\n/code [lock_id] — аварийный код\n"
    "/balance — баланс\n/dnd — «Не беспокоить»\n/help — справка"
)


class TelegramApiError(RuntimeError):
    """Sanitized Telegram Bot API or transport error."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(_scrub(message))
        self.status = status


@dataclass
class _CallbackToken:
    lock_id: str
    expires_at: float
    used: bool = False


def _scrub(text: str) -> str:
    """Scrub Telegram bot tokens and known secret fragments from text."""
    return redact_secrets_in_text(text)


def _clean_err(text: str, *hide: str) -> str:
    for secret in hide:
        if secret:
            text = text.replace(secret, "<REDACTED>")
    return " ".join(_scrub(text).split())[:240] or "telegram_error"


def _fmt_balance(row: dict[str, Any]) -> str:
    label = row.get("address") or row.get("place_address") or row.get("place_id") or "Адрес"
    amount = "недоступно" if row.get("amount_sum") is None else f"{row['amount_sum']} ₽"
    days = row.get("days_to_block")
    d_part = f", до блокировки: {days} дн." if days is not None else ""
    return f"• {label}: {amount} (блокировка: {'да' if row.get('blocked') else 'нет'}{d_part})"


def _chat_id(msg: Any) -> Any:
    chat = msg.get("chat") if isinstance(msg, dict) else None
    return chat.get("id") if isinstance(chat, dict) else None


def _parse_event(event: Any) -> tuple[str, dict[str, Any]] | None:
    get = event.get if isinstance(event, dict) else (lambda k: getattr(event, k, None))
    ev = get("event_type") or get("type") or get("event")
    raw = get("data") if isinstance(get("data"), dict) else get("payload")
    data = raw if isinstance(raw, dict) else (event if isinstance(event, dict) else {})
    return (ev, data) if isinstance(ev, str) and ev else None


def _find_lock(locks: list[Any], data: dict[str, Any]) -> tuple[Any | None, str | None]:
    keys = (("lock_id", ("lock_id",)), ("entrance_id", ("entrance_id", "lock_id")),
            ("camera_id", ("camera_id",)))
    hit = next((lk for k, attrs in keys if (w := data.get(k))
                for lk in locks if any(str(getattr(lk, a, "") or "") == str(w) for a in attrs)),
               None)
    lock = hit or (locks[0] if len(locks) == 1 else None)
    cam = data.get("camera_id") or (getattr(lock, "camera_id", None) if lock else None)
    return lock, (str(cam) if cam else None)


def _append_dnd_rows(
    pid: str, addr: str, items: Any, lines: list[str], kb: list[list[dict[str, str]]]
) -> None:
    for item in items if isinstance(items, list) else ():
        if not isinstance(item, dict):
            continue
        raw_k = item.get("type") or item.get("key") or item.get("name") or ""
        if not (key := str(raw_k) if isinstance(raw_k, (str, int)) else ""):
            continue
        on = bool(item["status"]) if "status" in item else bool(item.get("enabled", False))
        lbl = item.get("label") or item.get("name")
        label = str(lbl) if isinstance(lbl, str) and lbl else _DND_LABELS.get(key, key)
        lines.append(f"• {addr} — {label}: {'вкл' if on else 'выкл'}")
        cb = f"dnd:{pid}:{key}:{'0' if on else '1'}"
        if ":" not in pid and ":" not in key and len(cb.encode()) <= _MAX_CALLBACK_DATA_BYTES:
            kb.append([{"text": f"{'Выкл' if on else 'Вкл'}: {label}", "callback_data": cb}])


class TelegramBotService:
    """Built-in Telegram bot providing doorbell alerts, door control, and status commands."""

    def __init__(
        self, *, storage: BridgeStorage, event_bus: Any | None = None, intercom: Any | None = None,
        api_base: str = "https://api.telegram.org", poll_timeout_sec: int = 30,
        snapshot_budget_sec: float = 2.5, callback_ttl_sec: float = 60.0,
        open_cooldown_sec: float = 5.0,
    ) -> None:
        self._storage, self._event_bus, self._intercom = storage, event_bus, intercom
        self._api_base = api_base.rstrip("/")
        self._poll_timeout_sec, self._snapshot_budget_sec = poll_timeout_sec, snapshot_budget_sec
        self._callback_ttl_sec, self._open_cooldown_sec = callback_ttl_sec, open_cooldown_sec
        self._session: ClientSession | None = None
        self._poll_task: asyncio.Task[None] | None = None
        self._event_task: asyncio.Task[None] | None = None
        self._event_sub: Any = None
        self._active_token: str | None = None
        self._last_error: str | None = None
        self._last_update_at: str | None = None
        self._offset: int | None = None
        self._running = False
        self._tokens: dict[str, _CallbackToken] = {}
        self._cooldowns: dict[str, float] = {}
        self._reload_lock = asyncio.Lock()

    async def async_start(self) -> None:
        """Start polling and event forwarding if Telegram config is active."""
        await self.async_reload()

    async def async_stop(self) -> None:
        """Stop background tasks, unsubscribe from EventBus, and close HTTP session."""
        async with self._reload_lock:
            await self._stop_tasks_locked()
            session, self._session = self._session, None
            if session is not None and not session.closed:
                await session.close()

    async def async_reload(self) -> None:
        """Re-read storage Telegram state and reconcile background worker lifecycle."""
        async with self._reload_lock:
            cfg = self._storage.state.telegram
            if not (cfg.enabled and cfg.bot_token and cfg.allowed_chat_ids):
                await self._stop_tasks_locked()
                self._tokens.clear(), self._cooldowns.clear()
                self._offset = None
                return
            assert cfg.bot_token is not None
            changed = cfg.bot_token != self._active_token
            alive = (self._poll_task is not None and not self._poll_task.done()
                     and (self._event_bus is None or (self._event_task is not None
                                                      and not self._event_task.done())))
            if self._running and not changed and alive:
                return
            await self._stop_tasks_locked()
            if changed:
                self._tokens.clear(), self._cooldowns.clear()
                self._offset = None
            self._active_token, self._running = cfg.bot_token, True
            self._poll_task = asyncio.create_task(self._poll_loop(cfg.bot_token))
            if self._event_bus is not None:
                self._event_sub = self._event_bus.subscribe()
                q = getattr(self._event_sub, "queue", self._event_sub)
                self._event_task = asyncio.create_task(self._event_loop(cfg.bot_token, q))

    async def _stop_tasks_locked(self) -> None:
        self._running, self._active_token = False, None
        tasks = [t for t in (self._poll_task, self._event_task) if t is not None]
        self._poll_task = self._event_task = None
        sub, self._event_sub = self._event_sub, None
        if sub is not None and self._event_bus is not None:
            self._event_bus.unsubscribe(sub)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def status(self) -> dict[str, Any]:
        """Return safe public bot status without exposing bot_token."""
        c = self._storage.state.telegram
        return {"enabled": c.enabled, "running": self._running, "has_token": bool(c.bot_token),
                "allowed_chat_ids": list(c.allowed_chat_ids), "notify_doorbell": c.notify_doorbell,
                "notify_balance": c.notify_balance, "allow_emergency_code": c.allow_emergency_code,
                "last_error": self._last_error, "last_update_at": self._last_update_at}

    async def async_send_test(self, chat_id: int | None = None) -> dict[str, Any]:
        """Send a test message to an allowlisted chat and return scrubbed result."""
        cfg = self._storage.state.telegram
        if not cfg.bot_token or not cfg.allowed_chat_ids:
            err = "Токен не настроен." if not cfg.bot_token else "Список allowed_chat_ids пуст."
            return {"ok": False, "error": err}
        target = cfg.allowed_chat_ids[0] if chat_id is None else chat_id
        if type(target) is not int or target not in cfg.allowed_chat_ids:
            return {"ok": False, "error": "chat_id не входит в allowed_chat_ids."}
        try:
            body = {"chat_id": target, "text": "✅ Тестовое сообщение от myhome-bridge."}
            await self._api(cfg.bot_token, "sendMessage", body)
        except TelegramApiError as err:
            self._last_error = str(err)
            return {"ok": False, "error": str(err)}
        return {"ok": True, "error": None}

    async def _api(
        self, token: str, method: str, payload: dict[str, Any] | None = None,
        *, form: FormData | None = None, timeout: float = 15.0, hide: tuple[str, ...] = (),
    ) -> Any:
        owns_session = self._session is None or self._session.closed
        session = ClientSession() if owns_session else self._session
        assert session is not None
        url, kw = f"{self._api_base}/bot{token}/{method}", (
            {"data": form} if form is not None else {"json": payload or {}}
        )
        try:
            async with session.post(
                url, timeout=ClientTimeout(total=timeout), allow_redirects=False, **kw
            ) as resp:
                raw_text, status = await resp.text(), resp.status
        except (ClientError, TimeoutError, OSError) as err:
            err_msg = _clean_err(str(err) or type(err).__name__, token, *hide)
            raise TelegramApiError(err_msg) from None
        finally:
            if owns_session and not session.closed:
                await session.close()
        if 300 <= status < 400:
            raise TelegramApiError(f"HTTP {status}: redirect_disallowed", status=status)
        try:
            data = json.loads(raw_text) if raw_text else {}
        except ValueError:
            data = None
        if status != 200 or not isinstance(data, dict) or not data.get("ok"):
            desc = data.get("description") if isinstance(data, dict) else raw_text
            err_msg = _clean_err(f"HTTP {status}: {desc or 'request_failed'}", token, *hide)
            raise TelegramApiError(err_msg, status=status)
        return data.get("result")

    async def _reply(
        self, token: str, cid: int, text: str, markup: dict[str, Any] | None = None,
        *, hide: tuple[str, ...] = (),
    ) -> None:
        payload: dict[str, Any] = {"chat_id": cid, "text": text[:4096]}
        if markup is not None:
            payload["reply_markup"] = markup
        try:
            await self._api(token, "sendMessage", payload, hide=hide)
        except TelegramApiError as err:
            self._last_error = str(err)
            _LOGGER.warning("Telegram sendMessage failed: %s", err)

    async def _send_photo(
        self, token: str, cid: int, photo: bytes, caption: str,
        markup: dict[str, Any] | None = None,
    ) -> None:
        form = FormData()
        form.add_field("chat_id", str(cid))
        form.add_field("photo", photo, filename="snapshot.jpg", content_type="image/jpeg")
        if caption:
            form.add_field("caption", caption[:1024])
        if markup is not None:
            form.add_field("reply_markup", json.dumps(markup))
        await self._api(token, "sendPhoto", form=form)

    async def _answer_cb(self, token: str, cb_id: str, text: str, alert: bool = False) -> None:
        await self._api(token, "answerCallbackQuery",
                        {"callback_query_id": cb_id, "text": text[:200], "show_alert": alert})

    def _warn(self, label: str, err: Exception, token: str) -> None:
        self._last_error = _clean_err(str(err), token)
        _LOGGER.warning("%s: %s", label, self._last_error)

    async def _try_cmd(
        self, token: str, cid: int, label: str, fail_msg: str, coro: Awaitable[Any]
    ) -> tuple[bool, Any]:
        try:
            return True, await coro
        except Exception as err:
            self._warn(label, err, token)
            await self._reply(token, cid, fail_msg)
            return False, None

    def _prune(self, now: float) -> None:
        self._tokens = {k: v for k, v in self._tokens.items() if v.expires_at > now}
        while len(self._tokens) > _MAX_CALLBACK_TOKENS:
            self._tokens.pop(next(iter(self._tokens)))
        self._cooldowns = {k: u for k, u in self._cooldowns.items() if u > now}

    def _open_markup(self, lock_id: str, label: str = "🔓 Открыть дверь") -> dict[str, Any]:
        self._prune(now := time.monotonic())
        tok = secrets.token_hex(8)
        self._tokens[tok] = _CallbackToken(lock_id, now + self._callback_ttl_sec)
        return {"inline_keyboard": [[{"text": label, "callback_data": f"open:{tok}"}]]}

    async def _poll_loop(self, token: str) -> None:
        failures = 0
        while True:
            payload: dict[str, Any] = {"timeout": self._poll_timeout_sec}
            if self._offset is not None:
                payload["offset"] = self._offset
            try:
                res = await self._api(
                    token, "getUpdates", payload, timeout=self._poll_timeout_sec + 10.0
                )
                failures = 0
                for update in res if isinstance(res, list) else ():
                    await self._process_update(token, update)
            except asyncio.CancelledError:
                raise
            except Exception as err:
                failures += 1
                self._warn("Telegram getUpdates failed", err, token)
                await asyncio.sleep(min(30.0, 0.5 * (2 ** min(failures, 6))))

    async def _process_update(self, token: str, update: Any) -> None:
        if not isinstance(update, dict):
            return
        if type(uid := update.get("update_id")) is int:
            self._offset = max(self._offset or 0, uid + 1)
        self._last_update_at = datetime.now(UTC).isoformat()
        try:
            await self._dispatch_update(token, update)
        except asyncio.CancelledError:
            raise
        except Exception as err:
            self._warn("Telegram update handler error", err, token)

    async def _dispatch_update(self, token: str, update: dict[str, Any]) -> None:
        cfg = self._storage.state.telegram
        allowed = set(cfg.allowed_chat_ids)
        if not allowed:
            return
        if isinstance(cb := update.get("callback_query"), dict):
            if type(cid := _chat_id(cb.get("message"))) is int and cid in allowed:
                await self._handle_callback(token, cb)
            return
        if isinstance(msg := update.get("message"), dict):
            cid, text = _chat_id(msg), msg.get("text")
            if type(cid) is int and cid in allowed and isinstance(text, str):
                await self._handle_command(token, cfg, cid, text)

    async def _event_loop(self, token: str, queue: asyncio.Queue[Any]) -> None:
        while True:
            if (parsed := _parse_event(await queue.get())) is None:
                continue
            try:
                await self._handle_event(token, parsed[0], parsed[1])
            except asyncio.CancelledError:
                raise
            except Exception as err:
                self._warn("Telegram event delivery error", err, token)

    async def _handle_event(self, token: str, ev_type: str, data: dict[str, Any]) -> None:
        cfg = self._storage.state.telegram
        if not cfg.allowed_chat_ids:
            return
        if ev_type == "doorbell.ring" and cfg.notify_doorbell:
            return await self._notify_doorbell(token, cfg.allowed_chat_ids, data)
        if ev_type in {"account.blocked", "balance.low"} and cfg.notify_balance:
            lbl = data.get("address") or data.get("place_address") or data.get("place_id") or ""
            sfx = f" ({lbl})" if lbl else ""
            amt = "недоступно" if data.get("amount_sum") is None else f"{data['amount_sum']} ₽"
            days = data.get("days_to_block")
            d_txt = f", до блокировки: {days} дн." if days is not None else ""
            text = (f"⚠️ Аккаунт заблокирован{sfx}. Проверьте баланс."
                    if ev_type == "account.blocked"
                    else f"⚠️ Низкий баланс{sfx}: {amt}{d_txt}.")
            for cid in cfg.allowed_chat_ids:
                await self._reply(token, cid, text)

    async def _fetch_snap(self, token: str, lock: Any | None, cam: str | None) -> bytes | None:
        if self._intercom is None or (not cam and lock is None):
            return None
        coro = (
            self._intercom.async_get_camera_snapshot(cam, fresh=True)
            if cam
            else self._intercom.async_get_lock_snapshot(lock.lock_id, fresh=True)  # type: ignore[union-attr]
        )
        try:
            photo = await asyncio.wait_for(coro, timeout=self._snapshot_budget_sec)
        except TimeoutError:
            return None
        except Exception as err:
            _LOGGER.warning("Telegram doorbell snapshot failed (%s)", type(err).__name__)
            return None
        return photo if isinstance(photo, bytes) and photo else None

    async def _notify_doorbell(self, token: str, chat_ids: list[int], data: dict[str, Any]) -> None:
        locks = list(self._intercom.list_locks()) if self._intercom is not None else []
        lock, cam = _find_lock(locks, data)
        lbl = data.get("place_address") or getattr(lock, "place_address", None)
        caption = f"🔔 Вызов в домофон: {lbl or getattr(lock, 'name', None) or 'домофон'}"
        photo = await self._fetch_snap(token, lock, cam)
        can_open = lock is not None and bool(getattr(lock, "openable", True))
        for cid in chat_ids:
            markup = self._open_markup(str(lock.lock_id)) if can_open else None  # type: ignore[union-attr]
            if photo is not None:
                try:
                    await self._send_photo(token, cid, photo, caption, markup)
                    continue
                except TelegramApiError as err:
                    self._warn("Telegram sendPhoto failed", err, token)
            await self._reply(token, cid, caption, markup)

    async def _handle_callback(self, token: str, cb: dict[str, Any]) -> None:
        cb_id, cb_data = str(cb.get("id") or ""), cb.get("data")
        if not cb_id or not isinstance(cb_data, str):
            return
        if self._intercom is None:
            return await self._answer_cb(token, cb_id, "Домофон недоступен.", True)
        if m := _CALLBACK_OPEN_RE.fullmatch(cb_data):
            await self._on_open_cb(token, cb_id, m.group(1))
        elif m := _CALLBACK_DND_RE.fullmatch(cb_data):
            await self._on_dnd_cb(token, cb_id, m.group(1), m.group(2), m.group(3) == "1")
        else:
            await self._answer_cb(token, cb_id, "Неизвестное действие.", True)

    async def _on_open_cb(self, token: str, cb_id: str, cb_tok: str) -> None:
        self._prune(now := time.monotonic())
        rec = self._tokens.get(cb_tok)
        err_msg = (
            "Кнопка устарела или недействительна." if rec is None
            else "Кнопка уже использована." if rec.used
            else "Дверь недавно открывали, подождите."
            if self._cooldowns.get(rec.lock_id, 0.0) > now else None
        )
        if err_msg is not None or rec is None:
            return await self._answer_cb(token, cb_id, err_msg or "Ошибка.", True)
        rec.used = True
        try:
            await self._intercom.async_open_lock(rec.lock_id)
        except Exception as err:
            self._warn("Telegram open callback failed", err, token)
            return await self._answer_cb(token, cb_id, "Не удалось открыть дверь.", True)
        self._cooldowns[rec.lock_id] = time.monotonic() + self._open_cooldown_sec
        await self._answer_cb(token, cb_id, "Дверь открыта.")

    async def _on_dnd_cb(self, token: str, cb_id: str, pid: str, key: str, on: bool) -> None:
        try:
            await self._intercom.async_set_dnd(pid, {key: on})
        except Exception as err:
            self._warn("Telegram DND callback failed", err, token)
            return await self._answer_cb(token, cb_id, "Не удалось изменить DND.", True)
        await self._answer_cb(token, cb_id, f"DND обновлён: {'вкл' if on else 'выкл'}.")

    async def _handle_command(self, token: str, cfg: TelegramState, cid: int, text: str) -> None:
        if not (s := text.strip()).startswith("/"):
            return
        parts = s.split(maxsplit=1)
        cmd, arg = parts[0].split("@", 1)[0].lower(), (parts[1].strip() if len(parts) > 1 else "")
        if cmd in {"/help", "/start"}:
            return await self._reply(token, cid, _HELP_TEXT)
        if cmd == "/code" and not cfg.allow_emergency_code:
            return await self._reply(token, cid, "Аварийный код отключён в настройках Bridge.")
        if self._intercom is None:
            return await self._reply(token, cid, "Домофон недоступен.")
        dispatch = {
            "/open": (self._cmd_open, (token, cid, arg)),
            "/snap": (self._cmd_snap, (token, cid, arg)),
            "/code": (self._cmd_code, (token, cid, arg)),
            "/balance": (self._cmd_balance, (token, cid)),
            "/dnd": (self._cmd_dnd, (token, cid)),
        }
        if (entry := dispatch.get(cmd)) is not None:
            await entry[0](*entry[1])

    async def _cmd_open(self, token: str, cid: int, arg: str) -> None:
        locks = [lk for lk in self._intercom.list_locks() if getattr(lk, "openable", True)]
        if arg:
            tgt = next((lk for lk in locks if str(lk.lock_id) == arg), None)
            locks = [tgt] if tgt is not None else []
        if not locks:
            return await self._reply(token, cid, "Замок не найден." if arg else "Нет замков.")
        if len(locks) > 1:
            rows = [self._open_markup(str(lk.lock_id), f"🔓 {lk.name}")["inline_keyboard"][0]
                    for lk in locks]
            return await self._reply(token, cid, "Выберите дверь:", {"inline_keyboard": rows})
        lid = str(locks[0].lock_id)
        if self._cooldowns.get(lid, 0.0) > time.monotonic():
            return await self._reply(token, cid, "Дверь недавно открывали, подождите немного.")
        ok, _ = await self._try_cmd(
            token, cid, "Telegram /open failed",
            "Не удалось открыть дверь.", self._intercom.async_open_lock(lid),
        )
        if ok:
            self._cooldowns[lid] = time.monotonic() + self._open_cooldown_sec
            await self._reply(token, cid, f"🔓 Дверь открыта: {locks[0].name}.")

    async def _cmd_snap(self, token: str, cid: int, arg: str) -> None:
        locks = list(self._intercom.list_locks())
        if arg:
            is_lk = any(str(lk.lock_id) == arg for lk in locks)
            coro = (self._intercom.async_get_lock_snapshot(arg, fresh=True) if is_lk
                    else self._intercom.async_get_camera_snapshot(arg, fresh=True))
        elif cam := next((str(lk.camera_id) for lk in locks if lk.camera_id), None):
            coro = self._intercom.async_get_camera_snapshot(cam, fresh=True)
        elif locks:
            coro = self._intercom.async_get_lock_snapshot(str(locks[0].lock_id), fresh=True)
        else:
            return await self._reply(token, cid, "Снимок недоступен.")
        try:
            photo = await coro
            if not isinstance(photo, bytes) or not photo:
                return await self._reply(token, cid, "Снимок недоступен.")
            await self._send_photo(token, cid, photo, "📷 Снимок")
        except Exception as err:
            self._warn("Telegram /snap failed", err, token)
            await self._reply(token, cid, "Не удалось получить снимок.")

    async def _cmd_code(self, token: str, cid: int, arg: str) -> None:
        locks = list(self._intercom.list_locks())
        tgt = (next((lk for lk in locks if str(lk.lock_id) == arg), None)
               if arg else (locks[0] if locks else None))
        if tgt is None:
            return await self._reply(token, cid, "Замок не найден.")
        ok, data = await self._try_cmd(token, cid, "Telegram /code failed",
                                       "Аварийный код недоступен.",
                                       self._intercom.async_get_emergency_code(str(tgt.lock_id)))
        if not ok:
            return
        val = data.get("code") if isinstance(data, dict) else None
        if isinstance(val, str) and val.strip():
            return await self._reply(token, cid, f"🔑 Код ({tgt.name}): {val}", hide=(val,))
        await self._reply(token, cid, "Аварийный код недоступен.")

    async def _cmd_balance(self, token: str, cid: int) -> None:
        ok, rows = await self._try_cmd(
            token, cid, "Telegram /balance failed", "Не удалось получить баланс.",
            self._intercom.async_get_balances(include_payment_link=False),
        )
        if ok:
            lines = ["💰 Баланс:", *(_fmt_balance(r) for r in rows)]
            await self._reply(token, cid, "\n".join(lines) if rows else "Баланс недоступен.")

    async def _cmd_dnd(self, token: str, cid: int) -> None:
        ok, data = await self._try_cmd(token, cid, "Telegram /dnd failed",
                                       "Не удалось получить DND.", self._load_dnd())
        if ok and data:
            await self._reply(token, cid, "\n".join(data[0]),
                              {"inline_keyboard": data[1]} if data[1] else None)
        elif ok:
            await self._reply(token, cid, "Адреса не найдены.")

    async def _load_dnd(self) -> tuple[list[str], list[list[dict[str, str]]]] | None:
        list_places = getattr(self._intercom, "list_places", None)
        raw_places = list_places() if callable(list_places) else ()
        places = {
            str(pid): str(getattr(p, "address", None) or pid)
            for p in raw_places
            if (pid := getattr(p, "place_id", None)) is not None and str(pid)
        }
        for lk in self._intercom.list_locks():
            if (pid := getattr(lk, "place_id", None)) is not None and str(pid):
                places.setdefault(str(pid), str(getattr(lk, "place_address", None) or pid))
        if not places:
            return None
        lines, kb = ["🔕 Режим «Не беспокоить»:"], []
        for pid, addr in places.items():
            _append_dnd_rows(pid, addr, await self._intercom.async_get_dnd(pid), lines, kb)
        return lines, kb
