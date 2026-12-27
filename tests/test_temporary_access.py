"""Временный доступ по ссылке к выбранным дверям (A-118): транспорт и действия.

Контракт снят из кода «Мой Дом» (static-only, ADR-0006); чтение сроков и
объектов подтверждено живой пробой, создание ждёт подключения услуги на
адресе. Как и у приглашения в дом, проверяется не только happy path, но и
то, чего не происходит: ссылка (`sharedLinkMessage`) не оседает в журнале
и не отдаётся в списке, действия не достаются не-администратору, 404
(услуга не подключена) становится внятным отказом, а отзыв подтверждается
повторным чтением, а не кодом ответа.
"""
from __future__ import annotations

import asyncio
import json
import logging
import traceback
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiohttp import ClientResponse, StreamReader
from aiohttp.base_protocol import BaseProtocol

from homeassistant.core import Context, SupportsResponse
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceValidationError,
    Unauthorized,
)

from custom_components.elektronny_gorod.api import ElektronnyGorodAPI
from custom_components.elektronny_gorod.const import (
    CONF_ACCESS_TOKEN,
    CONF_OPERATOR_ID,
    CONF_REFRESH_TOKEN,
    CONF_USER_AGENT,
    DOMAIN,
)
from custom_components.elektronny_gorod.device import place_device_id
from custom_components.elektronny_gorod.http import OperatorResponseError
from custom_components.elektronny_gorod.user_agent import UserAgent

_PLACE = "1000000"
_TTLS = [3600, 14400, 43200, 86400]
_CONTROLS = [
    {"id": 11, "name": "Калитка", "roleName": "r", "externalId": "e1"},
    {"id": 22, "name": "Подъезд", "roleName": "r", "externalId": "e2"},
]
# Часовой ASCII: кириллица экранировалась бы в `\uXXXX`, и проверка «нет в
# тексте» прошла бы над самой утечкой.
_SECRET = "TEMP-PASS-LINK-DO-NOT-LOG"


def _api(hass) -> ElektronnyGorodAPI:
    return ElektronnyGorodAPI(hass, UserAgent())


def _response(status: int = 200, payload: Any = None) -> MagicMock:
    response = MagicMock(spec=ClientResponse)
    response.status = status
    response.json = AsyncMock(return_value=payload)
    return response


def _pass(pass_id: int = 7, message: str = "link") -> dict[str, Any]:
    return {
        "id": pass_id,
        "sharedLinkMessage": message,
        "status": "ACTIVE",
        "expiredAt": 1000000,
        "availableAccessControl": [{"id": 11, "name": "Калитка", "roleName": "r"}],
    }


# ─── Транспорт (методы API поверх подменённого http) ──────────────────────────


async def test_ttls_parsed_as_ints(hass) -> None:
    """`time-to-life` возвращает голый массив секунд; булевы не в счёт."""
    api = _api(hass)
    api.http.get = AsyncMock(return_value=_response(200, [3600, 14400.0, True, "x"]))
    assert await api.query_temp_access_ttls(_PLACE) == [3600, 14400]


async def test_controls_keep_only_objects(hass) -> None:
    api = _api(hass)
    api.http.get = AsyncMock(return_value=_response(200, [*_CONTROLS, "junk"]))
    assert await api.query_temp_access_controls(_PLACE) == _CONTROLS


async def test_list_endpoint_accepts_bare_array_and_data_wrapper(hass) -> None:
    """Эндпоинт отдаёт голый массив; обёртка `data` тоже принимается."""
    api = _api(hass)
    api.http.get = AsyncMock(return_value=_response(200, {"data": [_pass()]}))
    assert await api.query_temp_passes(_PLACE) == [_pass()]
    api.http.get = AsyncMock(return_value=_response(200, "not-a-list"))
    assert await api.query_temp_passes(_PLACE) == []


async def test_create_sends_exact_body(hass) -> None:
    """Тело POST — ровно `{placeId:int, ttl, accessControlIds}`."""
    api = _api(hass)
    api.http.post = AsyncMock(return_value=_response(200, _pass()))
    created = await api.create_temp_pass(_PLACE, 3600, [11, 22])
    assert created == _pass()
    assert api.http.post.await_args is not None
    url, body = api.http.post.await_args.args
    assert url == "/api/mh-temp-pass/mobile/v1/rest/v1/temp-passes"
    assert json.loads(body) == {"placeId": 1000000, "ttl": 3600, "accessControlIds": [11, 22]}


async def test_create_non_object_200_is_empty(hass) -> None:
    """Массив/скаляр на 200 не роняет `AttributeError`, а даёт пусто."""
    api = _api(hass)
    api.http.post = AsyncMock(return_value=_response(200, []))
    assert await api.create_temp_pass(_PLACE, 3600, [11]) == {}


async def test_create_rejects_binary_response(hass) -> None:
    """Если http отдал байты (binary-ветка), это не ответ — явный отказ."""
    api = _api(hass)
    api.http.post = AsyncMock(return_value=b"bytes")
    with pytest.raises(TypeError):
        await api.create_temp_pass(_PLACE, 3600, [11])


async def test_list_rejects_binary_response(hass) -> None:
    api = _api(hass)
    api.http.get = AsyncMock(return_value=b"bytes")
    with pytest.raises(TypeError):
        await api.query_temp_passes(_PLACE)


async def test_delete_sends_place_body(hass) -> None:
    """DELETE идёт с телом `{placeId}` — мирроринг приложения."""
    api = _api(hass)
    api.http.delete = AsyncMock(return_value=_response(200, None))
    await api.delete_temp_pass(_PLACE, 7)
    assert api.http.delete.await_args is not None
    url, body = api.http.delete.await_args.args
    assert url == "/api/mh-temp-pass/mobile/v1/rest/v1/temp-passes/7"
    assert json.loads(body) == {"placeId": 1000000}


def _wire_response(
    *,
    method: str,
    path: str,
    status: int = 200,
    payload: Any = None,
    content_type: str = "application/json",
) -> MagicMock:
    """Ответ уровня aiohttp с настоящим `StreamReader` сырых байт для проверок через `http.py`."""
    from custom_components.elektronny_gorod.const import BASE_API_URL

    raw = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    stream = StreamReader(
        MagicMock(spec=BaseProtocol),
        limit=2**16,
        loop=asyncio.get_running_loop(),
    )
    stream.feed_data(raw)
    stream.feed_eof()

    response = MagicMock(spec=ClientResponse)
    response.url = f"https://{BASE_API_URL}{path}"
    response.method = method
    response.status = status
    response.reason = "OK" if 200 <= status < 300 else "Error"
    response.ok = 200 <= status < 300
    response.headers = {"Content-Type": content_type, "Content-Length": str(len(raw))}
    response.content = stream

    async def _read() -> bytes:
        return await stream.read()

    async def _text() -> str:
        return (await _read()).decode("utf-8")

    async def _json(**_kwargs: Any) -> Any:
        data = await _read()
        return json.loads(data) if data else None

    response.read = AsyncMock(side_effect=_read)
    response.text = AsyncMock(side_effect=_text)
    response.json = AsyncMock(side_effect=_json)
    return response


async def test_delete_temp_pass_releases_response(hass, monkeypatch) -> None:
    """Успешный отзыв временного доступа освобождает ответ (A-141)."""
    delete_response = _wire_response(
        method="DELETE",
        path="/api/mh-temp-pass/mobile/v1/rest/v1/temp-passes/7",
    )
    session = MagicMock()
    session.delete = AsyncMock(return_value=delete_response)
    monkeypatch.setattr(
        "custom_components.elektronny_gorod.http.async_get_clientsession",
        lambda _hass: session,
    )
    api = _api(hass)

    assert await api.delete_temp_pass(_PLACE, 7) is None

    session.delete.assert_awaited_once()
    delete_response.release.assert_called_once_with()


@pytest.mark.parametrize("via", ["create", "list"])
async def test_temp_pass_link_never_reaches_journal_through_wire(
    hass, monkeypatch, caplog, via: str
) -> None:
    """Ссылка временного доступа (сырые байты `StreamReader`) не утекает в debug-лог `http.py` (S-34)."""
    link_message = f"Временный доступ: https://example.invalid/pass?code={_SECRET}"
    pass_item = {**_pass(message=link_message), "link": f"https://example.invalid/direct/{_SECRET}"}
    caplog.set_level(logging.DEBUG)
    session = MagicMock()
    if via == "create":
        session.post = AsyncMock(
            return_value=_wire_response(
                method="POST",
                path="/api/mh-temp-pass/mobile/v1/rest/v1/temp-passes",
                payload=pass_item,
            )
        )
    else:
        session.get = AsyncMock(
            return_value=_wire_response(
                method="GET",
                path=f"/api/mh-temp-pass/mobile/v1/rest/v1/temp-passes?placeId={_PLACE}",
                payload=[pass_item],
            )
        )
    monkeypatch.setattr(
        "custom_components.elektronny_gorod.http.async_get_clientsession",
        lambda _hass: session,
    )
    api = _api(hass)

    if via == "create":
        created = await api.create_temp_pass(_PLACE, 3600, [11])
        assert _SECRET in created["sharedLinkMessage"]
        assert _SECRET in created["link"]
    else:
        passes = await api.query_temp_passes(_PLACE)
        assert _SECRET in passes[0]["sharedLinkMessage"]
        assert _SECRET in passes[0]["link"]

    assert _SECRET not in caplog.text


async def test_temp_pass_error_response_never_leaks_link_through_wire(
    hass, monkeypatch, caplog
) -> None:
    """Отказ `mh-temp-pass` с `sharedLinkMessage`/`link` в сыром `StreamReader` не утекает (S-34)."""
    caplog.set_level(logging.DEBUG)
    err_response = _wire_response(
        method="POST",
        path="/api/mh-temp-pass/mobile/v1/rest/v1/temp-passes",
        status=500,
        payload={
            "errorCode": "500",
            "sharedLinkMessage": f"https://example.invalid/{_SECRET}",
            "link": f"https://example.invalid/alt/{_SECRET}",
        },
    )
    session = MagicMock()
    session.post = AsyncMock(return_value=err_response)
    monkeypatch.setattr(
        "custom_components.elektronny_gorod.http.async_get_clientsession",
        lambda _hass: session,
    )
    api = _api(hass)

    with pytest.raises(OperatorResponseError) as exc_info:
        await api.create_temp_pass(_PLACE, 3600, [11])

    err = exc_info.value
    err_response.release.assert_called_once_with()
    assert err.error_body is not None and _SECRET in err.error_body["sharedLinkMessage"]
    formatted_tb = "".join(traceback.format_exception(err))
    assert _SECRET not in caplog.text
    assert _SECRET not in str(err)
    assert _SECRET not in repr(err)
    assert _SECRET not in formatted_tb


# ─── Действия ─────────────────────────────────────────────────────────────────


async def _setup(hass, *, subscriber: str = "S1") -> tuple[MagicMock, Any]:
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
    with patch(
        "custom_components.elektronny_gorod.coordinator.ElektronnyGorodAPI"
    ) as cls:
        api = cls.return_value
        api.http = AsyncMock()
        api.query_places = AsyncMock(return_value=[{
            "subscriber": {"id": subscriber, "accountId": f"A{subscriber}", "name": "T"},
            "place": {"id": _PLACE, "address": "addr"},
        }])
        api.query_balance = AsyncMock(return_value={})
        api.query_access_controls = AsyncMock(return_value=[])
        api.query_cameras = AsyncMock(return_value=[])
        api.query_sections = AsyncMock(return_value=[])
        api.query_public_cameras = AsyncMock(return_value=[])
        api.query_screens_settings = AsyncMock(return_value={})
        api.query_dnd_settings = AsyncMock(return_value=[])
        api.query_temp_access_ttls = AsyncMock(return_value=list(_TTLS))
        api.query_temp_access_controls = AsyncMock(return_value=list(_CONTROLS))
        api.query_temp_passes = AsyncMock(return_value=[])
        api.create_temp_pass = AsyncMock(return_value=_pass())
        api.delete_temp_pass = AsyncMock(return_value=None)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return api, entry


def _place(hass, entry) -> str:
    device_id = place_device_id(hass, entry.entry_id, _PLACE)
    assert device_id, "устройство адреса не создано"
    return device_id


async def _user(hass, *, admin: bool = True):
    await hass.auth.async_create_user("Владелец", group_ids=["system-admin"])
    user = await hass.auth.async_create_user(
        "Кто-то", group_ids=["system-admin" if admin else "system-users"]
    )
    assert user.is_admin is admin
    return user


async def _call(hass, service: str, data: dict, *, response: bool = True) -> Any:
    user = await _user(hass, admin=True)
    return await hass.services.async_call(
        DOMAIN, service, data, blocking=True,
        return_response=response, context=Context(user_id=user.id),
    )


def _client_error(status: int) -> OperatorResponseError:
    return OperatorResponseError(status)


async def test_create_returns_message_without_link_fields_leaking(hass) -> None:
    api, entry = await _setup(hass)
    api.create_temp_pass = AsyncMock(return_value=_pass(message=_SECRET))
    result = await _call(
        hass, "create_temporary_access",
        {"device_id": _place(hass, entry), "ttl": 3600, "access_control_ids": [11]},
    )
    assert result == {"message": _SECRET, "expires_at": 1000000, "status": "ACTIVE"}
    api.create_temp_pass.assert_awaited_once_with(_PLACE, 3600, [11])


async def test_create_defaults_to_all_controls(hass) -> None:
    """Без явного списка доступ выдаётся всем доступным объектам адреса."""
    api, entry = await _setup(hass)
    await _call(hass, "create_temporary_access", {"device_id": _place(hass, entry), "ttl": 3600})
    api.create_temp_pass.assert_awaited_once_with(_PLACE, 3600, [11, 22])


@pytest.mark.parametrize(("sent", "granted"), [(None, [11, 22]), (22, [22]), ("22", [22])])
async def test_create_accepts_ui_shapes_of_controls(hass, sent, granted) -> None:
    """Форма действия шлёт `null` для пустого поля и скаляр для одного объекта."""
    api, entry = await _setup(hass)
    await _call(
        hass, "create_temporary_access",
        {"device_id": _place(hass, entry), "ttl": 3600, "access_control_ids": sent},
    )
    assert api.create_temp_pass.await_args is not None
    assert api.create_temp_pass.await_args.args[2] == granted


async def test_create_rejects_unknown_ttl(hass) -> None:
    api, entry = await _setup(hass)
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, "create_temporary_access", {"device_id": _place(hass, entry), "ttl": 999})
    assert err.value.translation_key == "temp_access_bad_ttl"
    api.create_temp_pass.assert_not_awaited()


async def test_create_rejects_unknown_control(hass) -> None:
    api, entry = await _setup(hass)
    with pytest.raises(ServiceValidationError) as err:
        await _call(
            hass, "create_temporary_access",
            {"device_id": _place(hass, entry), "ttl": 3600, "access_control_ids": [999]},
        )
    assert err.value.translation_key == "temp_access_bad_control"
    api.create_temp_pass.assert_not_awaited()


async def test_create_refuses_when_no_controls(hass) -> None:
    api, entry = await _setup(hass)
    api.query_temp_access_controls = AsyncMock(return_value=[])
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, "create_temporary_access", {"device_id": _place(hass, entry), "ttl": 3600})
    assert err.value.translation_key == "temp_access_no_controls"


async def test_create_404_is_not_connected(hass) -> None:
    """Услуга не подключена на адресе → внятный отказ, не «неизвестная ошибка»."""
    api, entry = await _setup(hass)
    api.create_temp_pass = AsyncMock(side_effect=_client_error(404))
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, "create_temporary_access", {"device_id": _place(hass, entry), "ttl": 3600})
    assert err.value.translation_key == "temp_access_not_connected"


async def test_create_other_error_is_request_failed(hass) -> None:
    api, entry = await _setup(hass)
    api.create_temp_pass = AsyncMock(side_effect=_client_error(500))
    with pytest.raises(HomeAssistantError) as err:
        await _call(hass, "create_temporary_access", {"device_id": _place(hass, entry), "ttl": 3600})
    assert err.value.translation_key == "temp_access_request_failed"


async def test_create_timeout_is_request_failed(hass) -> None:
    """Общий бюджет запроса aiohttp выражает `TimeoutError` (не `ClientError`)."""
    api, entry = await _setup(hass)
    api.create_temp_pass = AsyncMock(side_effect=TimeoutError)
    with pytest.raises(HomeAssistantError) as err:
        await _call(hass, "create_temporary_access", {"device_id": _place(hass, entry), "ttl": 3600})
    assert err.value.translation_key == "temp_access_request_failed"


async def test_create_empty_link_is_refused(hass) -> None:
    api, entry = await _setup(hass)
    api.create_temp_pass = AsyncMock(return_value={"status": "ACTIVE"})
    with pytest.raises(HomeAssistantError) as err:
        await _call(hass, "create_temporary_access", {"device_id": _place(hass, entry), "ttl": 3600})
    assert err.value.translation_key == "temp_access_empty"


async def test_create_requires_admin(hass) -> None:
    api, entry = await _setup(hass)
    user = await _user(hass, admin=False)
    ctx = Context(user_id=user.id)
    with pytest.raises(Unauthorized) as err:
        await hass.services.async_call(
            DOMAIN,
            "create_temporary_access",
            {"device_id": _place(hass, entry), "ttl": 3600},
            blocking=True,
            return_response=True,
            context=ctx,
        )
    assert err.value.context is ctx
    assert err.value.user_id == user.id
    api.create_temp_pass.assert_not_awaited()


async def test_create_rejects_non_place_device(hass) -> None:
    api, entry = await _setup(hass)
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, "create_temporary_access", {"device_id": "not-a-device", "ttl": 3600})
    assert err.value.translation_key == "invite_not_a_place"


async def test_create_is_response_only(hass) -> None:
    await _setup(hass)
    assert (
        hass.services.async_services_for_domain(DOMAIN)["create_temporary_access"].supports_response
        is SupportsResponse.ONLY
    )


async def test_create_link_never_logged(hass, caplog) -> None:
    api, entry = await _setup(hass)
    api.create_temp_pass = AsyncMock(return_value=_pass(message=_SECRET))
    with caplog.at_level(logging.DEBUG):
        await _call(
            hass, "create_temporary_access",
            {"device_id": _place(hass, entry), "ttl": 3600, "access_control_ids": [11]},
        )
    assert _SECRET not in caplog.text


# ─── Список и отзыв ───────────────────────────────────────────────────────────


async def test_list_never_returns_the_link(hass) -> None:
    """Список — для управления: отдаёт состав, но не `sharedLinkMessage`."""
    api, entry = await _setup(hass)
    api.query_temp_passes = AsyncMock(return_value=[_pass(message=_SECRET)])
    result = await _call(hass, "list_temporary_access", {"device_id": _place(hass, entry)})
    assert result == {
        "available_access_controls": [
            {"id": 11, "name": "Калитка"},
            {"id": 22, "name": "Подъезд"},
        ],
        "passes": [
            {
                "id": 7,
                "status": "ACTIVE",
                "expires_at": 1000000,
                "access_controls": [{"id": 11, "name": "Калитка"}],
            }
        ],
    }
    assert _SECRET not in json.dumps(result, ensure_ascii=False)


async def test_list_requires_admin(hass) -> None:
    api, entry = await _setup(hass)
    user = await _user(hass, admin=False)
    ctx = Context(user_id=user.id)
    with pytest.raises(Unauthorized) as err:
        await hass.services.async_call(
            DOMAIN,
            "list_temporary_access",
            {"device_id": _place(hass, entry)},
            blocking=True,
            return_response=True,
            context=ctx,
        )
    assert err.value.context is ctx
    assert err.value.user_id == user.id
    api.query_temp_passes.assert_not_awaited()


async def test_revoke_confirms_by_reread(hass) -> None:
    api, entry = await _setup(hass)
    # до отзыва пропуск есть, после — нет
    api.query_temp_passes = AsyncMock(side_effect=[[_pass(pass_id=7)], []])
    await _call(
        hass, "revoke_temporary_access",
        {"device_id": _place(hass, entry), "pass_id": 7}, response=False,
    )
    api.delete_temp_pass.assert_awaited_once_with(_PLACE, 7)


async def test_revoke_fails_if_still_listed(hass) -> None:
    """Код 200 не доказывает отзыв: пропуск остался в списке → ошибка."""
    api, entry = await _setup(hass)
    api.query_temp_passes = AsyncMock(return_value=[_pass(pass_id=7)])
    with pytest.raises(HomeAssistantError) as err:
        await _call(
            hass, "revoke_temporary_access",
            {"device_id": _place(hass, entry), "pass_id": 7}, response=False,
        )
    assert err.value.translation_key == "temp_access_revoke_failed"


async def test_revoke_requires_admin(hass) -> None:
    api, entry = await _setup(hass)
    user = await _user(hass, admin=False)
    ctx = Context(user_id=user.id)
    with pytest.raises(Unauthorized) as err:
        await hass.services.async_call(
            DOMAIN,
            "revoke_temporary_access",
            {"device_id": _place(hass, entry), "pass_id": 7},
            blocking=True,
            return_response=False,
            context=ctx,
        )
    assert err.value.context is ctx
    assert err.value.user_id == user.id
    api.delete_temp_pass.assert_not_awaited()


async def test_revoke_404_is_not_connected(hass) -> None:
    api, entry = await _setup(hass)
    api.query_temp_passes = AsyncMock(return_value=[_pass(pass_id=7)])
    api.delete_temp_pass = AsyncMock(side_effect=_client_error(404))
    with pytest.raises(ServiceValidationError) as err:
        await _call(
            hass, "revoke_temporary_access",
            {"device_id": _place(hass, entry), "pass_id": 7}, response=False,
        )
    assert err.value.translation_key == "temp_access_not_connected"


async def test_revoke_unknown_pass_is_validation_error(hass) -> None:
    """Неизвестный id — ошибка ввода до DELETE, а не «проверьте связь».

    Живая проба A-118 (project-audit.md): на неизвестный id сервер отвечает 500.
    """
    api, entry = await _setup(hass)
    api.query_temp_passes = AsyncMock(return_value=[_pass(pass_id=8)])
    with pytest.raises(ServiceValidationError) as err:
        await _call(
            hass, "revoke_temporary_access",
            {"device_id": _place(hass, entry), "pass_id": 7}, response=False,
        )
    assert err.value.translation_key == "temp_access_unknown_pass"
    api.delete_temp_pass.assert_not_awaited()


async def test_revoke_refuses_when_read_fails(hass) -> None:
    """Отказ при чтении перед отзывом — переведённая ошибка, до DELETE не доходит."""
    api, entry = await _setup(hass)
    api.query_temp_passes = AsyncMock(side_effect=_client_error(500))
    with pytest.raises(HomeAssistantError) as err:
        await _call(
            hass, "revoke_temporary_access",
            {"device_id": _place(hass, entry), "pass_id": 7}, response=False,
        )
    assert err.value.translation_key == "temp_access_request_failed"
    api.delete_temp_pass.assert_not_awaited()


async def test_list_404_is_not_connected(hass) -> None:
    """Отказ в списке переводится, сырой текст с URL наружу не уходит."""
    api, entry = await _setup(hass)
    api.query_temp_passes = AsyncMock(side_effect=_client_error(404))
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, "list_temporary_access", {"device_id": _place(hass, entry)})
    assert err.value.translation_key == "temp_access_not_connected"


async def test_create_refuses_when_reads_fail(hass) -> None:
    """Отказ при чтении сроков — переведённая ошибка, до создания не доходит."""
    api, entry = await _setup(hass)
    api.query_temp_access_ttls = AsyncMock(side_effect=_client_error(500))
    with pytest.raises(HomeAssistantError) as err:
        await _call(hass, "create_temporary_access", {"device_id": _place(hass, entry), "ttl": 3600})
    assert err.value.translation_key == "temp_access_request_failed"
    api.create_temp_pass.assert_not_awaited()


@pytest.mark.parametrize(
    ("service", "data", "response"),
    [
        ("create_temporary_access", {"ttl": 3600}, True),
        ("list_temporary_access", {}, True),
        ("revoke_temporary_access", {"pass_id": 7}, False),
    ],
)
@pytest.mark.parametrize("user_id", [None, "unknown-user-id"], ids=["no-user", "unknown-user"])
async def test_call_without_user_is_rejected(
    hass, service, data, response, user_id
) -> None:
    """Вызов без пользователя (автоматизация) или с неизвестным user_id отклоняется.

    Ядерный admin-сервис вызов без пользователя пропустил бы — ради этого гейт свой.
    Отказ поднимает `Unauthorized` с контекстом вызова.
    """
    api, entry = await _setup(hass)
    ctx = Context(user_id=user_id)
    with pytest.raises(Unauthorized) as err:
        await hass.services.async_call(
            DOMAIN, service, {"device_id": _place(hass, entry), **data},
            blocking=True, return_response=response, context=ctx,
        )
    assert err.value.context is ctx
    assert err.value.user_id == user_id
    for method in (
        api.query_temp_access_ttls,
        api.query_temp_access_controls,
        api.query_temp_passes,
        api.create_temp_pass,
        api.delete_temp_pass,
    ):
        method.assert_not_awaited()


def test_link_key_stays_under_redaction() -> None:
    """Ключ ссылки временного доступа не должен тихо пропасть из редакции.

    Сегодня сток недостижим, поведением его не проверить — поэтому пин.
    """
    from custom_components.elektronny_gorod._logging import SENSITIVE_KEYS, redact

    assert "sharedlinkmessage" in SENSITIVE_KEYS
    assert _SECRET not in str(redact({"sharedLinkMessage": _SECRET}))


# ─── Выбор дверей через `entity_id` и выпадающий список TTL ───────────────────


async def _setup_with_locks(
    hass,
    *,
    subscriber: str = "S1",
    places: list[tuple[str, list[dict[str, Any]]]] | None = None,
    temp_controls: list[dict[str, Any]] | None = None,
) -> tuple[MagicMock, Any]:
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    ua = UserAgent()
    ua.operator_id = "1"
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        unique_id=f"temp_access_locks_{subscriber}",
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
    place_spec = places or [
        (
            _PLACE,
            [
                {
                    "id": 11,
                    "name": "Калитка",
                    "allowOpen": True,
                    "allowVideo": False,
                    "entrances": [
                        {"id": 101, "name": "Калитка А", "allowOpen": True},
                        {"id": 102, "name": "Калитка Б", "allowOpen": True},
                    ],
                },
                {
                    "id": 22,
                    "name": "Подъезд",
                    "allowOpen": True,
                    "allowVideo": False,
                    "entrances": [],
                },
                {
                    "id": 33,
                    "name": "Шлагбаум",
                    "allowOpen": True,
                    "allowVideo": False,
                    "entrances": [],
                },
            ],
        )
    ]
    controls_by_place = {pid: ctrls for pid, ctrls in place_spec}

    with patch(
        "custom_components.elektronny_gorod.coordinator.ElektronnyGorodAPI"
    ) as cls:
        api = cls.return_value
        api.http = MagicMock()
        api.http.get = AsyncMock(return_value=MagicMock())
        api.query_places = AsyncMock(
            return_value=[
                {
                    "subscriber": {
                        "id": subscriber,
                        "accountId": f"A{subscriber}",
                        "name": "T",
                    },
                    "place": {"id": pid, "address": f"addr {pid}"},
                }
                for pid, _ in place_spec
            ]
        )
        api.query_balance = AsyncMock(return_value={})
        api.query_access_controls = AsyncMock(
            side_effect=lambda pid: list(controls_by_place[str(pid)])
        )
        api.query_cameras = AsyncMock(return_value=[])
        api.query_sections = AsyncMock(return_value=[])
        api.query_public_cameras = AsyncMock(return_value=[])
        api.query_screens_settings = AsyncMock(return_value={})
        api.query_dnd_settings = AsyncMock(return_value=[])
        api.query_temp_access_ttls = AsyncMock(return_value=list(_TTLS))
        api.query_temp_access_controls = AsyncMock(
            return_value=list(_CONTROLS if temp_controls is None else temp_controls)
        )
        api.query_temp_passes = AsyncMock(return_value=[])
        api.create_temp_pass = AsyncMock(return_value=_pass())
        api.delete_temp_pass = AsyncMock(return_value=None)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return api, entry


def _lock_entities_for_entry(hass, entry) -> dict[str, str]:
    """Вернуть словарь `unique_id → entity_id` для замков записи."""
    from homeassistant.helpers import entity_registry as er

    return {
        e.unique_id: e.entity_id
        for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if e.domain == "lock"
    }


async def test_create_accepts_lock_entities_dedupes_entrances_and_string_ttl(
    hass,
) -> None:
    """Выбор замков в UI (`entity_id`) и строковый `ttl` из выпадающего списка."""
    from custom_components.elektronny_gorod.entity_migration import lock_unique_id

    api, entry = await _setup_with_locks(hass)
    locks = _lock_entities_for_entry(hass, entry)
    gate_a = locks[lock_unique_id(_PLACE, "11", "101")]
    gate_b = locks[lock_unique_id(_PLACE, "11", "102")]
    porch = locks[lock_unique_id(_PLACE, "22", None)]

    # Одиночный замок строкой и строковый TTL из select-селектора.
    await _call(
        hass,
        "create_temporary_access",
        {"device_id": _place(hass, entry), "ttl": "14400", "entity_id": porch},
    )
    api.create_temp_pass.assert_awaited_with(_PLACE, 14400, [22])

    # Несколько замков, включая два входа одного домофона (дедупликация `11`).
    await _call(
        hass,
        "create_temporary_access",
        {
            "device_id": _place(hass, entry),
            "ttl": "3600",
            "entity_id": [gate_a, gate_b, porch],
        },
    )
    api.create_temp_pass.assert_awaited_with(_PLACE, 3600, [11, 22])

    # Пустой / `None` список замков → все доступные объекты адреса.
    for empty in (None, []):
        api.create_temp_pass.reset_mock()
        await _call(
            hass,
            "create_temporary_access",
            {"device_id": _place(hass, entry), "ttl": "86400", "entity_id": empty},
        )
        api.create_temp_pass.assert_awaited_once_with(_PLACE, 86400, [11, 22])


async def test_create_rejects_conflicting_entity_id_and_access_control_ids(
    hass,
) -> None:
    """Одновременная передача `entity_id` и `access_control_ids` отклоняется до API."""
    from custom_components.elektronny_gorod.entity_migration import lock_unique_id

    api, entry = await _setup_with_locks(hass)
    porch = _lock_entities_for_entry(hass, entry)[lock_unique_id(_PLACE, "22", None)]

    with pytest.raises(ServiceValidationError) as err:
        await _call(
            hass,
            "create_temporary_access",
            {
                "device_id": _place(hass, entry),
                "ttl": "3600",
                "entity_id": [porch],
                "access_control_ids": [11],
            },
        )
    assert err.value.translation_key == "temp_access_conflicting_targets"
    api.query_temp_access_ttls.assert_not_awaited()
    api.create_temp_pass.assert_not_awaited()


async def test_create_rejects_foreign_non_lock_other_place_and_other_account_locks(
    hass,
) -> None:
    """Чужая сущность, замок другого адреса и замок другого аккаунта отклоняются."""
    from homeassistant.helpers import entity_registry as er

    from custom_components.elektronny_gorod.entity_migration import lock_unique_id

    other_place = "2000000"
    api1, entry1 = await _setup_with_locks(
        hass,
        subscriber="S1",
        places=[
            (
                _PLACE,
                [
                    {"id": 11, "name": "Калитка", "allowOpen": True, "entrances": []},
                    {"id": 33, "name": "Шлагбаум", "allowOpen": True, "entrances": []},
                ],
            ),
            (
                other_place,
                [{"id": 44, "name": "Дача", "allowOpen": True, "entrances": []}],
            ),
        ],
    )
    _api2, entry2 = await _setup_with_locks(
        hass,
        subscriber="S2",
        places=[
            (
                "3000000",
                [{"id": 11, "name": "Чужая калитка", "allowOpen": True, "entrances": []}],
            )
        ],
    )
    # Добавим битые строки в coordinator.data для покрытия защитных веток индекса.
    entry1.runtime_data.data["locks"].extend(
        [
            {"place_id": None, "access_control_id": None},
            {"place_id": _PLACE, "access_control_id": "not-an-int"},
        ]
    )

    ent_reg = er.async_get(hass)
    foreign_lock = ent_reg.async_get_or_create(
        "lock", "other_integration", "foreign_temp_lock"
    ).entity_id
    our_sensor = next(
        e.entity_id
        for e in er.async_entries_for_config_entry(ent_reg, entry1.entry_id)
        if e.domain == "sensor"
    )
    other_place_lock = _lock_entities_for_entry(hass, entry1)[
        lock_unique_id(other_place, "44", None)
    ]
    other_account_lock = _lock_entities_for_entry(hass, entry2)[
        lock_unique_id("3000000", "11", None)
    ]
    place1_device = place_device_id(hass, entry1.entry_id, _PLACE)
    assert place1_device

    for bad_entity in (
        "lock.does_not_exist",
        foreign_lock,
        our_sensor,
        other_place_lock,
        other_account_lock,
    ):
        with pytest.raises(ServiceValidationError) as err:
            await _call(
                hass,
                "create_temporary_access",
                {"device_id": place1_device, "ttl": "3600", "entity_id": [bad_entity]},
            )
        assert err.value.translation_key == "temp_access_bad_control"

    api1.query_temp_access_ttls.assert_not_awaited()
    api1.create_temp_pass.assert_not_awaited()

    # Замок нашего адреса (id=33), которому оператор не разрешил TEMP_PASS → тоже отказ.
    ineligible_lock = _lock_entities_for_entry(hass, entry1)[
        lock_unique_id(_PLACE, "33", None)
    ]
    with pytest.raises(ServiceValidationError) as err:
        await _call(
            hass,
            "create_temporary_access",
            {"device_id": place1_device, "ttl": "3600", "entity_id": [ineligible_lock]},
        )
    assert err.value.translation_key == "temp_access_bad_control"
    api1.create_temp_pass.assert_not_awaited()


@pytest.mark.parametrize(
    "rel", ["strings.json", "translations/en.json", "translations/ru.json"]
)
def test_temporary_access_selector_and_translations_complete(rel: str) -> None:
    """Селектор `temp_access_ttl`, поля `create_temporary_access` и ошибки переведены."""
    from pathlib import Path
    import yaml
    from homeassistant.helpers import selector, service

    root = Path(__file__).resolve().parents[1] / "custom_components" / DOMAIN
    services_yaml = yaml.safe_load((root / "services.yaml").read_text(encoding="utf-8"))
    service._SERVICES_SCHEMA(services_yaml)
    fields = services_yaml["create_temporary_access"]["fields"]
    for field_cfg in fields.values():
        selector.validate_selector(field_cfg["selector"])

    data = json.loads((root / rel).read_text(encoding="utf-8"))
    svc_fields = data["services"]["create_temporary_access"]["fields"]
    assert set(svc_fields) == set(fields)
    for key in fields:
        assert svc_fields[key]["name"]
        assert svc_fields[key]["description"]

    ttl_options = data["selector"]["temp_access_ttl"]["options"]
    assert set(ttl_options) == {"3600", "14400", "43200", "86400"}
    assert all(ttl_options.values())
    assert data["exceptions"]["temp_access_conflicting_targets"]["message"]
