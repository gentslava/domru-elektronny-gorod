"""Behavioral tests for native reconfigure flow (A-26, IQS Gold).

Проверяют перенастройку существующей записи через `SOURCE_RECONFIGURE`:
- все способы входа (access_token, phone+password, phone+SMS 307 и multi-contract);
- сохранение go2rtc, FCM-ключей, `visibility_migration_v2` и устройства (S-14);
- ровно одну перезагрузку без предупреждения ядра об update listener (A-148);
- отказ при попытке входа в чужой аккаунт без мутации записи (S-31);
- ошибки формы, `OperatorMessageError`, откат бренда при отказе SMS и переводы.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Generator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiohttp import ClientResponse
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    SOURCE_USER,
    ConfigEntryState,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.elektronny_gorod import async_update_options
from custom_components.elektronny_gorod.api import HistoryPage, OperatorMessageError
from custom_components.elektronny_gorod.config_flow_helpers import legacy_ua_account_id
from custom_components.elektronny_gorod.const import (
    APP_VERSION,
    CONF_ACCESS_TOKEN,
    CONF_ACCOUNT_ID,
    CONF_ADVANCED,
    CONF_CONTRACT,
    CONF_FCM_CREDENTIALS,
    CONF_GO2RTC_BASE_URL,
    CONF_GO2RTC_KEEP_WARM,
    CONF_GO2RTC_PASSWORD,
    CONF_GO2RTC_RTSP_HOST,
    CONF_GO2RTC_USERNAME,
    CONF_OPERATOR_ID,
    CONF_PASSWORD,
    CONF_PHONE,
    CONF_REFRESH_TOKEN,
    CONF_SMS,
    CONF_SUBSCRIBER_ID,
    CONF_USE_GO2RTC,
    CONF_USER_AGENT,
    DOMAIN,
    RECONFIGURE_RELOAD_DATA,
    STREAM_MANAGER_DATA,
)
from custom_components.elektronny_gorod.coordinator import operator_credentials
from custom_components.elektronny_gorod.http import OperatorResponseError

_SUBSCRIBER = {"name": "Ivan", "accountId": "1000001", "id": 2000002}
_AUTH = {"accessToken": "FRESH_AT", "refreshToken": "FRESH_RT", "operatorId": 5}
_CONTRACT = {
    "operatorId": 1,
    "subscriberId": 2000002,
    "accountId": "1000001",
    "placeId": 3000003,
    "address": "Some St 1",
}
_CONTRACT_SECOND = {
    "operatorId": 1,
    "subscriberId": 2000099,
    "accountId": "1000099",
    "placeId": 3000099,
    "address": "Other St 2",
}

_STORED_UA = {
    "phone_manufacturer": "Google",
    "phone_model": "Pixel Test",
    "android_ver": "14",
    "app_version": {"name": "0.0.0", "code": "0"},
    "account_id": "1000001",
    "operator_id": "1",
    "uuid": "00000000-0000-4000-8000-000000000001",
    "place_id": "null",
    "brand": "ntk",
}

_PRESERVED_FCM_CREDS = {"fcm": {"token": "stored-fcm-value"}}


@pytest.fixture
def coordinator_api() -> Generator[MagicMock, None, None]:
    """Клиент оператора для координатора; `call_count` считает число setup записи."""
    with patch(
        "custom_components.elektronny_gorod.coordinator.ElektronnyGorodAPI"
    ) as api_cls:
        api = api_cls.return_value
        api.http = AsyncMock()
        api.http.user_agent = MagicMock()
        api.query_places = AsyncMock(
            return_value=[
                {
                    "subscriber": {
                        "id": 2000002,
                        "accountId": "1000001",
                        "name": "Ivan",
                    },
                    "place": {"id": "3000003", "address": "Some St 1"},
                }
            ]
        )
        api.query_balance = AsyncMock(return_value={})
        api.query_access_controls = AsyncMock(return_value=[])
        api.query_cameras = AsyncMock(return_value=[])
        api.query_sections = AsyncMock(return_value=[])
        api.query_public_cameras = AsyncMock(return_value=[])
        api.query_screens_settings = AsyncMock(return_value={"screens": []})
        api.query_dnd_settings = AsyncMock(return_value=[])
        api.query_events = AsyncMock(
            return_value=HistoryPage(events=(), number=0, last=True)
        )
        yield api_cls


@pytest.fixture
def flow_api() -> Generator[MagicMock, None, None]:
    """Мок ElektronnyGorodAPI в namespace config_flow."""
    with patch(
        "custom_components.elektronny_gorod.config_flow.ElektronnyGorodAPI"
    ) as cls:
        api = cls.return_value
        api.query_contracts = AsyncMock()
        api.verify_password = AsyncMock(return_value=_AUTH)
        api.verify_sms_code = AsyncMock(return_value=_AUTH)
        api.request_sms_code = AsyncMock(return_value=None)
        api.query_login_subscriber = AsyncMock(return_value=_SUBSCRIBER)
        yield api


def _build_entry(
    *,
    use_go2rtc: bool = False,
    title: str = "Ivan (1000001)",
    **overrides: Any,
) -> MockConfigEntry:
    data: dict[str, Any] = {
        CONF_NAME: "Ivan (1000001)",
        CONF_ACCOUNT_ID: "1000001",
        CONF_SUBSCRIBER_ID: 2000002,
        CONF_ACCESS_TOKEN: "OLD_AT",
        CONF_REFRESH_TOKEN: "OLD_RT",
        CONF_OPERATOR_ID: "1",
        CONF_USER_AGENT: json.dumps(_STORED_UA),
        "visibility_migration_v2": True,
        CONF_FCM_CREDENTIALS: _PRESERVED_FCM_CREDS,
        "fcm_token": "stored-fcm-token",
        CONF_USE_GO2RTC: use_go2rtc,
        CONF_GO2RTC_BASE_URL: "http://10.0.0.5:1984",
        CONF_GO2RTC_RTSP_HOST: "10.0.0.5",
        CONF_GO2RTC_USERNAME: "camuser",
        CONF_GO2RTC_PASSWORD: "camvalue",
        CONF_GO2RTC_KEEP_WARM: True,
    }
    data.update(overrides)
    return MockConfigEntry(domain=DOMAIN, version=3, title=title, data=data)


def _add_entry(hass: HomeAssistant, **kwargs: Any) -> MockConfigEntry:
    entry = _build_entry(**kwargs)
    entry.add_to_hass(hass)
    return entry


async def _loaded_entry(
    hass: HomeAssistant, *, use_go2rtc: bool = False, **overrides: Any
) -> MockConfigEntry:
    entry = _add_entry(hass, use_go2rtc=use_go2rtc, **overrides)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert entry.update_listeners
    return entry


async def _init_reconfigure(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, Any]:
    return await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id},
    )


def _listener_warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == "homeassistant.helpers.frame"
        and "update listener" in record.getMessage()
    ]


def _assert_preserved_non_auth_state(entry: MockConfigEntry, *, use_go2rtc: bool) -> None:
    assert entry.data[CONF_USE_GO2RTC] is use_go2rtc
    assert entry.data[CONF_GO2RTC_BASE_URL] == "http://10.0.0.5:1984"
    assert entry.data[CONF_GO2RTC_RTSP_HOST] == "10.0.0.5"
    assert entry.data[CONF_GO2RTC_USERNAME] == "camuser"
    assert entry.data[CONF_GO2RTC_PASSWORD] == "camvalue"
    assert entry.data[CONF_GO2RTC_KEEP_WARM] is True
    assert entry.data[CONF_FCM_CREDENTIALS] == _PRESERVED_FCM_CREDS
    assert entry.data["fcm_token"] == "stored-fcm-token"
    assert entry.data["visibility_migration_v2"] is True


def _assert_kept_device_identity(entry: MockConfigEntry) -> dict[str, Any]:
    stored = json.loads(entry.data[CONF_USER_AGENT])
    assert stored["uuid"] == _STORED_UA["uuid"]
    assert stored["phone_manufacturer"] == _STORED_UA["phone_manufacturer"]
    assert stored["phone_model"] == _STORED_UA["phone_model"]
    assert stored["android_ver"] == _STORED_UA["android_ver"]
    return stored


# ─── Happy paths & single-reload lifecycle (A-26, A-148, S-14) ──────────────


async def test_entry_declares_reconfigure_support(
    hass: HomeAssistant, coordinator_api: MagicMock
) -> None:
    """HA core видит `async_step_reconfigure` и включает пункт Reconfigure в UI."""
    entry = await _loaded_entry(hass, use_go2rtc=False)
    assert entry.supports_reconfigure is True


@pytest.mark.parametrize("use_go2rtc", [False, True], ids=["direct", "go2rtc"])
async def test_reconfigure_by_access_token_updates_preserves_state_and_reloads_once(
    hass: HomeAssistant,
    coordinator_api: MagicMock,
    flow_api: MagicMock,
    caplog: pytest.LogCaptureFixture,
    use_go2rtc: bool,
) -> None:
    """Перенастройка токеном обновляет токен, сохраняет состояние и перезагружает 1 раз."""
    caplog.set_level(logging.DEBUG)
    entry = await _loaded_entry(hass, use_go2rtc=use_go2rtc)
    if use_go2rtc:
        assert hass.data[STREAM_MANAGER_DATA][entry.entry_id]._started
    setups = coordinator_api.call_count

    result = await _init_reconfigure(hass, entry)
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    assert result["description_placeholders"] == {"account": entry.title}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "SECRET_FRESH_TOKEN"}},
    )
    await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert result["translation_domain"] == "homeassistant"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1
    assert entry.data[CONF_ACCESS_TOKEN] == "SECRET_FRESH_TOKEN"
    assert entry.data[CONF_REFRESH_TOKEN] is None
    assert entry.data[CONF_OPERATOR_ID] == "1"
    _assert_preserved_non_auth_state(entry, use_go2rtc=use_go2rtc)
    stored_ua = _assert_kept_device_identity(entry)
    assert stored_ua["operator_id"] == "1"
    assert stored_ua["brand"] == "ntk"
    assert coordinator_api.call_count - setups == 1
    assert entry.state is ConfigEntryState.LOADED
    assert not _listener_warnings(caplog)
    assert "SECRET_FRESH_TOKEN" not in "\n".join(
        r.getMessage()
        for r in caplog.records
        if r.name.startswith("custom_components.elektronny_gorod")
    )


async def test_reconfigure_by_sms_single_contract_307(
    hass: HomeAssistant,
    coordinator_api: MagicMock,
    flow_api: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Перенастройка по SMS с ответом 307 идёт сразу на шаг `sms` и перезагружает 1 раз."""
    caplog.set_level(logging.DEBUG)
    entry = await _loaded_entry(hass, use_go2rtc=True)
    setups = coordinator_api.call_count
    flow_api.query_contracts = AsyncMock(
        return_value={"password": False, "contracts": [_CONTRACT], "single": True}
    )

    result = await _init_reconfigure(hass, entry)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PHONE: "+79990000001"}
    )
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "sms"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_SMS: "Z9876Q"}
    )
    await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_ACCESS_TOKEN] == "FRESH_AT"
    assert entry.data[CONF_REFRESH_TOKEN] == "FRESH_RT"
    assert entry.data[CONF_OPERATOR_ID] == "5"
    _assert_preserved_non_auth_state(entry, use_go2rtc=True)
    stored_ua = _assert_kept_device_identity(entry)
    assert stored_ua["operator_id"] == "5"
    assert stored_ua["brand"] == "erth"
    assert coordinator_api.call_count - setups == 1
    assert entry.state is ConfigEntryState.LOADED
    assert not _listener_warnings(caplog)
    integration_log = "\n".join(
        r.getMessage()
        for r in caplog.records
        if r.name.startswith("custom_components.elektronny_gorod")
    )
    for secret in ("9990000001", "Z9876Q", "FRESH_AT", "FRESH_RT"):
        assert secret not in integration_log


async def test_reconfigure_by_sms_multi_contract(
    hass: HomeAssistant,
    coordinator_api: MagicMock,
    flow_api: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Перенастройка по SMS с несколькими договорами: reconfigure → contract → sms."""
    caplog.set_level(logging.WARNING)
    entry = await _loaded_entry(hass, use_go2rtc=False)
    setups = coordinator_api.call_count
    flow_api.query_contracts = AsyncMock(
        return_value={"password": False, "contracts": [_CONTRACT, _CONTRACT_SECOND]}
    )

    result = await _init_reconfigure(hass, entry)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PHONE: "+79990000001"}
    )
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "contract"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_CONTRACT: str(_CONTRACT["subscriberId"])}
    )
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "sms"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_SMS: "1234"}
    )
    await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_ACCESS_TOKEN] == "FRESH_AT"
    assert entry.data[CONF_REFRESH_TOKEN] == "FRESH_RT"
    _assert_preserved_non_auth_state(entry, use_go2rtc=False)
    _assert_kept_device_identity(entry)
    assert coordinator_api.call_count - setups == 1
    assert not _listener_warnings(caplog)


async def test_reconfigure_by_password(
    hass: HomeAssistant,
    coordinator_api: MagicMock,
    flow_api: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Перенастройка по паролю (переключение с токена) сохраняет устройство и состояние."""
    caplog.set_level(logging.DEBUG)
    entry = await _loaded_entry(hass, use_go2rtc=True, refresh_token=None)
    setups = coordinator_api.call_count
    flow_api.query_contracts = AsyncMock(return_value={"password": True})

    result = await _init_reconfigure(hass, entry)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PHONE: "+79990000001"}
    )
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "password"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "sample-login-value"}
    )
    await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_ACCESS_TOKEN] == "FRESH_AT"
    assert entry.data[CONF_REFRESH_TOKEN] == "FRESH_RT"
    assert entry.data[CONF_OPERATOR_ID] == "5"
    _assert_preserved_non_auth_state(entry, use_go2rtc=True)
    stored_ua = _assert_kept_device_identity(entry)
    assert stored_ua["operator_id"] == "5"
    assert stored_ua["brand"] == "erth"
    assert coordinator_api.call_count - setups == 1
    assert not _listener_warnings(caplog)
    assert "sample-login-value" not in "\n".join(
        r.getMessage()
        for r in caplog.records
        if r.name.startswith("custom_components.elektronny_gorod")
    )


async def test_reconfigure_updates_name_without_clobbering_custom_title(
    hass: HomeAssistant, flow_api: MagicMock
) -> None:
    """Переименование абонента у оператора обновляет `CONF_NAME`, не ломая title записи."""
    entry = _add_entry(hass, title="Квартира")
    flow_api.query_login_subscriber = AsyncMock(
        return_value={"name": "Иван Петров", "accountId": "1000001", "id": 2000002}
    )

    result = await _init_reconfigure(hass, entry)
    assert result["description_placeholders"] == {"account": "Квартира"}
    with patch.object(
        hass.config_entries, "async_reload", new=AsyncMock(return_value=True)
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "FRESH_AT"}}
        )
        await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1
    assert entry.data[CONF_NAME] == "Иван Петров (1000001)"
    assert entry.title == "Квартира"
    # Проверяем сохранение до reload (`async_reload` подменён, setup не запускался).
    _assert_preserved_non_auth_state(entry, use_go2rtc=False)


async def test_reconfigure_of_legacy_entry_with_ua_account_id_matches_and_rejects_foreign(
    hass: HomeAssistant, flow_api: MagicMock
) -> None:
    """Legacy-запись без верхних ID, но с `user_agent.account_id` сверяется по нему (S-31)."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        title="Ivan",
        data={
            CONF_NAME: "Ivan",
            CONF_ACCESS_TOKEN: "OLD_AT",
            CONF_REFRESH_TOKEN: "OLD_RT",
            CONF_OPERATOR_ID: "1",
            CONF_USER_AGENT: json.dumps(_STORED_UA),  # account_id = "1000001"
        },
    )
    entry.add_to_hass(hass)
    before = dict(entry.data)

    # Чужой аккаунт должен быть отклонён и не менять запись.
    flow_api.query_login_subscriber = AsyncMock(
        return_value={"name": "Foreign", "accountId": "9999999", "id": 8888888}
    )
    with patch.object(
        hass.config_entries, "async_reload", new=AsyncMock(return_value=True)
    ) as reload_mock:
        foreign = await _init_reconfigure(hass, entry)
        foreign = await hass.config_entries.flow.async_configure(
            foreign["flow_id"], {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "FOREIGN_AT"}}
        )
        await hass.async_block_till_done()

    assert foreign["type"] == FlowResultType.ABORT
    assert foreign["reason"] == "wrong_account"
    assert foreign["description_placeholders"] == {"account": "Ivan"}
    assert dict(entry.data) == before
    reload_mock.assert_not_awaited()

    # Свой аккаунт (account_id="1000001") проходит и дописывает верхние ID.
    flow_api.query_login_subscriber = AsyncMock(return_value=_SUBSCRIBER)
    with patch.object(
        hass.config_entries, "async_reload", new=AsyncMock(return_value=True)
    ):
        matched = await _init_reconfigure(hass, entry)
        matched = await hass.config_entries.flow.async_configure(
            matched["flow_id"], {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "FRESH_AT"}}
        )
        await hass.async_block_till_done()

    assert matched["reason"] == "reconfigure_successful"
    assert entry.data[CONF_ACCESS_TOKEN] == "FRESH_AT"
    assert entry.data[CONF_ACCOUNT_ID] == "1000001"
    assert entry.data[CONF_SUBSCRIBER_ID] == 2000002


async def test_reconfigure_fails_closed_on_idless_legacy_entry_while_reauth_recovers(
    hass: HomeAssistant, flow_api: MagicMock
) -> None:
    """Запись совсем без ID в reconfigure даёт `wrong_account`, а reauth её чинит (S-31)."""
    idless_ua = {**_STORED_UA, "account_id": ""}
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        title="Legacy Entry",
        data={
            CONF_NAME: "Legacy Entry",
            CONF_ACCESS_TOKEN: "OLD_AT",
            CONF_REFRESH_TOKEN: "OLD_RT",
            CONF_OPERATOR_ID: "1",
            CONF_USER_AGENT: json.dumps(idless_ua),
        },
    )
    entry.add_to_hass(hass)
    before = dict(entry.data)

    # Reconfigure fail-closed: запись не трогается и не перезагружается.
    with patch.object(
        hass.config_entries, "async_reload", new=AsyncMock(return_value=True)
    ) as reload_mock:
        reconf = await _init_reconfigure(hass, entry)
        reconf = await hass.config_entries.flow.async_configure(
            reconf["flow_id"], {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "ANY_AT"}}
        )
        await hass.async_block_till_done()

    assert reconf["type"] == FlowResultType.ABORT
    assert reconf["reason"] == "wrong_account"
    assert reconf["description_placeholders"] == {"account": "Legacy Entry"}
    assert dict(entry.data) == before
    reload_mock.assert_not_awaited()

    # Reauth сохраняет задокументированный путь восстановления (security.md S-31).
    with patch.object(
        hass.config_entries, "async_reload", new=AsyncMock(return_value=True)
    ):
        reauth = await entry.start_reauth_flow(hass)
        reauth = await hass.config_entries.flow.async_configure(
            reauth["flow_id"], {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "RECOVERED_AT"}}
        )
        await hass.async_block_till_done()

    assert reauth["type"] == FlowResultType.ABORT
    assert reauth["reason"] == "reauth_successful"
    assert entry.data[CONF_ACCESS_TOKEN] == "RECOVERED_AT"
    assert entry.data[CONF_ACCOUNT_ID] == "1000001"
    assert entry.data[CONF_SUBSCRIBER_ID] == 2000002


async def test_reconfigure_pre_a156_domru_entry_infers_brand_from_operator_id(
    hass: HomeAssistant, flow_api: MagicMock
) -> None:
    """Запись Дом.ру до A-156 без поля `brand` выводит `erth` из `operator_id`."""
    pre_a156_ua = {k: v for k, v in _STORED_UA.items() if k != "brand"}
    pre_a156_ua["operator_id"] = "3"
    entry = _add_entry(
        hass,
        **{
            CONF_OPERATOR_ID: "3",
            CONF_USER_AGENT: json.dumps(pre_a156_ua),
        },
    )

    with patch.object(
        hass.config_entries, "async_reload", new=AsyncMock(return_value=True)
    ):
        result = await _init_reconfigure(hass, entry)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "DOMRU_FRESH_AT"}}
        )
        await hass.async_block_till_done()

    assert result["reason"] == "reconfigure_successful"
    stored_ua = _assert_kept_device_identity(entry)
    assert stored_ua["brand"] == "erth"
    assert entry.data[CONF_OPERATOR_ID] == "3"


def test_legacy_ua_account_id_handles_malformed_and_empty_values() -> None:
    """Хелпер безопасно возвращает `None` на битом JSON и пустых значениях."""
    assert legacy_ua_account_id({}) is None
    assert legacy_ua_account_id({CONF_USER_AGENT: "{bad-json"}) is None
    assert legacy_ua_account_id({CONF_USER_AGENT: "[]"}) is None
    assert legacy_ua_account_id({CONF_USER_AGENT: json.dumps({"account_id": "null"})}) is None
    assert legacy_ua_account_id({CONF_USER_AGENT: json.dumps({"account_id": "1000001"})}) == "1000001"


async def test_reconfigure_foreign_guest_on_legacy_ua_only_entry_aborts_wrong_account(
    hass: HomeAssistant, flow_api: MagicMock
) -> None:
    """Чужой гость (`accountId=None`) на legacy UA-only записи не проходит самосравнением (S-31)."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        title="Legacy UA",
        data={
            CONF_NAME: "Legacy UA",
            CONF_ACCESS_TOKEN: "OLD_AT",
            CONF_REFRESH_TOKEN: "OLD_RT",
            CONF_OPERATOR_ID: "1",
            CONF_USER_AGENT: json.dumps(_STORED_UA),  # account_id = "1000001", no subscriber_id
        },
    )
    entry.add_to_hass(hass)
    before = dict(entry.data)
    flow_api.query_login_subscriber = AsyncMock(
        return_value={"name": "Foreign Guest", "accountId": None, "id": 5000005}
    )

    with patch.object(
        hass.config_entries, "async_reload", new=AsyncMock(return_value=True)
    ) as reload_mock:
        result = await _init_reconfigure(hass, entry)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "FOREIGN_GUEST_AT"}}
        )
        await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "wrong_account"
    assert result["description_placeholders"] == {"account": "Legacy UA"}
    assert dict(entry.data) == before
    reload_mock.assert_not_awaited()


async def test_reconfigure_matched_guest_preserves_stored_account_id(
    hass: HomeAssistant,
    coordinator_api: MagicMock,
    flow_api: MagicMock,
) -> None:
    """Гость (`accountId=None`), подтверждённый по `subscriber_id`, сохраняет счёт записи."""
    entry = await _loaded_entry(hass, use_go2rtc=False)
    setups = coordinator_api.call_count
    flow_api.query_login_subscriber = AsyncMock(
        return_value={"name": "Ivan", "accountId": None, "id": 2000002}
    )

    result = await _init_reconfigure(hass, entry)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "GUEST_FRESH_AT"}}
    )
    await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_ACCESS_TOKEN] == "GUEST_FRESH_AT"
    assert entry.data[CONF_ACCOUNT_ID] == "1000001"
    assert entry.data[CONF_SUBSCRIBER_ID] == 2000002
    assert coordinator_api.call_count - setups == 1


async def test_reconfigure_sms_contract_cannot_bypass_legacy_ua_only_guest_check(
    hass: HomeAssistant, flow_api: MagicMock
) -> None:
    """SMS-договор с `subscriberId=None` не подставляет счёт до сверки гостя на legacy UA-only (S-31)."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        title="Legacy UA",
        data={
            CONF_NAME: "Legacy UA",
            CONF_ACCESS_TOKEN: "OLD_AT",
            CONF_REFRESH_TOKEN: "OLD_RT",
            CONF_OPERATOR_ID: "1",
            CONF_USER_AGENT: json.dumps(_STORED_UA),  # account_id = "1000001", no subscriber_id
        },
    )
    entry.add_to_hass(hass)
    before = dict(entry.data)
    contract_no_sub = {**_CONTRACT, "subscriberId": None, "accountId": "1000001"}
    flow_api.query_contracts = AsyncMock(
        return_value={"password": False, "contracts": [contract_no_sub], "single": True}
    )
    flow_api.query_login_subscriber = AsyncMock(
        return_value={"name": "Foreign Guest", "accountId": None, "id": 5000005}
    )

    with patch.object(
        hass.config_entries, "async_reload", new=AsyncMock(return_value=True)
    ) as reload_mock:
        result = await _init_reconfigure(hass, entry)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PHONE: "+79990000001"}
        )
        assert result["step_id"] == "sms"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_SMS: "Z5555Q"}
        )
        await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "wrong_account"
    assert result["description_placeholders"] == {"account": "Legacy UA"}
    assert dict(entry.data) == before
    reload_mock.assert_not_awaited()


async def test_reconfigure_sms_conflicting_profile_account_is_not_overwritten_by_contract(
    hass: HomeAssistant,
    coordinator_api: MagicMock,
    flow_api: MagicMock,
) -> None:
    """Непустой конфликтующий `found[accountId]` не затирается договором даже при совпавшем `subscriberId`."""
    entry = await _loaded_entry(hass, use_go2rtc=False)
    before = dict(entry.data)
    setups = coordinator_api.call_count
    flow_api.query_contracts = AsyncMock(
        return_value={"password": False, "contracts": [_CONTRACT], "single": True}
    )
    flow_api.query_login_subscriber = AsyncMock(
        return_value={"name": "Ivan", "accountId": "9999999", "id": 2000002}
    )

    result = await _init_reconfigure(hass, entry)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PHONE: "+79990000001"}
    )
    assert result["step_id"] == "sms"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_SMS: "Z6666Q"}
    )
    await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "wrong_account"
    assert result["description_placeholders"] == {"account": entry.title}
    assert dict(entry.data) == before
    assert coordinator_api.call_count == setups


async def test_reconfigure_sms_verified_guest_enriches_missing_account_from_contract(
    hass: HomeAssistant, flow_api: MagicMock
) -> None:
    """После проверки по `subscriber_id` пустой счёт гостя обогащается из SMS-договора."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        title="Guest Entry",
        data={
            CONF_NAME: "Guest Entry",
            CONF_SUBSCRIBER_ID: 2000002,
            CONF_ACCESS_TOKEN: "OLD_AT",
            CONF_REFRESH_TOKEN: "OLD_RT",
            CONF_OPERATOR_ID: "1",
            CONF_USER_AGENT: json.dumps({**_STORED_UA, "account_id": ""}),
        },
    )
    entry.add_to_hass(hass)
    flow_api.query_contracts = AsyncMock(
        return_value={"password": False, "contracts": [_CONTRACT], "single": True}
    )
    flow_api.query_login_subscriber = AsyncMock(
        return_value={"name": "Ivan", "accountId": None, "id": 2000002}
    )

    with patch.object(
        hass.config_entries, "async_reload", new=AsyncMock(return_value=True)
    ):
        result = await _init_reconfigure(hass, entry)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PHONE: "+79990000001"}
        )
        assert result["step_id"] == "sms"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_SMS: "Z7777Q"}
        )
        await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_ACCOUNT_ID] == "1000001"
    assert entry.data[CONF_SUBSCRIBER_ID] == 2000002
    assert entry.data[CONF_ACCESS_TOKEN] == "FRESH_AT"


# ─── Reload edge cases (A-148) ──────────────────────────────────────────────


async def test_reconfigure_of_unloaded_entry_loads_it_once(
    hass: HomeAssistant,
    coordinator_api: MagicMock,
    flow_api: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Незагруженная запись без update listeners загружается после перенастройки."""
    caplog.set_level(logging.WARNING)
    entry = _add_entry(hass, use_go2rtc=False)
    places = coordinator_api.return_value.query_places.return_value
    coordinator_api.return_value.query_places = AsyncMock(
        side_effect=OperatorResponseError(401)
    )
    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert not entry.update_listeners
    coordinator_api.return_value.query_places = AsyncMock(return_value=places)
    setups = coordinator_api.call_count

    result = await _init_reconfigure(hass, entry)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "FRESH_AT"}}
    )
    await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_ACCESS_TOKEN] == "FRESH_AT"
    assert coordinator_api.call_count - setups == 1
    assert entry.state is ConfigEntryState.LOADED
    assert not _listener_warnings(caplog)


async def test_reconfigure_with_unchanged_data_still_reloads_once(
    hass: HomeAssistant,
    coordinator_api: MagicMock,
    flow_api: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Перенастройка с неизменными данными планирует одну перезагрузку без предупреждений."""
    caplog.set_level(logging.WARNING)
    entry = await _loaded_entry(hass, use_go2rtc=False, refresh_token=None)

    first = await _init_reconfigure(hass, entry)
    first = await hass.config_entries.flow.async_configure(
        first["flow_id"], {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "SAME_AT"}}
    )
    await hass.async_block_till_done()
    assert first["reason"] == "reconfigure_successful"

    setups = coordinator_api.call_count
    second = await _init_reconfigure(hass, entry)
    second = await hass.config_entries.flow.async_configure(
        second["flow_id"], {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "SAME_AT"}}
    )
    await hass.async_block_till_done()

    assert second["type"] == FlowResultType.ABORT
    assert second["reason"] == "reconfigure_successful"
    assert coordinator_api.call_count - setups == 1
    assert entry.state is ConfigEntryState.LOADED
    assert not _listener_warnings(caplog)


async def test_reconfigure_name_only_with_healthy_go2rtc_reloads_once_and_keeps_live_options(
    hass: HomeAssistant,
    coordinator_api: MagicMock,
    flow_api: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Смена одного имени при актуальном UA и здоровом go2rtc перезагружает запись через `RECONFIGURE_RELOAD_DATA`."""
    caplog.set_level(logging.WARNING)
    runtime_ua = {**_STORED_UA, "app_version": APP_VERSION}
    entry = await _loaded_entry(
        hass,
        use_go2rtc=True,
        access_token="SAME_AT",
        refresh_token=None,
        **{CONF_USER_AGENT: json.dumps(runtime_ua)},
    )
    assert hass.data[STREAM_MANAGER_DATA][entry.entry_id]._started
    assert not entry.runtime_data.auth_failed

    # До перенастройки: live hot-apply go2rtc на этой же записи даёт 0 перезагрузок.
    setups_before_opt = coordinator_api.call_count
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_GO2RTC_KEEP_WARM: False}
    )
    await hass.async_block_till_done()
    assert coordinator_api.call_count == setups_before_opt

    creds_before = operator_credentials(entry.data)
    ua_before = entry.data[CONF_USER_AGENT]
    flow_api.query_login_subscriber = AsyncMock(
        return_value={"name": "Иван Обновлённый", "accountId": "1000001", "id": 2000002}
    )
    setups = coordinator_api.call_count

    result = await _init_reconfigure(hass, entry)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "SAME_AT"}}
    )
    await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_NAME] == "Иван Обновлённый (1000001)"
    assert entry.data[CONF_USER_AGENT] == ua_before
    assert operator_credentials(entry.data) == creds_before
    assert entry.entry_id not in hass.data.get(RECONFIGURE_RELOAD_DATA, set())
    assert coordinator_api.call_count - setups == 1
    assert entry.state is ConfigEntryState.LOADED
    assert not _listener_warnings(caplog)

    # Следующая смена опций go2rtc по-прежнему применяется на лету (0 перезагрузок).
    setups_after = coordinator_api.call_count
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_GO2RTC_KEEP_WARM: True}
    )
    await hass.async_block_till_done()
    assert coordinator_api.call_count == setups_after
    assert entry.state is ConfigEntryState.LOADED


async def test_update_options_clears_reconfigure_reload_marker_during_unload(
    hass: HomeAssistant, coordinator_api: MagicMock
) -> None:
    """`UNLOAD_IN_PROGRESS` очищает отложенный `RECONFIGURE_RELOAD_DATA` до раннего возврата."""
    entry = await _loaded_entry(hass, use_go2rtc=True)
    hass.data.setdefault(RECONFIGURE_RELOAD_DATA, set()).add(entry.entry_id)
    setups = coordinator_api.call_count

    entry.mock_state(hass, ConfigEntryState.UNLOAD_IN_PROGRESS)
    try:
        await async_update_options(hass, entry)
    finally:
        entry.mock_state(hass, ConfigEntryState.LOADED)

    assert entry.entry_id not in hass.data[RECONFIGURE_RELOAD_DATA]
    assert coordinator_api.call_count == setups


# ─── Concurrency: overlapping flow submissions (S-40) ───────────────────────


async def test_reconfigure_overlapping_submissions_cannot_persist_second_token(
    hass: HomeAssistant,
    coordinator_api: MagicMock,
    flow_api: MagicMock,
) -> None:
    """Параллельные отправки в один flow не смешивают валидацию A с токеном B (S-40)."""
    entry = await _loaded_entry(hass, use_go2rtc=False)
    setups = coordinator_api.call_count
    first_entered = asyncio.Event()
    release_first = asyncio.Event()
    seen_tokens: list[str] = []

    async def slow_login_subscriber() -> dict[str, Any]:
        token = flow_api.http.access_token
        seen_tokens.append(token)
        if token == "TOKEN_A":
            first_entered.set()
            await release_first.wait()
            return _SUBSCRIBER
        return {"name": "Foreign", "accountId": "9999999", "id": 8888888}

    flow_api.query_login_subscriber = AsyncMock(side_effect=slow_login_subscriber)

    init = await _init_reconfigure(hass, entry)
    flow_id = init["flow_id"]

    task_a = asyncio.create_task(
        hass.config_entries.flow.async_configure(
            flow_id, {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "TOKEN_A"}}
        )
    )
    await asyncio.wait_for(first_entered.wait(), timeout=5)

    task_b = asyncio.create_task(
        hass.config_entries.flow.async_configure(
            flow_id, {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "TOKEN_B_FOREIGN"}}
        )
    )
    # Даём второй задаче дойти до `_submit_lock` до завершения первой.
    await asyncio.sleep(0)
    release_first.set()

    result_a, result_b = await asyncio.gather(task_a, task_b)
    await hass.async_block_till_done()

    assert result_a["type"] == FlowResultType.ABORT
    assert result_a["reason"] == "reconfigure_successful"
    assert result_b["type"] == FlowResultType.ABORT
    assert result_b["reason"] == "reconfigure_successful"
    assert seen_tokens == ["TOKEN_A"]
    assert entry.data[CONF_ACCESS_TOKEN] == "TOKEN_A"
    assert coordinator_api.call_count - setups == 1


async def test_reconfigure_mixed_307_sms_and_queued_token_does_not_persist_mutated_brand(
    hass: HomeAssistant, flow_api: MagicMock
) -> None:
    """307 SMS другого оператора переводит шаг в `sms`; отложенный токен не исполняется и не сохраняет чужой бренд."""
    domru_ua = {**_STORED_UA, "operator_id": "null", "brand": "erth"}
    entry = _add_entry(
        hass,
        **{
            CONF_OPERATOR_ID: "null",
            CONF_USER_AGENT: json.dumps(domru_ua),
        },
    )
    before = dict(entry.data)
    sms_entered = asyncio.Event()
    sms_release = asyncio.Event()

    async def slow_sms_request(_contract: dict[str, Any]) -> None:
        sms_entered.set()
        await sms_release.wait()

    # 307 от NTK (operatorId=1) меняет user_agent.brand на ntk во время запроса SMS.
    flow_api.query_contracts = AsyncMock(
        return_value={"password": False, "contracts": [_CONTRACT], "single": True}
    )
    flow_api.request_sms_code = AsyncMock(side_effect=slow_sms_request)

    init = await _init_reconfigure(hass, entry)
    flow_id = init["flow_id"]

    t_sms = asyncio.create_task(
        hass.config_entries.flow.async_configure(flow_id, {CONF_PHONE: "+79990000001"})
    )
    await asyncio.wait_for(sms_entered.wait(), timeout=5)

    t_tok = asyncio.create_task(
        hass.config_entries.flow.async_configure(
            flow_id, {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "QUEUED_SAME_ACCOUNT_TOKEN"}}
        )
    )
    await asyncio.sleep(0)
    sms_release.set()

    res_sms, res_tok = await asyncio.gather(t_sms, t_tok)

    assert res_sms["type"] == FlowResultType.FORM and res_sms["step_id"] == "sms"
    assert res_tok["type"] == FlowResultType.FORM and res_tok["step_id"] == "sms"
    flow_api.query_login_subscriber.assert_not_awaited()
    assert dict(entry.data) == before
    assert json.loads(entry.data[CONF_USER_AGENT])["brand"] == "erth"


async def test_reconfigure_overlapping_307_and_contract_submissions_send_one_sms(
    hass: HomeAssistant, flow_api: MagicMock
) -> None:
    """Параллельные 307-отправки и параллельный выбор договора шлют ровно один POST на SMS."""
    entry = _add_entry(hass)

    # 1. Параллельные 307-отправки телефона.
    e307 = asyncio.Event()
    r307 = asyncio.Event()

    async def slow_307_sms(_contract: dict[str, Any]) -> None:
        e307.set()
        await r307.wait()

    flow_api.query_contracts = AsyncMock(
        return_value={"password": False, "contracts": [_CONTRACT], "single": True}
    )
    flow_api.request_sms_code = AsyncMock(side_effect=slow_307_sms)

    init_307 = await _init_reconfigure(hass, entry)
    a1 = asyncio.create_task(
        hass.config_entries.flow.async_configure(
            init_307["flow_id"], {CONF_PHONE: "+79990000001"}
        )
    )
    await asyncio.wait_for(e307.wait(), timeout=5)
    a2 = asyncio.create_task(
        hass.config_entries.flow.async_configure(
            init_307["flow_id"], {CONF_PHONE: "+79990000001"}
        )
    )
    await asyncio.sleep(0)
    r307.set()
    out1, out2 = await asyncio.gather(a1, a2)

    assert out1["type"] == FlowResultType.FORM and out1["step_id"] == "sms"
    assert out2["type"] == FlowResultType.FORM and out2["step_id"] == "sms"
    assert flow_api.request_sms_code.await_count == 1

    # 2. Параллельные отправки на шаге выбора договора (`contract`).
    ec = asyncio.Event()
    rc = asyncio.Event()

    async def slow_contract_sms(_contract: dict[str, Any]) -> None:
        ec.set()
        await rc.wait()

    flow_api.query_contracts = AsyncMock(
        return_value={"password": False, "contracts": [_CONTRACT, _CONTRACT_SECOND]}
    )
    flow_api.request_sms_code = AsyncMock(side_effect=slow_contract_sms)

    init_c = await _init_reconfigure(hass, entry)
    c_step = await hass.config_entries.flow.async_configure(
        init_c["flow_id"], {CONF_PHONE: "+79990000001"}
    )
    assert c_step["step_id"] == "contract"

    c1 = asyncio.create_task(
        hass.config_entries.flow.async_configure(
            c_step["flow_id"], {CONF_CONTRACT: str(_CONTRACT["subscriberId"])}
        )
    )
    await asyncio.wait_for(ec.wait(), timeout=5)
    c2 = asyncio.create_task(
        hass.config_entries.flow.async_configure(
            c_step["flow_id"], {CONF_CONTRACT: str(_CONTRACT_SECOND["subscriberId"])}
        )
    )
    await asyncio.sleep(0)
    rc.set()
    co1, co2 = await asyncio.gather(c1, c2)

    assert co1["type"] == FlowResultType.FORM and co1["step_id"] == "sms"
    assert co2["type"] == FlowResultType.FORM and co2["step_id"] == "sms"
    assert flow_api.request_sms_code.await_count == 1


async def test_reconfigure_overlapping_password_submissions_do_not_double_apply(
    hass: HomeAssistant, flow_api: MagicMock
) -> None:
    """Параллельные отправки на шаге `password` сериализуются и не перезаписывают исход."""
    entry = _add_entry(hass)
    entered = asyncio.Event()
    release = asyncio.Event()

    async def slow_verify_password(*_args: Any) -> dict[str, Any]:
        entered.set()
        await release.wait()
        return {"accessToken": "PW_TOKEN_1", "refreshToken": "PW_RT_1", "operatorId": 1}

    flow_api.query_contracts = AsyncMock(return_value={"password": True})
    flow_api.verify_password = AsyncMock(side_effect=slow_verify_password)

    init = await _init_reconfigure(hass, entry)
    pw_step = await hass.config_entries.flow.async_configure(
        init["flow_id"], {CONF_PHONE: "+79990000001"}
    )
    assert pw_step["step_id"] == "password"

    with patch.object(
        hass.config_entries, "async_reload", new=AsyncMock(return_value=True)
    ) as reload_mock:
        t1 = asyncio.create_task(
            hass.config_entries.flow.async_configure(
                pw_step["flow_id"], {CONF_PASSWORD: "sample-alpha"}
            )
        )
        await asyncio.wait_for(entered.wait(), timeout=5)
        t2 = asyncio.create_task(
            hass.config_entries.flow.async_configure(
                pw_step["flow_id"], {CONF_PASSWORD: "sample-beta"}
            )
        )
        await asyncio.sleep(0)
        release.set()
        r1, r2 = await asyncio.gather(t1, t2)
        await hass.async_block_till_done()

    assert r1["reason"] == "reconfigure_successful"
    assert r2["reason"] == "reconfigure_successful"
    assert flow_api.verify_password.await_count == 1
    assert entry.data[CONF_ACCESS_TOKEN] == "PW_TOKEN_1"
    reload_mock.assert_awaited_once()


async def test_reconfigure_overlapping_sms_and_user_submissions_stay_bound(
    hass: HomeAssistant, flow_api: MagicMock
) -> None:
    """Параллельные отправки на шагах `sms` и `user` не переписывают первый исход (S-40)."""
    entry = _add_entry(hass)
    sms_entered = asyncio.Event()
    sms_release = asyncio.Event()

    async def slow_verify_sms(*_args: Any) -> dict[str, Any]:
        sms_entered.set()
        await sms_release.wait()
        return {"accessToken": "SMS_TOKEN_1", "refreshToken": "SMS_RT_1", "operatorId": 1}

    flow_api.query_contracts = AsyncMock(
        return_value={"password": False, "contracts": [_CONTRACT], "single": True}
    )
    flow_api.verify_sms_code = AsyncMock(side_effect=slow_verify_sms)

    init = await _init_reconfigure(hass, entry)
    sms_step = await hass.config_entries.flow.async_configure(
        init["flow_id"], {CONF_PHONE: "+79990000001"}
    )
    assert sms_step["step_id"] == "sms"

    with patch.object(
        hass.config_entries, "async_reload", new=AsyncMock(return_value=True)
    ) as reload_mock:
        t1 = asyncio.create_task(
            hass.config_entries.flow.async_configure(
                sms_step["flow_id"], {CONF_SMS: "Z1111Q"}
            )
        )
        await asyncio.wait_for(sms_entered.wait(), timeout=5)
        t2 = asyncio.create_task(
            hass.config_entries.flow.async_configure(
                sms_step["flow_id"], {CONF_SMS: "Z2222Q"}
            )
        )
        await asyncio.sleep(0)
        sms_release.set()
        r1, r2 = await asyncio.gather(t1, t2)
        await hass.async_block_till_done()

    assert r1["reason"] == "reconfigure_successful"
    assert r2["reason"] == "reconfigure_successful"
    assert flow_api.verify_sms_code.await_count == 1
    assert entry.data[CONF_ACCESS_TOKEN] == "SMS_TOKEN_1"
    reload_mock.assert_awaited_once()

    # Параллельная отправка на шаге `user`: вторая задача получает уже открытое меню go2rtc.
    user_entered = asyncio.Event()
    user_release = asyncio.Event()

    async def slow_user_sub() -> dict[str, Any]:
        user_entered.set()
        await user_release.wait()
        return {"name": "NewUser", "accountId": "7770001", "id": 7770002}

    flow_api.query_login_subscriber = AsyncMock(side_effect=slow_user_sub)
    user_init = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    u1 = asyncio.create_task(
        hass.config_entries.flow.async_configure(
            user_init["flow_id"], {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "USER_TOKEN_1"}}
        )
    )
    await asyncio.wait_for(user_entered.wait(), timeout=5)
    u2 = asyncio.create_task(
        hass.config_entries.flow.async_configure(
            user_init["flow_id"], {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "USER_TOKEN_2"}}
        )
    )
    await asyncio.sleep(0)
    user_release.set()
    ur1, ur2 = await asyncio.gather(u1, u2)

    assert ur1["type"] == FlowResultType.MENU and ur1["step_id"] == "go2rtc_menu"
    assert ur2["type"] == FlowResultType.MENU and ur2["step_id"] == "go2rtc_menu"
    assert flow_api.query_login_subscriber.await_count == 1


# ─── Security: same-account enforcement (S-31) ──────────────────────────────


@pytest.mark.parametrize(
    "subscriber",
    [
        pytest.param({"name": "Other", "accountId": "9999999", "id": 2000002}, id="account"),
        pytest.param({"name": "Other", "accountId": "1000001", "id": 7777777}, id="subscriber"),
    ],
)
async def test_reconfigure_token_foreign_account_aborts_without_mutating(
    hass: HomeAssistant,
    coordinator_api: MagicMock,
    flow_api: MagicMock,
    subscriber: dict[str, Any],
) -> None:
    """Токен чужого аккаунта даёт abort `wrong_account` и не трогает запись (S-31)."""
    entry = await _loaded_entry(hass, use_go2rtc=False)
    before = dict(entry.data)
    setups = coordinator_api.call_count
    flow_api.query_login_subscriber = AsyncMock(return_value=subscriber)

    result = await _init_reconfigure(hass, entry)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "FOREIGN_AT"}}
    )
    await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "wrong_account"
    assert result["description_placeholders"] == {"account": entry.title}
    assert dict(entry.data) == before
    assert coordinator_api.call_count == setups


@pytest.mark.parametrize(
    "subscriber",
    [
        pytest.param({"name": "Other", "accountId": "9999999", "id": 2000002}, id="account"),
        pytest.param({"name": "Other", "accountId": "1000001", "id": 7777777}, id="subscriber"),
    ],
)
async def test_reconfigure_password_foreign_account_aborts_without_mutating(
    hass: HomeAssistant, flow_api: MagicMock, subscriber: dict[str, Any]
) -> None:
    """Вход паролем в чужой аккаунт прерывается `wrong_account`, запись не меняется."""
    entry = _add_entry(hass)
    before = dict(entry.data)
    flow_api.query_contracts = AsyncMock(return_value={"password": True})
    flow_api.query_login_subscriber = AsyncMock(return_value=subscriber)

    result = await _init_reconfigure(hass, entry)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PHONE: "+79990000002"}
    )
    assert result["step_id"] == "password"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "sample-other-value"}
    )

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "wrong_account"
    assert result["description_placeholders"] == {"account": entry.title}
    assert dict(entry.data) == before


@pytest.mark.parametrize(
    ("contract", "subscriber"),
    [
        pytest.param(
            _CONTRACT_SECOND,
            {"name": "Other", "accountId": "1000099", "id": 2000099},
            id="foreign_contract",
        ),
        pytest.param(
            _CONTRACT,
            {"name": "Other", "accountId": "1000001", "id": 9999999},
            id="token_subscriber_mismatch_returns_none",
        ),
    ],
)
async def test_reconfigure_sms_foreign_account_aborts_without_mutating(
    hass: HomeAssistant,
    flow_api: MagicMock,
    contract: dict[str, Any],
    subscriber: dict[str, Any],
) -> None:
    """Вход по SMS в чужой договор или при расхождении токена — abort `wrong_account`."""
    entry = _add_entry(hass)
    before = dict(entry.data)
    flow_api.query_contracts = AsyncMock(
        return_value={"password": False, "contracts": [contract], "single": True}
    )
    flow_api.query_login_subscriber = AsyncMock(return_value=subscriber)

    result = await _init_reconfigure(hass, entry)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PHONE: "+79990000002"}
    )
    assert result["step_id"] == "sms"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_SMS: "1234"}
    )

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "wrong_account"
    assert result["description_placeholders"] == {"account": entry.title}
    assert dict(entry.data) == before


async def test_reconfigure_sms_multi_contract_foreign_aborts_with_zero_reloads(
    hass: HomeAssistant,
    coordinator_api: MagicMock,
    flow_api: MagicMock,
) -> None:
    """Выбор чужого договора в multi-contract SMS даёт `wrong_account` и 0 перезагрузок."""
    entry = await _loaded_entry(hass, use_go2rtc=False)
    before = dict(entry.data)
    setups = coordinator_api.call_count
    flow_api.query_contracts = AsyncMock(
        return_value={"password": False, "contracts": [_CONTRACT, _CONTRACT_SECOND]}
    )
    flow_api.query_login_subscriber = AsyncMock(
        return_value={"name": "Other", "accountId": "1000099", "id": 2000099}
    )

    result = await _init_reconfigure(hass, entry)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PHONE: "+79990000002"}
    )
    assert result["step_id"] == "contract"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_CONTRACT: str(_CONTRACT_SECOND["subscriberId"])}
    )
    assert result["step_id"] == "sms"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_SMS: "Z1234Q"}
    )
    await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "wrong_account"
    assert result["description_placeholders"] == {"account": entry.title}
    assert dict(entry.data) == before
    assert coordinator_api.call_count == setups


# ─── Error handling & recovery (A-142) ──────────────────────────────────────


@pytest.mark.parametrize(
    ("user_input", "setup_error", "expected_error"),
    [
        pytest.param({}, None, "invalid_phone", id="empty_submit"),
        pytest.param({CONF_PHONE: "   "}, None, "invalid_phone", id="blank_phone"),
        pytest.param(
            {CONF_PHONE: "+79990000001"},
            ("query_contracts", ValueError("unregistered")),
            "unregistered",
            id="unregistered_phone",
        ),
        pytest.param(
            {CONF_PHONE: "+79990000001"},
            ("query_contracts_empty", None),
            "no_contracts",
            id="no_contracts",
        ),
        pytest.param(
            {CONF_PHONE: "+79990000001"},
            ("query_contracts", ValueError("cannot_connect")),
            "cannot_connect",
            id="network_timeout",
        ),
        pytest.param(
            {CONF_PHONE: "+79990000001"},
            ("single_contract_sms", ValueError("limit_exceeded")),
            "limit_exceeded",
            id="single_contract_sms_limit",
        ),
        pytest.param(
            {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "BAD_TOKEN"}},
            ("query_login_subscriber", ValueError("unauthorized")),
            "unauthorized",
            id="invalid_token",
        ),
        pytest.param(
            {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "BAD_TOKEN"}},
            ("query_login_subscriber", ValueError("waf_blocked")),
            "waf_blocked",
            id="token_waf_blocked",
        ),
    ],
)
async def test_reconfigure_form_errors_stay_on_reconfigure_with_account(
    hass: HomeAssistant,
    flow_api: MagicMock,
    user_input: dict[str, Any],
    setup_error: tuple[str, Exception | None] | None,
    expected_error: str,
) -> None:
    """Ошибки валидации и API остаются на шаге `reconfigure` с `{account}`."""
    entry = _add_entry(hass)
    before = dict(entry.data)
    if setup_error is not None:
        kind, err = setup_error
        if kind == "query_contracts":
            flow_api.query_contracts = AsyncMock(side_effect=err)
        elif kind == "query_contracts_empty":
            flow_api.query_contracts = AsyncMock(
                return_value={"password": False, "contracts": []}
            )
        elif kind == "single_contract_sms":
            flow_api.query_contracts = AsyncMock(
                return_value={"password": False, "contracts": [_CONTRACT], "single": True}
            )
            flow_api.request_sms_code = AsyncMock(side_effect=err)
        elif kind == "query_login_subscriber":
            flow_api.query_login_subscriber = AsyncMock(side_effect=err)

    result = await _init_reconfigure(hass, entry)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], user_input)

    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    assert result["errors"] == {CONF_PHONE: expected_error}
    assert result["description_placeholders"] == {"account": entry.title}
    assert dict(entry.data) == before


@pytest.mark.parametrize(
    ("user_input", "failing_method"),
    [
        pytest.param({CONF_PHONE: "+79990000001"}, "query_contracts", id="phone"),
        pytest.param(
            {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "BAD_TOKEN"}},
            "query_login_subscriber",
            id="token",
        ),
    ],
)
async def test_reconfigure_operator_message_keeps_account_and_clears_stale_message(
    hass: HomeAssistant,
    flow_api: MagicMock,
    user_input: dict[str, Any],
    failing_method: str,
) -> None:
    """`OperatorMessageError` в reconfigure держит `{account}` и `{message}` и очищает его."""
    entry = _add_entry(hass)
    setattr(
        flow_api,
        failing_method,
        AsyncMock(side_effect=OperatorMessageError("Доступ ограничен")),
    )

    result = await _init_reconfigure(hass, entry)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], user_input)

    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    assert result["errors"] == {CONF_PHONE: "operator_message"}
    assert result["description_placeholders"] == {
        "account": entry.title,
        "message": "Доступ ограничен",
    }

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PHONE: "   "}
    )
    assert result["step_id"] == "reconfigure"
    assert result["errors"] == {CONF_PHONE: "invalid_phone"}
    assert result["description_placeholders"] == {"account": entry.title}


async def test_reconfigure_wrong_sms_code_and_wrong_password_stay_on_step(
    hass: HomeAssistant, flow_api: MagicMock
) -> None:
    """Неверный SMS-код и неверный пароль показывают ошибку на своём шаге."""
    entry = _add_entry(hass)
    flow_api.query_contracts = AsyncMock(
        return_value={"password": False, "contracts": [_CONTRACT], "single": True}
    )
    flow_api.verify_sms_code = AsyncMock(side_effect=ValueError("invalid_code"))

    sms_flow = await _init_reconfigure(hass, entry)
    sms_flow = await hass.config_entries.flow.async_configure(
        sms_flow["flow_id"], {CONF_PHONE: "+79990000001"}
    )
    assert sms_flow["step_id"] == "sms"
    sms_flow = await hass.config_entries.flow.async_configure(
        sms_flow["flow_id"], {CONF_SMS: "0000"}
    )
    assert sms_flow["type"] == FlowResultType.FORM
    assert sms_flow["step_id"] == "sms"
    assert sms_flow["errors"] == {CONF_SMS: "invalid_code"}

    flow_api.query_contracts = AsyncMock(return_value={"password": True})
    flow_api.verify_password = AsyncMock(side_effect=ValueError("invalid_password"))

    pw_flow = await _init_reconfigure(hass, entry)
    pw_flow = await hass.config_entries.flow.async_configure(
        pw_flow["flow_id"], {CONF_PHONE: "+79990000001"}
    )
    assert pw_flow["step_id"] == "password"
    pw_flow = await hass.config_entries.flow.async_configure(
        pw_flow["flow_id"], {CONF_PASSWORD: "wrong"}
    )
    assert pw_flow["type"] == FlowResultType.FORM
    assert pw_flow["step_id"] == "password"
    assert pw_flow["errors"] == {CONF_PASSWORD: "invalid_password"}


async def test_reconfigure_recovers_after_form_error_and_keeps_device(
    hass: HomeAssistant, flow_api: MagicMock
) -> None:
    """После ошибки на `reconfigure` повторная отправка завершает перенастройку."""
    entry = _add_entry(hass)
    flow_api.query_contracts = AsyncMock(side_effect=ValueError("cannot_connect"))

    result = await _init_reconfigure(hass, entry)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PHONE: "+79990000001"}
    )
    assert result["step_id"] == "reconfigure"
    assert result["errors"] == {CONF_PHONE: "cannot_connect"}

    with patch.object(
        hass.config_entries, "async_reload", new=AsyncMock(return_value=True)
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "FRESH_AT"}}
        )
        await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_ACCESS_TOKEN] == "FRESH_AT"
    _assert_kept_device_identity(entry)


@pytest.mark.parametrize("sms_failure", ["429", "timeout"])
async def test_reconfigure_failed_307_sms_restores_entry_brand(
    hass: HomeAssistant, sms_failure: str
) -> None:
    """В reconfigure отказ 307-SMS чужого оператора возвращает исходный бренд записи."""
    domru_ua = {**_STORED_UA, "operator_id": "3", "brand": "erth"}
    entry = _add_entry(
        hass,
        **{
            CONF_OPERATOR_ID: "3",
            CONF_USER_AGENT: json.dumps(domru_ua),
        },
    )

    def _resp(method: str, url: str, status: int, payload: Any) -> MagicMock:
        response = MagicMock(spec=ClientResponse)
        response.status = status
        response.ok = 200 <= status < 400
        response.reason = "R"
        response.method = method
        response.url = url
        response.headers = {"Content-Type": "application/json"}
        response.json = AsyncMock(return_value=payload)
        return response

    routes: dict[tuple[str, str], Any] = {
        ("GET", "/auth/v2/login/9990000001"): (307, _CONTRACT),  # operatorId=1 (ntk)
        ("POST", "/auth/v2/confirmation/9990000001"): (
            (429, {"errorCode": "5"}) if sms_failure == "429" else TimeoutError()
        ),
        ("GET", "/rest/v3/subscriber-places"): (
            200,
            {
                "data": [
                    {
                        "id": 1,
                        "place": {"id": 3000003},
                        "subscriber": {
                            "id": 2000002,
                            "name": "Ivan",
                            "accountId": "1000001",
                        },
                    }
                ]
            },
        ),
    }

    async def _call(method: str, url: str, **_kwargs: Any) -> Any:
        path = url.split("myhome.proptech.ru", 1)[-1]
        answer = routes[(method, path)]
        if isinstance(answer, BaseException):
            raise answer
        return _resp(method, url, *answer)

    class _FakeSession:
        async def get(self, url: str, **kw: Any) -> Any:
            return await _call("GET", url, **kw)

        async def post(self, url: str, **kw: Any) -> Any:
            return await _call("POST", url, **kw)

    fake_session = _FakeSession()

    with patch(
        "custom_components.elektronny_gorod.http.async_get_clientsession",
        return_value=fake_session,
    ):
        result = await _init_reconfigure(hass, entry)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PHONE: "+79990000001"}
        )
        assert result["type"] == FlowResultType.FORM
        assert result["step_id"] == "reconfigure"
        assert result["description_placeholders"] == {"account": entry.title}

        with patch.object(
            hass.config_entries, "async_reload", new=AsyncMock(return_value=True)
        ):
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"],
                {CONF_ADVANCED: {CONF_ACCESS_TOKEN: "MHAT-domru-fresh"}},
            )
            await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    stored_ua = _assert_kept_device_identity(entry)
    assert stored_ua["brand"] == "erth"
    assert entry.data[CONF_OPERATOR_ID] == "3"


# ─── Translations parity ────────────────────────────────────────────────────


def test_reconfigure_step_is_translated_and_synchronized() -> None:
    """Шаг `reconfigure` переведён во всех трёх файлах и синхронизирован в EN."""
    base = Path(__file__).resolve().parent.parent / "custom_components/elektronny_gorod"
    loaded = {
        name: json.loads((base / name).read_text(encoding="utf-8"))
        for name in ("strings.json", "translations/en.json", "translations/ru.json")
    }
    for name, data in loaded.items():
        step = data["config"]["step"].get("reconfigure")
        assert step, f"{name}: нет шага reconfigure"
        assert step.get("title") and step.get("description")
        assert "{account}" in step["description"], f"{name}: не подставляется account"
        assert step.get("data", {}).get("phone"), f"{name}: нет поля phone"
        advanced = step.get("sections", {}).get("advanced", {})
        assert advanced.get("name") and advanced.get("description")
        assert advanced.get("data", {}).get("access_token")

    assert (
        loaded["strings.json"]["config"]["step"]["reconfigure"]
        == loaded["translations/en.json"]["config"]["step"]["reconfigure"]
    )
