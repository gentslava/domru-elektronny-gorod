"""Pure validation, account-identity, and schema helpers for config/options flows."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import probatio as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.data_entry_flow import SectionConfig, section

from .api import OperatorMessageError
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_ACCOUNT_ID,
    CONF_ADVANCED,
    CONF_GO2RTC_BASE_URL,
    CONF_GO2RTC_KEEP_WARM,
    CONF_GO2RTC_KEEP_WARM_HIDDEN,
    CONF_GO2RTC_PASSWORD,
    CONF_GO2RTC_RTSP_HOST,
    CONF_GO2RTC_USERNAME,
    CONF_PHONE,
    CONF_SUBSCRIBER_ID,
    CONF_USE_GO2RTC,
    CONF_USER_AGENT,
    DEFAULT_GO2RTC_BASE_URL,
    DEFAULT_GO2RTC_KEEP_WARM,
    DEFAULT_GO2RTC_KEEP_WARM_HIDDEN,
)
from .go2rtc import entry_option_or_data


def legacy_ua_account_id(stored: Mapping[str, Any]) -> str | None:
    """Извлечь `account_id` из JSON `user_agent` для legacy-записей без верхних ID."""
    raw = stored.get(CONF_USER_AGENT)
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else None
    except ValueError:
        return None
    account_id = parsed.get("account_id") if isinstance(parsed, Mapping) else None
    return None if account_id in (None, "", "null") else str(account_id)


def verify_target_subscriber(
    stored: Mapping[str, Any],
    raw_subscriber: Mapping[str, Any],
    *,
    require_identity: bool = False,
) -> dict[str, Any] | None:
    """Проверить сырой профиль абонента против сохранённой записи (S-31, dd6e3fb0).

    Сохранённый `account_id` никогда не подставляется до проверки идентичности:
    - если в записи есть `subscriber_id`, он обязан совпасть с `raw_subscriber["id"]`.
      Только после этого совпадения гостевому профилю (`accountId` пуст, HAR A-151)
      разрешается перенести сохранённый `account_id`; если у входящего профиля
      `accountId` есть, он также сверяется с сохранённым счётом;
    - если `subscriber_id` отсутствует (legacy до 1d2fdac, dd6e3fb0), но есть
      верхний `account_id` или legacy `user_agent.account_id`, сырой `accountId`
      обязан прямо совпасть с ним (гостевой `None` отклоняется как `wrong_account`);
    - если запись не хранит ни одного идентификатора, reauth сохраняет путь
      восстановления (`require_identity=False`), а reconfigure отказывает fail-closed.
    """
    stored_sub = stored.get(CONF_SUBSCRIBER_ID)
    stored_acc = stored.get(CONF_ACCOUNT_ID) or legacy_ua_account_id(stored)
    raw_sub = raw_subscriber.get("id")
    raw_acc = raw_subscriber.get("accountId")

    if stored_sub is not None:
        if raw_sub != stored_sub:
            return None
        if raw_acc in (None, ""):
            return {**raw_subscriber, "accountId": stored_acc}
        return None if stored_acc not in (None, raw_acc) else dict(raw_subscriber)

    if stored_acc is not None:
        return dict(raw_subscriber) if raw_acc == stored_acc else None
    return None if require_identity else dict(raw_subscriber)


def apply_contract_account(
    subscriber: Mapping[str, Any],
    contract: Mapping[str, Any] | None,
    *,
    only_when_missing: bool,
) -> dict[str, Any]:
    """Дописать `accountId` из SMS-договора, не затирая уже проверенное непустое значение."""
    if contract is None:
        return dict(subscriber)
    current = subscriber.get("accountId")
    if only_when_missing and current not in (None, ""):
        return dict(subscriber)
    return {**subscriber, "accountId": contract.get("accountId") or current}


def valid_subscriber(subscriber: Mapping[str, Any]) -> tuple[str, Any, Any] | None:
    """Проверить обязательные поля профиля абонента `(name, account_id, subscriber_id)`."""
    name, account_id, subscriber_id = (
        subscriber.get("name"),
        subscriber.get("accountId"),
        subscriber.get("id"),
    )
    if (
        not isinstance(name, str)
        or not name
        or account_id in (None, "")
        or subscriber_id in (None, "")
    ):
        return None
    return name, account_id, subscriber_id


def form_error(err: ValueError, placeholders: dict[str, str]) -> str:
    """Ключ ошибки формы; текст оператора, если он есть, — в подстановку."""
    if isinstance(err, OperatorMessageError):
        placeholders["message"] = err.message
    return str(err)


def as_id(value: object) -> str | None:
    """Номер абонента строкой для сверки; null — не известен."""
    return None if value is None else str(value)


def credentials_schema() -> vol.Schema:
    """Форма входа: телефон на виду, токен в свёрнутой секции (A-107)."""
    return vol.Schema({
        vol.Optional(CONF_PHONE): str,
        vol.Optional(CONF_ADVANCED): section(
            vol.Schema({vol.Optional(CONF_ACCESS_TOKEN): str}),
            SectionConfig(collapsed=True),
        ),
    })


def go2rtc_setup_schema() -> vol.Schema:
    """Schema for initial go2rtc configuration step."""
    return vol.Schema({
        vol.Required(CONF_GO2RTC_BASE_URL, default=DEFAULT_GO2RTC_BASE_URL): str,
        vol.Optional(CONF_GO2RTC_USERNAME, default=""): str,
        vol.Optional(CONF_GO2RTC_PASSWORD, default=""): str,
        vol.Optional(CONF_GO2RTC_KEEP_WARM, default=DEFAULT_GO2RTC_KEEP_WARM): bool,
        vol.Optional(
            CONF_GO2RTC_KEEP_WARM_HIDDEN, default=DEFAULT_GO2RTC_KEEP_WARM_HIDDEN
        ): bool,
    })


def build_go2rtc_data(
    user_input: Mapping[str, Any],
    *,
    use_go2rtc: bool,
    base_url: str | None,
    rtsp_host: str | None,
    username: str | None,
    password: str | None,
) -> dict[str, Any]:
    """Собрать поля go2rtc для сохранения в config entry или options."""
    return {
        CONF_USE_GO2RTC: use_go2rtc,
        CONF_GO2RTC_BASE_URL: base_url,
        CONF_GO2RTC_RTSP_HOST: rtsp_host,
        CONF_GO2RTC_USERNAME: username,
        CONF_GO2RTC_PASSWORD: password,
        CONF_GO2RTC_KEEP_WARM: bool(
            user_input.get(CONF_GO2RTC_KEEP_WARM, DEFAULT_GO2RTC_KEEP_WARM)
        ),
        CONF_GO2RTC_KEEP_WARM_HIDDEN: bool(
            user_input.get(
                CONF_GO2RTC_KEEP_WARM_HIDDEN, DEFAULT_GO2RTC_KEEP_WARM_HIDDEN
            )
        ),
    }


def build_companion_go2rtc_data(
    *,
    base_url: str,
    rtsp_host: str,
    keep_warm: bool = DEFAULT_GO2RTC_KEEP_WARM,
    keep_warm_hidden: bool = DEFAULT_GO2RTC_KEEP_WARM_HIDDEN,
) -> dict[str, Any]:
    """Собрать поля go2rtc для 1-click подключения companion HA App."""
    return {
        CONF_USE_GO2RTC: True,
        CONF_GO2RTC_BASE_URL: base_url,
        CONF_GO2RTC_RTSP_HOST: rtsp_host,
        CONF_GO2RTC_USERNAME: "",
        CONF_GO2RTC_PASSWORD: "",
        CONF_GO2RTC_KEEP_WARM: keep_warm,
        CONF_GO2RTC_KEEP_WARM_HIDDEN: keep_warm_hidden,
    }


def go2rtc_menu_options(*, has_companion_app: bool) -> list[str]:
    """Пункты меню выбора go2rtc (companion App — первым, если запущен)."""
    if has_companion_app:
        return ["use_companion_app", "go2rtc", "skip_go2rtc"]
    return ["go2rtc", "skip_go2rtc"]


def options_schema_and_suggested(
    entry: ConfigEntry,
) -> tuple[vol.Schema, dict[str, str]]:
    """Build OptionsFlow schema and suggested username/password values (A-78)."""
    use_go2rtc_default = entry_option_or_data(entry, CONF_USE_GO2RTC, False)
    go2rtc_host_default = entry_option_or_data(entry, CONF_GO2RTC_BASE_URL, "127.0.0.1")
    go2rtc_username_default = entry_option_or_data(entry, CONF_GO2RTC_USERNAME, "")
    go2rtc_password_default = entry_option_or_data(entry, CONF_GO2RTC_PASSWORD, "")
    keep_warm_default = entry_option_or_data(
        entry, CONF_GO2RTC_KEEP_WARM, DEFAULT_GO2RTC_KEEP_WARM
    )
    keep_warm_hidden_default = entry_option_or_data(
        entry, CONF_GO2RTC_KEEP_WARM_HIDDEN, DEFAULT_GO2RTC_KEEP_WARM_HIDDEN
    )
    # NB: username/password — vol.Optional WITHOUT default. Schema default
    # would be back-filled into empty submit → юзер не мог бы очистить creds.
    schema = vol.Schema({
        vol.Optional(CONF_USE_GO2RTC, default=bool(use_go2rtc_default)): bool,
        vol.Optional(CONF_GO2RTC_BASE_URL, default=str(go2rtc_host_default)): str,
        vol.Optional(CONF_GO2RTC_USERNAME): str,
        vol.Optional(CONF_GO2RTC_PASSWORD): str,
        vol.Optional(CONF_GO2RTC_KEEP_WARM, default=bool(keep_warm_default)): bool,
        vol.Optional(
            CONF_GO2RTC_KEEP_WARM_HIDDEN, default=bool(keep_warm_hidden_default)
        ): bool,
    })
    suggested = {
        CONF_GO2RTC_USERNAME: str(go2rtc_username_default or ""),
        CONF_GO2RTC_PASSWORD: str(go2rtc_password_default or ""),
    }
    return schema, suggested
