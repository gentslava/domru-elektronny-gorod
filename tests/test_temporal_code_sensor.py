"""Тесты кэшируемого сенсора `sensor.*_emergency_code` (`temporal_code_sensor.py`)."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiohttp import ClientError, ClientResponse, StreamReader
from aiohttp.base_protocol import BaseProtocol
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from homeassistant.components.sensor import SensorExtraStoredData
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    restore_state as rs,
)
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.elektronny_gorod.const import (
    CONF_ACCESS_TOKEN,
    CONF_OPERATOR_ID,
    CONF_REFRESH_TOKEN,
    CONF_USER_AGENT,
    DOMAIN,
)
from custom_components.elektronny_gorod.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.elektronny_gorod.http import HTTP, OperatorResponseError
from custom_components.elektronny_gorod.temporal_code_sensor import (
    INITIAL_REFRESH_DELAY_SECONDS,
    INITIAL_REFRESH_STAGGER_SECONDS,
    TEMPORAL_CODE_CACHE_TTL,
    TEMPORAL_CODE_TRANSIENT_RETRY_DELAY,
    ElektronnyGorodEmergencyCodeSensor,
)
from custom_components.elektronny_gorod.user_agent import UserAgent

_PLACE = "1000000"
_AC_1 = "12345"
_AC_2 = "67890"
_SECRET = "TEMPORAL-SENSOR-DO-NOT-LOG"


def _response(payload: Any) -> MagicMock:
    resp = MagicMock(spec=ClientResponse)
    resp.status = 200
    resp.json = AsyncMock(return_value=payload)
    return resp


def _item(
    ac_id: str | int,
    code: str = "01234",
    panel_type: str | None = "BEWARD",
    update_date: str | None = "2026-01-15 12:00:00.123456",
) -> dict[str, Any]:
    data: dict[str, Any] = {"accessControlId": int(ac_id), "code": code}
    if panel_type is not None:
        data["type"] = panel_type
    if update_date is not None:
        data["updateDate"] = update_date
    return data


def _wire_response(path: str, payload: Any) -> MagicMock:
    from custom_components.elektronny_gorod.const import BASE_API_URL

    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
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
    response.status = 200
    response.reason = "OK"
    response.ok = True
    response.headers = {"Content-Type": "application/json", "Content-Length": str(len(raw))}
    response.content = stream

    async def _read() -> bytes:
        return await stream.read()

    async def _json(**_kwargs: Any) -> Any:
        return json.loads(await _read())

    response.read = AsyncMock(side_effect=_read)
    response.json = AsyncMock(side_effect=_json)
    return response


async def _setup_entry(
    hass: HomeAssistant,
    *,
    subscriber: str = "S1",
    place_id: str = _PLACE,
    access_controls: list[dict[str, Any]] | None = None,
    http_get_side_effect: Any = None,
    http_get_return_value: Any = None,
    real_http: HTTP | None = None,
) -> tuple[MagicMock, MockConfigEntry]:
    ua = UserAgent()
    ua.operator_id = "1"
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        unique_id=f"temporal_sensor_sub_{subscriber}",
        data={
            CONF_ACCESS_TOKEN: "AT",
            CONF_REFRESH_TOKEN: "RT",
            CONF_OPERATOR_ID: "1",
            CONF_USER_AGENT: json.dumps(ua.json()),
            "account_id": f"A{subscriber}",
            "subscriber_id": subscriber,
            "use_go2rtc": False,
            "go2rtc_base_url": "http://127.0.0.1:1984",
            "go2rtc_rtsp_host": "127.0.0.1",
        },
    )
    entry.add_to_hass(hass)
    controls = access_controls or [
        {
            "id": int(_AC_1),
            "name": f"Подъезд {subscriber}",
            "allowOpen": True,
            "allowVideo": False,
            "entrances": [
                {"id": 101, "name": f"Вход 1 {subscriber}", "allowOpen": True},
                {"id": 102, "name": f"Вход 2 {subscriber}", "allowOpen": True},
            ],
        }
    ]
    with patch(
        "custom_components.elektronny_gorod.coordinator.ElektronnyGorodAPI"
    ) as cls:
        api = cls.return_value
        if real_http is not None:
            api.http = real_http
        else:
            api.http = MagicMock()
            if http_get_side_effect is not None:
                api.http.get = AsyncMock(side_effect=http_get_side_effect)
            else:
                api.http.get = AsyncMock(
                    return_value=http_get_return_value or _response([_item(_AC_1)])
                )
        api.query_places = AsyncMock(
            return_value=[
                {
                    "subscriber": {
                        "id": subscriber,
                        "accountId": f"A{subscriber}",
                        "name": "T",
                    },
                    "place": {"id": place_id, "address": f"addr {subscriber}"},
                }
            ]
        )
        api.query_balance = AsyncMock(return_value={})
        api.query_access_controls = AsyncMock(return_value=controls)
        api.query_cameras = AsyncMock(return_value=[])
        api.query_sections = AsyncMock(return_value=[])
        api.query_public_cameras = AsyncMock(return_value=[])
        api.query_screens_settings = AsyncMock(return_value={})
        api.query_dnd_settings = AsyncMock(return_value=[])
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return api, entry


def _emergency_entity_id(
    hass: HomeAssistant, place_id: str = _PLACE, ac_id: str = _AC_1
) -> str:
    ent_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{DOMAIN}_emergency_code_{place_id}_{ac_id}"
    )
    assert ent_id is not None
    return ent_id


def _seed_restore_state(
    hass: HomeAssistant,
    entity_id: str,
    state: State,
    extra_data: SensorExtraStoredData | None = None,
) -> None:
    """Положить состояние в `RestoreStateData` HA 2026.12 для проверки перезапуска."""
    ent = er.async_get(hass).async_get(entity_id)
    assert ent is not None
    rs.async_get(hass).last_states_by_entity_registry_id[ent.id] = rs.StoredState(
        state, extra_data, dt_util.utcnow(), ent.id
    )


async def test_sensor_attached_to_intercom_device_deduped_and_staggered(
    hass: HomeAssistant,
) -> None:
    """Один сенсор на домофон (дедуп 2 entrances), привязан к Intercom, разнесённый старт."""
    controls = [
        {
            "id": int(_AC_1),
            "name": "Подъезд 1",
            "allowOpen": True,
            "allowVideo": False,
            "entrances": [
                {"id": 101, "name": "Вход А", "allowOpen": True},
                {"id": 102, "name": "Вход Б", "allowOpen": True},
            ],
        },
        {
            "id": int(_AC_2),
            "name": "Калитка 2",
            "allowOpen": True,
            "allowVideo": False,
            "entrances": [],
        },
    ]

    async def _get(url: str) -> MagicMock:
        if f"accessControlIds={_AC_1}" in url:
            return _response([_item(_AC_1, code="01234", panel_type="BEWARD")])
        return _response([_item(_AC_2, code="98765", panel_type="BEWARD")])

    api, _entry = await _setup_entry(
        hass, access_controls=controls, http_get_side_effect=_get
    )

    eid1 = _emergency_entity_id(hass, _PLACE, _AC_1)
    eid2 = _emergency_entity_id(hass, _PLACE, _AC_2)
    ent_reg = er.async_get(hass)
    call_eid1 = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"{DOMAIN}_call_state_{_PLACE}_{_AC_1}"
    )
    assert call_eid1 is not None
    e_code = ent_reg.async_get(eid1)
    e_call = ent_reg.async_get(call_eid1)
    assert e_code is not None and e_call is not None
    assert e_code.device_id == e_call.device_id
    dev = dr.async_get(hass).async_get(e_code.device_id or "")
    assert dev is not None and dev.model == "Intercom"

    # До срабатывания отложенного таймера HTTP-запросов нет.
    api.http.get.assert_not_awaited()
    assert hass.states.get(eid1).state == STATE_UNKNOWN  # type: ignore[union-attr]
    assert hass.states.get(eid2).state == STATE_UNKNOWN  # type: ignore[union-attr]

    # Через INITIAL_REFRESH_DELAY_SECONDS обновляется только первый домофон (ведущий ноль сохранён).
    now = dt_util.utcnow()
    async_fire_time_changed(
        hass, now + timedelta(seconds=INITIAL_REFRESH_DELAY_SECONDS + 0.1)
    )
    await hass.async_block_till_done()
    assert api.http.get.await_count == 1
    st1 = hass.states.get(eid1)
    assert st1 is not None
    assert st1.state == "01234"
    assert st1.attributes["panel_type"] == "BEWARD"
    assert st1.attributes["code_updated_at"] == "2026-01-15 12:00:00.123456"
    assert st1.attributes["fetched_at"] is not None
    dev_after = dr.async_get(hass).async_get(e_code.device_id or "")
    assert dev_after is not None and dev_after.hw_version == "BEWARD"
    assert hass.states.get(eid2).state == STATE_UNKNOWN  # type: ignore[union-attr]

    # Ещё через INITIAL_REFRESH_STAGGER_SECONDS обновляется второй домофон.
    async_fire_time_changed(
        hass,
        now
        + timedelta(
            seconds=INITIAL_REFRESH_DELAY_SECONDS + INITIAL_REFRESH_STAGGER_SECONDS + 0.2
        ),
    )
    await hass.async_block_till_done()
    assert api.http.get.await_count == 2
    st2 = hass.states.get(eid2)
    assert st2 is not None and st2.state == "98765"

    # Повторный вызов с тем же `panel_type` идемпотентен, а без `device_entry` безопасен.
    sensor1 = hass.data["entity_components"]["sensor"].get_entity(eid1)
    assert isinstance(sensor1, ElektronnyGorodEmergencyCodeSensor)
    sensor1._sync_device_hw_version()
    sensor1.device_entry = None
    sensor1._sync_device_hw_version()


async def test_sensor_restores_fresh_cache_without_network_until_ttl(
    hass: HomeAssistant,
) -> None:
    """Свежий кэш в `RestoreSensor` (< 7 дней) восстанавливается без HTTP-запроса на старте."""
    fetched = dt_util.utcnow() - timedelta(days=2)
    entity_id = "sensor.podiezd_s1_emergency_code"
    er.async_get(hass).async_get_or_create(
        "sensor",
        DOMAIN,
        f"{DOMAIN}_emergency_code_{_PLACE}_{_AC_1}",
        suggested_object_id="podiezd_s1_emergency_code",
    )
    _seed_restore_state(
        hass,
        entity_id,
        State(
            entity_id,
            "04321",
            {
                "panel_type": "BEWARD",
                "code_updated_at": "2026-01-15 12:00:00.123456",
                "fetched_at": fetched.isoformat(),
            },
        ),
        SensorExtraStoredData("04321", None),
    )

    api, _entry = await _setup_entry(
        hass, http_get_return_value=_response([_item(_AC_1, code="99999")])
    )
    st = hass.states.get(entity_id)
    assert st is not None
    assert st.state == "04321"
    assert st.attributes["panel_type"] == "BEWARD"

    # Ни через 10 секунд, ни через 4 дня запросов нет.
    now = dt_util.utcnow()
    async_fire_time_changed(hass, now + timedelta(seconds=10))
    await hass.async_block_till_done()
    async_fire_time_changed(hass, now + timedelta(days=4))
    await hass.async_block_till_done()
    api.http.get.assert_not_awaited()

    # По истечении 7 дней от fetched_at (ещё +1 день) срабатывает плановое обновление.
    async_fire_time_changed(hass, fetched + TEMPORAL_CODE_CACHE_TTL + timedelta(seconds=5))
    await hass.async_block_till_done()
    api.http.get.assert_awaited_once()
    st_refreshed = hass.states.get(entity_id)
    assert st_refreshed is not None and st_refreshed.state == "99999"


@pytest.mark.parametrize(
    "fetched_attr",
    [
        (dt_util.utcnow() - TEMPORAL_CODE_CACHE_TTL - timedelta(minutes=1)).isoformat(),
        (dt_util.utcnow() + timedelta(days=1)).isoformat(),
        "not-a-timestamp",
        None,
    ],
)
async def test_sensor_restores_legacy_state_and_refreshes_when_stale_or_invalid(
    hass: HomeAssistant, fetched_attr: str | None
) -> None:
    """Устаревший/битый `fetched_at` восстанавливает старый код сразу и обновляет через 5 с."""
    entity_id = "sensor.podiezd_s1_emergency_code"
    er.async_get(hass).async_get_or_create(
        "sensor",
        DOMAIN,
        f"{DOMAIN}_emergency_code_{_PLACE}_{_AC_1}",
        suggested_object_id="podiezd_s1_emergency_code",
    )
    attrs: dict[str, Any] = {"panel_type": "BEWARD"}
    if fetched_attr is not None:
        attrs["fetched_at"] = fetched_attr
    _seed_restore_state(hass, entity_id, State(entity_id, "11111", attrs))

    api, _entry = await _setup_entry(
        hass, http_get_return_value=_response([_item(_AC_1, code="22222")])
    )
    # Старый код доступен сразу, пока идёт короткая задержка.
    st = hass.states.get(entity_id)
    assert st is not None and st.state == "11111"
    api.http.get.assert_not_awaited()

    async_fire_time_changed(
        hass, dt_util.utcnow() + timedelta(seconds=INITIAL_REFRESH_DELAY_SECONDS + 0.1)
    )
    await hass.async_block_till_done()
    api.http.get.assert_awaited_once()
    assert hass.states.get(entity_id).state == "22222"  # type: ignore[union-attr]


@pytest.mark.parametrize(
    "side_effect",
    [
        OperatorResponseError(
            500,
            endpoint=f"/rest/v1/temporal-codes?accessControlIds={_AC_1}",
            error_body={"errorCode": 6000, "errorMessage": f"missing {_SECRET}"},
        ),
        None,  # 200 с пустым массивом []
    ],
)
async def test_sensor_negative_cache_survives_restart_without_spam(
    hass: HomeAssistant, caplog, side_effect: Exception | None
) -> None:
    """Дверь без кода (`500/6000` или `[]`) ставит негативный кэш на 7 дней без ERROR-ов."""
    caplog.set_level(logging.DEBUG)
    api, entry = await _setup_entry(
        hass,
        http_get_side_effect=side_effect,
        http_get_return_value=_response([]),
    )
    eid = _emergency_entity_id(hass)

    async_fire_time_changed(
        hass, dt_util.utcnow() + timedelta(seconds=INITIAL_REFRESH_DELAY_SECONDS + 0.1)
    )
    await hass.async_block_till_done()

    api.http.get.assert_awaited_once()
    st = hass.states.get(eid)
    assert st is not None
    assert st.state == STATE_UNKNOWN
    fetched_iso = st.attributes["fetched_at"]
    assert fetched_iso is not None
    assert _SECRET not in caplog.text
    assert not any(
        r.levelno >= logging.WARNING and r.filename == "temporal_code_sensor.py"
        for r in caplog.records
    )

    # Перезапуск/reload с восстановленным unknown + fetched_at не дёргает сервер 7 дней.
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    with patch(
        "custom_components.elektronny_gorod.coordinator.ElektronnyGorodAPI"
    ) as cls:
        api_reload = cls.return_value
        api_reload.http = MagicMock()
        api_reload.http.get = AsyncMock(return_value=_response([_item(_AC_1)]))
        api_reload.query_places = AsyncMock(
            return_value=[
                {
                    "subscriber": {"id": "S1", "accountId": "AS1", "name": "T"},
                    "place": {"id": _PLACE, "address": "addr S1"},
                }
            ]
        )
        api_reload.query_balance = AsyncMock(return_value={})
        api_reload.query_access_controls = AsyncMock(
            return_value=[{"id": int(_AC_1), "name": "Подъезд S1", "allowOpen": True}]
        )
        api_reload.query_cameras = AsyncMock(return_value=[])
        api_reload.query_sections = AsyncMock(return_value=[])
        api_reload.query_public_cameras = AsyncMock(return_value=[])
        api_reload.query_screens_settings = AsyncMock(return_value={})
        api_reload.query_dnd_settings = AsyncMock(return_value=[])
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    async_fire_time_changed(
        hass, dt_util.utcnow() + timedelta(seconds=INITIAL_REFRESH_DELAY_SECONDS + 1)
    )
    await hass.async_block_till_done()
    api_reload.http.get.assert_not_awaited()


async def test_sensor_transient_error_preserves_cached_code_and_retries_in_hour(
    hass: HomeAssistant, caplog
) -> None:
    """Сетевой сбой сохраняет закэшированный код и повторяет запрос через 1 час."""
    caplog.set_level(logging.DEBUG)
    stale_fetched = dt_util.utcnow() - TEMPORAL_CODE_CACHE_TTL - timedelta(hours=1)
    entity_id = "sensor.podiezd_s1_emergency_code"
    er.async_get(hass).async_get_or_create(
        "sensor",
        DOMAIN,
        f"{DOMAIN}_emergency_code_{_PLACE}_{_AC_1}",
        suggested_object_id="podiezd_s1_emergency_code",
    )
    _seed_restore_state(
        hass,
        entity_id,
        State(
            entity_id,
            "54321",
            {
                "panel_type": "BEWARD",
                "code_updated_at": "2026-01-15 12:00:00.123456",
                "fetched_at": stale_fetched.isoformat(),
            },
        ),
        SensorExtraStoredData("54321", None),
    )

    api, _entry = await _setup_entry(
        hass,
        http_get_side_effect=[
            ClientError(f"boom {_SECRET}"),
            _response([_item(_AC_1, code="67890")]),
        ],
    )
    now = dt_util.utcnow()
    async_fire_time_changed(
        hass, now + timedelta(seconds=INITIAL_REFRESH_DELAY_SECONDS + 0.1)
    )
    await hass.async_block_till_done()

    # Закэшированный код НЕ стёрт, сырой текст ошибки не попал в лог.
    assert api.http.get.await_count == 1
    assert hass.states.get(entity_id).state == "54321"  # type: ignore[union-attr]
    assert _SECRET not in caplog.text

    # Через 1 час повторный запрос успешен и обновляет код.
    async_fire_time_changed(
        hass,
        now
        + timedelta(seconds=INITIAL_REFRESH_DELAY_SECONDS + 1)
        + TEMPORAL_CODE_TRANSIENT_RETRY_DELAY,
    )
    await hass.async_block_till_done()
    assert api.http.get.await_count == 2
    assert hass.states.get(entity_id).state == "67890"  # type: ignore[union-attr]


async def test_sensor_manual_update_entity_bypasses_fresh_cache(
    hass: HomeAssistant,
) -> None:
    """`homeassistant.update_entity` принудительно обновляет свежий кэш."""
    assert await async_setup_component(hass, "homeassistant", {})
    fetched = dt_util.utcnow() - timedelta(hours=1)
    entity_id = "sensor.podiezd_s1_emergency_code"
    er.async_get(hass).async_get_or_create(
        "sensor",
        DOMAIN,
        f"{DOMAIN}_emergency_code_{_PLACE}_{_AC_1}",
        suggested_object_id="podiezd_s1_emergency_code",
    )
    _seed_restore_state(
        hass,
        entity_id,
        State(entity_id, "11111", {"fetched_at": fetched.isoformat()}),
        SensorExtraStoredData("11111", None),
    )
    api, _entry = await _setup_entry(
        hass,
        http_get_side_effect=[
            _response([_item(_AC_1, code="77777")]),
            OperatorResponseError(
                500,
                endpoint=f"/rest/v1/temporal-codes?accessControlIds={_AC_1}",
                error_body={"errorCode": 6000, "errorMessage": "Not found"},
            ),
        ],
    )
    api.http.get.assert_not_awaited()

    await hass.services.async_call(
        "homeassistant",
        "update_entity",
        {"entity_id": entity_id},
        blocking=True,
    )
    await hass.async_block_till_done()

    assert api.http.get.await_count == 1
    assert hass.states.get(entity_id).state == "77777"  # type: ignore[union-attr]

    # Если при ручном обновлении оператор вернул 500/6000, состояние сбрасывается в unknown.
    await hass.services.async_call(
        "homeassistant",
        "update_entity",
        {"entity_id": entity_id},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert api.http.get.await_count == 2
    assert hass.states.get(entity_id).state == STATE_UNKNOWN  # type: ignore[union-attr]


async def test_sensor_syncs_from_action_and_isolates_entries(
    hass: HomeAssistant,
) -> None:
    """`get_temporal_code` обновляет только сенсор своей записи и сбрасывает таймер."""
    api1, entry1 = await _setup_entry(
        hass,
        subscriber="S1",
        place_id="1001",
        access_controls=[{"id": int(_AC_1), "name": "Дверь 1", "allowOpen": True}],
        http_get_return_value=_response([_item(_AC_1, code="33333")]),
    )
    api2, _entry2 = await _setup_entry(
        hass,
        subscriber="S2",
        place_id="2002",
        access_controls=[{"id": int(_AC_1), "name": "Дверь 2", "allowOpen": True}],
        http_get_return_value=_response([_item(_AC_1, code="44444")]),
    )

    ent_reg = er.async_get(hass)
    lock1 = next(
        e.entity_id
        for e in er.async_entries_for_config_entry(ent_reg, entry1.entry_id)
        if e.domain == "lock"
    )
    eid1 = _emergency_entity_id(hass, "1001", _AC_1)
    eid2 = _emergency_entity_id(hass, "2002", _AC_1)

    resp = await hass.services.async_call(
        DOMAIN,
        "get_temporal_code",
        {"entity_id": lock1},
        blocking=True,
        return_response=True,
    )
    assert resp == {
        "code": "33333",
        "type": "BEWARD",
        "update_date": "2026-01-15 12:00:00.123456",
    }
    assert hass.states.get(eid1).state == "33333"  # type: ignore[union-attr]
    assert hass.states.get(eid2).state == STATE_UNKNOWN  # type: ignore[union-attr]

    # Для записи 1 таймер переставлен на 7 дней — через 10 секунд второго запроса нет.
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=10))
    await hass.async_block_till_done()
    api1.http.get.assert_awaited_once()
    api2.http.get.assert_awaited_once()


async def test_sensor_wire_never_leaks_code_to_logs_or_diagnostics(
    hass: HomeAssistant, monkeypatch, caplog
) -> None:
    """Сквозной wire-level запрос сенсора не светит код в debug-логе и diagnostics."""
    caplog.set_level(logging.DEBUG)
    session = MagicMock()
    session.get = AsyncMock(
        return_value=_wire_response(
            f"/rest/v1/temporal-codes?accessControlIds={_AC_1}",
            [_item(_AC_1, code=_SECRET)],
        )
    )
    monkeypatch.setattr(
        "custom_components.elektronny_gorod.http.async_get_clientsession",
        lambda _hass: session,
    )
    real_http = HTTP(hass, UserAgent(), "AT", "RT", "1")
    _api, entry = await _setup_entry(hass, real_http=real_http)
    eid = _emergency_entity_id(hass)

    async_fire_time_changed(
        hass, dt_util.utcnow() + timedelta(seconds=INITIAL_REFRESH_DELAY_SECONDS + 0.1)
    )
    await hass.async_block_till_done()

    assert hass.states.get(eid).state == _SECRET  # type: ignore[union-attr]
    integration_logs = "\n".join(
        r.getMessage()
        for r in caplog.records
        if r.name.startswith("custom_components.elektronny_gorod")
    )
    assert "temporal-codes" in integration_logs
    assert _SECRET not in integration_logs
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert _SECRET not in json.dumps(diag, ensure_ascii=False)


async def test_sensor_skips_timer_when_locked_and_cancels_inflight_on_unload(
    hass: HomeAssistant,
) -> None:
    """Конкурентный таймер при занятом lock пропускается; выгрузка отменяет in-flight задачу."""
    started = asyncio.Event()
    blocker = asyncio.Event()

    async def _slow_get(_url: str) -> MagicMock:
        started.set()
        await blocker.wait()
        return _response([_item(_AC_1, code="55555")])

    api, entry = await _setup_entry(hass, http_get_side_effect=_slow_get)
    async_fire_time_changed(
        hass, dt_util.utcnow() + timedelta(seconds=INITIAL_REFRESH_DELAY_SECONDS + 0.1)
    )
    await asyncio.wait_for(started.wait(), timeout=2.0)

    # Повторный тик таймера во время активного запроса не стартует второй HTTP-запрос.
    entity_comp = hass.data["entity_components"]["sensor"]
    eid = _emergency_entity_id(hass)
    sensor = entity_comp.get_entity(eid)
    assert isinstance(sensor, ElektronnyGorodEmergencyCodeSensor)
    sensor._on_refresh_timer(dt_util.utcnow())
    assert api.http.get.await_count == 1

    # Выгрузка чисто отменяет фоновую задачу и игнорирует поздние колбэки.
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert sensor._unloaded
    sensor._schedule_refresh(1.0)
    sensor._handle_external_code({"code": "99999", "type": None, "update_date": None})
    await sensor._async_refresh(write_state=True)
    assert sensor._cancel_timer is None


async def test_sensor_rearms_refresh_when_entry_still_setting_up(
    hass: HomeAssistant,
) -> None:
    """Если таймер сработал до перехода записи в `LOADED`, он переставляется, а не гаснет."""
    api, entry = await _setup_entry(
        hass, http_get_return_value=_response([_item(_AC_1, code="12121")])
    )
    eid = _emergency_entity_id(hass)
    sensor = hass.data["entity_components"]["sensor"].get_entity(eid)
    assert isinstance(sensor, ElektronnyGorodEmergencyCodeSensor)

    entry.mock_state(hass, ConfigEntryState.SETUP_IN_PROGRESS)
    await sensor._async_refresh(write_state=True)
    api.http.get.assert_not_awaited()
    assert sensor._cancel_timer is not None

    entry.mock_state(hass, ConfigEntryState.LOADED)
    async_fire_time_changed(
        hass, dt_util.utcnow() + timedelta(seconds=INITIAL_REFRESH_DELAY_SECONDS + 0.1)
    )
    await hass.async_block_till_done()
    api.http.get.assert_awaited_once()
    assert hass.states.get(eid).state == "12121"  # type: ignore[union-attr]


@pytest.mark.parametrize(
    "absence_effect",
    [
        OperatorResponseError(
            500,
            endpoint=f"/rest/v1/temporal-codes?accessControlIds={_AC_1}",
            error_body={"errorCode": 6000, "errorMessage": "Not found"},
        ),
        _response([]),
    ],
)
async def test_sensor_clears_stale_code_when_action_gets_explicit_absence(
    hass: HomeAssistant, absence_effect: Any
) -> None:
    """Явное отсутствие кода в `get_temporal_code` (`500/6000` или `[]`) очищает сенсор."""
    effects: list[Any] = [
        _response([_item(_AC_1, code="33333")]),
        ClientError("temporary glitch"),
        absence_effect,
    ]
    api, entry = await _setup_entry(hass, http_get_side_effect=effects)
    lock_id = next(
        e.entity_id
        for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if e.domain == "lock"
    )
    eid = _emergency_entity_id(hass)

    await hass.services.async_call(
        DOMAIN, "get_temporal_code", {"entity_id": lock_id}, blocking=True, return_response=True
    )
    assert hass.states.get(eid).state == "33333"  # type: ignore[union-attr]

    # Транзиентный сетевой сбой в действии НЕ стирает закэшированный код сенсора.
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN, "get_temporal_code", {"entity_id": lock_id}, blocking=True, return_response=True
        )
    assert hass.states.get(eid).state == "33333"  # type: ignore[union-attr]

    # Явное отсутствие кода сбрасывает сенсор в unknown и ставит негативный кэш.
    with pytest.raises(HomeAssistantError) as exc_info:
        await hass.services.async_call(
            DOMAIN, "get_temporal_code", {"entity_id": lock_id}, blocking=True, return_response=True
        )
    assert exc_info.value.translation_key == "temporal_code_unavailable"
    assert hass.states.get(eid).state == STATE_UNKNOWN  # type: ignore[union-attr]
    assert api.http.get.await_count == 3


@pytest.mark.parametrize(
    "slow_result",
    [_response([_item(_AC_1, code="11111")]), ClientError("late timeout")],
)
async def test_sensor_discards_stale_inflight_refresh_superseded_by_action(
    hass: HomeAssistant, slow_result: Any
) -> None:
    """Устаревший фоновый запрос, обогнанный действием, не перетирает свежий код."""
    started = asyncio.Event()
    release = asyncio.Event()

    async def _get(_url: str) -> MagicMock:
        started.set()
        await release.wait()
        if isinstance(slow_result, Exception):
            raise slow_result
        return slow_result

    _api, _entry = await _setup_entry(hass, http_get_side_effect=_get)
    eid = _emergency_entity_id(hass)
    sensor = hass.data["entity_components"]["sensor"].get_entity(eid)
    assert isinstance(sensor, ElektronnyGorodEmergencyCodeSensor)

    async_fire_time_changed(
        hass, dt_util.utcnow() + timedelta(seconds=INITIAL_REFRESH_DELAY_SECONDS + 0.1)
    )
    await asyncio.wait_for(started.wait(), timeout=2.0)

    # Пока фоновый запрос в полёте, приходит более свежий ответ от действия.
    sensor._handle_external_code(
        {"code": "88888", "type": "BEWARD", "update_date": "2026-01-15 12:00:00.123456"}
    )
    assert hass.states.get(eid).state == "88888"  # type: ignore[union-attr]

    release.set()
    await hass.async_block_till_done()
    assert hass.states.get(eid).state == "88888"  # type: ignore[union-attr]


@pytest.mark.parametrize(
    "rel", ["strings.json", "translations/en.json", "translations/ru.json"]
)
def test_emergency_code_sensor_translations_complete(rel: str) -> None:
    """Сенсор `emergency_code` и его атрибуты переведены во всех трёх файлах."""
    root = Path(__file__).resolve().parents[1] / "custom_components" / DOMAIN
    data = json.loads((root / rel).read_text(encoding="utf-8"))
    sensor_t = data["entity"]["sensor"]["emergency_code"]
    assert sensor_t["name"]
    for attr in ("panel_type", "code_updated_at", "fetched_at"):
        assert sensor_t["state_attributes"][attr]["name"]
