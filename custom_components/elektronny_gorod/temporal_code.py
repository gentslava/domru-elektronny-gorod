"""Аварийный код домофона (`GET /rest/v1/temporal-codes`) и действие HA.

Контракт снят из APK 9.13.0 («Мой Дом» / «Умный Дом.ру», `c2c`/`k2c`) и
подтверждён живой пробой (`live-verified`, ADR-0006).

🔴 Возвращённый `code` — долгоживущий физический код входа в подъезд
(на живой пробе `updateDate` месячной давности, не одноразовый).
Не логировать и не класть в `entry.data` / `coordinator.data` / `diagnostics.py`:
действие работает как `SupportsResponse.ONLY` (с оговоркой S-26 про трассировки
скриптов и `websocket_api: debug`) и по решению владельца синхронизирует
кэшируемый `RestoreSensor` (`temporal_code_sensor.py`) на устройстве домофона.
"""
from __future__ import annotations

from typing import Any, cast
from urllib.parse import urlencode

import probatio as vol
from aiohttp import ClientError, ClientResponse

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID, Platform
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceValidationError,
    Unauthorized,
    UnknownUser,
)
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import DOMAIN
from .coordinator import ElektronnyGorodConfigEntry
from .entity_migration import lock_unique_id
from .http import HTTP, OperatorResponseError, error_status

SERVICE_GET_TEMPORAL_CODE = "get_temporal_code"


def temporal_code_signal(entry_id: str, access_control_id: str) -> str:
    """Сигнал синхронизации аварийного кода для конкретного домофона записи."""
    return f"{DOMAIN}_temporal_code_{entry_id}_{access_control_id}"


def is_temporal_code_unavailable_error(err: Exception) -> bool:
    """Вернуть True, если оператор явно ответил отсутствием кода (`500`/`6000`)."""
    if isinstance(err, OperatorResponseError) and error_status(err) == 500:
        err_body = err.error_body
        if isinstance(err_body, dict) and str(err_body.get("errorCode", "")) == "6000":
            return True
    return False


def parse_temporal_code_payload(
    raw: dict[str, Any],
) -> dict[str, str | None] | None:
    """Извлечь `{code, type, update_date}` из ответа оператора или `None`."""
    code = raw.get("code")
    if not isinstance(code, str) or not code.strip():
        return None
    panel_type = raw.get("type")
    update_date = raw.get("updateDate")
    return {
        "code": code,
        "type": panel_type if isinstance(panel_type, str) else None,
        "update_date": update_date if isinstance(update_date, str) else None,
    }


async def async_query_temporal_code(
    http: HTTP, access_control_id: str | int
) -> dict[str, Any]:
    """Запросить аварийный код домофона по `access_control_id`.

    `GET /rest/v1/temporal-codes?accessControlIds=<id>` отдаёт голый
    JSON-массив `[{"accessControlId", "code", "type", "updateDate"}]`
    (обёртка `{"data": [...]}` также допускается).
    """
    target_id = str(access_control_id)
    query = urlencode({"accessControlIds": target_id})
    api_url = f"/rest/v1/temporal-codes?{query}"
    response = await http.get(api_url)
    if not isinstance(response, ClientResponse):
        raise TypeError(
            f"Expected ClientResponse, got {type(response).__name__}"
        )
    payload = await response.json()
    if isinstance(payload, dict):
        payload = payload.get("data")
    if not isinstance(payload, list):
        return {}
    for item in payload:
        if (
            isinstance(item, dict)
            and item.get("accessControlId") is not None
            and not isinstance(item.get("accessControlId"), bool)
            and str(item.get("accessControlId")) == target_id
        ):
            return item
    return {}


def _lock_entry(
    hass: HomeAssistant, entity_id: str
) -> tuple[ElektronnyGorodConfigEntry, str]:
    """Найти загруженную запись и `access_control_id` по сущности замка.

    Маршрутизация структурная, через `entity_registry` конкретной записи
    (как `_place_entry`): замок чужого аккаунта не может уйти под чужой токен.
    """
    ent_entry = er.async_get(hass).async_get(entity_id)
    if (
        ent_entry is None
        or ent_entry.platform != DOMAIN
        or ent_entry.domain != Platform.LOCK
        or ent_entry.config_entry_id is None
    ):
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="temporal_code_not_a_lock"
        )

    entry = hass.config_entries.async_get_entry(ent_entry.config_entry_id)
    if (
        entry is None
        or entry.domain != DOMAIN
        or entry.state is not ConfigEntryState.LOADED
    ):
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="integration_not_loaded"
        )

    loaded = cast("ElektronnyGorodConfigEntry", entry)
    locks = (loaded.runtime_data.data or {}).get("locks") or []
    for lk in locks:
        place_id = lk.get("place_id")
        ac_id = lk.get("access_control_id")
        if place_id is None or ac_id is None:
            continue
        entrance_id = lk.get("entrance_id")
        uid = lock_unique_id(
            str(place_id),
            str(ac_id),
            str(entrance_id) if entrance_id else None,
        )
        if uid == ent_entry.unique_id:
            return loaded, str(ac_id)

    raise HomeAssistantError(
        translation_domain=DOMAIN, translation_key="temporal_code_unavailable"
    )


def _temporal_code_error(err: Exception) -> HomeAssistantError:
    """Перевести отказ `temporal-codes` во внятную ошибку без утечки URL/тела."""
    if is_temporal_code_unavailable_error(err):
        return HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="temporal_code_unavailable",
        )
    return HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="temporal_code_request_failed",
    )


async def _async_require_lock_control(
    hass: HomeAssistant, call: ServiceCall, entity_id: str
) -> None:
    """Проверить право пользователя управлять выбранным замком.

    Автоматизации (`user_id is None`) и администраторы проходят всегда.
    Обычные домочадцы в группе `system-users` имеют `POLICY_CONTROL` по
    умолчанию; пользователи с ограниченной политикой сущностей (например,
    `read-only` или запрет на замок) получают `Unauthorized`, а неизвестный
    `user_id` — `UnknownUser` до обращения к реестру и оператору.
    """
    if not call.context.user_id:
        return
    user = await hass.auth.async_get_user(call.context.user_id)
    if user is None:
        raise UnknownUser(context=call.context)
    if not user.is_admin and not user.permissions.check_entity(
        entity_id, POLICY_CONTROL
    ):
        raise Unauthorized(context=call.context)


async def _service_get_temporal_code(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Запросить аварийный код домофона у оператора по требованию.

    🔴 В отличие от `create_home_invite` / `mh-temp-pass`, действие не
    ограничено администратором HA: в мобильном приложении аварийный код
    доступен всем участникам дома (не только владельцу), и без `_require_admin`
    его можно вызывать из автоматизаций (например, прислать код в пуш при
    отказе `lock.unlock`). Для аутентифицированного не-администратора при этом
    проверяется право управления выбранным замком (`POLICY_CONTROL`).
    """
    entity_id = str(call.data[ATTR_ENTITY_ID])
    await _async_require_lock_control(hass, call, entity_id)
    entry, access_control_id = _lock_entry(hass, entity_id)

    try:
        raw = await async_query_temporal_code(
            entry.runtime_data.api.http, access_control_id
        )
    except (ClientError, TimeoutError, ValueError) as err:
        if is_temporal_code_unavailable_error(err):
            async_dispatcher_send(
                hass,
                temporal_code_signal(entry.entry_id, access_control_id),
                None,
            )
        raise _temporal_code_error(err) from err

    parsed = parse_temporal_code_payload(raw)
    if parsed is None:
        async_dispatcher_send(
            hass,
            temporal_code_signal(entry.entry_id, access_control_id),
            None,
        )
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="temporal_code_unavailable"
        )
    async_dispatcher_send(
        hass,
        temporal_code_signal(entry.entry_id, access_control_id),
        parsed,
    )
    return cast(ServiceResponse, parsed)


def async_register_temporal_code_service(hass: HomeAssistant) -> None:
    """Зарегистрировать действие `elektronny_gorod.get_temporal_code`."""
    async def _get_temporal_code(call: ServiceCall) -> ServiceResponse:
        return await _service_get_temporal_code(hass, call)

    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_TEMPORAL_CODE,
        _get_temporal_code,
        schema=vol.Schema({vol.Required(ATTR_ENTITY_ID): cv.entity_id}),
        supports_response=SupportsResponse.ONLY,
    )
