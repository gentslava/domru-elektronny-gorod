"""Core camera listing, visibility, and strict stream URL REST methods."""

from __future__ import annotations

from typing import Any

from .auth_api import require_client_response
from .http import CoreHTTP


class CoreCameraMixin:
    """Shared camera discovery and stream URL REST methods over CoreHTTP."""

    http: CoreHTTP

    async def query_access_controls(self, place_id: str) -> list[dict[str, Any]]:
        """Query the list of access controls for a place."""
        api_url = f"/rest/v1/places/{place_id}/accesscontrols"
        response = require_client_response(await self.http.get(api_url))
        access_controls = await response.json()
        return access_controls.get("data") if access_controls else []

    async def query_cameras(self, place_id: str) -> list[dict[str, Any]]:
        """Query the list of private/place cameras for a place."""
        api_url = f"/rest/v1/places/{place_id}/cameras"
        response = require_client_response(await self.http.get(api_url))
        cameras = await response.json()
        return cameras.get("data") if cameras else []

    async def query_public_cameras(self, place_id: str) -> list[dict[str, Any]]:
        """Query the list of public cameras for a place."""
        api_url = f"/rest/v2/places/{place_id}/public/cameras"
        response = require_client_response(await self.http.get(api_url))
        cameras = await response.json()
        return cameras.get("data") if cameras else []

    async def query_sections(self, place_id: str) -> Any:
        """Query the screen sections of a place (neighbor entrance cameras)."""
        api_url = f"/rest/v1/places/{place_id}/screen-sections"
        response = require_client_response(await self.http.get(api_url))
        return await response.json()

    async def query_screens_settings(self, place_id: str) -> Any:
        """Query user visibility settings (`/settings/screens`) for a place."""
        api_url = (
            f"/api/mh-customer/mobile/v1/customers/places/{place_id}/settings/screens"
        )
        response = require_client_response(await self.http.get(api_url))
        return await response.json()

    async def fetch_camera_stream(self, camera_id: str) -> str | None:
        """Return stream URL or None, propagating 401/WAF/transport errors."""
        api_url = f"/rest/v1/forpost/cameras/{camera_id}/video?LightStream=0&Format=H264"
        response = require_client_response(await self.http.get(api_url))
        camera_stream = await response.json()
        data = camera_stream.get("data") if isinstance(camera_stream, dict) else None
        if not isinstance(data, dict):
            return None
        url = data.get("URL")
        return url if isinstance(url, str) and url else None
