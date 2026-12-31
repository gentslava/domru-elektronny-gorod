"""Options flow handler for Dom.ru and Elektronny Gorod (go2rtc settings)."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigFlowResult, OptionsFlow
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .companion_app import CompanionAppInfo, async_detect_companion_app
from .config_flow_helpers import (
    build_companion_go2rtc_data,
    build_go2rtc_data,
    options_schema_and_suggested,
)
from .const import (
    CONF_GO2RTC_BASE_URL,
    CONF_GO2RTC_KEEP_WARM,
    CONF_GO2RTC_KEEP_WARM_HIDDEN,
    CONF_GO2RTC_PASSWORD,
    CONF_GO2RTC_USERNAME,
    CONF_USE_GO2RTC,
    DEFAULT_GO2RTC_KEEP_WARM,
    DEFAULT_GO2RTC_KEEP_WARM_HIDDEN,
)
from .go2rtc import entry_option_or_data, normalize_base_url, validate_go2rtc


class ElektronnyGorodOptionsFlowHandler(OptionsFlow):
    """Options flow for Elektronny Gorod integration (go2rtc settings)."""

    def __init__(self, entry: ConfigEntry) -> None:
        """Initialize the options flow state."""
        self.entry = entry
        self._companion_app: CompanionAppInfo | None = None

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Offer 1-click companion app wiring when available, else manual form."""
        if user_input is None:
            app = await async_detect_companion_app(self.hass)
            current_url = normalize_base_url(
                entry_option_or_data(self.entry, CONF_GO2RTC_BASE_URL)
            )
            current_enabled = bool(
                entry_option_or_data(self.entry, CONF_USE_GO2RTC, False)
            )
            if app is not None and app.is_running and (
                not current_enabled or current_url != app.base_url
            ):
                self._companion_app = app
                return await self.async_step_init_menu()
        return await self.async_step_manual_go2rtc(user_input)

    async def async_step_init_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show companion app quick-connect menu."""
        return self.async_show_menu(
            step_id="init_menu",
            menu_options=["use_companion_app", "manual_go2rtc"],
        )

    async def async_step_use_companion_app(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Validate and wire the detected HA OS Companion App in 1 click."""
        app = self._companion_app or await async_detect_companion_app(self.hass)
        if app is None or not app.is_running:
            return await self.async_step_manual_go2rtc()
        result = await validate_go2rtc(
            app.base_url, async_get_clientsession(self.hass)
        )
        if not result.ok:
            return await self._show_manual_form(errors={"base": result.error})
        data = build_companion_go2rtc_data(
            base_url=app.base_url,
            rtsp_host=result.rtsp_host or app.rtsp_host,
            keep_warm=bool(
                entry_option_or_data(
                    self.entry, CONF_GO2RTC_KEEP_WARM, DEFAULT_GO2RTC_KEEP_WARM
                )
            ),
            keep_warm_hidden=bool(
                entry_option_or_data(
                    self.entry,
                    CONF_GO2RTC_KEEP_WARM_HIDDEN,
                    DEFAULT_GO2RTC_KEEP_WARM_HIDDEN,
                )
            ),
        )
        return self.async_create_entry(title="", data=data)

    async def async_step_manual_go2rtc(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit go2rtc settings manually after the integration has been set up."""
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
                        base_url,
                        async_get_clientsession(self.hass),
                        username,
                        password,
                    )
                    if not result.ok:
                        errors["base"] = result.error

            if not errors:
                data = build_go2rtc_data(
                    user_input,
                    use_go2rtc=use_go2rtc,
                    base_url=base_url,
                    rtsp_host=result.rtsp_host if (use_go2rtc and result) else None,
                    username=username,
                    password=password,
                )
                return self.async_create_entry(title="", data=data)

        return await self._show_manual_form(errors=errors)

    async def _show_manual_form(
        self, *, errors: dict[str, str]
    ) -> ConfigFlowResult:
        schema, suggested_values = options_schema_and_suggested(self.entry)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(schema, suggested_values),
            errors=errors,
        )
