"""Self-contained async HTTP client for bundled go2rtc management."""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlencode

from aiohttp import ClientError, ClientSession, ClientTimeout

_STREAM_API_TIMEOUT = ClientTimeout(total=10.0)


@dataclass(frozen=True)
class Go2RtcStreamInfo:
    """Sanitized producer/consumer metadata for one go2rtc stream."""

    producers: tuple[dict[str, int], ...]
    consumer_count: int
    producer_active: bool
    has_audio: bool | None = None


class Go2RtcRequestError(RuntimeError):
    """Sanitized go2rtc transport error without leaked source URLs or passwords."""

    def __init__(self, operation: str, category: str) -> None:
        super().__init__(f"go2rtc {operation} failed: {category}")
        self.operation = operation
        self.category = category


def go2rtc_auth_headers(username: str | None, password: str | None) -> dict[str, str]:
    """Return HTTP Basic authorization header if API credentials are configured."""
    if not username or not password:
        return {}
    raw = f"{username}:{password}".encode("utf-8")
    encoded = base64.b64encode(raw).decode("ascii")
    return {"Authorization": f"Basic {encoded}"}


def _extract_item_tracks(item: dict[str, Any]) -> tuple[bool, bool]:
    saw_video = False
    saw_audio = False
    raw_medias = item.get("medias")
    if isinstance(raw_medias, list):
        for entry in raw_medias:
            if not isinstance(entry, str):
                continue
            kind = entry.split(",", 1)[0].strip().lower()
            saw_video = saw_video or kind == "video"
            saw_audio = saw_audio or kind == "audio"
    raw_receivers = item.get("receivers")
    if isinstance(raw_receivers, list):
        for recv in raw_receivers:
            codec = recv.get("codec") if isinstance(recv, dict) else None
            ctype = codec.get("codec_type") if isinstance(codec, dict) else None
            saw_video = saw_video or ctype == "video"
            saw_audio = saw_audio or ctype == "audio"
    return saw_video, saw_audio


def _extract_producers_has_audio(items: tuple[dict[str, Any], ...]) -> bool | None:
    """Detect whether the newest active producer carries an audio track."""
    for item in reversed(items):
        saw_video, saw_audio = _extract_item_tracks(item)
        if saw_audio:
            return True
        if saw_video:
            return False
    return None


def _parse_stream_info(payload: Any) -> Go2RtcStreamInfo | None:
    """Parse stream metadata while dropping any upstream URL fields."""
    if not isinstance(payload, dict) or not payload:
        return None
    raw_producers = payload.get("producers")
    items = (
        tuple(item for item in raw_producers if isinstance(item, dict))
        if isinstance(raw_producers, list)
        else ()
    )
    producer_active = any(any(k != "url" for k in item) for item in items)
    has_audio = _extract_producers_has_audio(items) if producer_active else None
    producers = tuple(
        ({"bytes_recv": item["bytes_recv"]} if isinstance(item.get("bytes_recv"), int) else {})
        for item in items
    )
    raw_consumers = payload.get("consumers")
    consumer_count = len(raw_consumers) if isinstance(raw_consumers, list) else 0
    return Go2RtcStreamInfo(
        producers=producers,
        consumer_count=consumer_count,
        producer_active=producer_active,
        has_audio=has_audio,
    )


def build_rtsp_url(
    *,
    stream_name: str,
    rtsp_host: str,
    rtsp_port: int,
    username: str | None,
    password: str | None,
    include_credentials: bool,
) -> str:
    """Build RTSP URL for NVR output with optional credential redaction."""
    auth = ""
    if include_credentials and username and password:
        auth = f"{quote(username, safe='')}:{quote(password, safe='')}@"
    elif username:
        auth = f"{quote(username, safe='')}:<redacted>@"
    return f"rtsp://{auth}{rtsp_host}:{rtsp_port}/{quote(stream_name, safe='')}"


class Go2RtcClient:
    """Async client for bundled local go2rtc REST API."""

    def __init__(
        self,
        *,
        base_url: str,
        session: ClientSession,
        username: str | None = None,
        password: str | None = None,
    ) -> None:
        self.base_url = base_url.strip().rstrip("/")
        self._session = session
        self._headers = go2rtc_auth_headers(username, password)

    async def async_patch_stream(self, name: str, src: str) -> None:
        """Create or update stream source in memory via PATCH."""
        query = urlencode({"name": name, "src": src})
        await self._async_void(
            self._session.patch,
            f"{self.base_url}/api/streams?{query}",
            operation="patch",
            accepted=(200, 201, 204),
        )

    async def async_get_stream(self, name: str) -> Go2RtcStreamInfo | None:
        """Fetch sanitized info for one stream, returning None if absent."""
        query = urlencode({"src": name})
        payload = await self._async_json(
            f"{self.base_url}/api/streams?{query}", operation="get"
        )
        return _parse_stream_info(payload)

    async def async_list_streams(self) -> dict[str, Go2RtcStreamInfo]:
        """Return sanitized snapshot of all active streams."""
        payload = await self._async_json(f"{self.base_url}/api/streams", operation="list")
        if not isinstance(payload, dict):
            raise Go2RtcRequestError("list", "invalid_response")
        result: dict[str, Go2RtcStreamInfo] = {}
        for name, raw_info in payload.items():
            if isinstance(name, str):
                parsed = _parse_stream_info(raw_info)
                if parsed is not None:
                    result[name] = parsed
        return result

    async def async_list_preloads(self) -> set[str]:
        """Return active preload stream names."""
        payload = await self._async_json(
            f"{self.base_url}/api/preload", operation="preload_list"
        )
        if not isinstance(payload, dict):
            raise Go2RtcRequestError("preload_list", "invalid_response")
        return {name for name in payload if isinstance(name, str)}

    async def async_enable_preload(self, name: str) -> None:
        """Attach a persistent go2rtc preload consumer."""
        query = urlencode({"src": name})
        await self._async_void(
            self._session.put,
            f"{self.base_url}/api/preload?{query}",
            operation="preload_enable",
            accepted=(200, 201, 204),
        )

    async def async_disable_preload(self, name: str) -> None:
        """Remove a persistent go2rtc preload consumer if present."""
        query = urlencode({"src": name})
        await self._async_void(
            self._session.delete,
            f"{self.base_url}/api/preload?{query}",
            operation="preload_disable",
            accepted=(200, 201, 204, 404),
        )

    async def async_delete_stream(self, name: str) -> None:
        """Remove a named stream if present."""
        query = urlencode({"src": name})
        await self._async_void(
            self._session.delete,
            f"{self.base_url}/api/streams?{query}",
            operation="delete",
            accepted=(200, 201, 204, 404),
        )

    async def _async_void(
        self,
        request_fn: Callable[..., Any],
        url: str,
        *,
        operation: str,
        accepted: tuple[int, ...],
    ) -> None:
        try:
            async with request_fn(
                url, headers=self._headers, timeout=_STREAM_API_TIMEOUT
            ) as response:
                if response.status in accepted:
                    return
                raise Go2RtcRequestError(operation, f"http_{response.status}")
        except Go2RtcRequestError:
            raise
        except asyncio.TimeoutError:
            raise Go2RtcRequestError(operation, "timeout") from None
        except ClientError:
            raise Go2RtcRequestError(operation, "client_error") from None

    async def _async_json(self, url: str, *, operation: str) -> Any:
        try:
            async with self._session.get(
                url, headers=self._headers, timeout=_STREAM_API_TIMEOUT
            ) as response:
                if response.status != 200:
                    raise Go2RtcRequestError(operation, f"http_{response.status}")
                try:
                    return await response.json()
                except (TypeError, ValueError):
                    raise Go2RtcRequestError(operation, "invalid_response") from None
        except Go2RtcRequestError:
            raise
        except asyncio.TimeoutError:
            raise Go2RtcRequestError(operation, "timeout") from None
        except ClientError:
            raise Go2RtcRequestError(operation, "client_error") from None
