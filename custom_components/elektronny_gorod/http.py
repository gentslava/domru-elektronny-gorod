"""HTTP interface."""

import asyncio
import inspect
import json
import re
from typing import Any, Literal, assert_never

from aiohttp import (
    ClientConnectionError,
    ClientError,
    ClientPayloadError,
    ClientResponse,
    ClientResponseError,
    ClientTimeout,
    RequestInfo,
    StreamReader,
)
from multidict import CIMultiDict, CIMultiDictProxy
from yarl import URL

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ._logging import REDACTED, redact, is_auth_path, redact_path
from .const import (
    BASE_API_URL,
    LOGGER,
)
from .user_agent import UserAgent

# A-21 / S-10: явные таймауты и короткий ограниченный application-level
# retry/backoff строго для идемпотентных non-auth GET (независимо от
# встроенного однократного retry aiohttp на keep-alive disconnect). Без
# таймаутов shared HA-сессия использует дефолт aiohttp (total≈5 мин), а
# refresh coordinator-а сериальный (~6 HTTP на place). REST — короткий кап;
# binary (snapshot JPEG) — щедрее по total; connect-кап даёт быстрый fail на
# недоступный хост. Повторы допускаются только на транзиентных шлюзовых
# 502/503/504 и сетевых обрывах/таймаутах/усечённом теле: 500 (архив 11005,
# неизвестный temp-pass) и 531 (снимок busy) — штатные ответы оператора и
# повторяться не должны; POST, DELETE, /auth/*, 4xx и ServicePipe WAF не
# повторяются никогда.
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

# Endpoints that the stock 9.9.0 client calls before authentication. Keep this
# narrow: `/rest/v2/.../public/cameras` contains `public` but still requires a
# Bearer token.
_PREAUTH_PATH_PREFIXES = (
    "/auth/",
    "/api/mh-customer-device/mobile/public/",
)

_MAX_BLOCK_BODY_BYTES = 65536

# Сигнатуры HTML-заглушки ServicePipe / WAF (APK 9.9.0 ve/c.java, ve/d.java + issue #107/#102).
#
# S-32: разбор идёт синхронно в event loop, поэтому выражения обязаны быть
# линейными на любом теле до 64 KiB. Атрибуты тега ограничены `[^<>]*`, а не
# `[^>]*`: иначе с каждого `<p` перебор уходил до конца тела, и тело из
# одних `<p` держало loop десятки секунд. Номер запроса shape 1 ищется в два
# шага: сначала целый тег `<p …>` — каждый тег проходится один раз, — потом
# атрибут внутри найденного тега. Одно выражение «тег с атрибутом и `>`»
# при одном незакрытом `<p` с повторами атрибута откатывалось к каждому
# `id=` и с каждого снова шло до конца тела. По той же причине между
# переводом строки и `id:` допускаются только пробелы и табуляция — `\s*`
# захватывал все следующие переводы строки с каждого стартового.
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


def _log_request(url: str, method: str, headers: dict, body_size: int) -> None:
    """Log outgoing request. Headers redacted; body NEVER logged.

    Для auth-paths факт наличия body тоже не упоминаем (минимизируем сигнал).
    Для остальных — реальный размер body в байтах.
    """
    if is_auth_path(url):
        body_marker = "<auth-path-redacted>"
    elif body_size > 0:
        body_marker = f"<{body_size} bytes>"
    else:
        body_marker = "<none>"
    # URL — через ту же редакцию, что и лог отказа: телефон стоит прямо в
    # пути auth-запроса. Функция уже прятала заголовки и признак тела, но
    # оставляла его на виду, а именно debug-логи люди прикладывают к issue.
    LOGGER.debug(
        "Request %s %s headers=%s body=%s",
        method,
        redact_path(url),
        redact(headers),
        body_marker,
    )


async def _log_response(response: ClientResponse) -> None:
    """Log response status + length. Body НЕ логируется для auth-paths;
    для остальных — только размер, не содержимое.
    """
    url = str(response.url)
    if is_auth_path(url):
        # Полностью пропускаем — даже размер ответа может намекать на исход (success vs error).
        LOGGER.debug(
            "Response %s %s [%s]", response.method, redact_path(url), response.status
        )
        return
    # Не читаем body здесь — иначе streaming-ответы будут consumed.
    # Размер берём из Content-Length, если есть. Сырой `response.reason`
    # от сервера не логируем (S-39).
    content_length = response.headers.get("Content-Length", "?")
    LOGGER.debug(
        "Response %s %s [%s] content-length=%s",
        response.method,
        url,
        response.status,
        content_length,
    )


def redact_request_id(raw: str | None) -> str | None:
    """Оставить безопасные символы correlation ID и замаскировать середину."""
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

    def __init__(
        self,
        status: int | None = None,
        *,
        request_id: str | None = None,
    ) -> None:
        self.status: int | None = status
        self.request_id: str | None = redact_request_id(request_id)
        super().__init__(str(self))

    def __str__(self) -> str:
        """Безопасное текстовое представление без URL, заголовков и HTML."""
        if self.request_id:
            return (
                f"ServicePipe WAF block (status={self.status}, "
                f"request_id={self.request_id})"
            )
        return f"ServicePipe WAF block (status={self.status})"

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(status={self.status!r}, "
            f"request_id={self.request_id!r})"
        )


class OperatorResponseError(ClientResponseError):
    """Отказ оператора (не-2xx) с отредактированным URL и без секретных заголовков.

    Заменяет прежний `ClientError(response)` (A-20): несёт типизированный
    `status` и (при JSON-ответе) разобранное `error_body`, а исходный
    `ClientResponse` освобождается сразу в `http.py`, чтобы не удерживать
    соединения общей сессии HA. `error_body` не попадает в `str`/`repr`.
    """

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
        # Сырой server `reason` сюда намеренно не передаётся (S-39): он попадал
        # бы в `str`/`repr`/traceback.
        super().__init__(
            request_info,
            (),
            status=status,
            message="",
            headers=None,
        )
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
    """Case-insensitive чтение заголовка из dict или CIMultiDictProxy."""
    if not headers or not hasattr(headers, "items"):
        return None
    target = name.lower()
    for key, value in headers.items():
        if str(key).lower() == target:
            return str(value)
    return None


def _release_response(response: Any) -> None:
    """Вернуть соединение `ClientResponse` в пул общей сессии."""
    release_fn = getattr(response, "release", None)
    if callable(release_fn):
        release_fn()


def _close_response(response: Any) -> None:
    """Закрыть `ClientResponse` немедленно (освобождает слот пула при отмене/обрыве)."""
    close_fn = getattr(response, "close", None)
    if callable(close_fn):
        close_fn()


async def _read_stream_bounded(
    content: StreamReader, limit: int, *, allow_partial: bool = False
) -> bytes:
    """Прочитать не более `limit` байт из aiohttp `StreamReader`.

    При `allow_partial=True` сохраняет уже полученные байты, если соединение
    оборвалось до EOF (например усечённая WAF-страница ServicePipe с завышенным
    Content-Length).
    """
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
        content_type = (
            _find_header_ci(getattr(response, "headers", None), "Content-Type") or ""
        )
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
    """Безопасно прочитать до 64 KiB тела ответа для проверки ServicePipe.

    Возвращает `(decoded_text, uncached_prefix)`. `uncached_prefix` непустой,
    только если байты читались напрямую из `response.content` (что сдвигает
    `StreamReader` без записи в `response._body`) и их нужно склеить с
    остатком на не-ServicePipe `binary=True` ответах.
    """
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
                return (
                    bytes(raw[:_MAX_BLOCK_BODY_BYTES]).decode(
                        "utf-8", errors="replace"
                    ),
                    b"",
                )

        text_fn = getattr(response, "text", None)
        if inspect.iscoroutinefunction(text_fn):
            text = await text_fn()
            if isinstance(text, str):
                return text[:_MAX_BLOCK_BODY_BYTES], b""
    except (ClientError, TimeoutError, UnicodeDecodeError, OSError):
        return "", b""
    return "", b""


def _shape1_request_id(body: str) -> str | None:
    """Текст после первого тега `<p id="REQUEST-ID">`, за которым он есть."""
    for tag in _SP_P_TAG_RE.finditer(body):
        if not _SP_REQUEST_ID_ATTR_RE.search(tag.group()):
            continue
        text = _SP_SHAPE1_ID_TEXT_RE.match(body, tag.end())
        if text:
            return text.group(1).strip()
    return None


def _detect_service_pipe(
    status: int | None,
    sp_crid: str | None,
    body: str,
) -> tuple[bool, str | None]:
    """Распознать HTML-страницу блокировки ServicePipe по содержимому тела."""
    if body and _SP_SHAPE1_RE.search(body):
        raw_id = _shape1_request_id(body)
        return True, raw_id or sp_crid or None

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
    response: ClientResponse, endpoint: str
) -> bytes:
    """Проверить ответ на ServicePipe WAF и поднять ServicePipeBlockError.

    Если блок не подтвердился, возвращает uncached prefix байтов (если чтение
    шло напрямую из `response.content`), чтобы caller не потерял начало потока.
    """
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

    redacted_id = redact_request_id(raw_id)
    LOGGER.debug(
        "API request blocked by ServicePipe WAF: %s [%s] request_id=%s",
        redact_path(endpoint),
        status,
        redacted_id,
    )
    raise ServicePipeBlockError(status, request_id=raw_id)


def _body_size(data: object | None) -> int:
    """Размер тела запроса в байтах (безопасно для str/bytes/None)."""
    if data is None:
        return 0
    if isinstance(data, (bytes, bytearray)):
        return len(data)
    return len(str(data).encode("utf-8"))


def _is_retryable_get(method: str, endpoint: str) -> bool:
    """Повторять допустимо только идемпотентные non-auth GET (A-21 / S-10)."""
    return method == "GET" and not is_auth_path(endpoint)


def _build_response_error(
    response: ClientResponse,
    endpoint: str,
    *,
    error_body: dict[str, Any] | None = None,
) -> OperatorResponseError:
    """Собрать типизированный `OperatorResponseError` из ответа оператора."""
    return OperatorResponseError(
        response.status,
        method=str(getattr(response, "method", None) or "GET"),
        endpoint=endpoint,
        error_body=error_body,
    )


async def _sleep_before_retry(attempt: int, endpoint: str, reason: str) -> None:
    """Короткая экспоненциальная пауза перед повтором транзиентного GET."""
    delay = _GET_RETRY_DELAYS[attempt]
    LOGGER.debug(
        "API GET retry %d/%d in %.1fs (%s): %s",
        attempt + 1,
        len(_GET_RETRY_DELAYS),
        delay,
        reason,
        redact_path(endpoint),
    )
    await asyncio.sleep(delay)


async def _send_request(
    session: Any,
    method: Literal["GET", "POST", "DELETE"],
    url: str,
    data: object | None,
    headers: dict[str, str],
    timeout: ClientTimeout,
) -> ClientResponse:
    """Отправить один HTTP-запрос через общую сессию HA."""
    # Явный `assert_never` в конце, а не `else` у DELETE: если `Literal`
    # расширят, метод не должен молча подмениться на удаление.
    if method == "GET":
        return await session.get(url, headers=headers, timeout=timeout)
    if method == "POST":
        return await session.post(url, data=data, headers=headers, timeout=timeout)
    if method == "DELETE":
        return await session.delete(url, data=data, headers=headers, timeout=timeout)
    assert_never(method)  # pyright: ignore[reportUnreachable]


async def _handle_binary_response(
    response: ClientResponse,
    endpoint: str,
    *,
    can_retry_status: bool,
) -> bytes | int:
    """Разобрать бинарный ответ или вернуть retryable-статус, освободив ответ."""
    try:
        uncached_prefix = await _raise_if_service_pipe_block(response, endpoint)
        # Статус проверяем и здесь: иначе тело ошибки оператора уходит
        # вызывающему как «данные» (например JSON-ошибка вместо кадра снимка).
        if not response.ok:
            _release_response(response)
            if can_retry_status and response.status in _TRANSIENT_RETRY_STATUSES:
                return response.status
            LOGGER.debug(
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
    response: ClientResponse,
    endpoint: str,
    *,
    can_retry_status: bool,
) -> ClientResponse | int:
    """Разобрать REST-ответ, вернуть retryable-статус или поднять ошибку."""
    try:
        await _log_response(response)
        await _raise_if_service_pipe_block(response, endpoint)
        if response.ok:
            return response
        if can_retry_status and response.status in _TRANSIENT_RETRY_STATUSES:
            _release_response(response)
            return response.status
        error_body = await _read_error_json(response)
        # `debug`, как и у бинарной ветки: транспорт не знает, значим ли отказ;
        # решает вызывающий (координатор ограничивает жалобы по фронту, config
        # flow показывает причину в форме).
        LOGGER.debug(
            "API request failed: %s [%s]", redact_path(endpoint), response.status
        )
        raise _build_response_error(response, endpoint, error_body=error_body)
    except BaseException as exc:
        if not isinstance(exc, (OperatorResponseError, ServicePipeBlockError)):
            _close_response(response)
        raise


class HTTP:
    def __init__(
        self,
        hass: HomeAssistant,
        user_agent: UserAgent,
        access_token: str | None,
        refresh_token: str | None,
        operator: str | None,
    ) -> None:
        self._hass = hass
        self._base_url: str = f"https://{BASE_API_URL}"
        self.user_agent: UserAgent = user_agent
        self._headers: dict = {
            "accept-encoding": "gzip",
        }
        if operator is not None:
            self._headers["operator"] = operator
        self.access_token: str | None = access_token
        self._refresh_token: str | None = refresh_token

    def _build_headers(
        self,
        method: Literal["GET", "POST", "DELETE"],
        endpoint: str,
        data: object | None,
    ) -> dict[str, str]:
        """Собрать per-request заголовки (Bearer не утекает на pre-auth пути)."""
        headers: dict[str, str] = dict(self._headers)
        headers["user-agent"] = str(self.user_agent)
        # content-type — только когда есть тело (POST; DELETE с телом —
        # мирроринг отписки, см. api.unregister_push_device). POST без тела
        # приложение шлёт без типа (Retrofit без `@Body`, HAR `guests/link`).
        if method in ("POST", "DELETE") and data is not None:
            headers["content-type"] = "application/json; charset=UTF-8"
        is_preauth = any(
            endpoint.startswith(prefix) for prefix in _PREAUTH_PATH_PREFIXES
        )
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
        """Make a HTTP request through shared HA aiohttp session.

        См. ADR-0008. Не создаём свою ClientSession — это нарушение HA convention
        (audit A-05, security S-05).
        """
        session = async_get_clientsession(self._hass)
        url = f"{self._base_url}{endpoint}"
        headers = self._build_headers(method, endpoint, data)
        _log_request(url, method, headers, _body_size(data))
        timeout = _BINARY_TIMEOUT if binary else _REST_TIMEOUT
        max_retries = (
            len(_GET_RETRY_DELAYS) if _is_retryable_get(method, endpoint) else 0
        )

        attempt = 0
        while True:
            can_retry = attempt < max_retries
            try:
                response = await _send_request(
                    session, method, url, data, headers, timeout
                )
                if binary:
                    result: ClientResponse | bytes | int = await _handle_binary_response(
                        response, endpoint, can_retry_status=can_retry
                    )
                else:
                    result = await _handle_rest_response(
                        response, endpoint, can_retry_status=can_retry
                    )
            except _TRANSIENT_RETRY_EXCEPTIONS as exc:
                if not can_retry:
                    raise
                await _sleep_before_retry(attempt, endpoint, type(exc).__name__)
                attempt += 1
                continue
            if isinstance(result, int):
                await _sleep_before_retry(attempt, endpoint, f"HTTP {result}")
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
        """Handle DELETE requests (опц. тело — мирроринг отписки)."""
        return await self.__request(endpoint, method="DELETE", data=data, binary=False)
