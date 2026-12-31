"""Live detection of the companion HA OS App (`domru_elektronny_gorod`).

Supervisor rejects custom integration domains in `config.yaml`'s `discovery:`
list, so HA Core queries Supervisor directly over its Unix socket via
`get_supervisor_client(hass)` (never cached `get_addons_info(hass)`, which
misses freshly installed apps until restart).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.hassio import is_hassio

from .const import LOGGER

COMPANION_APP_SLUG_SUFFIX = "domru_elektronny_gorod"
COMPANION_API_PORT = 1984


@dataclass(frozen=True, slots=True)
class CompanionAppInfo:
    """Resolved internal endpoint for the companion HA OS App."""

    slug: str
    state: str
    host: str
    base_url: str
    rtsp_host: str
    is_running: bool


def _matches_companion_slug(slug: str) -> bool:
    return slug == COMPANION_APP_SLUG_SUFFIX or slug.endswith(
        f"_{COMPANION_APP_SLUG_SUFFIX}"
    )


def _select_candidate_slugs(addons: Iterable[Any]) -> list[str]:
    """Return matching add-on slugs, started instances first."""
    started: list[str] = []
    other: list[str] = []
    for addon in addons:
        slug = getattr(addon, "slug", None)
        if not isinstance(slug, str) or not _matches_companion_slug(slug):
            continue
        state = str(getattr(addon, "state", "")).lower()
        if state == "started":
            started.append(slug)
        else:
            other.append(slug)
    return [*started, *other]


def _is_companion_mode(info: Any) -> bool:
    """Return False when add-on explicitly runs in non-companion mode."""
    options = getattr(info, "options", None)
    if not isinstance(options, dict):
        return True
    mode = options.get("mode")
    if isinstance(mode, str) and mode.strip():
        return mode.strip().lower() == "ha_companion"
    return True


def _build_app_info(slug: str, info: Any) -> CompanionAppInfo:
    """Build sanitized internal endpoint info from `InstalledAddonComplete`."""
    host_network = bool(getattr(info, "host_network", False))
    hostname = getattr(info, "hostname", None)
    raw_host = str(hostname).strip() if hostname else ""
    host = "127.0.0.1" if host_network else (raw_host or slug.replace("_", "-"))
    url_host = f"[{host}]" if ":" in host else host
    state = str(getattr(info, "state", "")).lower()
    return CompanionAppInfo(
        slug=slug,
        state=state,
        host=host,
        base_url=f"http://{url_host}:{COMPANION_API_PORT}",
        rtsp_host=host,
        is_running=state == "started",
    )


async def async_detect_companion_app(
    hass: HomeAssistant,
) -> CompanionAppInfo | None:
    """Return the installed companion HA OS App endpoint, or `None`.

    Safe to call on HA Container / Core (returns `None` immediately when
    `hassio` is not loaded). Never logs `info.options` or credentials.
    """
    if not is_hassio(hass):
        return None
    try:
        from homeassistant.components.hassio import (  # noqa: PLC0415
            SupervisorError,
            get_supervisor_client,
        )
    except ImportError:
        return None

    try:
        client = get_supervisor_client(hass)
        installed = await client.addons.list()
        for slug in _select_candidate_slugs(installed):
            info = await client.addons.addon_info(slug)
            if not _is_companion_mode(info):
                continue
            return _build_app_info(slug, info)
        return None
    except (SupervisorError, HomeAssistantError, OSError, ValueError) as err:
        LOGGER.debug(
            "Companion app detection skipped: %s",
            type(err).__name__,
        )
        return None
