"""Pure helper utilities shared by Home Assistant and standalone Bridge."""

from __future__ import annotations

import base64
from collections.abc import Callable
import hashlib
import math
import re

# Ввод, который похож на телефон: цифры и то, чем их разделяют при записи.
_PHONE_INPUT_RE = re.compile(r"[\d\s()+\-]+")


def contains(items: list, condition: Callable) -> bool:
    """Return True if any item satisfies condition."""
    return any(condition(item) for item in items)


def append_unique(target_list: list, new_dict: dict) -> None:
    """Append dict if its id is not already in target_list."""
    existing_ids = [d["id"] for d in target_list]
    if new_dict["id"] not in existing_ids:
        target_list.append(new_dict)


def dedupe_by_id(
    items: list[dict], rank: Callable[[dict], int] | None = None
) -> list[dict]:
    """Keep one item per `id`, in the order of first appearance or lowest rank."""
    best: dict[str, dict] = {}
    for item in items:
        item_id = str(item.get("id"))
        if not item_id:
            continue
        current = best.get(item_id)
        if current is None or (rank is not None and rank(item) < rank(current)):
            best[item_id] = item
    return list(best.values())


def normalize_login(typed: str) -> str:
    """Normalize Russian 10/11-digit phones to 10 digits; keep contracts unchanged."""
    login = typed.strip()
    if not _PHONE_INPUT_RE.fullmatch(login):
        return login
    digits = re.sub(r"\D", "", login)
    if len(digits) == 10 and digits[0] not in "78":
        return digits
    if len(digits) == 11 and digits[0] in "78":
        return digits[1:]
    return login


def hash_password(password: str) -> str:
    """Compute Base64(SHA1(password)) expected by the password auth endpoint."""
    password_bytes = password.encode("utf-8")
    sha1_hash = hashlib.sha1(password_bytes).digest()
    return base64.b64encode(sha1_hash).decode("utf-8")


def hash_password_timestamp(login: str, password: str, time: str) -> str:
    """Compute salted MD5(prefix + login + password + timestamp + secret)."""
    prefix = "DigitalHomeNTKpassword"
    secret = "789sdgHJs678wertv34712376"
    raw_string = f"{prefix}{login}{password}{time}{secret}"
    return hashlib.md5(raw_string.encode()).hexdigest()


def capped_exponential_backoff(
    step: int,
    initial: float,
    maximum: float,
    *,
    max_exponent: int | None = None,
) -> float:
    """Compute `min(initial * 2**step, maximum)` without float overflow."""
    cap = (
        max(0, math.ceil(math.log2(maximum / initial)))
        if max_exponent is None
        else max(0, max_exponent)
    )
    exponent = min(max(step, 0), cap)
    return min(initial * 2**exponent, maximum)
