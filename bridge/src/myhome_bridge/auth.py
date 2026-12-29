"""Authentication, bootstrap secret, scrypt hashing, CSRF, and Ingress trust."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import hashlib
import hmac
import secrets
import time
from typing import Literal

from aiohttp import web

from .config import BridgeConfig
from .storage import AdminAccount, BridgeStorage, write_secret_file_atomic

SESSION_COOKIE = "mhb_session"
_SESSION_TTL_SEC = 12 * 3600
_MAX_TRACKED_KEYS = 1024
_MAX_FAILURES = 5
_LOCKOUT_SECONDS = 30.0
_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1


@dataclass(frozen=True)
class AuthContext:
    """Resolved authorization context for an HTTP or WebSocket request."""

    authenticated: bool
    role: Literal["admin", "control", "read", "anonymous"]
    username: str | None
    via_ingress: bool
    ingress_prefix: str | None
    csrf_token: str | None
    token_id: str | None = None


def _scrypt_hash_sync(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=32,
    )


async def hash_password(password: str) -> tuple[str, str]:
    """Generate salt and scrypt digest off the event loop."""
    salt = secrets.token_bytes(16)
    digest = await asyncio.to_thread(_scrypt_hash_sync, password, salt)
    return salt.hex(), digest.hex()


async def verify_password(password: str, account: AdminAccount) -> bool:
    """Verify candidate password against stored scrypt account off the event loop."""
    salt = bytes.fromhex(account.salt_hex)
    expected = bytes.fromhex(account.hash_hex)
    candidate = await asyncio.to_thread(_scrypt_hash_sync, password, salt)
    return hmac.compare_digest(candidate, expected)


def _sanitize_ingress_prefix(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = raw.strip()
    if not cleaned.startswith("/"):
        return None
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        return None
    if "://" in cleaned or "\\" in cleaned:
        return None
    return cleaned.rstrip("/") or "/"


class BridgeAuth:
    """Manage setup bootstrap secret, login throttling, cookies, CSRF, and Ingress."""

    def __init__(self, config: BridgeConfig, storage: BridgeStorage) -> None:
        self._config = config
        self._storage = storage
        self._login_attempts: dict[str, tuple[int, float]] = {}

    def ensure_bootstrap_secret(self) -> bool:
        """Create 0600 bootstrap.secret on first boot without printing it."""
        if self._storage.state.admin is not None:
            return False
        if self._storage.bootstrap_path.exists():
            return True
        secret_value = secrets.token_urlsafe(18)
        write_secret_file_atomic(
            self._storage.bootstrap_path,
            secret_value + "\n",
            mode=0o600,
        )
        return True

    def verify_bootstrap_secret(self, candidate: str) -> bool:
        """Constant-time validation against /data/bootstrap.secret."""
        path = self._storage.bootstrap_path
        if not candidate or not path.exists():
            return False
        try:
            expected = path.read_text(encoding="utf-8").strip()
        except OSError:
            return False
        return bool(expected) and hmac.compare_digest(candidate.strip(), expected)

    def clear_bootstrap_secret(self) -> None:
        """Remove consumed bootstrap.secret once admin setup succeeds."""
        try:
            self._storage.bootstrap_path.unlink(missing_ok=True)
        except OSError:
            pass

    def _cookie_sig(self, payload: str) -> str:
        secret = self._storage.state.cookie_secret.encode("utf-8")
        return hmac.new(secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()

    def issue_session_cookie(self, username: str) -> str:
        """Create signed cookie bound to current session_epoch."""
        exp = int(time.time()) + _SESSION_TTL_SEC
        epoch = self._storage.state.session_epoch
        payload = f"{username}:admin:{epoch}:{exp}"
        return f"{payload}:{self._cookie_sig(payload)}"

    def csrf_token_for(self, username: str, *, epoch: int | None = None) -> str:
        """Derive stable CSRF token bound to user and session_epoch."""
        active_epoch = self._storage.state.session_epoch if epoch is None else epoch
        secret = self._storage.state.cookie_secret.encode("utf-8")
        msg = f"csrf:{username}:{active_epoch}".encode("utf-8")
        return hmac.new(secret, msg, hashlib.sha256).hexdigest()[:32]

    def _verify_cookie(self, raw_cookie: str | None) -> tuple[str, int] | None:
        if not raw_cookie:
            return None
        parts = raw_cookie.split(":")
        if len(parts) != 5:
            return None
        username, role, epoch_str, exp_str, sig = parts
        if role != "admin" or not username:
            return None
        if not epoch_str.isdecimal() or not exp_str.isdecimal():
            return None
        payload = f"{username}:{role}:{epoch_str}:{exp_str}"
        if not hmac.compare_digest(sig, self._cookie_sig(payload)):
            return None
        epoch = int(epoch_str)
        exp = int(exp_str)
        if epoch != self._storage.state.session_epoch or exp < int(time.time()):
            return None
        admin = self._storage.state.admin
        if admin is None or not hmac.compare_digest(username, admin.username):
            return None
        return username, epoch

    async def async_ensure_admin_from_password_file(self) -> bool:
        """Optionally initialize headless admin account from BRIDGE_ADMIN_PASSWORD_FILE."""
        pw_file = self._config.admin_password_file
        if pw_file is None or self._storage.state.admin is not None:
            return False
        if not pw_file.is_file():
            return False
        password = (await asyncio.to_thread(pw_file.read_text, "utf-8")).strip()
        if len(password) < 8:
            raise ValueError("BRIDGE_ADMIN_PASSWORD_FILE must be at least 8 characters")
        salt_hex, hash_hex = await hash_password(password)
        await self._storage.async_set_admin(
            AdminAccount(username="admin", salt_hex=salt_hex, hash_hex=hash_hex)
        )
        self.clear_bootstrap_secret()
        return True

    def _verify_bearer_token(
        self, request: web.Request
    ) -> tuple[Literal["read", "control"], str] | None:
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return None
        token = auth_header[7:].strip()
        if not token:
            return None
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        for record in self._storage.state.api_tokens:
            if hmac.compare_digest(digest, record.token_hash):
                scope: Literal["read", "control"] = (
                    "control" if record.scope == "control" else "read"
                )
                return scope, record.token_id
        for token_id, expected in self._storage.state.read_tokens.items():
            if hmac.compare_digest(digest, expected):
                return "read", token_id
        return None

    def _is_trusted_ingress(self, request: web.Request) -> tuple[bool, str | None]:
        if not self._config.ingress_enabled:
            return False, None
        peer = request.remote or ""
        if peer != self._config.trusted_proxy_ip:
            return False, None
        raw_prefix = (
            request.headers.get("X-Forwarded-Prefix")
            or request.headers.get("X-Ingress-Path")
        )
        prefix = _sanitize_ingress_prefix(raw_prefix)
        if prefix is None:
            return False, None
        return True, prefix

    def authenticate_request(self, request: web.Request) -> AuthContext:
        """Resolve authentication and authorization for incoming request."""
        via_ingress, prefix = self._is_trusted_ingress(request)
        if via_ingress:
            return AuthContext(
                authenticated=True,
                role="admin",
                username="supervisor-ingress",
                via_ingress=True,
                ingress_prefix=prefix,
                csrf_token=self.csrf_token_for("supervisor-ingress"),
            )
        if "Authorization" in request.headers:
            matched = self._verify_bearer_token(request)
            if matched is not None:
                scope, token_id = matched
                return AuthContext(
                    authenticated=True,
                    role=scope,
                    username=f"{scope}-token",
                    via_ingress=False,
                    ingress_prefix=None,
                    csrf_token=None,
                    token_id=token_id,
                )
            return AuthContext(
                authenticated=False,
                role="anonymous",
                username=None,
                via_ingress=False,
                ingress_prefix=None,
                csrf_token=None,
            )
        verified = self._verify_cookie(request.cookies.get(SESSION_COOKIE))
        if verified is not None:
            username, epoch = verified
            return AuthContext(
                authenticated=True,
                role="admin",
                username=username,
                via_ingress=False,
                ingress_prefix=None,
                csrf_token=self.csrf_token_for(username, epoch=epoch),
            )
        return AuthContext(
            authenticated=False,
            role="anonymous",
            username=None,
            via_ingress=False,
            ingress_prefix=None,
            csrf_token=None,
        )

    def verify_csrf(self, request: web.Request, ctx: AuthContext) -> bool:
        """Validate X-Bridge-CSRF header on mutating cookie/Ingress requests."""
        if not ctx.authenticated or ctx.csrf_token is None:
            return False
        provided = request.headers.get("X-Bridge-CSRF", "")
        return bool(provided) and hmac.compare_digest(provided, ctx.csrf_token)

    def check_rate_limit(self, key: str) -> float:
        """Return remaining lockout seconds (0.0 if allowed)."""
        now = time.monotonic()
        entry = self._login_attempts.get(key)
        if entry is None:
            return 0.0
        failures, unlock_at = entry
        if failures >= _MAX_FAILURES and unlock_at > now:
            return unlock_at - now
        if unlock_at <= now and failures >= _MAX_FAILURES:
            self._login_attempts.pop(key, None)
        return 0.0

    def record_login_result(self, key: str, *, success: bool) -> None:
        """Update bounded failed-login attempt tracker."""
        if success:
            self._login_attempts.pop(key, None)
            return
        if len(self._login_attempts) >= _MAX_TRACKED_KEYS:
            oldest_key = next(iter(self._login_attempts))
            self._login_attempts.pop(oldest_key, None)
        failures, _ = self._login_attempts.get(key, (0, 0.0))
        failures += 1
        unlock_at = (
            time.monotonic() + _LOCKOUT_SECONDS if failures >= _MAX_FAILURES else 0.0
        )
        self._login_attempts[key] = (failures, unlock_at)

    def add_read_token_hash(self, token_id: str, raw_token: str) -> None:
        """Store SHA-256 digest of a read-only bearer token (used in tests/API)."""
        self._storage.state.read_tokens[token_id] = hashlib.sha256(
            raw_token.encode("utf-8")
        ).hexdigest()
