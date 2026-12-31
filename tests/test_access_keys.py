"""Tests for access-key door opening events and safe key-name resolution (#167)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aiohttp import ClientError, ClientResponse, StreamReader
from aiohttp.base_protocol import BaseProtocol
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.components.event import EventExtraStoredData
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_track_state_change_event

from custom_components.elektronny_gorod._logging import REDACTED, redact
from custom_components.elektronny_gorod.access_keys import (
    AccessKeyIndexCache,
    KeyMatch,
    PlaceKeyIndex,
    async_query_access_keys,
    classify_key_event,
    get_key_cache,
    parse_history_events,
    parse_place_event,
    register_key_cache,
    resolve_key_identity,
    unregister_key_cache,
)
from custom_components.elektronny_gorod.api import (
    ElektronnyGorodAPI,
    HistoryEvent,
    HistoryPage,
)
from custom_components.elektronny_gorod.const import (
    BASE_API_URL,
    CONF_ACCESS_TOKEN,
    CONF_OPERATOR_ID,
    CONF_REFRESH_TOKEN,
    CONF_USER_AGENT,
    DOMAIN,
    EVENT_KEY_ACTIVATED,
    LOGGER,
    doorbell_signal,
)
from custom_components.elektronny_gorod.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.elektronny_gorod.event import (
    ElektronnyGorodAccessHistoryEvent,
    ElektronnyGorodPlaceHistoryEvent,
)
from custom_components.elektronny_gorod.fcm import DoorbellFcmListener
from custom_components.elektronny_gorod import history, history_ws
from custom_components.elektronny_gorod.http import HTTP
from custom_components.elektronny_gorod.user_agent import UserAgent


def _mock_response(payload: object) -> MagicMock:
    response = MagicMock(spec=ClientResponse)
    response.json = AsyncMock(return_value=payload)
    return response


def _raw_key(
    key_id: int | None,
    *,
    code: str | None = None,
    name: str | None = None,
    place_id: int = 1001,
) -> dict:
    return {
        "id": key_id,
        "placeId": place_id,
        "accessKey": {
            "accessKeyCode": code,
            "name": name,
        },
    }


# --- 1. Endpoint query -------------------------------------------------------


@pytest.mark.asyncio
async def test_query_access_keys_accepts_bare_list_and_data_wrapper() -> None:
    """Endpoint returns a bare JSON list and also unwraps `data` defensively."""
    http = SimpleNamespace(
        get=AsyncMock(
            side_effect=[
                _mock_response([_raw_key(10, code="5034 0C4B", name="Мама"), "bad"]),
                _mock_response({"data": [_raw_key(11, code="AAAA 1111", name="Папа")]}),
                _mock_response([]),
                _mock_response({"data": "unexpected"}),
                "not-a-client-response",
            ]
        )
    )

    bare = await async_query_access_keys(http, "1001")
    wrapped = await async_query_access_keys(http, "1002&extra=2")
    empty = await async_query_access_keys(http, "1003")
    bad_shape = await async_query_access_keys(http, "1004")
    bad_resp = await async_query_access_keys(http, "1005")

    http.get.assert_any_await(
        "/api/mh-access-key/mobile/v1/rest/v1/access-keys?placeId=1001"
    )
    http.get.assert_any_await(
        "/api/mh-access-key/mobile/v1/rest/v1/access-keys?placeId=1002%26extra%3D2"
    )
    assert bare == [_raw_key(10, code="5034 0C4B", name="Мама")]
    assert wrapped == [_raw_key(11, code="AAAA 1111", name="Папа")]
    assert empty == []
    assert bad_shape is None
    assert bad_resp is None


@pytest.mark.asyncio
async def test_query_access_keys_releases_response_on_json_parse_error() -> None:
    """ClientResponse is released in finally even when response.json() fails."""
    bad_json_resp = MagicMock(spec=ClientResponse)
    bad_json_resp.json = AsyncMock(side_effect=ValueError("bad json"))
    http = SimpleNamespace(get=AsyncMock(return_value=bad_json_resp))

    assert await async_query_access_keys(http, "1001") is None
    bad_json_resp.release.assert_called_once_with()


@pytest.mark.parametrize(
    "exc",
    [
        ClientError("SECRET-BODY-TOKEN"),
        TimeoutError("SECRET-TIMEOUT-URL"),
        OSError("SECRET-OS-ERR"),
        ValueError("SECRET-JSON-BODY"),
        TypeError("SECRET-TYPE-ERR"),
    ],
)
@pytest.mark.asyncio
async def test_query_access_keys_returns_none_and_redacts_errors(
    exc: Exception,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Transport/parse failures return None and log only exception class."""
    http = SimpleNamespace(get=AsyncMock(side_effect=exc))
    caplog.set_level(logging.DEBUG, logger=LOGGER.name)

    result = await async_query_access_keys(http, "1001")

    assert result is None
    assert type(exc).__name__ in caplog.text
    assert "SECRET-" not in caplog.text


# --- 2. Safe key index (S-21) ------------------------------------------------


def test_place_key_index_matches_code_and_name_without_leaking_code() -> None:
    """S-21: accessKeyCode matches in memory, never enters key_name or repr."""
    index = PlaceKeyIndex.from_raw_keys(
        [
            _raw_key(101, code="5034 0C4B", name="Мама"),
            _raw_key(102, code="9988 7766", name="   "),
            _raw_key(103, code="1122 3344", name=None),
            _raw_key(104, code="ABCD 1234", name="abcd1234"),
        ]
    )

    assert repr(index) == f"PlaceKeyIndex(entries={len(index)})"
    assert "5034" not in repr(index)
    assert "0C4B" not in repr(index)
    assert "9988" not in repr(index)
    assert "Мама" not in repr(index)

    # Named key matches by spaced code, compact code, hyphenated code, and name
    assert resolve_key_identity("Дверь открыта ключом 50340C4B", index) == KeyMatch(
        key_service_id="101", key_name="Мама"
    )
    assert resolve_key_identity("Дверь открыта ключом 5034 0c4b", index) == KeyMatch(
        key_service_id="101", key_name="Мама"
    )
    assert resolve_key_identity("Дверь открыта ключом 5034-0C4B", index) == KeyMatch(
        key_service_id="101", key_name="Мама"
    )
    assert resolve_key_identity("Открыта дверь ключом «Мама»", index) == KeyMatch(
        key_service_id="101", key_name="Мама"
    )

    # Unnamed keys (including when operator mirrors accessKeyCode into name)
    # MUST resolve to key_name=None, NEVER accessKeyCode
    unnamed_ws = resolve_key_identity("Вход по ключу 99887766", index)
    assert unnamed_ws == KeyMatch(key_service_id="102", key_name=None)
    unnamed_none = resolve_key_identity("Вход по ключу 1122 3344", index)
    assert unnamed_none == KeyMatch(key_service_id="103", key_name=None)
    code_as_name = resolve_key_identity("Вход по ключу ABCD 1234", index)
    assert code_as_name == KeyMatch(key_service_id="104", key_name=None)


def test_place_key_index_boundaries_min_length_and_longest_first() -> None:
    """Short labels are ignored, word boundaries hold, longer labels win."""
    index = PlaceKeyIndex.from_raw_keys(
        [
            _raw_key(1, code="AB", name="Я"),
            _raw_key(2, code="12", name="a_b"),
            _raw_key(3, code="5034", name="Дом"),
            _raw_key(4, code="5034 0C4B", name="Ключ Мамы"),
            _raw_key(5, code="AAAA BBBB", name="Мамы"),
            _raw_key(6, code="CCDD EEFF", name="Мама (дом)+1"),
        ]
    )

    # Short 1-2 char labels cannot false-match
    assert index.match("Я зашёл AB 12 a_b") is None
    # Word boundary prevents "Дом" from matching "Домофон"
    assert index.match("Домофон открыт") is None
    assert index.match("Открыто ключом «Дом»") == KeyMatch("3", "Дом")
    # Longest label beats shorter substring / prefix
    assert index.match("Открыто ключом «Ключ Мамы»") == KeyMatch("4", "Ключ Мамы")
    assert index.match("Открыто ключом 50340C4B") == KeyMatch("4", "Ключ Мамы")
    # Regex metacharacters are safely escaped
    assert index.match("Ключ Мама (дом)+1 сработал") == KeyMatch("6", "Мама (дом)+1")
    assert index.match(None) is None
    assert index.match("") is None


@pytest.mark.asyncio
async def test_access_key_cache_keeps_previous_on_error_and_replaces_on_empty(
    hass: HomeAssistant,
) -> None:
    """Per-place refresh retains old data on failure and clears on explicit []."""
    cache = AccessKeyIndexCache()
    places = [{"place": {"id": "1001"}}, {"place": {"id": "1002"}}]

    http = SimpleNamespace(
        get=AsyncMock(
            side_effect=[
                _mock_response([_raw_key(10, code="5034 0C4B", name="Мама")]),
                _mock_response([_raw_key(20, code="1111 2222", name="Дача")]),
            ]
        )
    )
    await cache.async_refresh(http, places)
    assert cache.resolve("1001", "50340C4B") == KeyMatch("10", "Мама")
    assert cache.resolve("1002", "11112222") == KeyMatch("20", "Дача")

    # Place 1001 errors -> retained; place 1002 returns [] -> cleared
    http.get = AsyncMock(
        side_effect=[
            ClientError("temporary"),
            _mock_response([]),
        ]
    )
    await cache.async_refresh(http, places)
    assert cache.resolve("1001", "50340C4B") == KeyMatch("10", "Мама")
    assert cache.resolve("1002", "11112222") is None

    # Registry helpers isolate per entry (unregistering entry-1 keeps entry-2)
    other_cache = AccessKeyIndexCache()
    register_key_cache(hass, "entry-1", cache)
    register_key_cache(hass, "entry-2", other_cache)
    assert get_key_cache(hass, "entry-1") is cache
    assert get_key_cache(hass, "entry-2") is other_cache
    unregister_key_cache(hass, "entry-1")
    assert get_key_cache(hass, "entry-1") is None
    assert get_key_cache(hass, "entry-2") is other_cache
    unregister_key_cache(hass, "entry-2")
    assert get_key_cache(hass, "entry-2") is None


# --- 3. Event classification & parsing ---------------------------------------


@pytest.mark.parametrize(
    "event_type",
    [
        "openDoorNotification",
        "belatedOpenDoorNotification",
        "accessKeyActivated",
    ],
)
def test_classify_explicit_key_events_even_without_match(event_type: str) -> None:
    """Explicit backend key types always classify as key events."""
    index = PlaceKeyIndex.from_raw_keys([_raw_key(10, code="5034 0C4B", name="Мама")])
    is_key, match = classify_key_event(event_type, "Дверь открыта", "1001", lambda _p, m: index.match(m))
    assert is_key is True
    assert match is None

    is_key2, match2 = classify_key_event(
        event_type, "Ключ 50340C4B", "1001", lambda _p, m: index.match(m)
    )
    assert is_key2 is True
    assert match2 == KeyMatch("10", "Мама")


def test_classify_info_notification_and_reject_unrelated_types() -> None:
    """infoNotification matches only on key hit; unrelated types never match."""
    index = PlaceKeyIndex.from_raw_keys([_raw_key(10, code="5034 0C4B", name="Мама")])
    resolver = lambda _p, m: index.match(m)

    assert classify_key_event("infoNotification", "Ключом Мама открыта дверь", "1001", resolver) == (
        True,
        KeyMatch("10", "Мама"),
    )
    assert classify_key_event("infoNotification", "Баланс пополнен", "1001", resolver) == (
        False,
        None,
    )
    for unrelated in (
        "billingNotification",
        "guestAdded",
        "emergencyNotification",
        "accessControlCallAccepted",
    ):
        assert classify_key_event(unrelated, "Ключ Мама 50340C4B", "1001", resolver) == (
            False,
            None,
        )


def test_parse_place_event_valid_and_invalid_shapes() -> None:
    """PushEventRaw parser validates field types and rejects bools/malformed JSON."""
    valid_json = json.dumps(
        {
            "event": {
                "type": "placeEvent",
                "payload": {
                    "id": "evt-uuid-1",
                    "placeId": 1001,
                    "eventTypeName": "openDoorNotification",
                    "timestamp": "1770000123",
                    "source": {"type": "accessControl", "id": 2001},
                    "message": "Открыто ключом Мама",
                },
            }
        }
    )
    assert parse_place_event(valid_json) == {
        "id": "evt-uuid-1",
        "place_id": "1001",
        "event_type": "openDoorNotification",
        "timestamp": 1770000123,
        "source_type": "accessControl",
        "source_id": "2001",
        "message": "Открыто ключом Мама",
    }

    # Non-string message normalizes to ""
    no_msg = json.dumps(
        {
            "event": {
                "type": "placeEvent",
                "payload": {
                    "id": 999,
                    "placeId": "1001",
                    "eventTypeName": "accessKeyActivated",
                    "timestamp": 1770000124,
                    "source": {"type": "place", "id": "1001"},
                    "message": None,
                },
            }
        }
    )
    assert parse_place_event(no_msg)["message"] == ""
    assert parse_place_event(no_msg)["id"] == "999"


# --- 4. Sanitized HistoryEvent & api.query_events ----------------------------


@pytest.mark.asyncio
async def test_query_events_resolves_key_and_discards_message(hass: HomeAssistant) -> None:
    """api.query_events resolves key identity and discards raw message."""
    payload = {
        "content": [
            {
                "id": "evt-key-1",
                "placeId": 1001,
                "eventTypeName": "openDoorNotification",
                "timestamp": "1770000500",
                "message": "Дверь открыта ключом 50340C4B",
                "source": {"type": "accessControl", "id": 2001},
            },
            {
                "id": "evt-info-2",
                "placeId": 1001,
                "eventTypeName": "infoNotification",
                "timestamp": "1770000400",
                "message": "Сработал ключ 99887766",
                "source": {"type": "place", "id": 1001},
            },
            {
                "id": "evt-call-3",
                "placeId": 1001,
                "eventTypeName": "accessControlCallAccepted",
                "timestamp": "1770000300",
                "message": "Вызов с 50340C4B",
                "source": {"type": "accessControl", "id": 2001},
            },
        ],
        "number": 0,
        "last": True,
    }
    cache = AccessKeyIndexCache()
    cache._by_place["1001"] = PlaceKeyIndex.from_raw_keys(
        [
            _raw_key(10, code="5034 0C4B", name="Мама"),
            _raw_key(11, code="9988 7766", name=""),
        ]
    )
    api = ElektronnyGorodAPI(hass, UserAgent())
    api.http.post = AsyncMock(return_value=_mock_response(payload))

    page = await api.query_events([1001], page=0, key_resolver=cache)

    assert len(page.events) == 3
    for event in page.events:
        assert not hasattr(event, "message")
    assert page.events[0].key_name == "Мама"
    assert page.events[0].key_service_id == "10"
    assert page.events[1].key_name is None
    assert page.events[1].key_service_id == "11"
    # Non-key call event never runs key_resolver
    assert page.events[2].key_name is None
    assert page.events[2].key_service_id is None


def test_parse_history_events_handles_missing_source() -> None:
    """Missing/null source dict in backend row does not crash page parsing."""
    events = parse_history_events(
        {
            "content": [
                {
                    "id": "evt-1",
                    "placeId": 1001,
                    "eventTypeName": "openDoorNotification",
                    "timestamp": 1770000000,
                    "source": None,
                }
            ]
        }
    )
    assert events[0].source_type == ""
    assert events[0].source_id == ""


# --- 5. FCM realtime placeEvent ----------------------------------------------


@pytest.mark.asyncio
async def test_fcm_place_event_dispatches_sanitized_key_opening(
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """FCM data['u'] dispatches sanitized key_activated on entry history signal."""
    entry = MagicMock(entry_id="entry-1", title="Test", data={}, disabled_by=None)
    api = MagicMock()
    index = PlaceKeyIndex.from_raw_keys(
        [
            _raw_key(10, code="5034 0C4B", name="Мама"),
            _raw_key(11, code="9988 7766", name=""),
        ]
    )
    listener = DoorbellFcmListener(
        hass, entry, api, key_resolver=lambda _p, m: index.match(m)
    )
    received: list[dict] = []
    unsub = async_dispatcher_connect(
        hass, history.history_signal("entry-1"), received.append
    )
    other_received: list[dict] = []
    unsub_other = async_dispatcher_connect(
        hass, history.history_signal("entry-2"), other_received.append
    )
    doorbell_received: list[dict] = []
    unsub_doorbell = async_dispatcher_connect(
        hass, doorbell_signal("entry-1"), doorbell_received.append
    )

    caplog.set_level(logging.DEBUG, logger=LOGGER.name)
    try:
        # 1. Explicit key event with named key
        listener._on_notification(
            {
                "data": {
                    "u": json.dumps(
                        {
                            "event": {
                                "type": "placeEvent",
                                "payload": {
                                    "id": "fcm-evt-1",
                                    "placeId": 1001,
                                    "eventTypeName": "openDoorNotification",
                                    "timestamp": 1770000100,
                                    "source": {"type": "accessControl", "id": 2001},
                                    "message": "Открытие ключом 50340C4B",
                                },
                            }
                        }
                    )
                }
            },
            "pid-1",
        )
        # 2. infoNotification with unnamed key (S-21: no code in key_name!)
        listener._on_notification(
            {
                "data": {
                    "u": json.dumps(
                        {
                            "event": {
                                "type": "placeEvent",
                                "payload": {
                                    "id": "fcm-evt-2",
                                    "placeId": 1001,
                                    "eventTypeName": "infoNotification",
                                    "timestamp": 1770000200,
                                    "source": {"type": "place", "id": 1001},
                                    "message": "Ключ 99887766 открыл дверь",
                                },
                            }
                        }
                    )
                }
            },
            "pid-2",
        )
        # 3. Unrelated placeEvent with sensitive text -> ignored, not logged!
        listener._on_notification(
            {
                "data": {
                    "u": json.dumps(
                        {
                            "event": {
                                "type": "placeEvent",
                                "payload": {
                                    "id": "fcm-evt-3",
                                    "placeId": 1001,
                                    "eventTypeName": "billingNotification",
                                    "timestamp": 1770000300,
                                    "source": {"type": "place", "id": 1001},
                                    "message": "SENSITIVE-MESSAGE-SECRET",
                                },
                            }
                        }
                    )
                }
            },
            "pid-3",
        )
        # 4. Malformed u payload with PushType -> does NOT fall through!
        listener._on_notification(
            {
                "data": {
                    "u": "{bad-json-SECRET-RAW",
                    "PushType": "CALL_INCOMING",
                }
            },
            "pid-4",
        )
        await hass.async_block_till_done()
    finally:
        unsub()
        unsub_other()
        unsub_doorbell()

    assert other_received == []
    assert doorbell_received == []
    assert received == [
        {
            "event_type": EVENT_KEY_ACTIVATED,
            "event_id": "fcm-evt-1",
            "occurred_at": 1770000100,
            "place_id": "1001",
            "source_type": "accessControl",
            "source_id": "2001",
            "key_name": "Мама",
            "key_service_id": "10",
        },
        {
            "event_type": EVENT_KEY_ACTIVATED,
            "event_id": "fcm-evt-2",
            "occurred_at": 1770000200,
            "place_id": "1001",
            "source_type": "place",
            "source_id": "1001",
            "key_service_id": "11",
        },
    ]
    serialized = json.dumps(received, ensure_ascii=False)
    assert "message" not in serialized
    assert "50340C4B" not in serialized
    assert "99887766" not in serialized
    assert "50340C4B" not in caplog.text
    assert "99887766" not in caplog.text
    assert "Открытие ключом" not in caplog.text
    assert "SENSITIVE-MESSAGE-SECRET" not in caplog.text
    assert "SECRET-RAW" not in caplog.text
    assert "billingNotification" in caplog.text


# --- 6. History polling & manager refresh cadence ----------------------------


@pytest.mark.asyncio
async def test_history_poller_emits_key_activated_and_info_fallback() -> None:
    """Poller emits explicit key events and matched infoNotification events."""
    old = HistoryEvent(
        id="evt-old",
        place_id="1001",
        event_type="openDoorNotification",
        timestamp=1770000000,
        source_type="accessControl",
        source_id="2001",
    )
    explicit = HistoryEvent(
        id="evt-explicit",
        place_id="1001",
        event_type="belatedOpenDoorNotification",
        timestamp=1770000100,
        source_type="accessControl",
        source_id="2001",
        key_name="Мама",
        key_service_id="10",
    )
    info_matched = HistoryEvent(
        id="evt-info-ok",
        place_id="1001",
        event_type="infoNotification",
        timestamp=1770000200,
        source_type="accessControl",
        source_id="2001",
        key_service_id="11",
    )
    info_unmatched = HistoryEvent(
        id="evt-info-skip",
        place_id="1001",
        event_type="infoNotification",
        timestamp=1770000300,
        source_type="accessControl",
        source_id="2001",
    )
    api = SimpleNamespace(
        query_events=AsyncMock(
            side_effect=[
                HistoryPage(events=(old,), number=0, last=True),
                HistoryPage(
                    events=(info_unmatched, info_matched, explicit, old),
                    number=0,
                    last=True,
                ),
            ]
        )
    )
    coordinator = SimpleNamespace(
        api=api,
        data={"places": [{"place": {"id": "1001"}}], "cameras": []},
    )
    emitted: list[dict] = []
    poller = history.HistoryPoller(
        coordinator,
        history.HistoryWatermark(),
        emitted.append,
    )

    assert await poller.async_poll() is True
    assert emitted == []
    assert await poller.async_poll() is True
    assert emitted == [
        {
            "event_type": EVENT_KEY_ACTIVATED,
            "event_id": "evt-explicit",
            "occurred_at": 1770000100,
            "place_id": "1001",
            "source_type": "accessControl",
            "source_id": "2001",
            "key_name": "Мама",
            "key_service_id": "10",
        },
        {
            "event_type": EVENT_KEY_ACTIVATED,
            "event_id": "evt-info-ok",
            "occurred_at": 1770000200,
            "place_id": "1001",
            "source_type": "accessControl",
            "source_id": "2001",
            "key_service_id": "11",
        },
    ]


@pytest.mark.asyncio
async def test_history_manager_warms_and_refreshes_key_cache_every_6th_poll(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Manager refreshes keys before first poll, then every 6th interval tick."""
    call_order: list[str] = []

    async def fake_get(_url: str) -> MagicMock:
        call_order.append("access_keys")
        return _mock_response([_raw_key(10, code="5034 0C4B", name="Мама")])

    async def fake_query_events(*_args, **_kwargs) -> HistoryPage:
        call_order.append("query_events")
        return HistoryPage(events=(), number=0, last=True)

    api = SimpleNamespace(
        http=SimpleNamespace(get=AsyncMock(side_effect=fake_get)),
        query_events=AsyncMock(side_effect=fake_query_events),
    )
    coordinator = SimpleNamespace(
        api=api,
        data={"places": [{"place": {"id": "1001"}}], "cameras": []},
    )
    store = SimpleNamespace(
        async_load=AsyncMock(return_value=None),
        async_save=AsyncMock(),
    )
    interval_cb = {}

    def fake_track(_hass, cb, _interval):
        interval_cb["cb"] = cb
        return MagicMock()

    monkeypatch.setattr(history, "Store", lambda *_a, **_k: store)
    monkeypatch.setattr(history, "async_track_time_interval", fake_track)

    manager = history.HistoryManager(hass, "entry-keys", coordinator)
    await manager.async_start()

    assert call_order == ["access_keys", "query_events"]
    assert get_key_cache(hass, "entry-keys") is manager._key_cache
    assert manager.resolve_access_key("1001", "50340C4B") == KeyMatch("10", "Мама")
    assert api.query_events.await_args.kwargs["key_resolver"] is manager._key_cache

    # Ticks 1..5 do NOT refresh access keys; tick 6 DOES
    now = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
    for _ in range(5):
        await interval_cb["cb"](now)
    assert api.http.get.await_count == 1

    await interval_cb["cb"](now)
    assert api.http.get.await_count == 2

    manager.async_stop()
    assert get_key_cache(hass, "entry-keys") is None


# --- 7. Event entities routing & dedup ---------------------------------------


def _build_coordinator_mock(locks: list[dict]) -> MagicMock:
    coord = MagicMock()
    coord.data = {
        "places": [
            {
                "place": {
                    "id": "1001",
                    "address": {"visibleAddress": "Test street 1"},
                }
            }
        ],
        "locks": locks,
    }
    return coord


def test_event_entities_route_key_activated_dedup_and_sole_intercom() -> None:
    """Place/access entities route key_activated, respect sole_intercom, and dedup."""
    locks = [
        {"place_id": "1001", "access_control_id": "2001", "entrance_id": "1", "name": "Подъезд 1"},
        {"place_id": "1001", "access_control_id": "2002", "entrance_id": "2", "name": "Калитка"},
    ]
    coord = _build_coordinator_mock(locks)
    place_ent = ElektronnyGorodPlaceHistoryEvent(
        coord, "A1", "S1", "1001", "sig", locks
    )
    ac_multi = ElektronnyGorodAccessHistoryEvent(
        coord, locks[0], "sig", sole_intercom=False
    )
    ac_sole = ElektronnyGorodAccessHistoryEvent(
        _build_coordinator_mock([locks[0]]), locks[0], "sig", sole_intercom=True
    )
    for ent in (place_ent, ac_multi, ac_sole):
        ent.async_write_ha_state = MagicMock()

    triggered: dict[str, list[tuple[str, dict]]] = {"place": [], "multi": [], "sole": []}
    place_ent._trigger_event = lambda t, a=None: triggered["place"].append((t, dict(a or {})))
    ac_multi._trigger_event = lambda t, a=None: triggered["multi"].append((t, dict(a or {})))
    ac_sole._trigger_event = lambda t, a=None: triggered["sole"].append((t, dict(a or {})))

    # 1. accessControl key event (e.g. from FCM), then duplicate from REST poll
    ac_payload = {
        "event_type": EVENT_KEY_ACTIVATED,
        "event_id": "evt-1",
        "occurred_at": 1770000100,
        "place_id": "1001",
        "source_type": "accessControl",
        "source_id": "2001",
        "key_name": "Мама",
        "key_service_id": "10",
        "message": "SECRET-MSG",
        "accessKeyCode": "5034 0C4B",
    }
    for ent in (place_ent, ac_multi, ac_sole):
        ent._handle_history(ac_payload)
        ent._handle_history(ac_payload)  # duplicate!

    assert triggered["place"] == [
        (
            EVENT_KEY_ACTIVATED,
            {
                "event_id": "evt-1",
                "occurred_at": 1770000100,
                "key_name": "Мама",
                "key_service_id": "10",
                "place_id": "1001",
                "source_id": "2001",
                "source_name": "Подъезд 1",
            },
        )
    ]
    assert triggered["multi"] == [
        (
            EVENT_KEY_ACTIVATED,
            {
                "event_id": "evt-1",
                "occurred_at": 1770000100,
                "key_name": "Мама",
                "key_service_id": "10",
            },
        )
    ]
    assert triggered["sole"] == triggered["multi"]

    # 2. Non-accessControl key event: place accepts (no source_id/source_name),
    # sole intercom accepts, multi intercom rejects!
    place_payload = {
        "event_type": EVENT_KEY_ACTIVATED,
        "event_id": "evt-2",
        "occurred_at": 1770000200,
        "place_id": "1001",
        "source_type": "place",
        "source_id": "1001",
        "key_name": "Папа",
        "key_service_id": "11",
    }
    for ent in (place_ent, ac_multi, ac_sole):
        ent._handle_history(place_payload)

    assert triggered["place"][-1] == (
        EVENT_KEY_ACTIVATED,
        {
            "event_id": "evt-2",
            "occurred_at": 1770000200,
            "key_name": "Папа",
            "key_service_id": "11",
            "place_id": "1001",
        },
    )
    assert len(triggered["multi"]) == 1  # rejected!
    assert len(triggered["sole"]) == 2  # accepted!

    # 3. Bounded dedup eviction (> 128) keeps memory bounded
    for idx in range(140):
        ac_sole._record_event_id(f"bulk-{idx}")
    assert len(ac_sole._recent_event_ids) <= 128


# --- 8. History WebSocket ----------------------------------------------------


def _ws_connection() -> MagicMock:
    conn = MagicMock()
    conn.user = MagicMock(is_admin=True)
    return conn


@pytest.mark.asyncio
async def test_history_ws_serves_key_events_with_cache_and_sole_intercom(
    hass: HomeAssistant,
) -> None:
    """WS returns key_activated rows, uses warm key cache, respects sole_intercom."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Test account",
        data={"account_id": "A1", "subscriber_id": "S1"},
    )
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "event",
        DOMAIN,
        "elektronny_gorod_event_history_place_A1_S1_1001",
        suggested_object_id="account_a1_place_1001_event_history",
        config_entry=entry,
    )
    registry.async_get_or_create(
        "event",
        DOMAIN,
        "elektronny_gorod_event_history_access_1001_2001",
        suggested_object_id="sole_intercom_history",
        config_entry=entry,
    )
    registry.async_get_or_create(
        "event",
        DOMAIN,
        "elektronny_gorod_event_history_access_1002_3001",
        suggested_object_id="multi_intercom_history",
        config_entry=entry,
    )

    page = HistoryPage(
        events=(
            HistoryEvent(
                id="evt-ac-key",
                place_id="1001",
                event_type="openDoorNotification",
                timestamp=1770000300,
                source_type="accessControl",
                source_id="2001",
                key_name="Мама",
                key_service_id="10",
            ),
            HistoryEvent(
                id="evt-place-key",
                place_id="1001",
                event_type="infoNotification",
                timestamp=1770000200,
                source_type="place",
                source_id="1001",
                key_service_id="11",
            ),
            HistoryEvent(
                id="evt-multi-place-key",
                place_id="1002",
                event_type="accessKeyActivated",
                timestamp=1770000100,
                source_type="place",
                source_id="1002",
                key_name="Гость",
                key_service_id="12",
            ),
        ),
        number=0,
        last=True,
    )
    coordinator = SimpleNamespace(
        api=SimpleNamespace(query_events=AsyncMock(return_value=page)),
        data={
            "places": [
                {"place": {"id": "1001", "address": {"visibleAddress": "Дом 1"}}},
                {"place": {"id": "1002", "address": {"visibleAddress": "Дом 2"}}},
            ],
            "locks": [
                {"place_id": "", "access_control_id": "9999", "entrance_id": "0", "name": "Invalid"},
                {"place_id": "1001", "access_control_id": "2001", "entrance_id": "1", "name": "Подъезд 1"},
                {"place_id": "1002", "access_control_id": "3001", "entrance_id": "1", "name": "Подъезд 2"},
                {"place_id": "1002", "access_control_id": "3002", "entrance_id": "2", "name": "Калитка 2"},
            ],
        },
    )
    entry.runtime_data = coordinator
    entry.mock_state(hass, ConfigEntryState.LOADED)

    cache = AccessKeyIndexCache()
    cache._by_place["1001"] = PlaceKeyIndex.from_raw_keys(
        [_raw_key(10, code="5034 0C4B", name="Мама")]
    )
    register_key_cache(hass, entry.entry_id, cache)

    # 1. Place aggregate entity gets both ac and place-scoped key events, passing key_resolver
    conn_place = _ws_connection()
    await history_ws.async_handle_history(
        hass,
        conn_place,
        {"id": 1, "entity_id": "event.account_a1_place_1001_event_history", "page": 0},
    )
    coordinator.api.query_events.assert_awaited_with(
        [1001], page=0, key_resolver=cache
    )
    assert conn_place.send_result.call_args.args[1]["events"] == [
        {
            "event_id": "evt-ac-key",
            "event_type": EVENT_KEY_ACTIVATED,
            "occurred_at": 1770000300,
            "key_name": "Мама",
            "key_service_id": "10",
            "place_id": "1001",
            "source_id": "2001",
            "source_name": "Подъезд 1",
        },
        {
            "event_id": "evt-place-key",
            "event_type": EVENT_KEY_ACTIVATED,
            "occurred_at": 1770000200,
            "key_service_id": "11",
            "place_id": "1001",
        },
    ]

    # 2. Sole-intercom entity (place 1001) accepts both ac and place-scoped key events
    conn_sole = _ws_connection()
    await history_ws.async_handle_history(
        hass,
        conn_sole,
        {"id": 2, "entity_id": "event.sole_intercom_history", "page": 0},
    )
    assert conn_sole.send_result.call_args.args[1]["events"] == [
        {
            "event_id": "evt-ac-key",
            "event_type": EVENT_KEY_ACTIVATED,
            "occurred_at": 1770000300,
            "key_name": "Мама",
            "key_service_id": "10",
        },
        {
            "event_id": "evt-place-key",
            "event_type": EVENT_KEY_ACTIVATED,
            "occurred_at": 1770000200,
            "key_service_id": "11",
        },
    ]

    # 3. Multi-intercom entity (place 1002) rejects place-scoped key event
    conn_multi = _ws_connection()
    await history_ws.async_handle_history(
        hass,
        conn_multi,
        {"id": 3, "entity_id": "event.multi_intercom_history", "page": 0},
    )
    assert conn_multi.send_result.call_args.args[1]["events"] == []

    # 4. Unknown entity unique_id on the loaded entry returns not_found
    registry.async_get_or_create(
        "event",
        DOMAIN,
        "elektronny_gorod_event_unknown_uid",
        suggested_object_id="unknown_history",
        config_entry=entry,
    )
    conn_unknown = _ws_connection()
    await history_ws.async_handle_history(
        hass,
        conn_unknown,
        {"id": 4, "entity_id": "event.unknown_history", "page": 0},
    )
    assert conn_unknown.send_error.call_args.args[1] == "history_entity_not_found"

    unregister_key_cache(hass, entry.entry_id)


@pytest.mark.asyncio
async def test_setup_entry_wires_fcm_key_resolver_to_history_manager(
    hass: HomeAssistant,
) -> None:
    """__init__.async_setup_entry passes history_manager.resolve_access_key to FCM."""
    ua = UserAgent()
    ua.operator_id = "1"
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        unique_id="test_wire_keys",
        title="Test",
        data={
            CONF_ACCESS_TOKEN: "T1",
            CONF_REFRESH_TOKEN: "R1",
            CONF_OPERATOR_ID: "1",
            CONF_USER_AGENT: json.dumps(ua.json()),
            "account_id": "A1",
            "subscriber_id": "S1",
            "use_go2rtc": False,
            "go2rtc_base_url": "http://127.0.0.1:1984",
            "go2rtc_rtsp_host": "127.0.0.1",
        },
    )
    entry.add_to_hass(hass)

    with (
        patch("custom_components.elektronny_gorod.coordinator.ElektronnyGorodAPI") as api_cls,
        patch("custom_components.elektronny_gorod.DoorbellFcmListener") as fcm_cls,
    ):
        inst = api_cls.return_value
        inst.http = AsyncMock()
        inst.http.user_agent = AsyncMock()
        inst.query_places = AsyncMock(
            return_value=[
                {
                    "subscriber": {"id": "S1", "accountId": "A1", "name": "Test"},
                    "place": {"id": "1001", "address": {"house": "1"}},
                }
            ]
        )
        inst.query_balance = AsyncMock(return_value={})
        inst.query_access_controls = AsyncMock(return_value=[])
        inst.query_cameras = AsyncMock(return_value=[])
        inst.query_sections = AsyncMock(return_value=[])
        inst.query_public_cameras = AsyncMock(return_value=[])
        inst.query_screens_settings = AsyncMock(return_value={"screens": []})
        inst.query_dnd_settings = AsyncMock(return_value=[])
        inst.query_events = AsyncMock(
            return_value=HistoryPage(events=(), number=0, last=True)
        )
        inst.query_camera_events = AsyncMock(return_value=())

        fcm_inst = fcm_cls.return_value
        fcm_inst.fcm_token = None
        fcm_inst.async_start = AsyncMock()
        fcm_inst.async_stop = AsyncMock(return_value=True)

        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        assert fcm_cls.call_count >= 1
        resolver = fcm_cls.call_args.kwargs.get("key_resolver")
        assert callable(resolver)
        assert await hass.config_entries.async_unload(entry.entry_id)


def test_place_key_index_malformed_rows_duplicates_and_empty_index() -> None:
    """Malformed rows are skipped, duplicate labels keep best entry, empty is falsy."""
    empty = PlaceKeyIndex()
    assert not empty
    assert len(empty) == 0
    assert resolve_key_identity("Ключ Мама", None) is None

    index = PlaceKeyIndex.from_raw_keys(
        [
            "not-a-dict",
            {"id": 1, "accessKey": "not-a-dict"},
            _raw_key(2, code="", name=""),
            _raw_key(3, code="5034 0C4B", name="Мама"),
            _raw_key(4, code="5034 0C4B", name="Мама"),
        ]
    )
    assert bool(index) is True
    assert index.match("Открыто ключом Мама") == KeyMatch("3", "Мама")


@pytest.mark.asyncio
async def test_access_key_cache_filters_invalid_places_and_evicts_stale(
    hass: HomeAssistant,
) -> None:
    """Cache skips invalid/duplicate place entries, evicts removed places, handles cold unregister."""
    unregister_key_cache(hass, "never-registered")
    cache = AccessKeyIndexCache()
    http = SimpleNamespace(get=AsyncMock(return_value=_mock_response([])))

    await cache.async_refresh(http, ["bad", {"place": {"id": None}}, {"place": {"id": True}}])
    http.get.assert_not_awaited()

    http.get = AsyncMock(
        side_effect=[
            _mock_response([_raw_key(10, code="5034 0C4B", name="Мама")]),
            _mock_response([_raw_key(20, code="1111 2222", name="Дача")]),
        ]
    )
    await cache.async_refresh(
        http,
        [
            {"place": {"id": "1001"}},
            {"place": {"id": "1001"}},
            {"place": {"id": "1002"}},
        ],
    )
    assert http.get.await_count == 2
    assert cache.resolve("1002", "11112222") == KeyMatch("20", "Дача")

    # Place 1002 removed from places list -> evicted from cache
    http.get = AsyncMock(
        return_value=_mock_response([_raw_key(10, code="5034 0C4B", name="Мама")])
    )
    await cache.async_refresh(http, [{"place": {"id": "1001"}}])
    assert cache.resolve("1002", "11112222") is None


@pytest.mark.parametrize(
    "raw",
    [
        "not-json",
        "[]",
        json.dumps({"event": {"type": "other", "payload": {}}}),
        json.dumps(
            {
                "event": {
                    "type": "placeEvent",
                    "payload": {
                        "id": True,
                        "placeId": 1001,
                        "eventTypeName": "openDoorNotification",
                        "timestamp": 1700000000,
                        "source": {"type": "accessControl", "id": 10},
                    },
                }
            }
        ),
        json.dumps(
            {
                "event": {
                    "type": "placeEvent",
                    "payload": {
                        "id": "e1",
                        "placeId": True,
                        "eventTypeName": "openDoorNotification",
                        "timestamp": 1700000000,
                        "source": {"type": "accessControl", "id": 10},
                    },
                }
            }
        ),
        json.dumps(
            {
                "event": {
                    "type": "placeEvent",
                    "payload": {
                        "id": "e1",
                        "placeId": "abc",
                        "eventTypeName": "openDoorNotification",
                        "timestamp": 1700000000,
                        "source": {"type": "accessControl", "id": 10},
                    },
                }
            }
        ),
        json.dumps(
            {
                "event": {
                    "type": "placeEvent",
                    "payload": {
                        "id": "e1",
                        "placeId": -5,
                        "eventTypeName": "openDoorNotification",
                        "timestamp": 1700000000,
                        "source": {"type": "accessControl", "id": 10},
                    },
                }
            }
        ),
        json.dumps(
            {
                "event": {
                    "type": "placeEvent",
                    "payload": {
                        "id": "e1",
                        "placeId": 1001,
                        "eventTypeName": "openDoorNotification",
                        "timestamp": False,
                        "source": {"type": "accessControl", "id": 10},
                    },
                }
            }
        ),
        json.dumps(
            {
                "event": {
                    "type": "placeEvent",
                    "payload": {
                        "id": "e1",
                        "placeId": 1001,
                        "eventTypeName": "openDoorNotification",
                        "timestamp": 12.5,
                        "source": {"type": "accessControl", "id": 10},
                    },
                }
            }
        ),
        json.dumps(
            {
                "event": {
                    "type": "placeEvent",
                    "payload": {
                        "id": "e1",
                        "placeId": 1001,
                        "eventTypeName": "openDoorNotification",
                        "timestamp": 1700000000,
                        "source": {"type": "accessControl", "id": True},
                    },
                }
            }
        ),
    ],
)
def test_parse_place_event_rejects_malformed_shapes(raw: str) -> None:
    """Malformed JSON, wrong envelopes, bools, floats and negatives are rejected."""
    assert parse_place_event(raw) is None


@pytest.mark.asyncio
async def test_history_manager_stop_before_and_during_start(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stopping before or mid-start aborts cleanly and schedules no timer."""
    store = SimpleNamespace(
        async_load=AsyncMock(return_value={"streams": "not-a-mapping"}),
        async_save=AsyncMock(),
    )
    track = MagicMock()
    monkeypatch.setattr(history, "Store", lambda *_a, **_k: store)
    monkeypatch.setattr(history, "async_track_time_interval", track)

    # 1) Stop before start + poll before start
    mgr1 = history.HistoryManager(hass, "entry-stop-pre", SimpleNamespace(data={}))
    assert await mgr1.async_poll() is False
    mgr1.async_stop()
    mgr1.async_stop()
    await mgr1.async_start()
    store.async_load.assert_not_awaited()
    track.assert_not_called()

    # 2) Stop while store.async_load is awaiting
    mgr2 = history.HistoryManager(hass, "entry-stop-load", SimpleNamespace(data={}))

    async def stop_during_load():
        mgr2.async_stop()
        return None

    store.async_load = AsyncMock(side_effect=stop_during_load)
    await mgr2.async_start()
    track.assert_not_called()
    assert get_key_cache(hass, "entry-stop-load") is None

    # 3) Stop during key-cache refresh and during first poll
    for stop_stage in ("keys", "poll"):
        coordinator = SimpleNamespace(
            api=SimpleNamespace(
                http=SimpleNamespace(get=AsyncMock(return_value=_mock_response([]))),
                query_events=AsyncMock(
                    return_value=HistoryPage(events=(), number=0, last=True)
                ),
            ),
            data={"places": [{"place": {"id": "1001"}}], "cameras": []},
        )
        mgr = history.HistoryManager(hass, f"entry-stop-{stop_stage}", coordinator)
        store.async_load = AsyncMock(return_value={"streams": "bad"})
        if stop_stage == "keys":
            async def _stop_on_keys(_http, _places):
                mgr.async_stop()
            mgr._key_cache.async_refresh = AsyncMock(side_effect=_stop_on_keys)
        else:
            async def _stop_on_poll(*_a, **_k):
                mgr.async_stop()
                return HistoryPage(events=(), number=0, last=True)
            coordinator.api.query_events = AsyncMock(side_effect=_stop_on_poll)
        await mgr.async_start()
        track.assert_not_called()


def test_access_entities_ignore_non_ac_calls_and_allow_missing_event_id() -> None:
    """Non-accessControl calls are ignored; payloads without event_id are not deduped away."""
    coordinator = SimpleNamespace(data={"places": []})
    lock_info = {
        "place_id": "1001",
        "access_control_id": "2001",
        "entrance_id": "10",
        "name": "Подъезд 1",
    }
    place_entity = ElektronnyGorodPlaceHistoryEvent(
        coordinator, "A1", "S1", "1001", "sig", [lock_info]
    )
    access_entity = ElektronnyGorodAccessHistoryEvent(
        coordinator, lock_info, "sig", sole_intercom=True
    )
    place_entity.async_write_ha_state = MagicMock()
    access_entity.async_write_ha_state = MagicMock()
    place_entity._trigger_event = MagicMock()
    access_entity._trigger_event = MagicMock()

    # Non-accessControl call event must be ignored by both
    bad_call = {
        "event_type": "call_accepted",
        "event_id": "c1",
        "occurred_at": 1700000000,
        "place_id": "1001",
        "source_type": "billingSystem",
        "source_id": "18",
    }
    place_entity._handle_history(bad_call)
    access_entity._handle_history(bad_call)

    # Unknown accessControl source_id ignored by both
    foreign_ac = {
        "event_type": EVENT_KEY_ACTIVATED,
        "event_id": "k1",
        "occurred_at": 1700000001,
        "place_id": "1001",
        "source_type": "accessControl",
        "source_id": "9999",
    }
    place_entity._handle_history(foreign_ac)
    access_entity._handle_history(foreign_ac)
    place_entity._trigger_event.assert_not_called()
    access_entity._trigger_event.assert_not_called()

    # Payload without event_id fires without crashing dedup
    no_id_key = {
        "event_type": EVENT_KEY_ACTIVATED,
        "occurred_at": 1700000002,
        "place_id": "1001",
        "source_type": "accessControl",
        "source_id": "2001",
        "key_name": "Мама",
    }
    place_entity._handle_history(no_id_key)
    access_entity._handle_history(no_id_key)
    assert place_entity._trigger_event.call_count == 1
    assert access_entity._trigger_event.call_count == 1


# --- 9. Real HA integration, unload quiescence, and S-21 sentinels -----------


def _wire_response(
    *,
    path: str,
    status: int = 200,
    payload: Any = None,
    content_type: str = "application/json",
) -> MagicMock:
    """Create an aiohttp-like response backed by a real StreamReader."""
    raw = (
        b""
        if payload is None
        else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    )
    stream = StreamReader(
        MagicMock(spec=BaseProtocol),
        limit=2**16,
        loop=asyncio.get_running_loop(),
    )
    stream.feed_data(raw)
    stream.feed_eof()

    response = MagicMock(spec=ClientResponse)
    response.url = f"https://{BASE_API_URL}{path}"
    response.method = "GET"
    response.status = status
    response.reason = "OK" if 200 <= status < 300 else "Error"
    response.ok = 200 <= status < 300
    response.headers = {"Content-Type": content_type, "Content-Length": str(len(raw))}
    response.content = stream

    async def _read() -> bytes:
        return await stream.read()

    async def _json(**_kwargs: Any) -> Any:
        data = await _read()
        return json.loads(data) if data else None

    response.read = AsyncMock(side_effect=_read)
    response.json = AsyncMock(side_effect=_json)
    return response


@pytest.mark.asyncio
async def test_integration_numeric_place_ids_sole_intercom_and_cross_producer_dedup(
    hass: HomeAssistant,
) -> None:
    """End-to-end HA test with int place.id: sole_intercom routing + FCM/REST dedup."""
    ua = UserAgent()
    ua.operator_id = "1"
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        unique_id="test_numeric_place_ids",
        title="Test Numeric",
        data={
            CONF_ACCESS_TOKEN: "T1",
            CONF_REFRESH_TOKEN: "R1",
            CONF_OPERATOR_ID: "1",
            CONF_USER_AGENT: json.dumps(ua.json()),
            "account_id": "A1",
            "subscriber_id": "S1",
            "use_go2rtc": False,
            "go2rtc_base_url": "http://127.0.0.1:1984",
            "go2rtc_rtsp_host": "127.0.0.1",
        },
    )
    entry.add_to_hass(hass)

    key_code_1001 = "5034 0C4B"
    key_code_1002 = "ABCD 9876"
    raw_msg_1001 = "Открытие двери ключом 50340C4B"
    raw_msg_1002 = "Открытие двери ключом ABCD9876"

    def _fake_http_get(url: str) -> MagicMock:
        if "placeId=1001" in url:
            return _mock_response([_raw_key(10, code=key_code_1001, name="Мама", place_id=1001)])
        if "placeId=1002" in url:
            return _mock_response([_raw_key(20, code=key_code_1002, name="Папа", place_id=1002)])
        return _mock_response([])

    baseline_payload: dict[str, Any] = {
        "content": [
            {
                "id": "baseline-1001",
                "placeId": 1001,
                "eventTypeName": "openDoorNotification",
                "timestamp": 1770000000,
                "message": raw_msg_1001,
                "source": {"type": "place", "id": 1001},
            },
            {
                "id": "baseline-1002",
                "placeId": 1002,
                "eventTypeName": "openDoorNotification",
                "timestamp": 1770000001,
                "message": raw_msg_1002,
                "source": {"type": "place", "id": 1002},
            },
        ],
        "number": 0,
        "last": True,
    }
    second_poll_payload: dict[str, Any] = {
        "content": [
            {
                "id": "evt-shared-1001",
                "placeId": 1001,
                "eventTypeName": "openDoorNotification",
                "timestamp": 1770000100,
                "message": raw_msg_1001,
                "source": {"type": "place", "id": 1001},
            },
            {
                "id": "evt-place-1002",
                "placeId": 1002,
                "eventTypeName": "openDoorNotification",
                "timestamp": 1770000150,
                "message": raw_msg_1002,
                "source": {"type": "place", "id": 1002},
            },
            *baseline_payload["content"],
        ],
        "number": 0,
        "last": True,
    }
    active_poll_payload = [baseline_payload]

    captured_managers: list[history.HistoryManager] = []
    real_manager_cls = history.HistoryManager

    def _capture_manager(*args: Any, **kwargs: Any) -> history.HistoryManager:
        mgr = real_manager_cls(*args, **kwargs)
        captured_managers.append(mgr)
        return mgr

    captured_fcm: list[DoorbellFcmListener] = []
    real_fcm_cls = DoorbellFcmListener

    def _capture_fcm(*args: Any, **kwargs: Any) -> DoorbellFcmListener:
        listener = real_fcm_cls(*args, **kwargs)
        listener.async_start = AsyncMock()
        listener.async_stop = AsyncMock(return_value=True)
        captured_fcm.append(listener)
        return listener

    def _fake_access_controls(place_id: Any) -> list[dict[str, Any]]:
        if int(place_id) == 1001:
            return [
                {
                    "id": 2001,
                    "name": "Подъезд 1",
                    "entrances": [{"id": 11, "name": "Подъезд 1", "allowOpen": True}],
                }
            ]
        return [
            {
                "id": 3001,
                "name": "Подъезд 2",
                "entrances": [{"id": 21, "name": "Подъезд 2", "allowOpen": True}],
            },
            {
                "id": 3002,
                "name": "Калитка 2",
                "entrances": [{"id": 22, "name": "Калитка 2", "allowOpen": True}],
            },
        ]

    real_api = ElektronnyGorodAPI(hass, ua)

    async def _fake_post(_url: str, _body: Any) -> MagicMock:
        return _mock_response(active_poll_payload[0])

    real_api.http.get = AsyncMock(side_effect=_fake_http_get)
    real_api.http.post = AsyncMock(side_effect=_fake_post)
    real_api.query_places = AsyncMock(
        return_value=[
            {
                "subscriber": {"id": "S1", "accountId": "A1", "name": "Test"},
                "place": {"id": 1001, "address": {"visibleAddress": "Дом 1"}},
            },
            {
                "subscriber": {"id": "S1", "accountId": "A1", "name": "Test"},
                "place": {"id": 1002, "address": {"visibleAddress": "Дом 2"}},
            },
        ]
    )
    real_api.query_balance = AsyncMock(return_value={})
    real_api.query_access_controls = AsyncMock(side_effect=_fake_access_controls)
    real_api.query_cameras = AsyncMock(return_value=[])
    real_api.query_sections = AsyncMock(return_value=[])
    real_api.query_public_cameras = AsyncMock(return_value=[])
    real_api.query_screens_settings = AsyncMock(return_value={"screens": []})
    real_api.query_dnd_settings = AsyncMock(return_value=[])
    real_api.query_camera_events = AsyncMock(return_value=())

    with (
        patch(
            "custom_components.elektronny_gorod.coordinator.ElektronnyGorodAPI",
            return_value=real_api,
        ),
        patch(
            "custom_components.elektronny_gorod.HistoryManager",
            side_effect=_capture_manager,
        ),
        patch(
            "custom_components.elektronny_gorod.DoorbellFcmListener",
            side_effect=_capture_fcm,
        ),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    registry = er.async_get(hass)
    place_1001 = registry.async_get_entity_id(
        "event", DOMAIN, "elektronny_gorod_event_history_place_A1_S1_1001"
    )
    place_1002 = registry.async_get_entity_id(
        "event", DOMAIN, "elektronny_gorod_event_history_place_A1_S1_1002"
    )
    ac_2001 = registry.async_get_entity_id(
        "event", DOMAIN, "elektronny_gorod_event_history_access_1001_2001"
    )
    ac_3001 = registry.async_get_entity_id(
        "event", DOMAIN, "elektronny_gorod_event_history_access_1002_3001"
    )
    ac_3002 = registry.async_get_entity_id(
        "event", DOMAIN, "elektronny_gorod_event_history_access_1002_3002"
    )
    assert all(
        entity_id is not None
        for entity_id in (place_1001, place_1002, ac_2001, ac_3001, ac_3002)
    )

    state_changes: dict[str, int] = {
        place_1001: 0,
        place_1002: 0,
        ac_2001: 0,
        ac_3001: 0,
        ac_3002: 0,
    }
    unsub_track = async_track_state_change_event(
        hass,
        list(state_changes),
        lambda evt: state_changes.__setitem__(
            evt.data["entity_id"], state_changes[evt.data["entity_id"]] + 1
        ),
    )
    try:
        # 1. Deliver evt-shared-1001 via FCM first (non-accessControl on sole-intercom place 1001)
        fcm_listener = captured_fcm[-1]
        fcm_listener._on_notification(
            {
                "data": {
                    "u": json.dumps(
                        {
                            "event": {
                                "type": "placeEvent",
                                "payload": {
                                    "id": "evt-shared-1001",
                                    "placeId": 1001,
                                    "eventTypeName": "openDoorNotification",
                                    "timestamp": 1770000100,
                                    "source": {"type": "place", "id": 1001},
                                    "message": raw_msg_1001,
                                },
                            }
                        }
                    )
                }
            },
            "pid-shared",
        )
        await hass.async_block_till_done()

        # 2. Deliver the SAME evt-shared-1001 AND evt-place-1002 via REST HistoryManager poll
        active_poll_payload[0] = second_poll_payload
        manager = captured_managers[-1]
        assert await manager.async_poll() is True
        await hass.async_block_till_done()
    finally:
        unsub_track()

    # Cross-producer dedup: place 1001 and sole intercom 2001 each fired ONCE
    assert state_changes[place_1001] == 1
    assert state_changes[ac_2001] == 1
    # Multi-intercom place 1002: place fired once, NEITHER intercom fired
    assert state_changes[place_1002] == 1
    assert state_changes[ac_3001] == 0
    assert state_changes[ac_3002] == 0

    for eid, expected_name, expected_sid in (
        (place_1001, "Мама", "10"),
        (ac_2001, "Мама", "10"),
        (place_1002, "Папа", "20"),
    ):
        state = hass.states.get(eid)
        assert state is not None
        assert state.attributes["event_type"] == EVENT_KEY_ACTIVATED
        assert state.attributes["key_name"] == expected_name
        assert state.attributes["key_service_id"] == expected_sid
        attrs_blob = json.dumps(dict(state.attributes), ensure_ascii=False)
        assert "message" not in state.attributes
        assert "5034" not in attrs_blob
        assert "0C4B" not in attrs_blob
        assert "ABCD" not in attrs_blob
        assert "9876" not in attrs_blob
        assert "Открытие двери" not in attrs_blob

    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_access_entity_seeds_restored_event_id_on_added_to_hass(
    hass: HomeAssistant,
) -> None:
    """Restored event_id prevents re-firing the same event right after HA restart."""
    coordinator = _build_coordinator_mock([])
    lock_info = {
        "place_id": 1001,
        "access_control_id": 2001,
        "entrance_id": 1,
        "name": "Подъезд 1",
    }
    entity = ElektronnyGorodAccessHistoryEvent(
        coordinator, lock_info, "sig-restore", sole_intercom=True
    )
    entity.hass = hass
    entity.platform = MagicMock(platform_name=DOMAIN, domain="event")
    entity.entity_id = "event.restored_intercom_history"
    entity.async_write_ha_state = MagicMock()
    entity._trigger_event = MagicMock()

    restored_state = State(
        entity.entity_id,
        "2026-12-29T12:00:00.000+00:00",
        {
            "event_type": EVENT_KEY_ACTIVATED,
            "event_id": "evt-restored-1",
            "key_name": "Мама",
        },
    )
    restored_extra = EventExtraStoredData(
        last_event_type=EVENT_KEY_ACTIVATED,
        last_event_attributes={"event_id": "evt-restored-1", "key_name": "Мама"},
    )
    with (
        patch.object(
            entity, "async_get_last_state", AsyncMock(return_value=restored_state)
        ),
        patch.object(
            entity,
            "async_get_last_event_data",
            AsyncMock(return_value=restored_extra),
        ),
    ):
        await entity.async_internal_added_to_hass()
        await entity.async_added_to_hass()

    # Re-delivering the restored event_id is suppressed
    entity._handle_history(
        {
            "event_type": EVENT_KEY_ACTIVATED,
            "event_id": "evt-restored-1",
            "occurred_at": 1770000100,
            "place_id": "1001",
            "source_type": "accessControl",
            "source_id": "2001",
            "key_name": "Мама",
        }
    )
    entity._trigger_event.assert_not_called()

    # A fresh event_id still fires
    entity._handle_history(
        {
            "event_type": EVENT_KEY_ACTIVATED,
            "event_id": "evt-fresh-2",
            "occurred_at": 1770000200,
            "place_id": "1001",
            "source_type": "accessControl",
            "source_id": "2001",
            "key_name": "Мама",
        }
    )
    assert entity._trigger_event.call_count == 1
    entity.async_remove_callbacks() if hasattr(entity, "async_remove_callbacks") else None
    for unsub in entity._on_remove:
        unsub()


@pytest.mark.asyncio
async def test_history_manager_unload_quiescence_and_overlapped_refresh_retry(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stop during in-flight refresh/poll blocks I/O/dispatch/save; busy 6th tick retries."""
    store = SimpleNamespace(
        async_load=AsyncMock(return_value=None),
        async_save=AsyncMock(),
    )
    interval_cb: dict[str, Any] = {}
    monkeypatch.setattr(history, "Store", lambda *_a, **_k: store)
    monkeypatch.setattr(
        history,
        "async_track_time_interval",
        lambda _h, cb, _iv: (interval_cb.__setitem__("cb", cb) or MagicMock()),
    )

    # 1) Stop while _async_refresh_key_cache is in flight -> no query_events / no save
    refresh_started = asyncio.Event()
    release_refresh = asyncio.Event()

    async def gated_get(_url: str) -> MagicMock:
        refresh_started.set()
        await release_refresh.wait()
        return _mock_response([_raw_key(10, code="5034 0C4B", name="Мама")])

    api1 = SimpleNamespace(
        http=SimpleNamespace(get=AsyncMock(return_value=_mock_response([]))),
        query_events=AsyncMock(
            return_value=HistoryPage(events=(), number=0, last=True)
        ),
    )
    coord1 = SimpleNamespace(
        api=api1, data={"places": [{"place": {"id": "1001"}}], "cameras": []}
    )
    mgr1 = history.HistoryManager(hass, "entry-quiesce-1", coord1)
    await mgr1.async_start()
    api1.query_events.reset_mock()
    store.async_save.reset_mock()
    api1.http.get = AsyncMock(side_effect=gated_get)

    poll_task = hass.async_create_task(mgr1.async_poll(refresh_keys=True))
    await refresh_started.wait()
    mgr1.async_stop()
    release_refresh.set()
    assert await poll_task is False
    api1.query_events.assert_not_awaited()
    store.async_save.assert_not_awaited()
    # Calling _async_interval after stop is a no-op
    await interval_cb["cb"](datetime(2026, 12, 29, 12, 0, tzinfo=UTC))
    api1.query_events.assert_not_awaited()

    # 2) Stop while _poller.async_poll is in flight -> no dispatcher emit / no store save
    poll_started = asyncio.Event()
    release_poll = asyncio.Event()
    dispatched: list[dict] = []
    unsub = async_dispatcher_connect(
        hass, history.history_signal("entry-quiesce-2"), dispatched.append
    )
    try:
        old_ev = HistoryEvent(
            id="evt-old",
            place_id="1001",
            event_type="openDoorNotification",
            timestamp=1770000000,
            source_type="accessControl",
            source_id="2001",
        )
        new_ev = HistoryEvent(
            id="evt-new",
            place_id="1001",
            event_type="openDoorNotification",
            timestamp=1770000100,
            source_type="accessControl",
            source_id="2001",
            key_name="Мама",
            key_service_id="10",
        )

        async def gated_query(*_a: Any, **_k: Any) -> HistoryPage:
            poll_started.set()
            await release_poll.wait()
            return HistoryPage(events=(new_ev, old_ev), number=0, last=True)

        api2 = SimpleNamespace(
            http=SimpleNamespace(get=AsyncMock(return_value=_mock_response([]))),
            query_events=AsyncMock(
                return_value=HistoryPage(events=(old_ev,), number=0, last=True)
            ),
        )
        coord2 = SimpleNamespace(
            api=api2, data={"places": [{"place": {"id": "1001"}}], "cameras": []}
        )
        mgr2 = history.HistoryManager(hass, "entry-quiesce-2", coord2)
        await mgr2.async_start()
        store.async_save.reset_mock()
        api2.query_events = AsyncMock(side_effect=gated_query)

        in_flight = hass.async_create_task(mgr2.async_poll())
        await poll_started.wait()
        mgr2.async_stop()
        release_poll.set()
        assert await in_flight is False
        await hass.async_block_till_done()
        assert dispatched == []
        store.async_save.assert_not_awaited()
    finally:
        unsub()

    # 3) Overlapped 6th tick does NOT lose refresh counter — next tick refreshes
    api3 = SimpleNamespace(
        http=SimpleNamespace(get=AsyncMock(return_value=_mock_response([]))),
        query_events=AsyncMock(
            return_value=HistoryPage(events=(), number=0, last=True)
        ),
    )
    coord3 = SimpleNamespace(
        api=api3, data={"places": [{"place": {"id": "1001"}}], "cameras": []}
    )
    mgr3 = history.HistoryManager(hass, "entry-retry-6th", coord3)
    await mgr3.async_start()
    now = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
    for _ in range(5):
        await interval_cb["cb"](now)
    assert api3.http.get.await_count == 1
    # Simulate lock held during 6th tick
    async with mgr3._poll_lock:
        await interval_cb["cb"](now)
    assert api3.http.get.await_count == 1
    # 7th tick sees counter >= 6 and refreshes immediately
    await interval_cb["cb"](now)
    assert api3.http.get.await_count == 2
    mgr3.async_stop()


@pytest.mark.asyncio
async def test_store_ws_wire_http_and_diagnostics_never_leak_key_sentinels(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """S-21/M-01/M-02: Store, WS via real API, wire HTTP, diagnostics, redact."""
    code_sentinel = "KEYCODE-DO-NOT-LEAK-7788"
    msg_sentinel = f"RAW-MSG-SENTINEL {code_sentinel}"
    key_name = "Ключ Секрета"

    # 1. _logging.redact masks accessKeyCode (M-02)
    assert redact({"accessKeyCode": code_sentinel, "name": key_name}) == {
        "accessKeyCode": REDACTED,
        "name": key_name,
    }

    # 2. Wire-level HTTP + real StreamReader: 200 and 500 never log code_sentinel
    caplog.set_level(logging.DEBUG)
    ok_resp = _wire_response(
        path="/api/mh-access-key/mobile/v1/rest/v1/access-keys?placeId=1001",
        status=200,
        payload=[_raw_key(10, code=code_sentinel, name=key_name)],
    )
    err_resp = _wire_response(
        path="/api/mh-access-key/mobile/v1/rest/v1/access-keys?placeId=1001",
        status=500,
        payload={"errorCode": 5000, "errorMessage": f"fail {code_sentinel}"},
    )
    session = MagicMock()
    session.get = AsyncMock(side_effect=[ok_resp, err_resp])
    monkeypatch.setattr(
        "custom_components.elektronny_gorod.http.async_get_clientsession",
        lambda _hass: session,
    )
    http = HTTP(hass, UserAgent(), "AT", "RT", "1")

    keys_ok = await async_query_access_keys(http, "1001")
    keys_err = await async_query_access_keys(http, "1001")
    assert keys_ok == [_raw_key(10, code=code_sentinel, name=key_name)]
    assert keys_err is None
    ok_resp.release.assert_called_once_with()
    err_resp.release.assert_called_once_with()
    assert code_sentinel not in caplog.text

    # 3. Store persistence after key_activated poll keeps ONLY opaque event IDs
    saved_payloads: list[dict[str, Any]] = []
    store = SimpleNamespace(
        async_load=AsyncMock(return_value=None),
        async_save=AsyncMock(side_effect=lambda data: saved_payloads.append(data)),
    )
    monkeypatch.setattr(history, "Store", lambda *_a, **_k: store)
    monkeypatch.setattr(
        history, "async_track_time_interval", lambda *_a, **_k: MagicMock()
    )

    real_api = ElektronnyGorodAPI(hass, UserAgent())
    real_api.http.get = AsyncMock(
        return_value=_mock_response([_raw_key(10, code=code_sentinel, name=key_name)])
    )
    raw_events_page = {
        "content": [
            {
                "id": "evt-opaque-1",
                "placeId": 1001,
                "eventTypeName": "openDoorNotification",
                "timestamp": 1770000100,
                "message": msg_sentinel,
                "source": {"type": "accessControl", "id": 2001},
            }
        ],
        "number": 0,
        "last": True,
    }
    real_api.http.post = AsyncMock(return_value=_mock_response(raw_events_page))
    coord = SimpleNamespace(
        api=real_api,
        data={
            "places": [
                {"place": {"id": 1001, "address": {"visibleAddress": "Дом 1"}}}
            ],
            "locks": [
                {
                    "place_id": 1001,
                    "access_control_id": 2001,
                    "entrance_id": 1,
                    "name": "Подъезд 1",
                }
            ],
            "cameras": [],
        },
    )
    mgr = history.HistoryManager(hass, "entry-sentinel", coord)
    await mgr.async_start()

    assert saved_payloads == [
        {"streams": {"general:1001:accessControl:2001": ["evt-opaque-1"]}}
    ]
    store_blob = json.dumps(saved_payloads, ensure_ascii=False)
    assert code_sentinel not in store_blob
    assert msg_sentinel not in store_blob
    assert key_name not in store_blob

    # 4. history_ws through real ElektronnyGorodAPI with warm cache strips code & message
    entry = MockConfigEntry(
        domain=DOMAIN,
        entry_id="entry-sentinel",
        title="Sentinel Account",
        data={"account_id": "A1", "subscriber_id": "S1"},
    )
    entry.add_to_hass(hass)
    entry.runtime_data = coord
    entry.mock_state(hass, ConfigEntryState.LOADED)
    er.async_get(hass).async_get_or_create(
        "event",
        DOMAIN,
        "elektronny_gorod_event_history_access_1001_2001",
        suggested_object_id="sentinel_intercom_history",
        config_entry=entry,
    )
    real_api.http.post = AsyncMock(return_value=_mock_response(raw_events_page))
    conn = _ws_connection()
    await history_ws.async_handle_history(
        hass,
        conn,
        {"id": 42, "entity_id": "event.sentinel_intercom_history", "page": 0},
    )
    ws_result = conn.send_result.call_args.args[1]
    assert ws_result["events"] == [
        {
            "event_id": "evt-opaque-1",
            "event_type": EVENT_KEY_ACTIVATED,
            "occurred_at": 1770000100,
            "key_name": key_name,
            "key_service_id": "10",
        }
    ]
    ws_blob = json.dumps(ws_result, ensure_ascii=False)
    assert code_sentinel not in ws_blob
    assert msg_sentinel not in ws_blob
    assert "message" not in ws_blob

    # 5. Diagnostics with populated AccessKeyIndexCache never leaks code_sentinel
    diag = await async_get_config_entry_diagnostics(hass, entry)
    diag_blob = json.dumps(diag, default=str, ensure_ascii=False)
    assert code_sentinel not in diag_blob
    assert msg_sentinel not in diag_blob

    mgr.async_stop()


def test_place_key_index_suppresses_name_embedding_physical_key_code() -> None:
    """S-21: a key name embedding accessKeyCode (e.g. 'Ключ 5034 0C4B') must not leak."""
    index = PlaceKeyIndex.from_raw_keys(
        [
            _raw_key(201, code="5034 0C4B", name="Ключ 5034 0C4B"),
            _raw_key(202, code="7788 99AA", name="Key-778899aa-main"),
            _raw_key(203, code="5034 0C4B", name="Денис"),
        ]
    )
    embedded = resolve_key_identity("Дверь открыта ключом 7788 99AA", index)
    assert embedded == KeyMatch(key_service_id="202", key_name=None)

    only_embedded = PlaceKeyIndex.from_raw_keys(
        [_raw_key(201, code="5034 0C4B", name="Ключ 5034 0C4B")]
    )
    matched = resolve_key_identity("Открыта ключом 50340C4B", only_embedded)
    assert matched == KeyMatch(key_service_id="201", key_name=None)


def test_access_entity_sole_intercom_tracks_coordinator_lock_changes() -> None:
    """Live sole-intercom routing follows coordinator.data['locks'] updates."""
    lock_1 = {
        "place_id": 1001,
        "access_control_id": 2001,
        "entrance_id": 10,
        "name": "Подъезд 1",
    }
    lock_2 = {
        "place_id": 1001,
        "access_control_id": 2002,
        "entrance_id": 20,
        "name": "Калитка",
    }
    coordinator = SimpleNamespace(data={"places": [], "locks": [lock_1]})
    entity = ElektronnyGorodAccessHistoryEvent(
        coordinator, lock_1, "sig", sole_intercom=True
    )
    entity._trigger_event = MagicMock()
    entity.async_write_ha_state = MagicMock()

    place_key = {
        "event_type": EVENT_KEY_ACTIVATED,
        "event_id": "dyn-1",
        "occurred_at": 1770000100,
        "place_id": "1001",
        "source_type": "billingSystem",
        "source_id": "18",
        "key_name": "Мама",
    }
    entity._handle_history(place_key)
    assert entity._trigger_event.call_count == 1

    # Second intercom arrives on refresh -> place-level key event is rejected
    coordinator.data["locks"] = [lock_1, lock_2]
    entity._handle_history({**place_key, "event_id": "dyn-2"})
    assert entity._trigger_event.call_count == 1

    # Drops back to one intercom -> accepted again
    coordinator.data["locks"] = [lock_1]
    entity._handle_history({**place_key, "event_id": "dyn-3"})
    assert entity._trigger_event.call_count == 2


@pytest.mark.asyncio
async def test_api_query_access_keys_and_cache_error_isolation(
    hass: HomeAssistant,
) -> None:
    """ElektronnyGorodAPI.query_access_keys delegates to async_query_access_keys."""
    api = ElektronnyGorodAPI(hass, UserAgent())
    api.http.get = AsyncMock(
        return_value=_mock_response([_raw_key(10, code="5034 0C4B", name="Мама")])
    )
    rows = await api.query_access_keys("1001")
    assert rows == [_raw_key(10, code="5034 0C4B", name="Мама")]

    # Cache calling an API client whose query_access_keys fails keeps prior state
    cache = AccessKeyIndexCache()
    await cache.async_refresh(api, [{"place": {"id": 1001}}])
    assert cache.resolve("1001", "50340C4B") == KeyMatch("10", "Мама")

    broken_api = SimpleNamespace(
        query_access_keys=AsyncMock(side_effect=ClientError("boom"))
    )
    await cache.async_refresh(broken_api, [{"place": {"id": 1001}}])
    assert cache.resolve("1001", "50340C4B") == KeyMatch("10", "Мама")

    sync_mock_api = SimpleNamespace(query_access_keys=MagicMock(return_value=[]))
    await cache.async_refresh(sync_mock_api, [{"place": {"id": 1001}}])
    assert cache.resolve("1001", "50340C4B") == KeyMatch("10", "Мама")
