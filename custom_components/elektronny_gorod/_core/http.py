"""Core HTTP transport decoupled from Home Assistant (PR #149 hardened)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import inspect
import json
import logging
import re
from typing import Any, Literal, assert_never

from aiohttp import (
    ClientConnectionError,
    ClientError,
    ClientPayloadError,
    ClientResponse,
    ClientResponseError,
    ClientSession,
    ClientTimeout,
    RequestInfo,
    StreamReader,
)
from multidict import CIMultiDict, CIMultiDictProxy
from yarl import URL

from ._logging import REDACTED, is_auth_path, redact, redact_path
from .const import BASE_API_URL
from .user_agent import UserAgent

_DEFAULT_LOGGER = logging.getLogger(__name__)

_REST_TIMEOUT = ClientTimeout(total=30, connect=10)
_BINARY_TIMEOUT = ClientTimeout(total=60, connect=10)
_GET_RETRY_DELAYS: tuple[float, ...] = (0.5, 1.0)
_TRANSIENT_RETRY_STATUSES: frozenset[int] = frozenset({502, 503, 504})
_TRANSIENT_RETRY_EXCEPTIONS = (
    ClientConnectionError,
    ClientPayloadError,
    TimeoutError,
)
_JSON_ERROR_MIME_TYPES: frozenset[str] = frozenset({"application/json", "text/plain"})

_PREAUTH_PATH_PREFIXES = (
    "/auth/",
    "/api/mh-customer-device/mobile/public/",
)

_MAX_BLOCK_BODY_BYTES = 65536

_SP_SHAPE1_RE = re.compile(r"""<p\b[^<>]*\bid\s*=\s*["']REQUEST-ID["']""", re.IGNORECASE)
_SP_P_TAG_RE = re.compile(r"""<p\b[^<>]*>""", re.IGNORECASE)
_SP_REQUEST_ID_ATTR_RE = re.compile(r"""\bid\s*=\s*["']REQUEST-ID["']""", re.IGNORECASE)
_SP_SHAPE1_ID_TEXT_RE = re.compile(r"""\s*(?:ID:\s*)?([^<\r\n]+)""", re.IGNORECASE)
_SP_SHAPE2_INFO_RE = re.compile(r"""\bid\s*=\s*["']info["']""", re.IGNORECASE)
_SP_SHAPE2_DATETIME_RE = re.compile(r"""\bdatetime\s*:""", re.IGNORECASE)
_SP_SHAPE2_IP_RE = re.compile(r"""\bip\s*:""", re.IGNORECASE)
_SP_SHAPE2_ID_RE = re.compile(
    r"""(?:<br\s*/?>|\n)[ \t]*id:\s*([^\s<]+)""",
    re.IGNORECASE,
)


def _log_request(
    logger: logging.Logger, url: str, method: str, headers: dict, body_size: int
) -> None:
    """Log outgoing request with redacted path, redacted headers, and no body."""
    if is_auth_path(url):
        body_marker = "<auth-path-redacted>"
    elif body_size > 0:
        body_marker = f"<{body_size} bytes>"
    else:
        body_marker = "<none>"
    logger.debug(
        "Request %s %s headers=%s body=%s",
        method,
        redact_path(url),
        redact(headers),
        body_marker,
    )


async def _log_response(logger: logging.Logger, response: ClientResponse) -> None:
    """Log response status and length without reading body or server reason."""
    url = str(response.url)
    if is_auth_path(url):
        logger.debug("Response %s %s [%s]", response.method, redact_path(url), response.status)
        return
    content_length = response.headers.get("Content-Length", "?")
    logger.debug(
        "Response %s %s [%s] content-length=%s",
        response.method,
        url,
        response.status,
        content_length,
    )


def redact_request_id(raw: str | None) -> str | None:
    """Keep safe ASCII correlation ID chars and mask the middle."""
    if raw is None:
        return None
    stripped = raw.strip()
    if stripped == REDACTED:
        return REDACTED
    cleaned = "".join(
        ch for ch in stripped if ch.isascii() and (ch.isalnum() or ch in ":._-")
    )
    if not cleaned:
        return None
    if len(cleaned) > 8:
        return f"{cleaned[:4]}...{cleaned[-4:]}"
    return REDACTED


class ServicePipeBlockError(ClientError):
    """Запрос заблокирован антибот-защитой ServicePipe / WAF."""

    def __init__(self, status: int | None = None, *, request_id: str | None = None) -> None:
        self.status: int | None = status
        self.request_id: str | None = redact_request_id(request_id)
        super().__init__(str(self))

    def __str__(self) -> str:
        """Безопасное текстовое представление без URL, заголовков и HTML."""
        if self.request_id:
            return f"ServicePipe WAF block (status={self.status}, request_id={self.request_id})"
        return f"ServicePipe WAF block (status={self.status})"

    def __repr__(self) -> str:
        return f"{type(self).__name__}(status={self.status!r}, request_id={self.request_id!r})"


class OperatorResponseError(ClientResponseError):
    """Отказ оператора (не-2xx) с отредактированным URL и без секретных заголовков."""

    def __init__(
        self,
        status: int,
        *,
        method: str = "GET",
        endpoint: str = "",
        error_body: dict[str, Any] | None = None,
    ) -> None:
        safe_path = redact_path(endpoint.split("?", 1)[0])
        safe_url = URL(f"https://{BASE_API_URL}{safe_path}")
        request_info = RequestInfo(
            url=safe_url,
            method=method,
            headers=CIMultiDictProxy(CIMultiDict()),
            real_url=safe_url,
        )
        super().__init__(request_info, (), status=status, message="", headers=None)
        self.error_body: dict[str, Any] | None = error_body


def is_service_pipe_block(err: BaseException) -> bool:
    """True, если исключение вызвано блокировкой ServicePipe / WAF."""
    return isinstance(err, ServicePipeBlockError)


def error_status(err: BaseException) -> int | None:
    """Статус ответа оператора, если исключение его несёт."""
    if isinstance(err, ServicePipeBlockError):
        return err.status
    if isinstance(err, ClientResponseError):
        return err.status or None
    return None


def is_unauthorized(err: BaseException) -> bool:
    """Оператор отверг токен: нужна новая авторизация, а не повтор запроса."""
    return error_status(err) == 401


def _find_header_ci(headers: Any, name: str) -> str | None:
    if not headers or not hasattr(headers, "items"):
        return None
    target = name.lower()
    for key, value in headers.items():
        if str(key).lower() == target:
            return str(value)
    return None


def _release_response(response: Any) -> None:
    release_fn = getattr(response, "release", None)
    if callable(release_fn):
        release_fn()


def _close_response(response: Any) -> None:
    close_fn = getattr(response, "close", None)
    if callable(close_fn):
        close_fn()


async def _read_stream_bounded(
    content: StreamReader, limit: int, *, allow_partial: bool = False
) -> bytes:
    """Прочитать не более `limit` байт из aiohttp `StreamReader`."""
    chunks: list[bytes] = []
    total = 0
    while total < limit:
        try:
            chunk = await content.read(limit - total)
        except (ClientError, TimeoutError, OSError):
            if allow_partial and chunks:
                break
            raise
        if not chunk:
            break
        chunks.append(bytes(chunk))
        total += len(chunk)
    return b"".join(chunks)[:limit]


async def _read_error_json(response: ClientResponse) -> dict[str, Any] | None:
    """Прочитать JSON-тело отказа оператора (до 64 KiB) и освободить ответ."""
    try:
        headers = getattr(response, "headers", None)
        content_type = _find_header_ci(headers, "Content-Type") or ""
        mime_type = content_type.split(";", 1)[0].strip().lower()
        if mime_type not in _JSON_ERROR_MIME_TYPES and not mime_type.endswith("+json"):
            return None
        content = getattr(response, "content", None)
        if isinstance(content, StreamReader):
            raw = await _read_stream_bounded(content, _MAX_BLOCK_BODY_BYTES)
            payload = json.loads(raw)
        else:
            json_fn = getattr(response, "json", None)
            if not inspect.iscoroutinefunction(json_fn):
                return None
            payload = await json_fn(content_type=None)
    except (ClientError, TimeoutError, OSError, ValueError, UnicodeDecodeError):
        return None
    finally:
        _release_response(response)
    return payload if isinstance(payload, dict) else None


async def _read_bounded_body(response: ClientResponse) -> tuple[str, bytes]:
    """Безопасно прочитать до 64 KiB тела ответа для проверки ServicePipe."""
    try:
        content = getattr(response, "content", None)
        content_read = getattr(content, "read", None)
        if inspect.iscoroutinefunction(content_read):
            if isinstance(content, StreamReader):
                prefix = await _read_stream_bounded(
                    content, _MAX_BLOCK_BODY_BYTES, allow_partial=True
                )
                return prefix.decode("utf-8", errors="replace"), prefix
            raw = await content_read(_MAX_BLOCK_BODY_BYTES)
            if isinstance(raw, (bytes, bytearray)):
                prefix = bytes(raw[:_MAX_BLOCK_BODY_BYTES])
                return prefix.decode("utf-8", errors="replace"), prefix
        read_fn = getattr(response, "read", None)
        if inspect.iscoroutinefunction(read_fn):
            raw = await read_fn()
            if isinstance(raw, (bytes, bytearray)):
                decoded = bytes(raw[:_MAX_BLOCK_BODY_BYTES]).decode("utf-8", errors="replace")
                return decoded, b""
        text_fn = getattr(response, "text", None)
        if inspect.iscoroutinefunction(text_fn):
            body_text = await text_fn()
            if isinstance(body_text, str):
                return body_text[:_MAX_BLOCK_BODY_BYTES], b""
    except (ClientError, TimeoutError, UnicodeDecodeError, OSError):
        return "", b""
    return "", b""


def _shape1_request_id(body: str) -> str | None:
    for tag in _SP_P_TAG_RE.finditer(body):
        if not _SP_REQUEST_ID_ATTR_RE.search(tag.group()):
            continue
        text = _SP_SHAPE1_ID_TEXT_RE.match(body, tag.end())
        if text:
            return text.group(1).strip()
    return None


def _detect_service_pipe(
    status: int | None, sp_crid: str | None, body: str
) -> tuple[bool, str | None]:
    if body and _SP_SHAPE1_RE.search(body):
        return True, _shape1_request_id(body) or sp_crid or None
    if (
        body
        and _SP_SHAPE2_INFO_RE.search(body)
        and _SP_SHAPE2_DATETIME_RE.search(body)
        and _SP_SHAPE2_IP_RE.search(body)
    ):
        match = _SP_SHAPE2_ID_RE.search(body)
        raw_id = match.group(1).strip() if match else None
        return True, raw_id or sp_crid or None
    if status == 403 and body and "if you are not a bot" in body.lower():
        return True, sp_crid or None
    return False, None


async def _raise_if_service_pipe_block(
    logger: logging.Logger, response: ClientResponse, endpoint: str
) -> bytes:
    headers = getattr(response, "headers", None)
    content_type = _find_header_ci(headers, "Content-Type") or ""
    mime_type = content_type.split(";", 1)[0].strip().lower()
    sp_crid = _find_header_ci(headers, "X-SP-CRID")
    inspect_body = (
        mime_type == "text/html"
        if response.ok
        else ("html" in mime_type or (not mime_type and sp_crid is not None))
    )
    if not inspect_body:
        return b""
    body, uncached_prefix = await _read_bounded_body(response)
    status = getattr(response, "status", None)
    matched, raw_id = _detect_service_pipe(status, sp_crid, body)
    if not matched:
        return uncached_prefix
    _close_response(response)
    logger.debug(
        "API request blocked by ServicePipe WAF: %s [%s] request_id=%s",
        redact_path(endpoint),
        status,
        redact_request_id(raw_id),
    )
    raise ServicePipeBlockError(status, request_id=raw_id)


def _body_size(data: object | None) -> int:
    if data is None:
        return 0
    if isinstance(data, (bytes, bytearray)):
        return len(data)
    return len(str(data).encode("utf-8"))


def _is_retryable_get(method: str, endpoint: str) -> bool:
    return method == "GET" and not is_auth_path(endpoint)


def _build_response_error(
    response: ClientResponse,
    endpoint: str,
    *,
    error_body: dict[str, Any] | None = None,
) -> OperatorResponseError:
    return OperatorResponseError(
        response.status,
        method=str(getattr(response, "method", None) or "GET"),
        endpoint=endpoint,
        error_body=error_body,
    )


async def _sleep_before_retry(
    logger: logging.Logger, attempt: int, endpoint: str, reason: str
) -> None:
    delay = _GET_RETRY_DELAYS[attempt]
    logger.debug(
        "API GET retry %d/%d in %.1fs (%s): %s",
        attempt + 1,
        len(_GET_RETRY_DELAYS),
        delay,
        reason,
        redact_path(endpoint),
    )
    await asyncio.sleep(delay)


async def _send_raw(
    session: ClientSession,
    url: str,
    method: Literal["GET", "POST", "DELETE"],
    data: object | None,
    headers: dict[str, str],
    timeout: ClientTimeout,
) -> ClientResponse:
    if method == "GET":
        return await session.get(url, headers=headers, timeout=timeout)
    if method == "POST":
        return await session.post(url, data=data, headers=headers, timeout=timeout)
    if method == "DELETE":
        return await session.delete(url, data=data, headers=headers, timeout=timeout)
    assert_never(method)  # pyright: ignore[reportUnreachable]


async def _handle_binary_response(
    logger: logging.Logger,
    response: ClientResponse,
    endpoint: str,
    *,
    can_retry_status: bool,
) -> bytes | int:
    try:
        uncached_prefix = await _raise_if_service_pipe_block(logger, response, endpoint)
        if not response.ok:
            _release_response(response)
            if can_retry_status and response.status in _TRANSIENT_RETRY_STATUSES:
                return response.status
            logger.debug(
                "API binary request failed: %s [%s]",
                redact_path(endpoint),
                response.status,
            )
            raise _build_response_error(response, endpoint)
        tail = await response.read()
        return uncached_prefix + tail if uncached_prefix else tail
    except BaseException as exc:
        if not isinstance(exc, (OperatorResponseError, ServicePipeBlockError)):
            _close_response(response)
        raise


async def _handle_rest_response(
    logger: logging.Logger,
    response: ClientResponse,
    endpoint: str,
    *,
    can_retry_status: bool,
) -> ClientResponse | int:
    try:
        await _log_response(logger, response)
        await _raise_if_service_pipe_block(logger, response, endpoint)
        if response.ok:
            return response
        if can_retry_status and response.status in _TRANSIENT_RETRY_STATUSES:
            _release_response(response)
            return response.status
        error_body = await _read_error_json(response)
        logger.debug("API request failed: %s [%s]", redact_path(endpoint), response.status)
        raise _build_response_error(response, endpoint, error_body=error_body)
    except BaseException as exc:
        if not isinstance(exc, (OperatorResponseError, ServicePipeBlockError)):
            _close_response(response)
        raise


class CoreHTTP:
    """HA-free HTTP client parameterized by session factory and logger."""

    def __init__(
        self,
        session_factory: Callable[[], ClientSession],
        user_agent: UserAgent,
        access_token: str | None,
        refresh_token: str | None,
        operator: str | None,
        *,
        logger: logging.Logger | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._logger: logging.Logger = logger or _DEFAULT_LOGGER
        self._base_url: str = f"https://{BASE_API_URL}"
        self.user_agent: UserAgent = user_agent
        self._headers: dict[str, str] = {"accept-encoding": "gzip"}
        if operator is not None:
            self._headers["operator"] = operator
        self.access_token: str | None = access_token
        self._refresh_token: str | None = refresh_token

    def _build_headers(
        self,
        endpoint: str,
        method: Literal["GET", "POST", "DELETE"],
        data: object | None,
    ) -> dict[str, str]:
        headers: dict[str, str] = dict(self._headers)
        headers["user-agent"] = str(self.user_agent)
        if method in ("POST", "DELETE") and data is not None:
            headers["content-type"] = "application/json; charset=UTF-8"
        is_preauth = any(endpoint.startswith(prefix) for prefix in _PREAUTH_PATH_PREFIXES)
        if self.access_token is not None and not is_preauth:
            headers["authorization"] = f"Bearer {self.access_token}"
        return headers

    async def __request(
        self,
        endpoint: str,
        method: Literal["GET", "POST", "DELETE"],
        data: object | None,
        binary: bool,
    ) -> ClientResponse | bytes:
        session = self._session_factory()
        url = f"{self._base_url}{endpoint}"
        headers = self._build_headers(endpoint, method, data)
        _log_request(self._logger, url, method, headers, _body_size(data))
        timeout = _BINARY_TIMEOUT if binary else _REST_TIMEOUT
        max_retries = len(_GET_RETRY_DELAYS) if _is_retryable_get(method, endpoint) else 0
        attempt = 0
        while True:
            can_retry = attempt < max_retries
            try:
                response = await _send_raw(session, url, method, data, headers, timeout)
                if binary:
                    result: ClientResponse | bytes | int = await _handle_binary_response(
                        self._logger, response, endpoint, can_retry_status=can_retry
                    )
                else:
                    result = await _handle_rest_response(
                        self._logger, response, endpoint, can_retry_status=can_retry
                    )
            except _TRANSIENT_RETRY_EXCEPTIONS as exc:
                if not can_retry:
                    raise
                await _sleep_before_retry(self._logger, attempt, endpoint, type(exc).__name__)
                attempt += 1
                continue
            if isinstance(result, int):
                await _sleep_before_retry(self._logger, attempt, endpoint, f"HTTP {result}")
                attempt += 1
                continue
            return result

    async def get(self, endpoint: str, binary: bool = False) -> ClientResponse | bytes:
        """Handle GET requests."""
        return await self.__request(endpoint, method="GET", data=None, binary=binary)

    async def post(
        self, endpoint: str, data: object, binary: bool = False
    ) -> ClientResponse | bytes:
        """Handle POST requests."""
        return await self.__request(endpoint, method="POST", data=data, binary=binary)

    async def delete(
        self, endpoint: str, data: object | None = None
    ) -> ClientResponse | bytes:
        """Handle DELETE requests."""
        return await self.__request(endpoint, method="DELETE", data=data, binary=False)
