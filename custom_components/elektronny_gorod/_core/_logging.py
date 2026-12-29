"""Утилиты безопасного логирования. См. ADR-0004 (token redaction).

🔴 Категорически нельзя логировать (см. также .agents/rules/no-secret-logs.md):
- access_token / refresh_token (в любом регистре);
- headers целиком (там Bearer);
- password / SMS-код / emergency_code;
- bot_token / telegram_bot_token (и URL вида `/bot<id>:<token>/`);
- entry.data / entry.options целиком;
- тело auth-ответов;
- go2rtc_username / go2rtc_password;
- phone / contract_id / account_id в auth URL path.

Используй redact(data) для dict/headers, попадающих в логи.
Используй redact_path(url) для URL/path попадающих в логи.
"""

from __future__ import annotations

import re
from typing import Any

REDACTED = "***"

# Источник правды по списку — ADR-0004 (Token redaction strategy).
# При добавлении ключа сюда — обновить также TO_REDACT в diagnostics.py.
SENSITIVE_KEYS: frozenset[str] = frozenset({
    "access_token",
    "refresh_token",
    "accesstoken",
    "refreshtoken",
    "password",
    "go2rtc_password",
    "go2rtc_username",
    "user_agent",
    "authorization",
    "sms",
    "confirm1",
    "confirm2",
    "hash1",
    "hash2",
    "fcm_credentials",
    "pushtoken",
    "realm",
    "link",
    "sharedlinkmessage",
    "bot_token",
    "telegram_bot_token",
    "emergency_code",
})


def _normalize_key(name: object) -> str:
    """Нормализовать имя ключа: lowercase + дефис → подчёркивание."""
    return str(name).lower().replace("-", "_")


def redact(value: Any, keys: frozenset[str] = SENSITIVE_KEYS) -> Any:
    """Рекурсивно маскировать значения для sensitive-ключей."""
    if isinstance(value, dict):
        return {
            k: REDACTED if _normalize_key(k) in keys else redact(v, keys)
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        kind = type(value)
        return kind(redact(v, keys) for v in value)
    return value


AUTH_PATH_MARKERS: tuple[str, ...] = (
    "/auth/",
)


def is_auth_path(url_or_path: str) -> bool:
    """True, если URL/path относится к auth-flow и body не должно попадать в логи."""
    return any(marker in url_or_path for marker in AUTH_PATH_MARKERS)


_AUTH_PATH_ID_PATTERN = re.compile(r"(/auth/v\d+/[a-z]+/)[^/?#]+", re.IGNORECASE)
_TELEGRAM_BOT_TOKEN_PATTERN = re.compile(r"(/bot)[0-9]+:[^/\s\"'<>?#]+", re.IGNORECASE)


def redact_secrets_in_text(text: str) -> str:
    """Маскировать известные секретные фрагменты в произвольной строке/URL."""
    return _TELEGRAM_BOT_TOKEN_PATTERN.sub(r"\1<REDACTED>", text)


def redact_path(url_or_path: str) -> str:
    """Маскировать PII identifier в auth-URL path и токены Telegram-бота."""
    cleaned = redact_secrets_in_text(url_or_path)
    if not is_auth_path(cleaned):
        return cleaned
    return _AUTH_PATH_ID_PATTERN.sub(r"\1***", cleaned)
