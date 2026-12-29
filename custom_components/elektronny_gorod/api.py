"""The Elektronny Gorod API — Home Assistant wrapper over `_core` mixins."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from aiohttp import ClientError, ClientResponse

from homeassistant.core import HomeAssistant

from ._core.auth_api import (
    PARSE_ERRORS as _PARSE_ERRORS,
    SUBSCRIBER_PLACES as _SUBSCRIBER_PLACES,
    CoreAuthMixin,
    OperatorMessageError,
    is_safe_error_code as _is_safe_error_code,
    release_if_response as _release_if_response,
    require_client_response as _require_client_response,
)
from ._core.camera_api import CoreCameraMixin
from ._core.intercom_api import (
    DEVICE_INSTALLATIONS_PATH as _DEVICE_INSTALLATIONS,
    SUBSCRIBER_NOTIFICATIONS_PATH as _SUBSCRIBER_NOTIFICATIONS,
    CoreIntercomMixin,
)
from .const import LOGGER
from .http import HTTP, OperatorResponseError, ServicePipeBlockError, is_service_pipe_block
from .user_agent import UserAgent


@dataclass(frozen=True, slots=True)
class HistoryEvent:
    """Sanitized event DTO used by the durable-history pipeline."""

    id: str
    place_id: str
    event_type: str
    timestamp: int
    source_type: str
    source_id: str


@dataclass(frozen=True, slots=True)
class HistoryPage:
    """One backend history page without localized message/PII fields."""

    events: tuple[HistoryEvent, ...]
    number: int
    last: bool


@dataclass(frozen=True, slots=True)
class CameraHistoryEvent:
    """Sanitized forpost camera event bound to the requested camera ID."""

    id: str
    camera_id: str
    backend_camera_id: str
    timestamp: int
    duration: int
    event_subject_id: int
    available: bool
    goto_enabled: bool


class ForpostDownloadError(Exception):
    """Forpost event-download failure with a parsed backend error code."""

    def __init__(self, error_code: str | None) -> None:
        safe_code = error_code if _is_safe_error_code(error_code) else None
        super().__init__(f"forpost_download_failed_{safe_code or 'unknown'}")
        self.error_code = error_code


def _parse_forpost_error_code(err: ClientError) -> str | None:
    """Extract a backend `errorCode`/`ErrorCode` string from an error response."""
    error_body = err.error_body if isinstance(err, OperatorResponseError) else None
    if not isinstance(error_body, dict):
        return None
    raw_code = error_body.get("errorCode")
    if raw_code is None:
        raw_code = error_body.get("ErrorCode")
    if raw_code is not None and str(raw_code):
        return str(raw_code)
    return None


class ElektronnyGorodAPI(CoreAuthMixin, CoreCameraMixin, CoreIntercomMixin):
    """Elektronny Gorod HTTP API wrapper for Home Assistant."""

    def __init__(
        self,
        hass: HomeAssistant,
        user_agent: UserAgent,
        access_token: str | None = None,
        refresh_token: str | None = None,
        operator: str | None = None,
    ) -> None:
        self.http: HTTP = HTTP(
            hass,
            user_agent,
            access_token,
            refresh_token,
            operator,
        )
        self._phone: str | None = None
        self._logger = LOGGER

    async def query_events(
        self,
        place_ids: list[int],
        *,
        page: int = 0,
    ) -> HistoryPage:
        """Query one page of sanitized durable events for the given places."""
        api_url = f"/rest/v1/events/search?page={page}&sort=occurredAt%2CDESC"
        response = _require_client_response(
            await self.http.post(api_url, json.dumps({"placeIds": place_ids}))
        )
        payload = await response.json()
        events = tuple(
            HistoryEvent(
                id=str(item["id"]),
                place_id=str(item["placeId"]),
                event_type=str(item["eventTypeName"]),
                timestamp=int(item["timestamp"]),
                source_type=str((item.get("source") or {})["type"]),
                source_id=str((item.get("source") or {})["id"]),
            )
            for item in (payload or {}).get("content") or []
        )
        return HistoryPage(
            events=events,
            number=int((payload or {}).get("number") or 0),
            last=bool((payload or {}).get("last")),
        )

    async def query_camera_events(
        self,
        camera_id: str,
        *,
        lower_date: str,
        upper_date: str,
    ) -> tuple[CameraHistoryEvent, ...]:
        """Query sanitized forpost events for one camera and time window."""
        query = urlencode({
            "UpperDate": upper_date,
            "LowerDate": lower_date,
            "Count": 100,
            "orderByTime": "DESC",
        })
        response = _require_client_response(
            await self.http.get(f"/rest/v2/forpost/cameras/{camera_id}/events?{query}")
        )
        payload = await response.json()
        return tuple(
            CameraHistoryEvent(
                id=str(item["ID"]),
                camera_id=str(camera_id),
                backend_camera_id=str(item.get("CameraID") or ""),
                timestamp=int(item["Time"]),
                duration=int(item.get("Duration") or 0),
                event_subject_id=int(item.get("EventSubjectID") or 0),
                available=bool(item.get("isAvailable")),
                goto_enabled=int(item.get("IsGotoEnabled") or 0) == 1,
            )
            for item in (payload or {}).get("data") or []
        )

    async def query_event_download(self, event_id: str) -> str:
        """Query the signed mp4 download URL for one forpost event."""
        api_url = f"/rest/v1/forpost/events/{event_id}/downloads?container=mp4"
        try:
            response = _require_client_response(await self.http.get(api_url))
        except ClientError as ex:
            if is_service_pipe_block(ex):
                raise
            if (code := _parse_forpost_error_code(ex)) is not None:
                raise ForpostDownloadError(code) from ex
            raise
        payload = await response.json()
        url = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(url, str) or not url:
            raise ForpostDownloadError(None)
        return url

    async def query_old_cameras(self) -> list[dict[str, Any]]:
        """Query the list of cameras for the current access token."""
        try:
            response = _require_client_response(await self.http.get("/rest/v1/forpost/cameras"))
            cameras = await response.json()
            return (cameras.get("data") or []) if isinstance(cameras, dict) else []
        except ServicePipeBlockError:
            raise
        except _PARSE_ERRORS:
            return []

    async def create_home_invite(self, place_id: str) -> dict[str, Any]:
        """Создать приглашение в дом (`guests/link`) — ответ не сохраняется."""
        query = urlencode({"placeId": place_id, "app": self.http.user_agent.app.app_id})
        response = _require_client_response(
            await self.http.post(f"/api/mh-auth/mobile/v1/guests/link?{query}", None)
        )
        payload = await response.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        return data if isinstance(data, dict) else {}

    async def query_temp_access_controls(self, place_id: str) -> list[dict[str, Any]]:
        """Объекты адреса, которым можно выдать временный доступ (A-118)."""
        url = f"/api/mh-temp-pass/mobile/v1/rest/v1/temp-passes/access-controls?placeId={place_id}"
        return [item for item in await self._temp_pass_list(url) if isinstance(item, dict)]

    async def query_temp_access_ttls(self, place_id: str) -> list[int]:
        """Допустимые сроки жизни ссылки временного доступа (A-118)."""
        url = f"/api/mh-temp-pass/mobile/v1/rest/v1/temp-passes/time-to-life?placeId={place_id}"
        return [
            int(x)
            for x in await self._temp_pass_list(url)
            if isinstance(x, (int, float)) and not isinstance(x, bool)
        ]

    async def query_temp_passes(self, place_id: str) -> list[dict[str, Any]]:
        """Выданные ссылки временного доступа адреса (A-118)."""
        url = f"/api/mh-temp-pass/mobile/v1/rest/v1/temp-passes?placeId={place_id}"
        return [item for item in await self._temp_pass_list(url) if isinstance(item, dict)]

    async def create_temp_pass(
        self, place_id: str, ttl: int, access_control_ids: list[int]
    ) -> dict[str, Any]:
        """Создать ссылку временного доступа (A-118)."""
        body = {
            "placeId": int(place_id),
            "ttl": ttl,
            "accessControlIds": access_control_ids,
        }
        response = _require_client_response(
            await self.http.post(
                "/api/mh-temp-pass/mobile/v1/rest/v1/temp-passes", json.dumps(body)
            )
        )
        payload = await response.json()
        data = payload.get("data") if isinstance(payload, dict) and "data" in payload else payload
        return data if isinstance(data, dict) else {}

    async def delete_temp_pass(self, place_id: str, pass_id: int) -> None:
        """Отозвать выданную ссылку временного доступа (A-118)."""
        response = _require_client_response(
            await self.http.delete(
                f"/api/mh-temp-pass/mobile/v1/rest/v1/temp-passes/{pass_id}",
                json.dumps({"placeId": int(place_id)}),
            )
        )
        response.release()

    async def _temp_pass_list(self, api_url: str) -> list[Any]:
        response = _require_client_response(await self.http.get(api_url))
        payload = await response.json()
        if isinstance(payload, dict):
            payload = payload.get("data")
        return payload if isinstance(payload, list) else []

    async def query_camera_stream(self, camera_id: str) -> str | None:
        """Query the stream URL for the given camera (forgiving HA wrapper)."""
        api_url = f"/rest/v1/forpost/cameras/{camera_id}/video?LightStream=0&Format=H264"
        try:
            response = _require_client_response(await self.http.get(api_url))
            camera_stream = await response.json()
        except _PARSE_ERRORS:
            return None
        data = camera_stream.get("data") if isinstance(camera_stream, dict) else None
        return data.get("URL") if isinstance(data, dict) else None

    async def query_camera_archive_stream(
        self, camera_id: str, start_ts: int, tz_offset: int
    ) -> str | None:
        """Поток архива камеры с момента `start_ts` (A-124)."""
        api_url = (
            f"/rest/v1/forpost/cameras/{camera_id}/video"
            f"?TS={int(start_ts)}&TZ={int(tz_offset)}"
            "&LightStream=0&Format=H264&Speed=-1.0"
        )
        try:
            response = await self.http.get(api_url)
            if not isinstance(response, ClientResponse):
                return None
            payload = await response.json()
        except _PARSE_ERRORS:
            return None
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            return None
        if data.get("Error") or data.get("ErrorCode") is not None:
            return None
        url = data.get("URL")
        return url if isinstance(url, str) and url else None

    async def mint_sip_device(
        self, place_id: str, access_control_id: str
    ) -> dict[str, Any]:
        """Mint SIP-устройство (login/password/realm) для приёма вызова домофона."""
        api_url = f"/rest/v1/places/{place_id}/accesscontrols/{access_control_id}/sipdevices"
        body = json.dumps({"installationId": self.http.user_agent.uuid})
        response = _require_client_response(await self.http.post(api_url, body))
        payload = await response.json()
        return (payload.get("data") if payload else {}) or {}


__all__ = [
    "CameraHistoryEvent",
    "ElektronnyGorodAPI",
    "ForpostDownloadError",
    "HistoryEvent",
    "HistoryPage",
    "OperatorMessageError",
    "_DEVICE_INSTALLATIONS",
    "_SUBSCRIBER_NOTIFICATIONS",
    "_SUBSCRIBER_PLACES",
    "_release_if_response",
]
