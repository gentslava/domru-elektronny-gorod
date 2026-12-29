"""HA-free intercom control, telemetry, snapshot, push, and temporal-code helpers."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlencode
import uuid

from .auth_api import TRANSPORT_ERRORS, release_if_response, require_client_response
from .http import CoreHTTP, OperatorResponseError, error_status

DEVICE_INSTALLATIONS_PATH = (
    "/api/mh-customer-device/mobile/public/v1/customers/device-installations"
)
SUBSCRIBER_NOTIFICATIONS_PATH = "/rest/v1/subscriberNotifications"


def push_device_id(installation_id: str) -> str:
    """Стабильный 16-hex deviceId, производный от installationId (UA.uuid)."""
    return uuid.uuid5(uuid.NAMESPACE_DNS, f"eg-fcm-{installation_id}").hex[:16]


def is_temporal_code_unavailable_error(err: Exception) -> bool:
    """Вернуть True, если оператор явно ответил отсутствием кода (`500`/`6000`)."""
    if isinstance(err, OperatorResponseError) and error_status(err) == 500:
        err_body = err.error_body
        if isinstance(err_body, dict) and str(err_body.get("errorCode", "")) == "6000":
            return True
    return False


def parse_temporal_code_payload(raw: dict[str, Any]) -> dict[str, str | None] | None:
    """Извлечь `{code, type, update_date}` из ответа оператора или `None`."""
    code = raw.get("code")
    if not isinstance(code, str) or not code.strip():
        return None
    panel_type = raw.get("type")
    update_date = raw.get("updateDate")
    return {
        "code": code,
        "type": panel_type if isinstance(panel_type, str) else None,
        "update_date": update_date if isinstance(update_date, str) else None,
    }


async def async_query_temporal_code(
    http: CoreHTTP, access_control_id: str | int
) -> dict[str, Any]:
    """Запросить аварийный код домофона по `access_control_id`."""
    target_id = str(access_control_id)
    query = urlencode({"accessControlIds": target_id})
    response = require_client_response(await http.get(f"/rest/v1/temporal-codes?{query}"))
    payload = await response.json()
    if isinstance(payload, dict):
        payload = payload.get("data")
    if not isinstance(payload, list):
        return {}
    for item in payload:
        if (
            isinstance(item, dict)
            and item.get("accessControlId") is not None
            and not isinstance(item.get("accessControlId"), bool)
            and str(item.get("accessControlId")) == target_id
        ):
            return item
    return {}


def collect_locks_for_place(
    place_id: str,
    access_controls: list[dict[str, Any]],
    hidden_entrance_ids: set[str],
) -> list[dict[str, Any]]:
    """Normalize intercom locks for a place (one per entrance, or per AC)."""
    locks: list[dict[str, Any]] = []
    for ac in access_controls:
        ac_name = ac.get("name")
        entrances = ac.get("entrances") or []
        if entrances:
            for entrance in entrances:
                eid = entrance.get("id")
                locks.append({
                    "place_id": place_id,
                    "access_control_id": ac.get("id"),
                    "entrance_id": eid,
                    "name": entrance.get("name"),
                    "ac_name": ac_name,
                    "openable": entrance.get("allowOpen"),
                    "hidden": str(eid) in hidden_entrance_ids,
                })
        else:
            locks.append({
                "place_id": place_id,
                "access_control_id": ac.get("id"),
                "entrance_id": None,
                "name": ac_name,
                "ac_name": ac_name,
                "openable": ac.get("allowOpen"),
                "hidden": False,
            })
    return locks


class CoreIntercomMixin:
    """Shared lock, snapshot, balance, DND, push, and temporal-code REST methods."""

    http: CoreHTTP

    async def open_lock(
        self, place_id: str, access_control_id: str, entrance_id: str | None
    ) -> None:
        """Send `accessControlOpen` action to the intercom door."""
        if entrance_id is None:
            api_url = f"/rest/v1/places/{place_id}/accesscontrols/{access_control_id}/actions"
        else:
            api_url = (
                f"/rest/v1/places/{place_id}/accesscontrols/{access_control_id}"
                f"/entrances/{entrance_id}/actions"
            )
        release_if_response(
            await self.http.post(api_url, json.dumps({"name": "accessControlOpen"}))
        )

    async def query_camera_snapshot(
        self, camera_id: str, width: int | None, height: int | None
    ) -> bytes:
        """Fetch raw JPEG snapshot bytes for a forpost camera."""
        api_url = f"/rest/v1/forpost/cameras/{camera_id}/snapshots?width={width}&height={height}"
        result = await self.http.get(api_url, binary=True)
        if isinstance(result, (bytes, bytearray)):
            return bytes(result)
        raise TypeError(f"Unexpected response type: {type(result)!r}")

    async def query_intercom_snapshot(
        self,
        place_id: str,
        access_control_id: str,
        entrance_id: str | None = None,
        *,
        width: int = 320,
        height: int = 180,
    ) -> bytes:
        """Fetch intercom door snapshot (`A-48` fallback endpoint)."""
        params: dict[str, str | int] = {"width": width, "height": height}
        if entrance_id is not None:
            params["entranceId"] = entrance_id
        api_url = (
            f"/rest/v1/places/{place_id}/accesscontrols/{access_control_id}"
            f"/snapshots?{urlencode(params)}"
        )
        result = await self.http.get(api_url, binary=True)
        if isinstance(result, (bytes, bytearray)):
            return bytes(result)
        raise TypeError(f"Unexpected response type: {type(result)!r}")

    async def query_balance(self, place_id: str) -> dict[str, Any]:
        """Query balance/finance info for a place."""
        api_url = f"/api/mh-payment/mobile/v1/finance?placeId={place_id}"
        response = require_client_response(await self.http.get(api_url))
        finance = await response.json()
        return (finance.get("data") or {}) if isinstance(finance, dict) else {}

    async def query_dnd_settings(self, place_id: str) -> list[dict[str, Any]]:
        """Get Do Not Disturb settings list for a place."""
        api_url = (
            f"/api/mh-customer/mobile/v1/customers/places/{place_id}/settings/do_not_disturb"
        )
        response = require_client_response(await self.http.get(api_url))
        data = await response.json()
        return (data or {}).get("do_not_disturb") or []

    async def post_dnd_settings(self, place_id: str, items: list[dict[str, Any]]) -> bool:
        """Update Do Not Disturb settings list for a place."""
        api_url = (
            f"/api/mh-customer/mobile/v1/customers/places/{place_id}/settings/do_not_disturb"
        )
        try:
            response = await self.http.post(api_url, json.dumps(items))
            ok = hasattr(response, "ok") and bool(response.ok)
            release_if_response(response)
            return ok
        except TRANSPORT_ERRORS:
            return False

    async def query_temporal_code(self, access_control_id: str | int) -> dict[str, Any]:
        """Fetch raw emergency keypad code entry for an access control."""
        return await async_query_temporal_code(self.http, access_control_id)

    def _push_body(
        self, fcm_token: str | None = None, *, include_device_type: bool = True
    ) -> dict[str, Any]:
        ua = self.http.user_agent
        body: dict[str, Any] = {
            "appVersionCode": int(ua.app_version["code"]),
            "installationId": ua.uuid,
            "appId": ua.app.app_id,
            "appVersion": ua.app_version["name"],
            "platform": "google",
            "isDevelop": False,
            "deviceManufacturer": ua.phone_manufacturer,
            "deviceModelName": ua.phone_model,
            "osVersion": ua.android_ver,
            "deviceId": push_device_id(ua.uuid),
        }
        if include_device_type:
            body["deviceType"] = "MOBILE_APPLICATION"
        if fcm_token is not None:
            body["pushToken"] = fcm_token
        return body

    async def register_push_device(self, fcm_token: str) -> bool:
        """Register FCM push token with the operator."""
        try:
            device_body = json.dumps(self._push_body(fcm_token, include_device_type=False))
            subscriber_body = json.dumps(self._push_body(fcm_token))
            release_if_response(await self.http.post(DEVICE_INSTALLATIONS_PATH, device_body))
            release_if_response(
                await self.http.post(SUBSCRIBER_NOTIFICATIONS_PATH, subscriber_body)
            )
            return True
        except TRANSPORT_ERRORS:
            return False

    async def unregister_push_device(self) -> bool:
        """Unregister this device from operator push notifications."""
        try:
            release_if_response(
                await self.http.delete(SUBSCRIBER_NOTIFICATIONS_PATH, json.dumps(self._push_body()))
            )
            return True
        except TRANSPORT_ERRORS:
            return False
