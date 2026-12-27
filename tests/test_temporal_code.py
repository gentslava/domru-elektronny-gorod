"""Аварийный код домофона (`GET /rest/v1/temporal-codes`): транспорт и действие.

Контракт снят из APK 9.13.0 («Мой Дом» / «Умный Дом.ру», `c2c`/`k2c`) и
подтверждён живой пробой (`live-verified`, ADR-0006): голый JSON-массив
`[{"accessControlId", "code", "type", "updateDate"}]`.

В отличие от `create_home_invite` / `mh-temp-pass`, действие доступно
обычным пользователям HA и автоматизациям (как в мобильном приложении,
где аварийный код видят все участники дома, а не только владелец).
При этом сам код долгоживущий и НИКОГДА не попадает в состояние сущностей,
координатор, журнал или трассировки исключений (`SupportsResponse.ONLY`).
"""
from __future__ import annotations

import asyncio
import json
import logging
import traceback
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiohttp import ClientError, ClientResponse, StreamReader
from aiohttp.base_protocol import BaseProtocol

from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_READ_ONLY, GROUP_ID_USER
from homeassistant.core import Context, SupportsResponse
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceValidationError,
    Unauthorized,
    UnknownUser,
)
from homeassistant.helpers import entity_registry as er

from custom_components.elektronny_gorod.const import (
    CONF_ACCESS_TOKEN,
    CONF_OPERATOR_ID,
    CONF_REFRESH_TOKEN,
    CONF_USER_AGENT,
    DOMAIN,
)
from custom_components.elektronny_gorod.http import HTTP, OperatorResponseError
from custom_components.elektronny_gorod.temporal_code import async_query_temporal_code
from custom_components.elektronny_gorod.user_agent import UserAgent

_PLACE = "1000000"
_AC_ID = "12345"
_ENTRANCE_ID = "678"
_SERVICE = "get_temporal_code"
# ASCII-часовой для сквозных проверок на утечки через настоящий `http.py` (S-34).
_SECRET = "TEMPORAL-CODE-DO-NOT-LOG"


def _http(hass) -> HTTP:
    return HTTP(hass, UserAgent(), "AT", "RT", "1")


def _response(status: int = 200, payload: Any = None) -> MagicMock:
    response = MagicMock(spec=ClientResponse)
    response.status = status
    response.json = AsyncMock(return_value=payload)
    return response


def _wire_response(
    *,
    path: str,
    status: int = 200,
    payload: Any = None,
    content_type: str = "application/json",
) -> MagicMock:
    """Ответ уровня aiohttp с настоящим `StreamReader` для проверок через `http.py`."""
    from custom_components.elektronny_gorod.const import BASE_API_URL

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


def _temporal_item(
    ac_id: int | str = 12345,
    code: str = "54321",
    panel_type: str | None = "BEWARD",
    update_date: str | None = "2026-01-15 12:00:00.123456",
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "accessControlId": ac_id,
        "code": code,
    }
    if panel_type is not None:
        item["type"] = panel_type
    if update_date is not None:
        item["updateDate"] = update_date
    return item


# ─── Транспорт (`temporal_code.async_query_temporal_code`) ────────────────────


async def test_query_temporal_code_matches_requested_id_from_bare_list(hass) -> None:
    """`rest/v1/temporal-codes` отдаёт голый массив; выбирается элемент нужного id."""
    http = _http(hass)
    target = _temporal_item(ac_id=12345, code="54321")
    http.get = AsyncMock(
        return_value=_response(
            200,
            [
                "junk",
                {"accessControlId": True, "code": "00000"},
                _temporal_item(ac_id=99999, code="11111"),
                target,
            ],
        )
    )
    assert await async_query_temporal_code(http, _AC_ID) == target
    assert http.get.await_args is not None
    assert http.get.await_args.args == (
        "/rest/v1/temporal-codes?accessControlIds=12345",
    )


async def test_query_temporal_code_escapes_query_and_accepts_data_wrapper(hass) -> None:
    """Query экранируется через `urlencode`; обёртка `{"data": [...]}` тоже принимается."""
    http = _http(hass)
    item = _temporal_item(ac_id="1&extra=2", code="77777")
    http.get = AsyncMock(return_value=_response(200, {"data": [item]}))
    assert await async_query_temporal_code(http, "1&extra=2") == item
    assert http.get.await_args is not None
    assert http.get.await_args.args == (
        "/rest/v1/temporal-codes?accessControlIds=1%26extra%3D2",
    )


@pytest.mark.parametrize(
    "payload",
    [
        [],
        [_temporal_item(ac_id=99999)],
        {"data": []},
        "not-a-list",
        None,
    ],
)
async def test_query_temporal_code_missing_or_unexpected_payload_is_empty(
    hass, payload: Any
) -> None:
    http = _http(hass)
    http.get = AsyncMock(return_value=_response(200, payload))
    assert await async_query_temporal_code(http, _AC_ID) == {}


async def test_query_temporal_code_rejects_binary_response(hass) -> None:
    http = _http(hass)
    http.get = AsyncMock(return_value=b"bytes")
    with pytest.raises(TypeError):
        await async_query_temporal_code(http, _AC_ID)


async def test_temporal_code_never_reaches_journal_through_wire(
    hass, monkeypatch, caplog
) -> None:
    """Аварийный код из сырого `StreamReader` не попадает в debug-лог `http.py` (S-34)."""
    caplog.set_level(logging.DEBUG)
    session = MagicMock()
    session.get = AsyncMock(
        return_value=_wire_response(
            path=f"/rest/v1/temporal-codes?accessControlIds={_AC_ID}",
            payload=[_temporal_item(ac_id=int(_AC_ID), code=_SECRET)],
        )
    )
    monkeypatch.setattr(
        "custom_components.elektronny_gorod.http.async_get_clientsession",
        lambda _hass: session,
    )
    http = _http(hass)

    item = await async_query_temporal_code(http, _AC_ID)
    assert item["code"] == _SECRET
    assert _SECRET not in caplog.text


async def test_temporal_code_error_response_never_leaks_through_wire(
    hass, monkeypatch, caplog
) -> None:
    """Отказ `temporal-codes` освобождает ответ и не светит тело в логах/str/traceback."""
    caplog.set_level(logging.DEBUG)
    err_response = _wire_response(
        path=f"/rest/v1/temporal-codes?accessControlIds={_AC_ID}",
        status=500,
        payload={"errorCode": 6000, "errorMessage": f"err {_SECRET}"},
    )
    session = MagicMock()
    session.get = AsyncMock(return_value=err_response)
    monkeypatch.setattr(
        "custom_components.elektronny_gorod.http.async_get_clientsession",
        lambda _hass: session,
    )
    http = _http(hass)

    with pytest.raises(OperatorResponseError) as exc_info:
        await async_query_temporal_code(http, _AC_ID)

    err = exc_info.value
    err_response.release.assert_called_once_with()
    formatted_tb = "".join(traceback.format_exception(err))
    assert _SECRET not in caplog.text
    assert _SECRET not in str(err)
    assert _SECRET not in repr(err)
    assert _SECRET not in formatted_tb


# ─── Действие `elektronny_gorod.get_temporal_code` ────────────────────────────


async def _setup_with_lock(
    hass,
    *,
    subscriber: str = "S1",
    place_id: str = _PLACE,
    ac_id: str = _AC_ID,
    entrance_id: str | None = _ENTRANCE_ID,
    temporal_items: list[dict[str, Any]] | None = None,
) -> tuple[MagicMock, Any, str]:
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    ua = UserAgent()
    ua.operator_id = "1"
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        unique_id=f"test_unique_subscriber_{subscriber}",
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
    access_control: dict[str, Any] = {
        "id": int(ac_id),
        "name": f"Подъезд {subscriber}",
        "allowOpen": True,
        "allowVideo": False,
        "entrances": (
            [{"id": int(entrance_id), "name": f"Подъезд {subscriber}", "allowOpen": True}]
            if entrance_id
            else []
        ),
    }
    items = (
        temporal_items
        if temporal_items is not None
        else [_temporal_item(ac_id=int(ac_id), code="54321")]
    )
    with patch(
        "custom_components.elektronny_gorod.coordinator.ElektronnyGorodAPI"
    ) as cls:
        api = cls.return_value
        api.http = MagicMock()
        api.http.get = AsyncMock(return_value=_response(200, items))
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
        api.query_access_controls = AsyncMock(return_value=[access_control])
        api.query_cameras = AsyncMock(return_value=[])
        api.query_sections = AsyncMock(return_value=[])
        api.query_public_cameras = AsyncMock(return_value=[])
        api.query_screens_settings = AsyncMock(return_value={})
        api.query_dnd_settings = AsyncMock(return_value=[])
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    registry = er.async_get(hass)
    lock_entity = next(
        e.entity_id
        for e in er.async_entries_for_config_entry(registry, entry.entry_id)
        if e.domain == "lock"
    )
    return api, entry, lock_entity


async def test_service_registered_before_any_entry_loads(hass) -> None:
    """Bronze `action-setup`: действие доступно сразу после `async_setup`, до загрузки записей."""
    from custom_components.elektronny_gorod import SERVICE_GET_TEMPORAL_CODE, async_setup

    assert await async_setup(hass, {})
    assert hass.services.has_service(DOMAIN, SERVICE_GET_TEMPORAL_CODE)


async def test_service_is_response_only(hass) -> None:
    """Действие зарегистрировано как `SupportsResponse.ONLY`."""
    api_mock, _entry, lock_id = await _setup_with_lock(hass)
    assert (
        hass.services.async_services_for_domain(DOMAIN)[_SERVICE].supports_response
        is SupportsResponse.ONLY
    )
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            _SERVICE,
            {"entity_id": lock_id},
            blocking=True,
            return_response=False,
        )
    api_mock.http.get.assert_not_awaited()


async def test_service_returns_code_for_household_admin_and_automation(
    hass, caplog
) -> None:
    """Код доступен домочадцу с правом на замок, админу и автоматизации, без следов в HA."""
    caplog.set_level(logging.DEBUG)
    api, entry, lock_id = await _setup_with_lock(
        hass,
        temporal_items=[
            _temporal_item(
                ac_id=int(_AC_ID),
                code=_SECRET,
                panel_type="BEWARD",
                update_date="2026-01-15 12:00:00.123456",
            )
        ],
    )

    owner = await hass.auth.async_create_user("Owner", group_ids=[GROUP_ID_ADMIN])
    family = await hass.auth.async_create_user("Family", group_ids=[GROUP_ID_USER])
    assert owner.is_admin
    assert not family.is_admin

    resp_user = await hass.services.async_call(
        DOMAIN,
        _SERVICE,
        {"entity_id": lock_id},
        blocking=True,
        return_response=True,
        context=Context(user_id=family.id),
    )
    assert resp_user == {
        "code": _SECRET,
        "type": "BEWARD",
        "update_date": "2026-01-15 12:00:00.123456",
    }

    resp_admin = await hass.services.async_call(
        DOMAIN,
        _SERVICE,
        {"entity_id": lock_id},
        blocking=True,
        return_response=True,
        context=Context(user_id=owner.id),
    )
    assert resp_admin == resp_user

    resp_auto = await hass.services.async_call(
        DOMAIN,
        _SERVICE,
        {"entity_id": lock_id},
        blocking=True,
        return_response=True,
        context=Context(user_id=None),
    )
    assert resp_auto == resp_user
    assert api.http.get.await_count == 3
    api.http.get.assert_awaited_with(
        f"/rest/v1/temporal-codes?accessControlIds={_AC_ID}"
    )

    # Код синхронизирован только в сенсор аварийного кода этого домофона,
    # и не осел в логах интеграции, прочих сущностях, coordinator/entry и diagnostics.
    from custom_components.elektronny_gorod.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    emergency_sensor_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{DOMAIN}_emergency_code_{_PLACE}_{_AC_ID}"
    )
    assert emergency_sensor_id is not None
    sensor_state = hass.states.get(emergency_sensor_id)
    assert sensor_state is not None
    assert sensor_state.state == _SECRET
    assert sensor_state.attributes["panel_type"] == "BEWARD"
    assert sensor_state.attributes["code_updated_at"] == "2026-01-15 12:00:00.123456"
    assert sensor_state.attributes["fetched_at"] is not None

    integration_logs = "\n".join(
        r.getMessage()
        for r in caplog.records
        if r.name.startswith("custom_components.elektronny_gorod")
    )
    assert _SECRET not in integration_logs
    for st in hass.states.async_all():
        if st.entity_id == emergency_sensor_id:
            continue
        assert _SECRET not in st.state
        assert _SECRET not in str(st.attributes)
    assert _SECRET not in str(entry.data)
    assert _SECRET not in str(entry.runtime_data.data)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert _SECRET not in json.dumps(diag, ensure_ascii=False)


@pytest.mark.parametrize(
    "group_ids",
    [[GROUP_ID_READ_ONLY], []],
)
async def test_service_denies_user_without_lock_control_permission(
    hass, group_ids: list[str]
) -> None:
    """Пользователь без `POLICY_CONTROL` на замок получает `Unauthorized` до запроса к оператору."""
    api, _entry, lock_id = await _setup_with_lock(hass)
    await hass.auth.async_create_user("Owner", group_ids=[GROUP_ID_ADMIN])
    restricted = await hass.auth.async_create_user("Guest", group_ids=group_ids)
    assert not restricted.is_admin

    for target_entity in (lock_id, "lock.does_not_exist"):
        with pytest.raises(Unauthorized):
            await hass.services.async_call(
                DOMAIN,
                _SERVICE,
                {"entity_id": target_entity},
                blocking=True,
                return_response=True,
                context=Context(user_id=restricted.id),
            )

    api.http.get.assert_not_awaited()


async def test_service_rejects_unknown_user(hass) -> None:
    """Удалённый или неизвестный `user_id` отклоняется `UnknownUser` до обращения к оператору."""
    api, _entry, lock_id = await _setup_with_lock(hass)
    with pytest.raises(UnknownUser):
        await hass.services.async_call(
            DOMAIN,
            _SERVICE,
            {"entity_id": lock_id},
            blocking=True,
            return_response=True,
            context=Context(user_id="ghost-user-id"),
        )
    api.http.get.assert_not_awaited()


async def test_service_handles_main_entrance_without_entrance_id_and_missing_optional_fields(
    hass,
) -> None:
    """Домофон без `entrances` (entrance_id=None) и ответ без `type`/`updateDate`."""
    api, _entry, lock_id = await _setup_with_lock(
        hass,
        entrance_id=None,
        temporal_items=[{"accessControlId": int(_AC_ID), "code": "98765", "type": 123}],
    )
    resp = await hass.services.async_call(
        DOMAIN,
        _SERVICE,
        {"entity_id": lock_id},
        blocking=True,
        return_response=True,
    )
    assert resp == {"code": "98765", "type": None, "update_date": None}
    api.http.get.assert_awaited_once_with(
        f"/rest/v1/temporal-codes?accessControlIds={_AC_ID}"
    )


async def test_service_routes_structurally_between_two_accounts(hass) -> None:
    """Замок одного аккаунта всегда бьёт в API именно своей записи."""
    api1, _e1, lock1 = await _setup_with_lock(
        hass,
        subscriber="S1",
        place_id="1001",
        ac_id="111",
        temporal_items=[_temporal_item(ac_id=111, code="11111")],
    )
    api2, _e2, lock2 = await _setup_with_lock(
        hass,
        subscriber="S2",
        place_id="2002",
        ac_id="222",
        temporal_items=[_temporal_item(ac_id=222, code="22222")],
    )

    resp1 = await hass.services.async_call(
        DOMAIN,
        _SERVICE,
        {"entity_id": lock1},
        blocking=True,
        return_response=True,
    )
    assert resp1["code"] == "11111"
    api1.http.get.assert_awaited_once_with("/rest/v1/temporal-codes?accessControlIds=111")
    api2.http.get.assert_not_awaited()

    resp2 = await hass.services.async_call(
        DOMAIN,
        _SERVICE,
        {"entity_id": lock2},
        blocking=True,
        return_response=True,
    )
    assert resp2["code"] == "22222"
    api2.http.get.assert_awaited_once_with("/rest/v1/temporal-codes?accessControlIds=222")
    api1.http.get.assert_awaited_once()


async def test_service_rejects_foreign_or_non_lock_entity(hass) -> None:
    """Несуществующий id, чужой замок и не-замок интеграции → `temporal_code_not_a_lock`."""
    api, entry, _lock_id = await _setup_with_lock(hass)
    registry = er.async_get(hass)
    foreign_lock = registry.async_get_or_create(
        "lock", "other_integration", "foreign_1"
    ).entity_id
    our_sensor = next(
        e.entity_id
        for e in er.async_entries_for_config_entry(registry, entry.entry_id)
        if e.domain == "sensor"
    )

    for bad_id in ("lock.does_not_exist", foreign_lock, our_sensor):
        with pytest.raises(ServiceValidationError) as exc_info:
            await hass.services.async_call(
                DOMAIN,
                _SERVICE,
                {"entity_id": bad_id},
                blocking=True,
                return_response=True,
            )
        assert exc_info.value.translation_key == "temporal_code_not_a_lock"

    api.http.get.assert_not_awaited()


async def test_service_rejects_unloaded_entry(hass) -> None:
    """Сущность выгруженной записи → `integration_not_loaded`."""
    api, entry, lock_id = await _setup_with_lock(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    with pytest.raises(ServiceValidationError) as exc_info:
        await hass.services.async_call(
            DOMAIN,
            _SERVICE,
            {"entity_id": lock_id},
            blocking=True,
            return_response=True,
        )
    assert exc_info.value.translation_key == "integration_not_loaded"
    api.http.get.assert_not_awaited()


async def test_service_unavailable_when_lock_absent_from_coordinator(hass) -> None:
    """Устаревший замок в реестре без совпадения в coordinator.data → `temporal_code_unavailable`."""
    api, entry, lock_id = await _setup_with_lock(hass)
    entry.runtime_data.data = {
        "locks": [
            {"place_id": None, "access_control_id": None},
            {"place_id": _PLACE, "access_control_id": "99999", "entrance_id": "1"},
        ]
    }

    with pytest.raises(HomeAssistantError) as exc_info:
        await hass.services.async_call(
            DOMAIN,
            _SERVICE,
            {"entity_id": lock_id},
            blocking=True,
            return_response=True,
        )
    assert exc_info.value.translation_key == "temporal_code_unavailable"
    api.http.get.assert_not_awaited()


@pytest.mark.parametrize(
    "items",
    [
        [],
        [{"accessControlId": 12345, "code": ""}],
        [{"accessControlId": 12345, "code": "   "}],
        [{"accessControlId": 12345, "code": 12345}],
    ],
)
async def test_service_unavailable_when_operator_returns_empty_or_invalid_code(
    hass, items: list[dict[str, Any]]
) -> None:
    _api_mock, _entry, lock_id = await _setup_with_lock(hass, temporal_items=items)
    with pytest.raises(HomeAssistantError) as exc_info:
        await hass.services.async_call(
            DOMAIN,
            _SERVICE,
            {"entity_id": lock_id},
            blocking=True,
            return_response=True,
        )
    assert exc_info.value.translation_key == "temporal_code_unavailable"


async def test_service_maps_operator_500_code_6000_to_unavailable(hass) -> None:
    """Живая проба: 500 + `errorCode: 6000` (нет кода/неизвестный id) → `temporal_code_unavailable`."""
    api, _entry, lock_id = await _setup_with_lock(hass)
    api.http.get = AsyncMock(
        side_effect=OperatorResponseError(
            500,
            endpoint=f"/rest/v1/temporal-codes?accessControlIds={_AC_ID}",
            error_body={"errorCode": 6000, "errorMessage": "Not found"},
        )
    )
    with pytest.raises(HomeAssistantError) as exc_info:
        await hass.services.async_call(
            DOMAIN,
            _SERVICE,
            {"entity_id": lock_id},
            blocking=True,
            return_response=True,
        )
    assert exc_info.value.translation_key == "temporal_code_unavailable"


@pytest.mark.parametrize(
    "error",
    [
        OperatorResponseError(
            500,
            endpoint=f"/rest/v1/temporal-codes?accessControlIds={_AC_ID}",
            error_body={"errorCode": 9999, "errorMessage": "Internal"},
        ),
        OperatorResponseError(
            401,
            endpoint=f"/rest/v1/temporal-codes?accessControlIds={_AC_ID}",
        ),
        ClientError("connection reset"),
        TimeoutError(),
        ValueError("bad json"),
    ],
)
async def test_service_maps_transport_and_other_errors_to_request_failed(
    hass, error: Exception
) -> None:
    """Сетевые сбои, таймаут, битый JSON и прочие HTTP-коды → `temporal_code_request_failed`."""
    api, _entry, lock_id = await _setup_with_lock(hass)
    api.http.get = AsyncMock(side_effect=error)

    with pytest.raises(HomeAssistantError) as exc_info:
        await hass.services.async_call(
            DOMAIN,
            _SERVICE,
            {"entity_id": lock_id},
            blocking=True,
            return_response=True,
        )
    assert exc_info.value.translation_key == "temporal_code_request_failed"


@pytest.mark.parametrize("rel", ["strings.json", "translations/en.json", "translations/ru.json"])
def test_temporal_code_translations_complete(rel: str) -> None:
    """Сервис `get_temporal_code` и все его исключения переведены в трёх файлах."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "custom_components" / DOMAIN
    data = json.loads((root / rel).read_text(encoding="utf-8"))
    svc = data["services"][_SERVICE]
    assert svc["name"]
    assert svc["description"]
    assert svc["fields"]["entity_id"]["name"]
    assert svc["fields"]["entity_id"]["description"]
    for key in (
        "temporal_code_not_a_lock",
        "temporal_code_unavailable",
        "temporal_code_request_failed",
    ):
        assert data["exceptions"][key]["message"]
