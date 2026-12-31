"""Access-key lookup, safe in-memory matching, and event parsing (#167).

Реализует контракт APK 9.13.0 (`AccessKeyServiceRaw` / `AccessKeyRaw`,
`PushEventRaw`, `la4`/`ub4`) при строгом соблюдении S-21 и ADR-0004:

- `accessKeyCode` используется **только** в памяти для компиляции regex-матчера
  и никогда не попадает в `KeyMatch.key_name`, состояние HA, WS-ответы или логи;
- `PlaceKeyIndex.__repr__` скрывает скомпилированные паттерны от трассировок;
- сырое поле `message` событий используется только для сопоставления ключа и
  сразу отбрасывается.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
import inspect
import json
import re
from typing import Any, Final
from urllib.parse import urlencode

from aiohttp import ClientError, ClientResponse

from homeassistant.core import HomeAssistant

from .const import DOMAIN, LOGGER

_ACCESS_KEYS_URL: Final = "/api/mh-access-key/mobile/v1/rest/v1/access-keys"
_ACCESS_KEY_CACHE_DATA: Final = f"{DOMAIN}_access_key_caches"
_PARSE_ERRORS = (ClientError, TimeoutError, OSError, ValueError, TypeError)
_MIN_LABEL_LENGTH: Final = 3

_NON_ALNUM_RE = re.compile(r"[\W_]+", flags=re.UNICODE)
_TOKEN_SPLIT_RE = re.compile(r"\W+", flags=re.UNICODE)

# Явные backend-типы открытия двери ключом (APK 9.13.0 `la4`/`ub4`).
EXPLICIT_KEY_EVENT_TYPES: Final[frozenset[str]] = frozenset(
    {
        "openDoorNotification",
        "belatedOpenDoorNotification",
        "accessKeyActivated",
    }
)
INFO_NOTIFICATION_EVENT_TYPE: Final = "infoNotification"
KEY_RESOLVABLE_EVENT_TYPES: Final[frozenset[str]] = (
    EXPLICIT_KEY_EVENT_TYPES | {INFO_NOTIFICATION_EVENT_TYPE}
)


@dataclass(frozen=True, slots=True)
class HistoryEvent:
    """Sanitized event DTO used by the durable-history pipeline."""

    id: str
    place_id: str
    event_type: str
    timestamp: int
    source_type: str
    source_id: str
    key_name: str | None = None
    key_service_id: str | None = None


@dataclass(frozen=True, slots=True)
class KeyMatch:
    """Resolved non-sensitive access-key identity (never holds accessKeyCode)."""

    key_service_id: str | None = None
    key_name: str | None = None


type KeyResolver = Callable[[str, Any], KeyMatch | None]


def _compile_label_pattern(raw_label: str) -> tuple[int, re.Pattern[str]] | None:
    """Compile a Unicode word-boundary matcher for a key name or code."""
    folded = _NON_ALNUM_RE.sub("", raw_label.lower())
    if len(folded) < _MIN_LABEL_LENGTH:
        return None
    tokens = [token for token in _TOKEN_SPLIT_RE.split(raw_label.strip()) if token]
    body = r"\W*".join(re.escape(token) for token in tokens)
    return len(folded), re.compile(rf"\b{body}\b", flags=re.UNICODE | re.IGNORECASE)


def _extract_raw_key_labels(item: Any) -> tuple[KeyMatch, tuple[str, ...]] | None:
    """Extract safe KeyMatch and raw matcher labels from one API key record."""
    if not isinstance(item, dict):
        return None
    access_key = item.get("accessKey")
    if not isinstance(access_key, dict):
        return None
    raw_id = item.get("id")
    key_service_id = (
        str(raw_id)
        if raw_id is not None and not isinstance(raw_id, bool) and str(raw_id)
        else None
    )
    raw_name = access_key.get("name")
    key_name = raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() else None
    raw_code = access_key.get("accessKeyCode")
    code = raw_code.strip() if isinstance(raw_code, str) and raw_code.strip() else None
    # S-21: если оператор подставил физический accessKeyCode в поле name
    # (целиком или как подстроку, например «Ключ 5034 0C4B»), не выпускаем
    # код наружу под видом key_name.
    if key_name is not None and code is not None:
        folded_code = _NON_ALNUM_RE.sub("", code.lower())
        folded_name = _NON_ALNUM_RE.sub("", key_name.lower())
        if folded_code and (
            folded_name == folded_code
            or (len(folded_code) >= _MIN_LABEL_LENGTH and folded_code in folded_name)
        ):
            key_name = None

    labels = tuple(label for label in (key_name, code) if label is not None)
    if not labels:
        return None
    # S-21: accessKeyCode используется только в labels для матчинга и никогда
    # не подставляется в KeyMatch.key_name.
    return KeyMatch(key_service_id=key_service_id, key_name=key_name), labels


class PlaceKeyIndex:
    """In-memory matcher for one place's access keys without exposing codes."""

    __slots__ = ("_matchers",)

    def __init__(
        self,
        matchers: tuple[tuple[re.Pattern[str], KeyMatch], ...] = (),
    ) -> None:
        self._matchers = matchers

    def __bool__(self) -> bool:
        return bool(self._matchers)

    def __len__(self) -> int:
        return len(self._matchers)

    def __repr__(self) -> str:
        return f"PlaceKeyIndex(entries={len(self._matchers)})"

    @classmethod
    def from_raw_keys(cls, raw_keys: Iterable[Any]) -> PlaceKeyIndex:
        """Build a longest-first key matcher from raw operator key records."""
        candidates: list[tuple[int, int, int, re.Pattern[str], KeyMatch]] = []
        order = 0
        for item in raw_keys:
            extracted = _extract_raw_key_labels(item)
            if extracted is None:
                continue
            identity, labels = extracted
            for label in labels:
                compiled = _compile_label_pattern(label)
                if compiled is None:
                    continue
                folded_len, pattern = compiled
                candidates.append(
                    (
                        -folded_len,
                        0 if identity.key_name is not None else 1,
                        order,
                        pattern,
                        identity,
                    )
                )
                order += 1

        candidates.sort(key=lambda entry: (entry[0], entry[1], entry[2]))
        seen_patterns: set[str] = set()
        matchers: list[tuple[re.Pattern[str], KeyMatch]] = []
        for _, _, _, pattern, identity in candidates:
            if pattern.pattern in seen_patterns:
                continue
            seen_patterns.add(pattern.pattern)
            matchers.append((pattern, identity))
        return cls(tuple(matchers))

    def match(self, message: object) -> KeyMatch | None:
        """Return the best matching key identity for a raw event message."""
        if not isinstance(message, str) or not message or not self._matchers:
            return None
        for pattern, identity in self._matchers:
            if pattern.search(message):
                return identity
        return None


_EMPTY_INDEX = PlaceKeyIndex()


def resolve_key_identity(
    message: object,
    index: PlaceKeyIndex | None,
) -> KeyMatch | None:
    """Resolve a key identity against a PlaceKeyIndex without retaining message."""
    if index is None:
        return None
    return index.match(message)


async def async_query_access_keys(
    http: Any,
    place_id: str,
) -> list[dict[str, Any]] | None:
    """Fetch access keys for one place; return None on transport/parse failure."""
    query = urlencode({"placeId": place_id})
    api_url = f"{_ACCESS_KEYS_URL}?{query}"
    response: Any = None
    try:
        response = await http.get(api_url)
        if not isinstance(response, ClientResponse):
            return None
        payload = await response.json()
    except _PARSE_ERRORS as err:
        LOGGER.debug("Access keys fetch failed (%s)", type(err).__name__)
        return None
    finally:
        if isinstance(response, ClientResponse):
            response.release()

    if isinstance(payload, dict):
        payload = payload.get("data")
    if not isinstance(payload, list):
        return None
    return [item for item in payload if isinstance(item, dict)]


def _extract_place_ids(places_data: Iterable[Any]) -> list[str]:
    """Extract unique string place IDs from coordinator `places` payloads."""
    place_ids: list[str] = []
    seen: set[str] = set()
    for subscriber_place in places_data:
        if not isinstance(subscriber_place, dict):
            continue
        place = subscriber_place.get("place")
        raw_id = place.get("id") if isinstance(place, dict) else None
        if raw_id is None or isinstance(raw_id, bool):
            continue
        place_id = str(raw_id)
        if place_id and place_id not in seen:
            seen.add(place_id)
            place_ids.append(place_id)
    return place_ids


async def _fetch_place_keys(
    client: Any,
    place_id: str,
) -> list[dict[str, Any]] | None:
    """Fetch access keys via an API client (`query_access_keys`) or raw HTTP."""
    query_fn = getattr(client, "query_access_keys", None)
    if callable(query_fn):
        try:
            pending = query_fn(place_id)
            if not inspect.isawaitable(pending):
                return None
            result = await pending
        except _PARSE_ERRORS as err:
            LOGGER.debug("Access keys fetch failed (%s)", type(err).__name__)
            return None
        return result if isinstance(result, list) else None
    return await async_query_access_keys(client, place_id)


class AccessKeyIndexCache:
    """Per-entry cache of per-place access-key matchers."""

    def __init__(self) -> None:
        self._by_place: dict[str, PlaceKeyIndex] = {}

    def __bool__(self) -> bool:
        return any(self._by_place.values())

    def __call__(self, place_id: str, message: object) -> KeyMatch | None:
        return self.resolve(place_id, message)

    def get(self, place_id: str) -> PlaceKeyIndex:
        """Return the matcher index for one place (empty index when absent)."""
        return self._by_place.get(str(place_id), _EMPTY_INDEX)

    def has_any(self, place_ids: Iterable[str]) -> bool:
        """Return True if at least one requested place has compiled key matchers."""
        return any(self.get(place_id) for place_id in place_ids)

    def resolve(self, place_id: str, message: object) -> KeyMatch | None:
        """Resolve one raw message against the cached index for `place_id`."""
        return resolve_key_identity(message, self.get(place_id))

    async def async_refresh(
        self,
        api_or_http: Any,
        places_data: Iterable[Any],
    ) -> None:
        """Refresh per-place key indices, keeping previous data on per-place errors."""
        place_ids = _extract_place_ids(places_data)
        if not place_ids:
            return
        for place_id in place_ids:
            raw_keys = await _fetch_place_keys(api_or_http, place_id)
            if raw_keys is None:
                continue
            self._by_place[place_id] = PlaceKeyIndex.from_raw_keys(raw_keys)
        active = set(place_ids)
        for stale in [pid for pid in self._by_place if pid not in active]:
            self._by_place.pop(stale, None)


def register_key_cache(
    hass: HomeAssistant,
    entry_id: str,
    cache: AccessKeyIndexCache,
) -> None:
    """Register one config entry's key cache in `hass.data`."""
    hass.data.setdefault(_ACCESS_KEY_CACHE_DATA, {})[entry_id] = cache


def unregister_key_cache(hass: HomeAssistant, entry_id: str) -> None:
    """Remove one config entry's key cache from `hass.data`."""
    caches = hass.data.get(_ACCESS_KEY_CACHE_DATA)
    if isinstance(caches, dict):
        caches.pop(entry_id, None)


def get_key_cache(
    hass: HomeAssistant,
    entry_id: str,
) -> AccessKeyIndexCache | None:
    """Look up one config entry's registered key cache."""
    caches = hass.data.get(_ACCESS_KEY_CACHE_DATA)
    if isinstance(caches, dict):
        cache = caches.get(entry_id)
        if isinstance(cache, AccessKeyIndexCache):
            return cache
    return None


def classify_key_event(
    event_type: str,
    message: object,
    place_id: str,
    key_resolver: KeyResolver | None,
) -> tuple[bool, KeyMatch | None]:
    """Classify whether a backend event is a key-activated door opening."""
    if event_type in EXPLICIT_KEY_EVENT_TYPES:
        match = key_resolver(place_id, message) if key_resolver is not None else None
        return True, match
    if event_type == INFO_NOTIFICATION_EVENT_TYPE:
        match = key_resolver(place_id, message) if key_resolver is not None else None
        return match is not None, match
    return False, None


def _parse_digit_str(value: object) -> str | None:
    """Return a canonical non-negative integer string, rejecting bools/garbage."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value) if value >= 0 else None
    if isinstance(value, str):
        return value if value.isascii() and value.isdigit() else None
    return None


def _parse_event_id(value: object) -> str | None:
    """Return a non-empty event ID string from str/int (never bool)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and value:
        return value
    return None


def parse_place_event(raw: str) -> dict[str, Any] | None:
    """Parse FCM `data['u']` JSON matching `PushEventRaw` (`placeEvent`)."""
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(parsed, dict):
        return None
    event = parsed.get("event")
    if not isinstance(event, dict) or event.get("type") != "placeEvent":
        return None
    payload = event.get("payload")
    if not isinstance(payload, dict):
        return None

    event_type = payload.get("eventTypeName")
    event_id = _parse_event_id(payload.get("id"))
    place_id = _parse_digit_str(payload.get("placeId"))
    ts_str = _parse_digit_str(payload.get("timestamp"))
    source = payload.get("source")
    source_type = source.get("type") if isinstance(source, dict) else None
    source_id = _parse_digit_str(source.get("id")) if isinstance(source, dict) else None

    if (
        not isinstance(event_type, str)
        or not event_type
        or event_id is None
        or place_id is None
        or ts_str is None
        or not isinstance(source_type, str)
        or not source_type
        or source_id is None
    ):
        return None

    raw_message = payload.get("message")
    return {
        "id": event_id,
        "place_id": place_id,
        "event_type": event_type,
        "timestamp": int(ts_str),
        "source_type": source_type,
        "source_id": source_id,
        "message": raw_message if isinstance(raw_message, str) else "",
    }


def parse_history_events(
    payload: Any,
    key_resolver: KeyResolver | None = None,
) -> tuple[HistoryEvent, ...]:
    """Parse `/rest/v1/events/search` rows into sanitized HistoryEvent DTOs."""
    events: list[HistoryEvent] = []
    for item in (payload or {}).get("content") or []:
        place_id = str(item["placeId"])
        event_type = str(item["eventTypeName"])
        raw_source = item.get("source")
        source = raw_source if isinstance(raw_source, dict) else {}
        source_type = "" if source.get("type") is None else str(source.get("type"))
        source_id = "" if source.get("id") is None else str(source.get("id"))

        match: KeyMatch | None = None
        if key_resolver is not None and event_type in KEY_RESOLVABLE_EVENT_TYPES:
            match = key_resolver(place_id, item.get("message"))

        events.append(
            HistoryEvent(
                id=str(item["id"]),
                place_id=place_id,
                event_type=event_type,
                timestamp=int(item["timestamp"]),
                source_type=source_type,
                source_id=source_id,
                key_name=match.key_name if match is not None else None,
                key_service_id=match.key_service_id if match is not None else None,
            )
        )
    return tuple(events)
