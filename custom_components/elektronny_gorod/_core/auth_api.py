"""Core operator authentication and subscriber/places REST methods."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import json
import logging
from typing import Any, NoReturn
from urllib.parse import quote

from aiohttp import ClientError, ClientResponse, ClientResponseError

from ._logging import redact_path
from .http import CoreHTTP, OperatorResponseError, error_status, is_service_pipe_block

_DEFAULT_LOGGER = logging.getLogger(__name__)
SUBSCRIBER_PLACES = "/rest/v3/subscriber-places"

TRANSPORT_ERRORS = (ClientError, TimeoutError, OSError)
PARSE_ERRORS = (ClientError, TimeoutError, OSError, ValueError, TypeError)

_PLANNED_WORK_STATUSES = range(502, 505)
_COMMON_REFUSALS: dict[int, str] = {
    401: "unauthorized",
    403: "operator_refused",
    409: "contract_problem",
    429: "limit_exceeded",
}
_OPERATOR_TEXT_KEYS = frozenset({"operator_refused", "contract_problem"})
_OPERATOR_TEXT_LIMIT = 200
_ERROR_CODE_LOG_LIMIT = 32


def is_safe_error_code(code: str | None) -> bool:
    """True if error code contains only safe ASCII identifier characters."""
    return bool(code) and all(
        char.isascii() and (char.isalnum() or char in "-.") for char in code
    )


def login_segment(login: str) -> str:
    """Escape login as a single path segment (slashes/queries encoded)."""
    return quote(login, safe="")


def is_contract(contract: object) -> bool:
    """Validate ContractAddressRaw structure accepted by the mobile client."""
    return (
        isinstance(contract, dict)
        and isinstance(contract.get("operatorId"), int)
        and not isinstance(contract.get("operatorId"), bool)
        and isinstance(contract.get("address"), str)
    )


def contract_shape(contract: object) -> str:
    """Summarize contract schema without PII or contract identifiers."""
    if not isinstance(contract, dict):
        return f"[{type(contract).__name__}]"
    operator_id = contract.get("operatorId")
    op = operator_id if isinstance(operator_id, int) else type(operator_id).__name__
    profile_id = contract.get("profileId")
    if profile_id is None:
        profile = "null"
    elif isinstance(profile_id, str):
        profile = f"str({len(profile_id)})"
    else:
        profile = type(profile_id).__name__
    keys = ",".join(sorted(str(key) for key in contract))
    nulls = ",".join(sorted(str(key) for key, value in contract.items() if value is None))
    return f"[op={op} keys={keys} nulls={nulls or '-'} profileId={profile}]"


def log_contracts_shape(contracts: object, *, logger: logging.Logger | None = None) -> None:
    """Log one non-PII schema line for auth/v2/login contract lists."""
    log = logger or _DEFAULT_LOGGER
    items = contracts if isinstance(contracts, list) else [contracts]
    log.warning(
        "Login contracts n=%d: %s",
        len(items),
        " ".join(contract_shape(contract) for contract in items),
    )


def as_text(value: object) -> str | None:
    """Convert non-None value to string while preserving None."""
    return None if value is None else str(value)


def app_body(*fields: tuple[str, object]) -> str:
    """Serialize request JSON matching Moshi model order and omitting None fields."""
    return json.dumps({name: value for name, value in fields if value is not None})


def require_client_response(response: Any) -> ClientResponse:
    """Validate that CoreHTTP returned an aiohttp ClientResponse."""
    if not isinstance(response, ClientResponse):
        raise TypeError(f"Unexpected response type: {type(response)!r}")
    return response


def release_if_response(response: object) -> None:
    """Release an unread aiohttp ClientResponse back to the session pool."""
    if isinstance(response, ClientResponse):
        response.release()


class OperatorMessageError(ValueError):
    """Отказ, который объясняет текст оператора (`errorMessage`)."""

    def __init__(self, message: str) -> None:
        super().__init__("operator_message")
        self.message = message


@dataclass(frozen=True, slots=True)
class _Refusal:
    status: int
    error_code: str
    message: str | None


def _operator_text(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    printable = "".join(ch if ch.isprintable() else " " for ch in raw)
    return " ".join(printable.split())[:_OPERATOR_TEXT_LIMIT] or None


def read_refusal(err: BaseException, status: int) -> _Refusal:
    """Extract sanitized refusal metadata from `OperatorResponseError`."""
    body = err.error_body if isinstance(err, OperatorResponseError) else None
    if not isinstance(body, dict):
        return _Refusal(status, "unknown", None)
    code = body.get("errorCode")
    return _Refusal(
        status,
        str(code) if code is not None else "unknown",
        _operator_text(body.get("errorMessage")),
    )


def _refusal_key(
    refusal: _Refusal,
    statuses: Mapping[int, str],
    error_codes: Mapping[str, str],
) -> str:
    if refusal.status in _PLANNED_WORK_STATUSES:
        return "planned_work"
    if refusal.error_code in error_codes:
        return error_codes[refusal.error_code]
    return statuses.get(refusal.status) or _COMMON_REFUSALS.get(
        refusal.status, "unknown_status"
    )


def _log_refusal(
    step: str,
    path: str,
    status: int | None,
    error_code: str,
    *,
    logger: logging.Logger | None = None,
) -> None:
    log = logger or _DEFAULT_LOGGER
    safe_code = error_code if is_safe_error_code(error_code) else "unknown"
    log.warning(
        "Login step %s refused by operator: %s [%s] errorCode=%s",
        step,
        redact_path(path),
        status,
        safe_code[:_ERROR_CODE_LOG_LIMIT],
    )


def raise_auth_error(
    err: Exception,
    *,
    step: str,
    path: str,
    statuses: Mapping[int, str] | None = None,
    error_codes: Mapping[str, str] | None = None,
    preserve_value_error: bool = False,
    logger: logging.Logger | None = None,
) -> NoReturn:
    """Translate an operator auth failure into a safe form error key and log it."""
    log = logger or _DEFAULT_LOGGER
    if preserve_value_error and isinstance(err, ValueError):
        raise err
    status = error_status(err)
    if is_service_pipe_block(err):
        _log_refusal(step, path, status, "servicepipe", logger=log)
        raise ValueError("waf_blocked") from err
    if status is None:
        if isinstance(err, TRANSPORT_ERRORS) and not isinstance(err, ClientResponseError):
            log.warning(
                "Login step %s failed: %s (%s)", step, redact_path(path), type(err).__name__
            )
            raise ValueError("cannot_connect") from err
        raise ValueError("unknown_status") from err
    refusal = read_refusal(err, status)
    _log_refusal(step, path, status, refusal.error_code, logger=log)
    key = _refusal_key(refusal, statuses or {}, error_codes or {})
    if key in _OPERATOR_TEXT_KEYS and refusal.message:
        raise OperatorMessageError(refusal.message) from err
    raise ValueError(key) from err


class CoreAuthMixin:
    """Shared auth, subscriber, and places REST operations over CoreHTTP."""

    http: CoreHTTP
    _phone: str | None
    _logger: logging.Logger

    def _ensure_phone(self) -> str:
        if not self._phone:
            raise ValueError("missing_phone")
        return self._phone

    async def query_contracts(self, phone: str) -> dict[str, Any]:
        """Query the list of contracts for the given phone number."""
        self._phone = phone
        api_url = f"/auth/v2/login/{login_segment(phone)}"
        try:
            response = require_client_response(await self.http.get(api_url))
            if response.status == 300:
                contracts = await response.json()
                log_contracts_shape(contracts, logger=self._logger)
                if not isinstance(contracts, list) or not all(
                    is_contract(c) for c in contracts
                ):
                    raise ValueError("unknown_status")
                return {"password": False, "contracts": contracts}
            if response.status == 307:
                contract = await response.json()
                log_contracts_shape([contract], logger=self._logger)
                if not is_contract(contract):
                    raise ValueError("unknown_status")
                return {"password": False, "contracts": [contract], "single": True}
            response.release()
            if response.status == 200:
                return {"password": True, "contracts": []}
            if response.status == 204:
                raise ValueError("unregistered")
            raise ValueError("unknown_status")
        except PARSE_ERRORS as e:
            raise_auth_error(
                e,
                step="login",
                path=api_url,
                statuses={400: "invalid_login"},
                preserve_value_error=True,
                logger=self._logger,
            )

    async def verify_password(self, timestamp: str, hash1: str, hash2: str) -> dict[str, Any]:
        """Authenticate using password."""
        phone = self._ensure_phone()
        api_url = f"/auth/v2/auth/{login_segment(phone)}/password"
        payload = {"login": phone, "timestamp": timestamp, "hash1": hash1, "hash2": hash2}
        try:
            response = require_client_response(await self.http.post(api_url, json.dumps(payload)))
            return await response.json()
        except PARSE_ERRORS as e:
            raise_auth_error(
                e,
                step="password",
                path=api_url,
                statuses={400: "invalid_password", 406: "invalid_password"},
                logger=self._logger,
            )

    async def request_sms_code(self, contract: dict[str, Any]) -> None:
        """Request SMS code for the selected contract."""
        phone = self._ensure_phone()
        api_url = f"/auth/v2/confirmation/{login_segment(phone)}"
        payload = app_body(
            ("operatorId", contract.get("operatorId")),
            ("accountId", contract.get("accountId")),
            ("address", contract.get("address")),
            ("profileId", contract.get("profileId")),
            ("subscriberId", as_text(contract.get("subscriberId"))),
            ("placeId", contract.get("placeId")),
        )
        try:
            response = require_client_response(await self.http.post(api_url, payload))
        except PARSE_ERRORS as e:
            raise_auth_error(e, step="sms_request", path=api_url, logger=self._logger)
        response.release()

    async def verify_sms_code(self, contract: dict[str, Any], code: str) -> dict[str, Any]:
        """Verify the SMS code."""
        phone = self._ensure_phone()
        api_url = f"/auth/v3/auth/{login_segment(phone)}/confirmation"
        payload = app_body(
            ("operatorId", contract.get("operatorId")),
            ("login", phone),
            ("accountId", contract.get("accountId")),
            ("profileId", contract.get("profileId")),
            ("confirm1", code),
            ("confirm2", code),
            ("subscriberId", as_text(contract.get("subscriberId"))),
        )
        try:
            response = require_client_response(await self.http.post(api_url, payload))
            return await response.json()
        except PARSE_ERRORS as e:
            raise_auth_error(
                e,
                step="sms_confirm",
                path=api_url,
                statuses={400: "invalid_login", 406: "invalid_code"},
                error_codes={"3002": "invalid_code"},
                logger=self._logger,
            )

    async def query_places(self, place_id: str = "") -> list[dict[str, Any]]:
        """Query the list of places for the subscriber."""
        suffix = f"?placeId={place_id}" if place_id else ""
        api_url = f"{SUBSCRIBER_PLACES}{suffix}"
        response = require_client_response(await self.http.get(api_url))
        places = await response.json()
        return (places.get("data") or []) if isinstance(places, dict) else []

    async def query_login_subscriber(self) -> dict[str, Any]:
        """Extract single subscriber metadata from subscriber-places."""
        try:
            places = await self.query_places()
        except PARSE_ERRORS as e:
            raise_auth_error(
                e, step="subscriber", path=SUBSCRIBER_PLACES, logger=self._logger
            )
        subscribers: dict[str, dict[str, Any]] = {}
        for place in places if isinstance(places, list) else []:
            subscriber = place.get("subscriber") if isinstance(place, dict) else None
            if isinstance(subscriber, dict):
                subscribers.setdefault(str(subscriber.get("id")), subscriber)
        if not subscribers:
            raise ValueError("no_contracts")
        if len(subscribers) > 1:
            self._logger.warning(
                "Login step subscriber: %s returned %d subscribers, expected one",
                SUBSCRIBER_PLACES,
                len(subscribers),
            )
            raise ValueError("unknown_account")
        return next(iter(subscribers.values()))
