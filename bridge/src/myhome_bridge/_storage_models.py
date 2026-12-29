"""Dataclasses, validation, cloning, and atomic file helpers for BridgeStorage."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
import secrets
from typing import Any, TypeVar

_T = TypeVar("_T")

_STATE_VERSION = 1
VALID_BRAND_HINTS = frozenset({"ntk", "erth", "unknown"})
VALID_AUTH_STATUSES = frozenset({"ok", "reauth_required", "waf_blocked"})
VALID_TOKEN_SCOPES = frozenset({"read", "control"})
_REQUIRED_UA_KEYS = frozenset(
    {
        "phone_manufacturer",
        "phone_model",
        "android_ver",
        "app_version",
        "account_id",
        "operator_id",
        "uuid",
        "place_id",
    }
)


def has_control_chars(value: str) -> bool:
    """True if string contains ASCII control characters."""
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


@dataclass(frozen=True)
class OperatorAccount:
    """Persisted confirmed operator account credentials and device fingerprint."""

    account_id: str | None
    subscriber_id: str | None
    name: str
    operator_id: str
    brand_hint: str
    access_token: str
    refresh_token: str | None
    user_agent: dict[str, Any]
    auth_status: str = "ok"


@dataclass(frozen=True)
class AdminAccount:
    """Persisted admin login record with salted scrypt digest."""

    username: str
    salt_hex: str
    hash_hex: str


@dataclass(frozen=True)
class RtspCredentials:
    """Dedicated non-admin credentials for NVR RTSP consumption."""

    username: str
    password: str


@dataclass(frozen=True)
class ApiTokenRecord:
    """Persisted scoped Bearer token record (only SHA-256 digest is stored)."""

    token_id: str
    name: str
    scope: str
    token_hash: str
    created_at: str


@dataclass(frozen=True)
class WebhookRecord:
    """Persisted signed webhook target configuration."""

    webhook_id: str
    name: str
    url: str
    secret: str
    events: list[str]
    enabled: bool = True


@dataclass(frozen=True)
class FcmState:
    """Opt-in realtime FCM receiver state (credentials stay in 0600 state.json)."""

    enabled: bool = False
    credentials: dict[str, Any] | None = None


@dataclass(frozen=True)
class TelegramState:
    """Built-in Telegram Bot configuration (token stays in 0600 state.json)."""

    enabled: bool = False
    bot_token: str | None = None
    allowed_chat_ids: list[int] = field(default_factory=list)
    notify_doorbell: bool = True
    notify_balance: bool = True
    allow_emergency_code: bool = False


class StorageCorruptError(RuntimeError):
    """Raised when an existing state.json cannot be parsed or validated safely."""


class DurabilitySyncError(OSError):
    """Raised when atomic replace updated disk state, but parent directory fsync failed."""


@dataclass(frozen=True)
class WriteHooks:
    """Lifecycle hooks bracketing an atomic state persistence transition."""

    before_write: Callable[[], None] | None = None
    on_write_started: Callable[[], None] | None = None
    on_committed: Callable[[BridgeState], None] | None = None
    on_finished: Callable[[BaseException | None], None] | None = None


async def await_shielded_task(task: asyncio.Task[_T]) -> _T:
    """Await a background task without cancelling it or triggering shield loop warnings."""
    if task.done():
        return await task
    waiter: asyncio.Future[_T] = asyncio.get_running_loop().create_future()

    def _relay(done: asyncio.Task[_T]) -> None:
        if waiter.done():
            return
        if done.cancelled():
            waiter.cancel()
        elif (exc := done.exception()) is not None:
            waiter.set_exception(exc)
        else:
            waiter.set_result(done.result())

    task.add_done_callback(_relay)
    try:
        return await waiter
    finally:
        task.remove_done_callback(_relay)


@dataclass
class BridgeState:
    """In-memory representation of persisted /data/state.json."""

    version: int
    instance_id: str
    cookie_secret: str
    session_epoch: int
    rtsp: RtspCredentials
    admin: AdminAccount | None = None
    published_cameras: list[str] = field(default_factory=list)
    read_tokens: dict[str, str] = field(default_factory=dict)
    account: OperatorAccount | None = None
    api_tokens: list[ApiTokenRecord] = field(default_factory=list)
    webhooks: list[WebhookRecord] = field(default_factory=list)
    fcm: FcmState = field(default_factory=FcmState)
    telegram: TelegramState = field(default_factory=TelegramState)
    rtsp_public_host: str | None = None

    @classmethod
    def create_initial(cls) -> BridgeState:
        """Create default first-run state with NO published cameras."""
        instance_id = secrets.token_hex(4)
        return cls(
            version=_STATE_VERSION,
            instance_id=instance_id,
            cookie_secret=secrets.token_urlsafe(32),
            session_epoch=1,
            rtsp=RtspCredentials(
                username=f"nvr_{instance_id}",
                password=secrets.token_urlsafe(18),
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize state cleanly for JSON persistence."""
        return {
            "version": self.version,
            "instance_id": self.instance_id,
            "cookie_secret": self.cookie_secret,
            "session_epoch": self.session_epoch,
            "rtsp": asdict(self.rtsp),
            "admin": asdict(self.admin) if self.admin is not None else None,
            "published_cameras": list(self.published_cameras),
            "read_tokens": dict(self.read_tokens),
            "account": asdict(self.account) if self.account is not None else None,
            "api_tokens": [asdict(t) for t in self.api_tokens],
            "webhooks": [asdict(w) for w in self.webhooks],
            "fcm": asdict(self.fcm),
            "telegram": asdict(self.telegram),
            "rtsp_public_host": self.rtsp_public_host,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> BridgeState:
        """Validate loaded JSON fail-closed without coercing corrupt fields."""
        if not isinstance(raw, dict) or raw.get("version") != _STATE_VERSION:
            raise StorageCorruptError("Invalid or unsupported state.json")
        instance_id = raw.get("instance_id")
        cookie_secret = raw.get("cookie_secret")
        session_epoch = raw.get("session_epoch")
        if (
            not isinstance(instance_id, str)
            or not instance_id
            or not isinstance(cookie_secret, str)
            or len(cookie_secret) < 16
            or type(session_epoch) is not int
            or session_epoch < 1
        ):
            raise StorageCorruptError("Invalid identity or session metadata in state.json")
        rtsp_raw = raw.get("rtsp")
        if not isinstance(rtsp_raw, dict):
            raise StorageCorruptError("Missing rtsp credentials object in state.json")
        rtsp_user = rtsp_raw.get("username")
        rtsp_pass = rtsp_raw.get("password")
        if (
            not isinstance(rtsp_user, str)
            or not rtsp_user
            or not isinstance(rtsp_pass, str)
            or len(rtsp_pass) < 8
        ):
            raise StorageCorruptError("Invalid RTSP credentials in state.json")
        return cls(
            version=_STATE_VERSION,
            instance_id=instance_id,
            cookie_secret=cookie_secret,
            session_epoch=session_epoch,
            rtsp=RtspCredentials(username=rtsp_user, password=rtsp_pass),
            admin=_parse_admin(raw.get("admin")),
            published_cameras=_parse_published(raw.get("published_cameras")),
            read_tokens=_parse_read_tokens(raw.get("read_tokens", {})),
            account=_parse_account(raw.get("account")),
            api_tokens=_parse_api_tokens(raw.get("api_tokens", [])),
            webhooks=_parse_webhooks(raw.get("webhooks", [])),
            fcm=_parse_fcm(raw.get("fcm")),
            telegram=_parse_telegram(raw.get("telegram")),
            rtsp_public_host=_opt_str(raw.get("rtsp_public_host"), "rtsp_public_host"),
        )


def _opt_str(raw: Any, label: str) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str) or has_control_chars(raw):
        raise StorageCorruptError(f"Invalid {label} in state.json")
    return raw


def _req_str(raw: Any, label: str) -> str:
    if not isinstance(raw, str) or not raw or has_control_chars(raw):
        raise StorageCorruptError(f"Invalid {label} in state.json")
    return raw


def _parse_admin(raw: Any) -> AdminAccount | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise StorageCorruptError("Invalid admin section in state.json")
    return AdminAccount(
        username=_req_str(raw.get("username"), "admin.username"),
        salt_hex=_req_str(raw.get("salt_hex"), "admin.salt_hex"),
        hash_hex=_req_str(raw.get("hash_hex"), "admin.hash_hex"),
    )


def _parse_published(raw: Any) -> list[str]:
    if not isinstance(raw, list) or not all(isinstance(x, str) and x for x in raw):
        raise StorageCorruptError("Invalid published_cameras list in state.json")
    return list(dict.fromkeys(raw))


def _parse_read_tokens(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise StorageCorruptError("Invalid read_tokens mapping in state.json")
    return {
        _req_str(k, "read_tokens key"): _req_str(v, "read_tokens value")
        for k, v in raw.items()
    }


def _parse_user_agent(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or not _REQUIRED_UA_KEYS.issubset(raw):
        raise StorageCorruptError("Invalid account user_agent in state.json")
    app_ver = raw.get("app_version")
    uuid_val = raw.get("uuid")
    if (
        not isinstance(uuid_val, str)
        or not uuid_val
        or not isinstance(app_ver, dict)
        or not isinstance(app_ver.get("name"), str)
        or not isinstance(app_ver.get("code"), str)
    ):
        raise StorageCorruptError("Corrupt account user_agent metadata in state.json")
    return dict(raw)


def _parse_account(raw: Any) -> OperatorAccount | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise StorageCorruptError("Invalid account section in state.json")
    brand = _req_str(raw.get("brand_hint"), "account.brand_hint")
    status = _req_str(raw.get("auth_status"), "account.auth_status")
    if brand not in VALID_BRAND_HINTS or status not in VALID_AUTH_STATUSES:
        raise StorageCorruptError("Invalid account brand_hint or auth_status in state.json")
    return OperatorAccount(
        account_id=_opt_str(raw.get("account_id"), "account.account_id"),
        subscriber_id=_opt_str(raw.get("subscriber_id"), "account.subscriber_id"),
        name=_req_str(raw.get("name"), "account.name"),
        operator_id=_req_str(raw.get("operator_id"), "account.operator_id"),
        brand_hint=brand,
        access_token=_req_str(raw.get("access_token"), "account.access_token"),
        refresh_token=_opt_str(raw.get("refresh_token"), "account.refresh_token"),
        user_agent=_parse_user_agent(raw.get("user_agent")),
        auth_status=status,
    )


def _parse_api_tokens(raw: Any) -> list[ApiTokenRecord]:
    if not isinstance(raw, list):
        raise StorageCorruptError("Invalid api_tokens list in state.json")
    items: list[ApiTokenRecord] = []
    for row in raw:
        if not isinstance(row, dict):
            raise StorageCorruptError("Invalid api_tokens entry in state.json")
        scope = _req_str(row.get("scope"), "api_tokens.scope")
        if scope not in VALID_TOKEN_SCOPES:
            raise StorageCorruptError("Invalid api_tokens scope in state.json")
        items.append(
            ApiTokenRecord(
                token_id=_req_str(row.get("token_id"), "api_tokens.token_id"),
                name=_req_str(row.get("name"), "api_tokens.name"),
                scope=scope,
                token_hash=_req_str(row.get("token_hash"), "api_tokens.token_hash"),
                created_at=_req_str(row.get("created_at"), "api_tokens.created_at"),
            )
        )
    return items


def _parse_webhooks(raw: Any) -> list[WebhookRecord]:
    if not isinstance(raw, list):
        raise StorageCorruptError("Invalid webhooks list in state.json")
    items: list[WebhookRecord] = []
    for row in raw:
        if not isinstance(row, dict):
            raise StorageCorruptError("Invalid webhooks entry in state.json")
        events = row.get("events", [])
        if not isinstance(events, list) or not all(isinstance(e, str) and e for e in events):
            raise StorageCorruptError("Invalid webhooks.events in state.json")
        enabled = row.get("enabled", True)
        if not isinstance(enabled, bool):
            raise StorageCorruptError("Invalid webhooks.enabled in state.json")
        items.append(
            WebhookRecord(
                webhook_id=_req_str(row.get("webhook_id"), "webhooks.webhook_id"),
                name=_req_str(row.get("name"), "webhooks.name"),
                url=_req_str(row.get("url"), "webhooks.url"),
                secret=_req_str(row.get("secret"), "webhooks.secret"),
                events=list(events),
                enabled=enabled,
            )
        )
    return items


def _parse_fcm(raw: Any) -> FcmState:
    if raw is None:
        return FcmState()
    if not isinstance(raw, dict):
        raise StorageCorruptError("Invalid fcm section in state.json")
    enabled = raw.get("enabled", False)
    creds = raw.get("credentials")
    if not isinstance(enabled, bool) or (creds is not None and not isinstance(creds, dict)):
        raise StorageCorruptError("Invalid fcm settings in state.json")
    return FcmState(enabled=enabled, credentials=dict(creds) if creds is not None else None)


def _parse_telegram(raw: Any) -> TelegramState:
    if raw is None:
        return TelegramState()
    if not isinstance(raw, dict):
        raise StorageCorruptError("Invalid telegram section in state.json")
    chat_ids = raw.get("allowed_chat_ids", [])
    if not isinstance(chat_ids, list) or not all(
        type(c) is int for c in chat_ids
    ):
        raise StorageCorruptError("Invalid telegram.allowed_chat_ids in state.json")
    for flag in ("enabled", "notify_doorbell", "notify_balance", "allow_emergency_code"):
        if flag in raw and not isinstance(raw[flag], bool):
            raise StorageCorruptError(f"Invalid telegram.{flag} in state.json")
    return TelegramState(
        enabled=bool(raw.get("enabled", False)),
        bot_token=_opt_str(raw.get("bot_token"), "telegram.bot_token"),
        allowed_chat_ids=list(chat_ids),
        notify_doorbell=bool(raw.get("notify_doorbell", True)),
        notify_balance=bool(raw.get("notify_balance", True)),
        allow_emergency_code=bool(raw.get("allow_emergency_code", False)),
    )


def clone_account(account: OperatorAccount | None) -> OperatorAccount | None:
    """Return a defensive copy of OperatorAccount."""
    if account is None:
        return None
    return OperatorAccount(
        account_id=account.account_id,
        subscriber_id=account.subscriber_id,
        name=account.name,
        operator_id=account.operator_id,
        brand_hint=account.brand_hint,
        access_token=account.access_token,
        refresh_token=account.refresh_token,
        user_agent=dict(account.user_agent),
        auth_status=account.auth_status,
    )


def clone_state(state: BridgeState, **changes: Any) -> BridgeState:
    """Clone BridgeState applying field overrides without mutating the source."""
    acct_src = changes["account"] if "account" in changes else state.account
    fcm_src = changes["fcm"] if "fcm" in changes else state.fcm
    tg_src = changes["telegram"] if "telegram" in changes else state.telegram
    return BridgeState(
        version=state.version,
        instance_id=state.instance_id,
        cookie_secret=state.cookie_secret,
        session_epoch=changes.get("session_epoch", state.session_epoch),
        rtsp=changes.get("rtsp", state.rtsp),
        admin=changes.get("admin", state.admin),
        published_cameras=list(changes.get("published_cameras", state.published_cameras)),
        read_tokens=dict(changes.get("read_tokens", state.read_tokens)),
        account=clone_account(acct_src),
        api_tokens=list(changes.get("api_tokens", state.api_tokens)),
        webhooks=list(changes.get("webhooks", state.webhooks)),
        fcm=FcmState(
            enabled=fcm_src.enabled,
            credentials=dict(fcm_src.credentials) if fcm_src.credentials is not None else None,
        ),
        telegram=TelegramState(
            enabled=tg_src.enabled,
            bot_token=tg_src.bot_token,
            allowed_chat_ids=list(tg_src.allowed_chat_ids),
            notify_doorbell=tg_src.notify_doorbell,
            notify_balance=tg_src.notify_balance,
            allow_emergency_code=tg_src.allow_emergency_code,
        ),
        rtsp_public_host=changes.get("rtsp_public_host", state.rtsp_public_host),
    )
