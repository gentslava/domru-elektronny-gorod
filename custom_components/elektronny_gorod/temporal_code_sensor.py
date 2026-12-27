"""Кэшируемый сенсор аварийного кода на устройстве домофона (`RestoreSensor`).

В официальном приложении (APK 9.13.0) `/rest/v1/temporal-codes` не опрашивается
в фоне и запрашивается строго по одному `accessControlId` (смешанный пакет с
неподдерживаемым id на живом сервере возвращает `500`/`errorCode: 6000`).

Сенсор хранит последний полученный код в состоянии HA (`RestoreSensor`) и не
добавляет 5-минутный опрос в координатор (`_attr_should_poll = False`):
- при старте со свежим кэшем (`fetched_at` моложе `TEMPORAL_CODE_CACHE_TTL` =
  7 дней) сетевой запрос не делается вообще;
- при холодном старте или истёкшем кэше выполняется одиночный отложенный
  запрос с разнесением по дверям;
- двери без кода (`500`/`6000` или пустой ответ) получают негативный кэш на
  7 дней (`unknown`, без шума в логах);
- сетевые сбои не стирают ранее закэшированный код и повторяются через 1 ч;
- `homeassistant.update_entity` принудительно обновляет код, а действие
  `elektronny_gorod.get_temporal_code` синхронизирует сенсор без второго запроса.

В логи интеграции и `diagnostics.py` сам код не попадает.
"""
from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from aiohttp import ClientError

from homeassistant.components.sensor import RestoreSensor
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .const import DOMAIN, LOGGER
from .coordinator import ElektronnyGorodConfigEntry
from .device import intercom_device_info, place_device_id, place_manufacturer
from .temporal_code import (
    async_query_temporal_code,
    is_temporal_code_unavailable_error,
    parse_temporal_code_payload,
    temporal_code_signal,
)

TEMPORAL_CODE_CACHE_TTL = timedelta(days=7)
TEMPORAL_CODE_TRANSIENT_RETRY_DELAY = timedelta(hours=1)
INITIAL_REFRESH_DELAY_SECONDS = 5.0
INITIAL_REFRESH_STAGGER_SECONDS = 1.5
INITIAL_REFRESH_MAX_DELAY_SECONDS = 30.0


class ElektronnyGorodEmergencyCodeSensor(RestoreSensor):
    """Кэшируемый аварийный код клавиатуры на устройстве домофона."""

    _attr_has_entity_name = True
    _attr_translation_key = "emergency_code"
    _attr_icon = "mdi:dialpad"
    _attr_should_poll = False

    def __init__(
        self,
        entry: ElektronnyGorodConfigEntry,
        lock_info: dict[str, Any],
        manufacturer: str,
        via_device_id: str | None = None,
        *,
        stagger_index: int = 0,
    ) -> None:
        self._entry = entry
        self._place_id = str(lock_info["place_id"])
        self._access_control_id = str(lock_info["access_control_id"])
        self._stagger_index = stagger_index
        self._attr_native_value: str | None = None
        self._panel_type: str | None = None
        self._code_updated_at: str | None = None
        self._fetched_at: datetime | None = None
        self._refresh_lock = asyncio.Lock()
        self._cancel_timer: CALLBACK_TYPE | None = None
        self._bg_task: asyncio.Task[None] | None = None
        self._unloaded = False
        self._cache_revision = 0
        self._attr_unique_id = (
            f"{DOMAIN}_emergency_code_{self._place_id}_{self._access_control_id}"
        )
        self._attr_device_info = intercom_device_info(
            self._place_id,
            self._access_control_id,
            lock_info.get("entrance_id"),
            lock_info["name"],
            manufacturer,
            via_device_id,
        )

    @property
    def extra_state_attributes(self) -> dict[str, str | None]:
        """Вернуть метаданные кэша (тип панели, дату оператора и время проверки)."""
        return {
            "panel_type": self._panel_type,
            "code_updated_at": self._code_updated_at,
            "fetched_at": (
                self._fetched_at.isoformat() if self._fetched_at is not None else None
            ),
        }

    async def async_added_to_hass(self) -> None:
        """Восстановить кэш, подписаться на действие и запланировать редкую сверку."""
        await super().async_added_to_hass()
        await self._async_restore_cache()
        self._sync_device_hw_version()
        self.async_on_remove(self._cleanup)
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                temporal_code_signal(self._entry.entry_id, self._access_control_id),
                self._handle_external_code,
            )
        )
        self._schedule_refresh(self._initial_refresh_delay())

    async def _async_restore_cache(self) -> None:
        """Восстановить код и время проверки из `RestoreSensor` / последнего State."""
        last_sensor = await self.async_get_last_sensor_data()
        last_state = await self.async_get_last_state()
        if last_sensor is not None and isinstance(last_sensor.native_value, str):
            self._attr_native_value = last_sensor.native_value
        elif (
            last_sensor is None
            and last_state is not None
            and last_state.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE, "")
        ):
            self._attr_native_value = last_state.state

        if last_state is None:
            return
        attrs = last_state.attributes
        panel_type = attrs.get("panel_type")
        code_updated_at = attrs.get("code_updated_at")
        fetched_raw = attrs.get("fetched_at")
        self._panel_type = panel_type if isinstance(panel_type, str) else None
        self._code_updated_at = (
            code_updated_at if isinstance(code_updated_at, str) else None
        )
        if isinstance(fetched_raw, str):
            parsed = dt_util.parse_datetime(fetched_raw)
            if parsed is not None:
                self._fetched_at = dt_util.as_utc(parsed)

    def _initial_refresh_delay(self) -> float:
        """Вернуть задержку до следующей сверки с учётом свежести кэша."""
        if self._fetched_at is not None:
            age = dt_util.utcnow() - self._fetched_at
            if timedelta(0) <= age < TEMPORAL_CODE_CACHE_TTL:
                return (TEMPORAL_CODE_CACHE_TTL - age).total_seconds()
        return min(
            INITIAL_REFRESH_DELAY_SECONDS
            + self._stagger_index * INITIAL_REFRESH_STAGGER_SECONDS,
            INITIAL_REFRESH_MAX_DELAY_SECONDS,
        )

    @callback
    def _cleanup(self) -> None:
        """Остановить отложенный таймер и фоновую задачу при выгрузке сущности."""
        self._unloaded = True
        if self._cancel_timer is not None:
            self._cancel_timer()
            self._cancel_timer = None
        if self._bg_task is not None and not self._bg_task.done():
            self._bg_task.cancel()
        self._bg_task = None

    @callback
    def _schedule_refresh(self, delay_seconds: float) -> None:
        """Переставить одиночный таймер следующей проверки."""
        if self._cancel_timer is not None:
            self._cancel_timer()
            self._cancel_timer = None
        if self._unloaded:
            return
        self._cancel_timer = async_call_later(
            self.hass, max(delay_seconds, 0.0), self._on_refresh_timer
        )

    @callback
    def _on_refresh_timer(self, _now: datetime) -> None:
        """Запустить фоновый запрос кода, если другой запрос сейчас не идёт."""
        self._cancel_timer = None
        if self._unloaded or self._refresh_lock.locked():
            return
        self._bg_task = self._entry.async_create_background_task(
            self.hass,
            self._async_run_background_refresh(),
            name=f"{DOMAIN}_temporal_code_{self._access_control_id}",
            eager_start=False,
        )

    async def _async_run_background_refresh(self) -> None:
        try:
            await self._async_refresh(write_state=True)
        finally:
            self._bg_task = None

    @callback
    def _handle_external_code(self, payload: dict[str, str | None] | None) -> None:
        """Синхронизировать сенсор после ручного вызова `get_temporal_code`."""
        if self._unloaded:
            return
        self._cache_revision += 1
        if payload is None:
            self._apply_unavailable()
        else:
            self._apply_code(payload)
        self._schedule_refresh(TEMPORAL_CODE_CACHE_TTL.total_seconds())
        self.async_write_ha_state()

    def _sync_device_hw_version(self) -> None:
        """Отобразить тип панели (`BEWARD` и т.п.) в `hw_version` карточки домофона."""
        if not self._panel_type or self._unloaded:
            return
        device = self.device_entry
        if (
            not isinstance(device, dr.DeviceEntry)
            or device.hw_version == self._panel_type
        ):
            return
        dr.async_get(self.hass).async_update_device(
            device.id, hw_version=self._panel_type
        )

    def _apply_code(self, payload: dict[str, str | None]) -> None:
        self._attr_native_value = payload["code"]
        self._panel_type = payload["type"]
        self._code_updated_at = payload["update_date"]
        self._fetched_at = dt_util.utcnow()
        self._sync_device_hw_version()

    def _apply_unavailable(self) -> None:
        self._attr_native_value = None
        self._panel_type = None
        self._code_updated_at = None
        self._fetched_at = dt_util.utcnow()

    async def async_update(self) -> None:
        """Принудительное обновление по `homeassistant.update_entity`."""
        await self._async_refresh(write_state=False)

    def _handle_refresh_error(self, err: Exception, *, write_state: bool) -> None:
        if is_temporal_code_unavailable_error(err):
            LOGGER.debug(
                "Emergency code unavailable for access_control_id=%s",
                self._access_control_id,
            )
            self._apply_unavailable()
            self._schedule_refresh(TEMPORAL_CODE_CACHE_TTL.total_seconds())
            if write_state:
                self.async_write_ha_state()
            return
        LOGGER.debug(
            "Emergency code refresh deferred for access_control_id=%s (%s)",
            self._access_control_id,
            type(err).__name__,
        )
        self._schedule_refresh(TEMPORAL_CODE_TRANSIENT_RETRY_DELAY.total_seconds())

    async def _async_refresh(self, *, write_state: bool) -> None:
        """Спросить код у оператора, обновить кэш и переставить таймер."""
        async with self._refresh_lock:
            if self._unloaded:
                return
            if self._entry.state is not ConfigEntryState.LOADED:
                self._schedule_refresh(INITIAL_REFRESH_DELAY_SECONDS)
                return
            revision = self._cache_revision
            try:
                raw = await async_query_temporal_code(
                    self._entry.runtime_data.api.http,
                    self._access_control_id,
                )
            except (ClientError, TimeoutError, ValueError, TypeError) as err:
                if not self._unloaded and self._cache_revision == revision:
                    self._handle_refresh_error(err, write_state=write_state)
                return

            if self._unloaded or self._cache_revision != revision:
                return
            parsed = parse_temporal_code_payload(raw)
            if parsed is None:
                self._apply_unavailable()
            else:
                self._apply_code(parsed)
            self._schedule_refresh(TEMPORAL_CODE_CACHE_TTL.total_seconds())
            if write_state:
                self.async_write_ha_state()


def build_emergency_code_sensors(
    hass: HomeAssistant,
    entry: ElektronnyGorodConfigEntry,
    locks_by_ac: Mapping[tuple[str, str | int], dict[str, Any]],
) -> list[ElektronnyGorodEmergencyCodeSensor]:
    """Собрать кэшируемые сенсоры аварийного кода по одному на домофон."""
    coordinator_data = entry.runtime_data.data
    return [
        ElektronnyGorodEmergencyCodeSensor(
            entry,
            lk,
            place_manufacturer(coordinator_data, lk["place_id"]),
            place_device_id(hass, entry.entry_id, str(lk["place_id"])),
            stagger_index=idx,
        )
        for idx, lk in enumerate(locks_by_ac.values())
    ]
