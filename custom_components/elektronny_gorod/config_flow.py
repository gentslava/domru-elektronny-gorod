import asyncio
import json
import probatio as vol

from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import (
    SOURCE_REAUTH, SOURCE_RECONFIGURE, ConfigEntry, ConfigFlow, ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.const import CONF_NAME
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    DOMAIN, LOGGER, RECONFIGURE_RELOAD_DATA,
    CONF_ACCESS_TOKEN, CONF_ADVANCED, CONF_REFRESH_TOKEN, CONF_PHONE, CONF_PASSWORD,
    CONF_CONTRACT, CONF_SMS, CONF_OPERATOR_ID, CONF_ACCOUNT_ID, CONF_SUBSCRIBER_ID,
    CONF_USER_AGENT,
    # --- go2rtc ---
    CONF_USE_GO2RTC, CONF_GO2RTC_BASE_URL, CONF_GO2RTC_USERNAME, CONF_GO2RTC_PASSWORD,
    CONF_GO2RTC_KEEP_WARM, CONF_GO2RTC_KEEP_WARM_HIDDEN, DEFAULT_GO2RTC_KEEP_WARM,
    DEFAULT_GO2RTC_KEEP_WARM_HIDDEN,
)
from .api import ElektronnyGorodAPI
from .config_flow_helpers import (
    apply_contract_account as _apply_contract_account,
    as_id as _as_id,
    build_go2rtc_data as _build_go2rtc_data,
    credentials_schema as _credentials_schema,
    form_error as _form_error,
    go2rtc_setup_schema as _go2rtc_setup_schema,
    options_schema_and_suggested as _options_schema_and_suggested,
    valid_subscriber as _valid_subscriber,
    verify_target_subscriber as _verify_target_subscriber,
)
from .helpers import hash_password, hash_password_timestamp, normalize_login
from .brand import brand_for_operator
from .user_agent import UserAgent
from .time import Time
from .go2rtc import normalize_base_url, validate_go2rtc


class ElektronnyGorodConfigFlow(ConfigFlow, domain=DOMAIN):
    """Elektronny Gorod config flow."""

    VERSION = 3

    def __init__(self) -> None:
        """Initialize the config flow state."""
        self.user_agent = UserAgent()
        # self.hass устанавливается framework-ом ConfigFlow до первого async_step_*
        # (через сеттер `hass`), но в момент __init__ ещё не инициализирован.
        # Поэтому API создаём лениво — при первом обращении (см. @property api ниже).
        self._api: ElektronnyGorodAPI | None = None

        self.access_token: str | None = None
        self.refresh_token: str | None = None
        self.operator_id: str = "null"

        self.phone: str | None = None
        self.contract: dict[str, Any] | None = None
        self.contracts: list[dict[str, Any]] | None = None

        # Prepared entry payload to be created after the final go2rtc decision
        self._entry_data: dict[str, Any] | None = None
        self._identity_restored: bool = False
        self._submit_lock = asyncio.Lock()
        self._active_step: str | None = None
        self._active_result: ConfigFlowResult | None = None

    @property
    def api(self) -> ElektronnyGorodAPI:
        """Lazy-init API клиента после того, как HA установил self.hass.

        Создаётся при первом обращении в любом step (например, async_step_user).
        См. ADR-0008.
        """
        if self._api is None:
            self._api = ElektronnyGorodAPI(self.hass, self.user_agent)
        return self._api

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Collect phone or access token and start the authentication flow."""
        return await self._async_credentials_step("user", user_input, {})

    def _record_step(self, result: ConfigFlowResult) -> ConfigFlowResult:
        """Запомнить активный шаг/исход для отсечения устаревших отправок (S-40)."""
        self._active_step = (
            None if result.get("type") is FlowResultType.ABORT else result.get("step_id")
        )
        self._active_result = result
        return result

    def _stale_step_result(self, expected_step: str) -> ConfigFlowResult | None:
        """Вернуть актуальный результат, если поток уже ушёл с `expected_step` или завершён."""
        if self._active_result is not None and self._active_step != expected_step:
            return self._active_result
        return None

    async def _async_submit_credentials(
        self,
        user_input: dict[str, Any],
        placeholders: dict[str, str],
        errors: dict[str, str],
    ) -> ConfigFlowResult | None:
        """Выполнить одну попытку входа по токену или телефону под `_submit_lock`."""
        advanced = user_input.get(CONF_ADVANCED) or {}
        token = str(advanced.get(CONF_ACCESS_TOKEN) or "").strip()
        phone = normalize_login(str(user_input.get(CONF_PHONE) or ""))

        # Токен вперёд: если человек его вставил, он знает, что делает, и
        # проходить SMS ему незачем.
        if token:
            LOGGER.debug("Credentials captured (length=%d)", len(token))
            try:
                return await self._async_finish_account(
                    token=token, refresh_token=None, operator_id=self.operator_id, contract=None
                )
            except ValueError as e:
                errors[CONF_PHONE] = _form_error(e, placeholders)
            return None
        if not phone:
            errors[CONF_PHONE] = "invalid_phone"
            return None

        self.phone = phone
        LOGGER.debug("Phone captured (length=%d)", len(phone))
        try:
            res = await self.api.query_contracts(phone)
            if res.get("password"):
                return await self.async_step_password()
            contracts = res.get("contracts")
            if not contracts:
                errors[CONF_PHONE] = "no_contracts"
            elif res.get("single"):
                # Ответ 307: договор один, выбирать нечего — как в приложении, сразу SMS.
                await self._async_request_sms_code(contracts[0])
                self.contract = contracts[0]
                return await self.async_step_sms()
            else:
                self.contracts = contracts
                return await self.async_step_contract()
        except ValueError as e:
            errors[CONF_PHONE] = _form_error(e, placeholders)
        return None

    async def _async_credentials_step(
        self,
        step_id: str,
        user_input: dict[str, Any] | None,
        placeholders: dict[str, str],
    ) -> ConfigFlowResult:
        """Validate phone or access token and re-render `step_id` on form errors."""
        errors: dict[str, str] = {}
        if user_input is not None:
            async with self._submit_lock:
                if (stale := self._stale_step_result(step_id)) is not None:
                    return stale
                if (result := await self._async_submit_credentials(user_input, placeholders, errors)) is not None:
                    return result
        return self._record_step(
            self.async_show_form(
                step_id=step_id,
                data_schema=_credentials_schema(),
                errors=errors,
                description_placeholders=placeholders,
            )
        )

    def _restore_entry_identity(self, entry_data: Mapping[str, Any]) -> None:
        """Восстановить «телефон», оператора и бренд записи (S-14, A-156).

        От `uuid` зависит идентификатор устройства для push, и новый `uuid`
        выглядел бы у оператора как вход с другого телефона. `from_json`
        меняет объект на месте, поэтому API, если он уже создан, видит то же
        устройство. Оператора и бренд согласуем так же, как
        `UserAgent.from_entry_data`: для записей до A-156 без поля `brand`
        бренд выводится из `operator_id`, а при неизвестном операторе остаётся
        сохранённый.
        """
        self.user_agent.from_json(json.loads(entry_data[CONF_USER_AGENT]))
        self.operator_id = str(entry_data[CONF_OPERATOR_ID])
        self._use_operator_brand(self.operator_id)
        self._identity_restored = True

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Оператор отверг токен — Home Assistant просит войти заново."""
        self._restore_entry_identity(entry_data)
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Повторный вход в ту же учётную запись.

        Отдельный шаг, а не «добавьте интеграцию ещё раз»: по нему ядро само
        показывает кнопку в уведомлении о проблеме, а по завершении обновляет
        существующую запись вместо создания второй.
        """
        placeholders = {"account": self._get_reauth_entry().title}
        return await self._async_credentials_step("reauth_confirm", user_input, placeholders)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Перенастроить учётные данные существующей записи (A-26).

        Позволяет обновить токен или сменить способ входа (SMS/пароль/токен)
        для того же аккаунта без удаления записи и без потери настроек go2rtc,
        ключей FCM и идентификатора устройства (S-14, S-31).
        """
        reconfigure_entry = self._get_reconfigure_entry()
        if not self._identity_restored:
            self._restore_entry_identity(reconfigure_entry.data)
        placeholders = {"account": reconfigure_entry.title}
        return await self._async_credentials_step("reconfigure", user_input, placeholders)

    def _apply_auth_tokens(
        self, auth: dict[str, Any]
    ) -> tuple[str, str | None, str] | None:
        """Store tokens/operator from auth response and return immutable credential tuple."""
        token = auth.get("accessToken")
        refresh_token = auth.get("refreshToken")
        operator_id = auth.get("operatorId")
        resolved_operator = str(operator_id) if operator_id is not None else "null"
        self.access_token = token
        self.refresh_token = refresh_token
        self.operator_id = resolved_operator
        self.user_agent.operator_id = resolved_operator
        self._use_operator_brand(resolved_operator)
        if not token:
            return None
        return token, refresh_token, resolved_operator

    def _use_operator_brand(self, operator_id: Any) -> None:
        """Представляться приложением абонента этого оператора (A-156).

        Абонент Дом.ру пользуется «Умным Дом.ру», «Электронного города» —
        «Мой Дом». Неизвестный оператор (вход готовым токеном) бренд не
        меняет: его определит запись по адресам после первого опроса.
        """
        self.user_agent.brand = (
            brand_for_operator(operator_id) or self.user_agent.brand
        )

    async def _async_request_sms_code(self, contract: dict[str, Any]) -> None:
        """Запросить SMS под брендом договора; при отказе вернуть прежний бренд.

        При отказе запроса форма возвращается на шаг ввода, и в той же сессии
        пользователь может ввести готовый токен другого оператора (или в reauth
        вернуться к токену этой записи): чужой бренд от неудавшейся попытки
        не должен залипать на `self.user_agent`.
        """
        previous_brand = self.user_agent.brand
        self._use_operator_brand(contract.get("operatorId"))
        succeeded = False
        try:
            await self.api.request_sms_code(contract)
            succeeded = True
        finally:
            if not succeeded:
                self.user_agent.brand = previous_brand

    async def async_step_password(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for password and complete password-based authentication."""
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}

        if user_input:
            async with self._submit_lock:
                if (stale := self._stale_step_result("password")) is not None:
                    return stale
                password = user_input.get(CONF_PASSWORD)
                if not isinstance(password, str) or not password:
                    errors[CONF_PASSWORD] = "invalid_password"
                elif not (phone := self.phone):
                    return self._record_step(self.async_abort(reason="missing_phone"))
                else:
                    time = Time()
                    hash1 = hash_password(password)
                    hash2 = hash_password_timestamp(phone, password, time.get_simpletime())
                    try:
                        auth = await self.api.verify_password(time.get_timestamp(), hash1, hash2)
                        if (creds := self._apply_auth_tokens(auth)) is not None:
                            return await self._async_finish_account(
                                token=creds[0], refresh_token=creds[1], operator_id=creds[2], contract=None
                            )
                        errors[CONF_PASSWORD] = "invalid_password"
                    except ValueError as e:
                        errors[CONF_PASSWORD] = _form_error(e, placeholders)

        return self._record_step(
            self.async_show_form(
                step_id="password",
                data_schema=vol.Schema({vol.Required(CONF_PASSWORD): str}),
                errors=errors,
                description_placeholders=placeholders,
            )
        )

    async def async_step_contract(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask the user to select a contract and request an SMS code."""
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}

        contracts = self.contracts
        if not contracts:
            return self._record_step(self.async_abort(reason="no_contracts"))

        by_key = {
            _as_id(contract.get("subscriberId")) or f"#{index}": contract
            for index, contract in enumerate(contracts)
        }
        contract_choices = {
            key: f'{contract["address"]} (Account ID: {contract["accountId"]})'
            if contract.get("accountId") is not None
            else str(contract["address"])
            for key, contract in by_key.items()
        }

        if user_input is not None:
            async with self._submit_lock:
                if (stale := self._stale_step_result("contract")) is not None:
                    return stale
                selected_id = user_input.get(CONF_CONTRACT)
                contract = by_key.get(selected_id) if isinstance(selected_id, str) and selected_id else None
                if contract is None:
                    errors[CONF_CONTRACT] = "invalid_contract"
                else:
                    LOGGER.debug("Selected contract subscriberId=%s", selected_id)
                    try:
                        await self._async_request_sms_code(contract)
                        self.contract = contract
                        return await self.async_step_sms()
                    except ValueError as e:
                        errors[CONF_CONTRACT] = _form_error(e, placeholders)

        return self._record_step(
            self.async_show_form(
                step_id="contract",
                data_schema=vol.Schema({vol.Required(CONF_CONTRACT): vol.In(contract_choices)}),
                errors=errors,
                description_placeholders=placeholders,
            )
        )

    async def async_step_sms(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for an SMS code and complete SMS-based authentication."""
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}

        if (contract := self.contract) is None:
            return self._record_step(self.async_abort(reason="missing_contract"))

        if user_input:
            async with self._submit_lock:
                if (stale := self._stale_step_result("sms")) is not None:
                    return stale
                code = user_input.get(CONF_SMS)
                if not isinstance(code, str) or not code:
                    errors[CONF_SMS] = "invalid_code"
                else:
                    try:
                        auth = await self.api.verify_sms_code(contract, code)
                        if (creds := self._apply_auth_tokens(auth)) is not None:
                            return await self._async_finish_account(
                                token=creds[0], refresh_token=creds[1], operator_id=creds[2], contract=contract
                            )
                        errors[CONF_SMS] = "invalid_code"
                    except ValueError as e:
                        errors[CONF_SMS] = _form_error(e, placeholders)

        return self._record_step(
            self.async_show_form(
                step_id="sms",
                data_schema=vol.Schema({vol.Required(CONF_SMS): str}),
                errors=errors,
                description_placeholders=placeholders,
            )
        )

    def _target_entry(self) -> ConfigEntry | None:
        """Запись, которую обновляет reauth или reconfigure; иначе `None`."""
        if self.source == SOURCE_REAUTH:
            return self._get_reauth_entry()
        if self.source == SOURCE_RECONFIGURE:
            return self._get_reconfigure_entry()
        return None

    async def _login_subscriber(
        self, contract: dict[str, Any] | None
    ) -> dict[str, Any] | None:
        """Сырой профиль `{id, name, accountId}` абонента токена; `None` — не совпал с договором."""
        found = await self.api.query_login_subscriber()
        if contract is not None:
            contract_sub = _as_id(contract.get("subscriberId"))
            if contract_sub is not None and str(found.get("id")) != contract_sub:
                return None
        return found

    def _abort_wrong_account(self, entry: ConfigEntry) -> ConfigFlowResult:
        return self._record_step(
            self.async_abort(
                reason="wrong_account", description_placeholders={"account": entry.title}
            )
        )

    async def get_account(self) -> ConfigFlowResult:
        """Fetch the subscriber and finalize entry data (entry is created after go2rtc choice)."""
        async with self._submit_lock:
            return await self._async_finish_account(
                token=self.access_token,
                refresh_token=self.refresh_token,
                operator_id=self.operator_id,
                contract=self.contract,
            )

    async def _async_finish_account(
        self,
        *,
        token: str | None,
        refresh_token: str | None,
        operator_id: str,
        contract: dict[str, Any] | None,
    ) -> ConfigFlowResult:
        """Проверить абонента и сохранить ровно тот набор учётных данных, который проверен (S-40)."""
        if not token:
            return self._record_step(self.async_abort(reason="missing_access_token"))

        target_entry = self._target_entry()
        self.api.http.access_token = token
        subscriber = await self._login_subscriber(contract)
        if subscriber is None:
            if target_entry is not None:
                return self._abort_wrong_account(target_entry)
            raise ValueError("no_contracts")
        if target_entry is not None:
            subscriber = _verify_target_subscriber(
                target_entry.data, subscriber, require_identity=self.source == SOURCE_RECONFIGURE
            )
            if subscriber is None:
                return self._abort_wrong_account(target_entry)
        subscriber = _apply_contract_account(
            subscriber, contract, only_when_missing=target_entry is not None
        )
        if (valid := _valid_subscriber(subscriber)) is None:
            raise ValueError("unknown_account")
        name, account_id, subscriber_id = valid
        self.user_agent.account_id = account_id
        ua_payload = {**self.user_agent.json(), "account_id": account_id, "operator_id": operator_id}

        data: dict[str, Any] = {
            CONF_NAME: f"{name} ({account_id})",
            CONF_ACCOUNT_ID: account_id,
            CONF_SUBSCRIBER_ID: subscriber_id,
            CONF_ACCESS_TOKEN: token,
            CONF_REFRESH_TOKEN: refresh_token,
            CONF_OPERATOR_ID: operator_id,
            CONF_USER_AGENT: json.dumps(ua_payload),
        }

        if target_entry is not None:
            return self._record_step(self._async_update_and_reload(target_entry, data))

        # Тот же аккаунт уже настроен: тот же токен либо тот же счёт и
        # абонент (имя не сверяется — оператор вправе его сменить). Запись
        # не трогаем: чинят и перенастраивают её только нативными reauth /
        # reconfigure, которые входят от имени устройства записи (S-14).
        self._async_abort_entries_match({CONF_ACCESS_TOKEN: data[CONF_ACCESS_TOKEN]})
        self._async_abort_entries_match(
            {CONF_ACCOUNT_ID: data[CONF_ACCOUNT_ID], CONF_SUBSCRIBER_ID: data[CONF_SUBSCRIBER_ID]}
        )
        self._entry_data = data
        return await self.async_step_go2rtc_menu()

    @callback
    def _async_update_and_reload(
        self, entry: ConfigEntry, data_updates: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Дописать данные записи, перезагрузить её ровно один раз и завершить flow.

        Загруженную запись с изменившимися данными перезагружает её update
        listener (`async_update_options`) — так требует ядро:
        `async_update_reload_and_abort` поверх слушателя ставил вторую
        перезагрузку и писал в журнал `has an update listener and should use it
        for scheduling a reload`. Сам flow перезагружает запись, только когда
        слушатель не сработает: запись не загружена (setup упал до его
        регистрации) или данные не изменились (ядро его не зовёт). Для
        `SOURCE_RECONFIGURE` отмечаем `RECONFIGURE_RELOAD_DATA`, чтобы слушатель
        гарантированно выполнил одну перезагрузку даже при смене одного имени
        с активным go2rtc, не ломая live hot-apply для `OptionsFlow`.

        Данные дописываются поверх прежних, поэтому настройки go2rtc, ключи
        FCM и отметка миграции видимости переживают повторный вход и перенастройку.
        """
        data_changed = {**entry.data, **data_updates} != entry.data
        reload_here = not entry.update_listeners or not data_changed
        if not reload_here and self.source == SOURCE_RECONFIGURE:
            self.hass.data.setdefault(RECONFIGURE_RELOAD_DATA, set()).add(entry.entry_id)
        result = self.async_update_and_abort(entry, data_updates=data_updates)
        if reload_here:
            self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return result

    async def async_step_go2rtc_menu(self, user_input=None) -> ConfigFlowResult:
        """Small decision step: configure go2rtc or skip it."""
        return self._record_step(
            self.async_show_menu(
                step_id="go2rtc_menu",
                menu_options=["go2rtc", "skip_go2rtc"],
            )
        )

    async def async_step_skip_go2rtc(self, user_input=None) -> ConfigFlowResult:
        """Create the entry without go2rtc configuration."""
        if self._entry_data is None:
            return self.async_abort(reason="missing_entry_data")

        data = {
            **self._entry_data,
            CONF_USE_GO2RTC: False,
            CONF_GO2RTC_KEEP_WARM: DEFAULT_GO2RTC_KEEP_WARM,
            CONF_GO2RTC_KEEP_WARM_HIDDEN: DEFAULT_GO2RTC_KEEP_WARM_HIDDEN,
        }
        return self.async_create_entry(title=data[CONF_NAME], data=data)

    async def async_step_go2rtc(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Configure go2rtc (single form + validation)."""
        if self._entry_data is None:
            return self.async_abort(reason="missing_entry_data")

        errors: dict[str, str] = {}
        if user_input is not None:
            base_url = normalize_base_url(user_input.get(CONF_GO2RTC_BASE_URL))
            username = user_input.get(CONF_GO2RTC_USERNAME)
            password = user_input.get(CONF_GO2RTC_PASSWORD)
            if not base_url:
                errors["base"] = "go2rtc_required_fields"
            else:
                result = await validate_go2rtc(
                    base_url, async_get_clientsession(self.hass), username, password
                )
                if not result.ok:
                    errors["base"] = result.error
                else:
                    data = {
                        **self._entry_data,
                        **_build_go2rtc_data(
                            user_input,
                            use_go2rtc=True,
                            base_url=base_url,
                            rtsp_host=result.rtsp_host,
                            username=username,
                            password=password,
                        ),
                    }
                    return self.async_create_entry(title=data[CONF_NAME], data=data)

        return self.async_show_form(
            step_id="go2rtc", data_schema=_go2rtc_setup_schema(), errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry):
        """Return the options flow handler."""
        return ElektronnyGorodOptionsFlowHandler(config_entry)


class ElektronnyGorodOptionsFlowHandler(OptionsFlow):
    """Options flow for Elektronny Gorod integration (go2rtc settings)."""

    def __init__(self, entry: ConfigEntry) -> None:
        """Initialize the options flow state."""
        self.entry = entry

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        """Edit go2rtc settings after the integration has been set up."""
        errors: dict[str, str] = {}
        result = None

        if user_input is not None:
            use_go2rtc = bool(user_input.get(CONF_USE_GO2RTC, False))
            base_url = normalize_base_url(user_input.get(CONF_GO2RTC_BASE_URL))
            username = user_input.get(CONF_GO2RTC_USERNAME) or ""
            password = user_input.get(CONF_GO2RTC_PASSWORD) or ""

            if use_go2rtc:
                if not base_url:
                    errors["base"] = "go2rtc_required_fields"
                else:
                    result = await validate_go2rtc(
                        base_url, async_get_clientsession(self.hass), username, password
                    )
                    if not result.ok:
                        errors["base"] = result.error

            if not errors:
                data = _build_go2rtc_data(
                    user_input,
                    use_go2rtc=use_go2rtc,
                    base_url=base_url,
                    rtsp_host=result.rtsp_host if (use_go2rtc and result) else None,
                    username=username,
                    password=password,
                )
                return self.async_create_entry(title="", data=data)

        schema, suggested_values = _options_schema_and_suggested(self.entry)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(schema, suggested_values),
            errors=errors,
        )
