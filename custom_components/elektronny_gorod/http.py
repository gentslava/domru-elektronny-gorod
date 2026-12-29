"""Home Assistant adapter over HA-free `_core.http.CoreHTTP`."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ._core.http import (
    CoreHTTP,
    OperatorResponseError,
    ServicePipeBlockError,
    _BINARY_TIMEOUT,
    _GET_RETRY_DELAYS,
    _MAX_BLOCK_BODY_BYTES,
    _REST_TIMEOUT,
    _TRANSIENT_RETRY_STATUSES,
    error_status,
    is_service_pipe_block,
    is_unauthorized,
    redact_request_id,
)
from .const import LOGGER
from .user_agent import UserAgent


class HTTP(CoreHTTP):
    """Operator HTTP client bound to Home Assistant's shared aiohttp session."""

    def __init__(
        self,
        hass: HomeAssistant,
        user_agent: UserAgent,
        access_token: str | None,
        refresh_token: str | None,
        operator: str | None,
    ) -> None:
        self._hass = hass
        super().__init__(
            lambda: async_get_clientsession(self._hass),
            user_agent,
            access_token,
            refresh_token,
            operator,
            logger=LOGGER,
        )


__all__ = [
    "HTTP",
    "OperatorResponseError",
    "ServicePipeBlockError",
    "_BINARY_TIMEOUT",
    "_GET_RETRY_DELAYS",
    "_MAX_BLOCK_BODY_BYTES",
    "_REST_TIMEOUT",
    "_TRANSIENT_RETRY_STATUSES",
    "error_status",
    "is_service_pipe_block",
    "is_unauthorized",
    "redact_request_id",
]
