"""In-memory event bus, SSE subscriptions, and signed webhook delivery for Bridge."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import hmac
import json
import logging
import secrets
from typing import Any
from urllib.parse import urlsplit

from aiohttp import ClientError, ClientSession, ClientTimeout

from ._storage_models import WebhookRecord, has_control_chars
from .storage import BridgeStorage

LOGGER = logging.getLogger(__name__)

MAX_SSE_SUBSCRIBERS = 32
SSE_QUEUE_SIZE = 32
MAX_WEBHOOKS = 16
WEBHOOK_TIMEOUT_SEC = 5.0
# Total delivery attempts: 1 initial + 2 retries (using delays 0.5s, 1.5s).
WEBHOOK_MAX_ATTEMPTS = 3
WEBHOOK_RETRY_DELAYS = (0.5, 1.5, 3.0)
ALLOWED_EVENT_TYPES = frozenset(
    {
        "doorbell.ring",
        "doorbell.ended",
        "door.opened",
        "account.blocked",
        "balance.low",
        "test",
    }
)
_MAX_BACKGROUND_WEBHOOK_TASKS = MAX_WEBHOOKS * 4


def validate_webhook_url(url: str) -> str:
    """Validate an http/https webhook URL allowing private/LAN hosts without credentials."""
    if not isinstance(url, str):
        raise ValueError("webhook_url_must_be_string")
    cleaned = url.strip()
    if not cleaned or has_control_chars(cleaned) or any(ch.isspace() for ch in cleaned):
        raise ValueError("invalid_webhook_url")
    parsed = urlsplit(cleaned)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("unsupported_webhook_scheme")
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise ValueError("webhook_credentials_forbidden")
    if not parsed.hostname:
        raise ValueError("missing_webhook_host")
    _ = parsed.port
    return cleaned


def _safe_webhook_target(url: str) -> str:
    """Return scheme://host[:port] for logging without query string or credentials."""
    parsed = urlsplit(url)
    host = parsed.hostname or "unknown"
    try:
        port = parsed.port
    except ValueError:
        port = None
    return f"{parsed.scheme}://{host}:{port}" if port is not None else f"{parsed.scheme}://{host}"


def sign_webhook_payload(secret: str, body: bytes) -> str:
    """Compute HMAC-SHA256 webhook signature header value."""
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _push_nonblocking(queue: asyncio.Queue[dict[str, Any] | None], item: Any) -> None:
    """Push item into a bounded queue, dropping the oldest entry when full."""
    try:
        queue.put_nowait(item)
        return
    except asyncio.QueueFull:
        pass
    try:
        queue.get_nowait()
    except asyncio.QueueEmpty:
        pass
    try:
        queue.put_nowait(item)
    except asyncio.QueueFull:
        pass


@dataclass
class EventSubscription:
    """Active SSE subscriber handle tied to an optional API token ID."""

    queue: asyncio.Queue[dict[str, Any] | None]
    token_id: str | None
    closed: bool = False


class EventBus:
    """Fan-out bridge events to SSE subscribers and bounded async webhook deliveries."""

    def __init__(
        self,
        *,
        storage: BridgeStorage | None = None,
        session_getter: Callable[[], ClientSession | None] | None = None,
    ) -> None:
        self._storage = storage
        self._session_getter = session_getter
        self._subscribers: list[EventSubscription] = []
        self._tasks: set[asyncio.Task[Any]] = set()
        self._closed = False

    @property
    def active_subscriber_count(self) -> int:
        """Return count of currently registered SSE subscriptions."""
        return len(self._subscribers)

    def subscribe(self, *, token_id: str | None = None) -> EventSubscription:
        """Register a new bounded SSE subscription or raise if capacity is reached."""
        if len(self._subscribers) >= MAX_SSE_SUBSCRIBERS:
            raise RuntimeError("too_many_subscribers")
        sub = EventSubscription(
            queue=asyncio.Queue(maxsize=SSE_QUEUE_SIZE),
            token_id=token_id,
        )
        self._subscribers.append(sub)
        return sub

    def unsubscribe(self, sub: EventSubscription) -> None:
        """Mark subscription closed and remove it from active fan-out."""
        sub.closed = True
        try:
            self._subscribers.remove(sub)
        except ValueError:
            pass

    def revoke_token(self, token_id: str) -> int:
        """Close and signal termination on all SSE streams bound to token_id."""
        if not token_id:
            return 0
        matched = [sub for sub in self._subscribers if sub.token_id == token_id]
        for sub in matched:
            sub.closed = True
            self._subscribers.remove(sub)
            _push_nonblocking(sub.queue, None)
        return len(matched)

    def emit(self, event_type: str, data: dict[str, Any]) -> dict[str, Any]:
        """Broadcast an event to all SSE subscribers and schedule matching webhooks."""
        event: dict[str, Any] = {
            "event_id": secrets.token_hex(12),
            "event": event_type,
            "ts": datetime.now(UTC).isoformat(),
            "data": dict(data),
        }
        for sub in list(self._subscribers):
            if not sub.closed:
                _push_nonblocking(sub.queue, event)
        self._schedule_webhooks(event_type, event)
        return event

    def _schedule_webhooks(self, event_type: str, event: dict[str, Any]) -> None:
        if self._closed or self._storage is None or self._session_getter is None:
            return
        try:
            webhooks = self._storage.state.webhooks
        except RuntimeError:
            return
        targets = [
            wh for wh in webhooks if wh.enabled and event_type in wh.events
        ][:MAX_WEBHOOKS]
        if not targets:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        for webhook in targets:
            if len(self._tasks) >= _MAX_BACKGROUND_WEBHOOK_TASKS:
                LOGGER.warning(
                    "Webhook task limit reached; dropping delivery for %s",
                    webhook.webhook_id,
                )
                return
            task = loop.create_task(self.deliver_webhook(webhook, event))
            self._tasks.add(task)
            task.add_done_callback(self._on_task_done)

    def _on_task_done(self, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        if not task.cancelled():
            err = task.exception()
            if err is not None:
                LOGGER.warning("Webhook delivery task failed: %s", type(err).__name__)

    async def deliver_webhook(
        self,
        webhook: WebhookRecord,
        event: dict[str, Any],
        *,
        max_attempts: int = WEBHOOK_MAX_ATTEMPTS,
    ) -> tuple[bool, int | None]:
        """Deliver one signed webhook event with bounded retries (default 3 total attempts)."""
        try:
            url = validate_webhook_url(webhook.url)
        except ValueError:
            LOGGER.warning("Skipping webhook %s with invalid URL", webhook.webhook_id)
            return False, None
        session = self._session_getter() if self._session_getter is not None else None
        if session is None or session.closed:
            return False, None
        body = json.dumps(event, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "X-MyHome-Event": str(event["event"]),
            "X-MyHome-Event-ID": str(event["event_id"]),
            "X-MyHome-Signature": sign_webhook_payload(webhook.secret, body),
        }
        return await self._send_with_retries(
            session, webhook.webhook_id, url, body, headers, max(1, max_attempts)
        )

    async def _send_with_retries(
        self,
        session: ClientSession,
        webhook_id: str,
        url: str,
        body: bytes,
        headers: dict[str, str],
        max_attempts: int,
    ) -> tuple[bool, int | None]:
        safe_target = _safe_webhook_target(url)
        last_status: int | None = None
        for attempt in range(max_attempts):
            ok, status, retryable = await self._post_once(
                session, webhook_id, url, safe_target, body, headers, attempt + 1
            )
            if ok or not retryable:
                return ok, status
            last_status = status
            if attempt + 1 < max_attempts:
                delay = WEBHOOK_RETRY_DELAYS[min(attempt, len(WEBHOOK_RETRY_DELAYS) - 1)]
                await asyncio.sleep(delay)
        return False, last_status

    async def _post_once(
        self,
        session: ClientSession,
        webhook_id: str,
        url: str,
        safe_target: str,
        body: bytes,
        headers: dict[str, str],
        attempt_num: int,
    ) -> tuple[bool, int | None, bool]:
        try:
            async with session.post(
                url,
                data=body,
                headers=headers,
                allow_redirects=False,
                timeout=ClientTimeout(total=WEBHOOK_TIMEOUT_SEC),
            ) as resp:
                status = resp.status
        except (ClientError, TimeoutError, OSError) as err:
            LOGGER.warning(
                "Webhook %s delivery to %s failed on attempt %d (%s)",
                webhook_id,
                safe_target,
                attempt_num,
                type(err).__name__,
            )
            return False, None, True
        if 200 <= status < 300:
            return True, status, False
        if status >= 500:
            LOGGER.warning(
                "Webhook %s delivery to %s returned HTTP %d on attempt %d",
                webhook_id,
                safe_target,
                status,
                attempt_num,
            )
            return False, status, True
        return False, status, False

    async def async_close(self) -> None:
        """Close all active SSE subscriptions and cancel pending webhook deliveries."""
        self._closed = True
        subs = list(self._subscribers)
        self._subscribers.clear()
        for sub in subs:
            sub.closed = True
            _push_nonblocking(sub.queue, None)
        tasks = [task for task in list(self._tasks) if not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()
