"""Действия (services) интеграции `elektronny_gorod`."""
from __future__ import annotations

from collections.abc import Awaitable
from typing import Any, TypeVar, cast

import probatio as vol
from aiohttp import ClientError

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_DEVICE_ID, ATTR_ENTITY_ID, Platform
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
)
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
)

from .const import DOMAIN, SIP_DATA as _SIP_DATA
from .coordinator import ElektronnyGorodConfigEntry
from .device import device_place_id
from .entity_migration import lock_unique_id
from .http import error_status
from .sip.call_controller import DoorbellCallController
from .temporal_code import (
    SERVICE_GET_TEMPORAL_CODE,
    async_register_temporal_code_service,
)

_T = TypeVar("_T")

SERVICE_ANSWER = "answer"
SERVICE_CREATE_HOME_INVITE = "create_home_invite"
SERVICE_CREATE_TEMPORARY_ACCESS = "create_temporary_access"
SERVICE_HANGUP = "hangup"
SERVICE_LIST_TEMPORARY_ACCESS = "list_temporary_access"
SERVICE_REVOKE_TEMPORARY_ACCESS = "revoke_temporary_access"

ATTR_TTL = "ttl"
ATTR_ACCESS_CONTROL_IDS = "access_control_ids"
ATTR_PASS_ID = "pass_id"

__all__ = [
    "SERVICE_ANSWER",
    "SERVICE_CREATE_HOME_INVITE",
    "SERVICE_CREATE_TEMPORARY_ACCESS",
    "SERVICE_GET_TEMPORAL_CODE",
    "SERVICE_HANGUP",
    "SERVICE_LIST_TEMPORARY_ACCESS",
    "SERVICE_REVOKE_TEMPORARY_ACCESS",
    "_async_register_services",
]


def _loaded_controllers(hass: HomeAssistant) -> list[DoorbellCallController]:
    """Контроллеры загруженных записей — либо внятный отказ.

    Действие существует всегда (правило Bronze `action-setup`), поэтому
    «интеграция не загружена» надо отличать от «сейчас никто не звонит»:
    иначе человек ищет пропущенный вызов вместо выгруженной записи.
    """
    controllers = list(hass.data.get(_SIP_DATA, {}).values())
    if not controllers:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="integration_not_loaded"
        )
    return controllers


async def _service_answer(hass: HomeAssistant, _call: ServiceCall) -> None:
    controllers = _loaded_controllers(hass)
    for controller in controllers:
        if controller.current_call() is not None:
            # Отказ (связь не поднялась, уже идёт разговор, гость повесил
            # трубку) контроллер поднимает сам: причину знает только он.
            await controller.async_answer()
            return
    # Окно ответа истекло, а разговор идёт: `current_call()` уже пуст, но
    # «нет вызова» отправило бы человека искать пропущенный звонок.
    if any(controller.in_conversation for controller in controllers):
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="call_already_active"
        )
    # Успешно завершиться, ничего не сделав, — значит соврать вызывающему.
    # Автоматизация не отличит ответ на звонок от промаха по времени, а
    # человек в интерфейсе не поймёт, почему кнопка молчит. Тот же случай,
    # что кнопка «Закрыть» у замка (правило Silver `action-exceptions`).
    raise ServiceValidationError(
        translation_domain=DOMAIN, translation_key="no_active_call"
    )


async def _service_hangup(hass: HomeAssistant, _call: ServiceCall) -> None:
    # Спрашиваем контроллер, было ли что снимать, а не «идёт ли вызов»:
    # `current_call()` гаснет по истечении окна ответа, а разговор живёт
    # дальше. Отбой по этому признаку отказывался завершать живой
    # разговор с открытым микрофоном — он держался до страховки.
    torn_down = False
    for controller in _loaded_controllers(hass):
        if await controller.async_hangup():
            torn_down = True
    if not torn_down:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="no_active_call"
        )


def _place_entry(
    hass: HomeAssistant, device_id: str
) -> tuple[ElektronnyGorodConfigEntry, str]:
    """Найти загруженную запись и адрес по выбранному устройству.

    Маршрутизация структурная, а не поисковая: устройство адреса создано
    в реестре под конкретной записью, поэтому у двух аккаунтов их нельзя
    перепутать. Искать адрес перебором записей было бы можно, но тогда
    совпадение id в чужом аккаунте увело бы запрос под чужой токен.
    """
    registry = dr.async_get(hass)
    device = registry.async_get(device_id)
    place_id = device_place_id(device)
    if device is None or place_id is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="invite_not_a_place"
        )

    # С HA 2026.8 устройство принадлежит одной записи (`config_entry_id`);
    # `config_entries` с 2026.10 предупреждает и уйдёт в 2027.10. Исключение —
    # id устройства до этого разделения (адрес двух аккаунтов, id сохранён в
    # скрипте): реестр собирает его из частей, а `config_entry_id` у сборки —
    # только бывшая основная запись. Перебираем части, чтобы выгруженная
    # основная запись не закрыла живую вторую.
    owners = registry.async_get_devices_for_composite_device_id(device_id) or [device]
    for owner in owners:
        entry = hass.config_entries.async_get_entry(owner.config_entry_id)
        if (
            entry is not None
            and entry.domain == DOMAIN
            and entry.state is ConfigEntryState.LOADED
        ):
            return cast("ElektronnyGorodConfigEntry", entry), place_id

    # Устройство в реестре переживает выгрузку записи. Без этой ветки
    # человек получил бы «нет такого адреса» и пошёл искать адрес,
    # а не выключенную интеграцию.
    raise ServiceValidationError(
        translation_domain=DOMAIN, translation_key="integration_not_loaded"
    )


async def _require_admin(hass: HomeAssistant, call: ServiceCall) -> None:
    """Пропустить только администратора HA с живым контекстом вызова.

    Одной «авторизации» в HA мало: действие выдаёт доступ к дому или к
    дверям у оператора, и раздавать его автоматизации нельзя. Ядерный
    `async_register_admin_service` тут не подходит намеренно: он
    пропускает вызов без пользователя, а автоматизация стирает `user_id`
    (`automation/entity.py:489,802`, `Context(parent_id=...)`) — и любой
    домочадец, дёрнув `automation.trigger`, чеканил бы ключ от подъезда.
    Цена решения: из автоматизации действие недоступно, из скрипта от
    администратора — работает (скрипт контекст вызывающего хранит).

    Отказ поднимает `Unauthorized(context=call.context)` (как ядерный
    `_async_admin_handler`): в HA 2026.12 `Unauthorized` не принимает
    `translation_key`, но именно по этому типу ядро отличает отказ в
    правах от ошибки ввода (REST API возвращает 401, `core.py` пишет
    warning без трейсбека, WS `call_service` шлёт `home_assistant_error`
    с текстом `Unauthorized` вместо `service_validation_error`).
    """
    user = (
        await hass.auth.async_get_user(call.context.user_id)
        if call.context.user_id
        else None
    )
    if user is None or not user.is_admin:
        raise Unauthorized(context=call.context)


async def _require_admin_place_entry(
    hass: HomeAssistant,
    call: ServiceCall,
) -> tuple[ElektronnyGorodConfigEntry, str]:
    """Verify an admin call context and resolve the target loaded entry + place_id."""
    await _require_admin(hass, call)
    return _place_entry(hass, str(call.data[ATTR_DEVICE_ID]))


def _temp_access_error(err: Exception) -> Exception:
    """Перевести отказ `mh-temp-pass` во внятную ошибку.

    404 — услуга `TEMP_PASS` на адресе не подключена оператором (A-118):
    это не поломка, а ожидаемое состояние, пока услуги нет. Остальное —
    сетевой отказ или битое тело на 200; сырой текст наружу нельзя, он
    несёт URL с id адреса.
    """
    if error_status(err) == 404:
        return ServiceValidationError(
            translation_domain=DOMAIN, translation_key="temp_access_not_connected"
        )
    return HomeAssistantError(
        translation_domain=DOMAIN, translation_key="temp_access_request_failed"
    )


async def _run_temp_access(coro: Awaitable[_T]) -> _T:
    """Await a `mh-temp-pass` request and normalize transport/body errors."""
    try:
        return await coro
    except (ClientError, TimeoutError, ValueError) as err:
        raise _temp_access_error(err) from err


def _lock_index_for_place(
    entry: ElektronnyGorodConfigEntry, place_id: str
) -> dict[str, int]:
    """Сопоставить `unique_id` замков выбранного адреса с числовым `access_control_id`."""
    result: dict[str, int] = {}
    for lk in (entry.runtime_data.data or {}).get("locks") or []:
        lk_place_id = lk.get("place_id")
        ac_id = lk.get("access_control_id")
        if lk_place_id is None or ac_id is None or str(lk_place_id) != place_id:
            continue
        try:
            numeric_ac_id = int(ac_id)
        except (TypeError, ValueError):
            continue
        entrance_id = lk.get("entrance_id")
        uid = lock_unique_id(
            str(lk_place_id),
            str(ac_id),
            str(entrance_id) if entrance_id else None,
        )
        result[uid] = numeric_ac_id
    return result


def _resolve_temp_access_entity_ids(
    hass: HomeAssistant,
    entry: ElektronnyGorodConfigEntry,
    place_id: str,
    entity_ids: list[str],
) -> list[int]:
    """Преобразовать выбранные `lock.*` адреса в уникальные `access_control_id`."""
    registry = er.async_get(hass)
    by_uid = _lock_index_for_place(entry, place_id)
    resolved: list[int] = []
    for entity_id in entity_ids:
        ent_entry = registry.async_get(entity_id)
        if (
            ent_entry is None
            or ent_entry.platform != DOMAIN
            or ent_entry.domain != Platform.LOCK
            or ent_entry.config_entry_id != entry.entry_id
            or ent_entry.unique_id not in by_uid
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="temp_access_bad_control",
            )
        ac_id = by_uid[ent_entry.unique_id]
        if ac_id not in resolved:
            resolved.append(ac_id)
    return resolved


def _resolve_temp_access_ids(
    controls: list[dict[str, Any]],
    requested: Any,
) -> list[int]:
    """Validate requested access control IDs or fall back to all eligible controls."""
    available_ids = [c["id"] for c in controls if isinstance(c.get("id"), int)]
    if requested:
        ids = [int(x) for x in requested]
        if any(i not in available_ids for i in ids):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="temp_access_bad_control",
            )
    else:
        # Без явного списка — все объекты адреса, которым доступ можно
        # выдать: самый частый сценарий «пусти гостя во все двери».
        ids = available_ids
    if not ids:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="temp_access_no_controls"
        )
    return ids


def _summarize_access_control(obj: dict[str, Any]) -> dict[str, Any]:
    """Project an access-control payload to its public service response fields."""
    return {"id": obj.get("id"), "name": obj.get("name")}


async def _service_create_home_invite(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Выдать вызывающему ссылку-приглашение в дом.

    Ответ — действующее приглашение: принять его может кто угодно, кто
    увидел ссылку. Поэтому `SupportsResponse.ONLY` — оно уходит
    вызывающему и не оседает ни в сущности, ни в состоянии, ни в наших
    логах. Инвариантом это назвать нельзя: ядро пишет исходящий кадр
    целиком при `websocket_api: debug`, а `response_variable` кладёт
    ответ в трассировку скрипта. Расширяя состав ответа, помни про эти
    два стока — они вне нашего контроля (S-26).
    """
    entry, place_id = await _require_admin_place_entry(hass, call)

    try:
        invite = await entry.runtime_data.api.create_home_invite(place_id)
    except (ClientError, TimeoutError, ValueError) as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="invite_request_failed"
        ) from err

    link = invite.get("link")
    if not link:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="invite_empty"
        )
    return {"link": link, "message": invite.get("message")}


async def _service_create_temporary_access(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Выдать ссылку временного доступа к выбранным дверям (A-118)."""
    entry, place_id = await _require_admin_place_entry(hass, call)
    api = entry.runtime_data.api
    ttl = int(call.data[ATTR_TTL])
    entity_ids = call.data.get(ATTR_ENTITY_ID) or []
    raw_ids = call.data.get(ATTR_ACCESS_CONTROL_IDS) or []
    if entity_ids and raw_ids:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="temp_access_conflicting_targets",
        )
    requested_ids = (
        _resolve_temp_access_entity_ids(hass, entry, place_id, entity_ids)
        if entity_ids
        else raw_ids
    )

    allowed_ttls = await _run_temp_access(api.query_temp_access_ttls(place_id))
    controls = await _run_temp_access(api.query_temp_access_controls(place_id))

    if ttl not in allowed_ttls:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="temp_access_bad_ttl",
            translation_placeholders={
                "allowed": ", ".join(str(t) for t in allowed_ttls)
            },
        )

    ids = _resolve_temp_access_ids(controls, requested_ids)
    created = await _run_temp_access(api.create_temp_pass(place_id, ttl, ids))

    message = created.get("sharedLinkMessage")
    if not message:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="temp_access_empty"
        )
    return {
        "message": message,
        "expires_at": created.get("expiredAt"),
        "status": created.get("status"),
    }


async def _service_list_temporary_access(
    hass: HomeAssistant, call: ServiceCall
) -> ServiceResponse:
    """Показать выданные ссылки адреса и объекты, доступные для выдачи (A-118).

    🔴 Ссылку (`sharedLinkMessage`) наружу НЕ отдаём: список нужен, чтобы
    отозвать доступ по `id`, а не чтобы переслать ссылку заново.
    """
    entry, place_id = await _require_admin_place_entry(hass, call)
    api = entry.runtime_data.api
    passes = await _run_temp_access(api.query_temp_passes(place_id))
    controls = await _run_temp_access(api.query_temp_access_controls(place_id))
    return {
        "available_access_controls": [
            _summarize_access_control(obj) for obj in controls
        ],
        "passes": [
            {
                "id": item.get("id"),
                "status": item.get("status"),
                "expires_at": item.get("expiredAt"),
                "access_controls": [
                    _summarize_access_control(obj)
                    for obj in (item.get("availableAccessControl") or [])
                    if isinstance(obj, dict)
                ],
            }
            for item in passes
        ],
    }


async def _service_revoke_temporary_access(
    hass: HomeAssistant, call: ServiceCall
) -> None:
    """Отозвать выданную ссылку по `pass_id` (A-118)."""
    entry, place_id = await _require_admin_place_entry(hass, call)
    pass_id = int(call.data[ATTR_PASS_ID])
    api = entry.runtime_data.api
    issued = await _run_temp_access(api.query_temp_passes(place_id))
    if not any(item.get("id") == pass_id for item in issued):
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="temp_access_unknown_pass"
        )
    await _run_temp_access(api.delete_temp_pass(place_id, pass_id))
    remaining = await _run_temp_access(api.query_temp_passes(place_id))
    if any(item.get("id") == pass_id for item in remaining):
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="temp_access_revoke_failed"
        )


def _register_temp_access_services(hass: HomeAssistant) -> None:
    """Зарегистрировать действия временного доступа (`mh-temp-pass`)."""
    async def _create_temporary_access(call: ServiceCall) -> ServiceResponse:
        return await _service_create_temporary_access(hass, call)

    async def _list_temporary_access(call: ServiceCall) -> ServiceResponse:
        return await _service_list_temporary_access(hass, call)

    async def _revoke_temporary_access(call: ServiceCall) -> None:
        await _service_revoke_temporary_access(hass, call)

    hass.services.async_register(
        DOMAIN,
        SERVICE_CREATE_TEMPORARY_ACCESS,
        _create_temporary_access,
        schema=vol.Schema(
            {
                vol.Required(ATTR_DEVICE_ID): cv.string,
                vol.Required(ATTR_TTL): vol.Coerce(int),
                vol.Optional(ATTR_ENTITY_ID): vol.Any(None, cv.entity_ids),
                # Обратная совместимость для YAML: форма шлёт `null` или скаляр,
                # ensure_list сводит оба к списку.
                vol.Optional(ATTR_ACCESS_CONTROL_IDS): vol.All(
                    cv.ensure_list, [vol.Coerce(int)]
                ),
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_LIST_TEMPORARY_ACCESS,
        _list_temporary_access,
        schema=vol.Schema({vol.Required(ATTR_DEVICE_ID): cv.string}),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REVOKE_TEMPORARY_ACCESS,
        _revoke_temporary_access,
        schema=vol.Schema(
            {
                vol.Required(ATTR_DEVICE_ID): cv.string,
                vol.Required(ATTR_PASS_ID): vol.Coerce(int),
            }
        ),
    )


def _async_register_services(hass: HomeAssistant) -> None:
    """Зарегистрировать действия интеграции (один раз на интеграцию).

    Сервисы без target: действуют на текущий звонящий домофон — резолвят
    контроллер с активным вызовом (`current_call`). Это mirror UX приложения
    («Ответить» на входящий), без необходимости указывать устройство.
    """
    if hass.services.has_service(DOMAIN, SERVICE_ANSWER):
        return

    async def _answer(call: ServiceCall) -> None:
        await _service_answer(hass, call)

    async def _hangup(call: ServiceCall) -> None:
        await _service_hangup(hass, call)

    async def _create_home_invite(call: ServiceCall) -> ServiceResponse:
        return await _service_create_home_invite(hass, call)

    hass.services.async_register(DOMAIN, SERVICE_ANSWER, _answer)
    hass.services.async_register(DOMAIN, SERVICE_HANGUP, _hangup)
    hass.services.async_register(
        DOMAIN,
        SERVICE_CREATE_HOME_INVITE,
        _create_home_invite,
        schema=vol.Schema({vol.Required(ATTR_DEVICE_ID): cv.string}),
        supports_response=SupportsResponse.ONLY,
    )
    _register_temp_access_services(hass)
    async_register_temporal_code_service(hass)
