"""Pure camera normalization, visibility extraction, ranking, and place assembly."""

from __future__ import annotations

from collections.abc import Awaitable, Iterable, Iterator, Mapping
import logging
from typing import Any, NamedTuple, Protocol

from .helpers import dedupe_by_id
from .http import ServicePipeBlockError, is_unauthorized

_DEFAULT_LOGGER = logging.getLogger(__name__)

CAMERA_SOURCE_RANK = {"intercom": 0, "place": 1, "public": 2, "neighbor": 3}
NEIGHBOR_SECTION_TYPE = "ACCESS_CONTROL_CAMERA"
NEIGHBOR_ITEM_TYPE = "NEIGHBORING_ENTRANCE"
NEIGHBOR_SCREEN_TYPE = "NEIGHBOR_CAMERAS"


class PlaceScreens(NamedTuple):
    """Hidden entity IDs extracted from `/settings/screens` for a place."""

    hidden_cameras: set[str]
    hidden_entrances: set[str]
    hidden_neighbors: set[str]
    failed: bool


class CameraListClient(Protocol):
    """Minimal protocol required to fetch per-place camera inputs."""

    async def query_screens_settings(self, place_id: str) -> Any: ...
    async def query_access_controls(self, place_id: str) -> list[dict[str, Any]]: ...
    async def query_sections(self, place_id: str) -> Any: ...
    async def query_cameras(self, place_id: str) -> list[dict[str, Any]]: ...
    async def query_public_cameras(self, place_id: str) -> list[dict[str, Any]]: ...


def dict_rows(raw: object) -> list[dict[str, Any]]:
    """Return object rows of an operator list; anything else counts as empty."""
    if not isinstance(raw, list):
        return []
    return [row for row in raw if isinstance(row, dict)]


def row_name(row: Mapping[str, Any]) -> str | None:
    """Return the display name of an operator row as text, or None."""
    name = row.get("name")
    if isinstance(name, str):
        return name
    if isinstance(name, int | float) and not isinstance(name, bool):
        return str(name)
    return None


def access_control_rows(raw: object) -> list[dict[str, Any]]:
    """Normalize access controls once for both camera and lock collectors."""
    access_controls: list[dict[str, Any]] = []
    for ac in dict_rows(raw):
        raw_entrances = ac.get("entrances")
        entrances = dict_rows(raw_entrances)
        if raw_entrances and not entrances:
            continue
        access_controls.append(
            {
                **ac,
                "name": row_name(ac),
                "entrances": [{**e, "name": row_name(e)} for e in entrances],
            }
        )
    return access_controls


def neighbor_camera_id(row: Mapping[str, Any]) -> str | None:
    """Return neighbor camera id as text, or None if unavailable."""
    camera_id = row.get("externalCameraId")
    if isinstance(camera_id, bool) or not isinstance(camera_id, str | int):
        return None
    return str(camera_id) or None


def neighbor_video_allowed(row: Mapping[str, Any]) -> bool:
    """Whether the app would play neighbor video (allowVideo & serviceActivated)."""
    return row.get("allowVideo") is True and row.get("serviceActivated") is True


def neighbor_rows(sections: object) -> Iterator[dict[str, Any]]:
    """Yield object rows of every ACCESS_CONTROL_CAMERA section."""
    for section in dict_rows(sections):
        if section.get("type") == NEIGHBOR_SECTION_TYPE:
            yield from dict_rows(section.get("entities"))


def collect_intercom_cameras(
    place_id: str,
    access_controls: list[dict[str, Any]],
    hidden_entrance_ids: set[str],
) -> list[dict[str, Any]]:
    """Build intercom camera entries grouped by entrance (or AC without entrances)."""
    cameras: list[dict[str, Any]] = []
    for ac in access_controls:
        ac_id = ac.get("id")
        entrances = ac.get("entrances") or []
        if entrances:
            for entrance in entrances:
                eid = entrance.get("externalCameraId")
                if not eid:
                    continue
                entrance_id = entrance.get("id")
                cameras.append(
                    {
                        "id": eid,
                        "name": entrance.get("name"),
                        "place_id": place_id,
                        "access_control_id": ac_id,
                        "entrance_id": entrance_id,
                        "source": "intercom",
                        "hidden": str(entrance_id) in hidden_entrance_ids,
                    }
                )
        elif cid := ac.get("externalCameraId"):
            cameras.append(
                {
                    "id": cid,
                    "name": ac.get("name"),
                    "place_id": place_id,
                    "access_control_id": ac_id,
                    "entrance_id": None,
                    "source": "intercom",
                    "hidden": False,
                }
            )
    return cameras


def collect_neighbor_cameras(
    place_id: str,
    sections: list[Any],
    hidden_access_control_ids: set[str],
) -> list[dict[str, Any]]:
    """Build neighbor entrance cameras from `screen-sections`."""
    cameras: list[dict[str, Any]] = []
    for row in neighbor_rows(sections):
        camera_id = neighbor_camera_id(row)
        if camera_id is None or not neighbor_video_allowed(row):
            continue
        ac_id = row.get("accessControlId")
        cameras.append(
            {
                "id": camera_id,
                "name": row_name(row),
                "place_id": place_id,
                "neighbor_access_control_id": ac_id,
                "source": "neighbor",
                "archive": row.get("videoDownloadAvailable") is True,
                "hidden": ac_id is not None and str(ac_id) in hidden_access_control_ids,
            }
        )
    return cameras


def append_camera_entries(
    cameras: list[dict[str, Any]],
    place_id: str,
    raw_cameras: object,
    *,
    source: str,
    hidden_ids: set[str] | None = None,
) -> None:
    """Normalize place or public camera records and skip malformed rows."""
    for cam in dict_rows(raw_cameras):
        cid = cam.get("externalCameraId") or cam.get("id")
        cameras.append(
            {
                "id": cid,
                "name": row_name(cam),
                "place_id": place_id,
                "source": source,
                "hidden": bool(hidden_ids is not None and str(cid) in hidden_ids),
            }
        )


def camera_rank(camera: Mapping[str, Any]) -> int:
    """Rank camera source for deduplication; unknown sources go last."""
    return CAMERA_SOURCE_RANK.get(str(camera.get("source")), len(CAMERA_SOURCE_RANK))


def dedupe_cameras(cameras: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate cameras globally by id respecting CAMERA_SOURCE_RANK."""
    return dedupe_by_id(cameras, rank=camera_rank)


async def sections_of(answer: Awaitable[Any]) -> Any:
    """Unwrap `screen-sections` envelope `{"sections": [...]}`."""
    body = await answer
    if not body:
        return []
    if not isinstance(body, dict):
        raise TypeError(f"screen-sections answer is {type(body).__name__}")
    return body.get("sections")


async def operator_list(coro: Awaitable[object]) -> list[Any]:
    """Await an operator list answer; anything other than list raises TypeError."""
    rows = await coro
    if not isinstance(rows, list):
        raise TypeError(f"operator list answer is {type(rows).__name__}")
    return rows


def extract_screens_list(screens: Any, drift: set[str]) -> tuple[list[Any], bool]:
    """Extract raw `/settings/screens` sections or report top-level schema drift."""
    if not isinstance(screens, dict):
        drift.add(f"корень {type(screens).__name__}")
        return [], False
    if not screens:
        return [], True
    if "screens" not in screens:
        drift.add("нет ключа screens")
        return [], False
    raw_screens = screens["screens"]
    if not isinstance(raw_screens, list):
        if not isinstance(raw_screens, (dict, str)) and raw_screens is not None:
            iter(raw_screens)
        drift.add("поле screens не список")
        return [], False
    return raw_screens, False


def extract_screen_item_id(item: Any, drift: set[str]) -> str | None:
    """Validate and stringify one hidden-item ID from a `/settings/screens` entry."""
    if not isinstance(item, dict):
        drift.add("скрытый элемент не словарь")
        return None
    iid = item.get("id")
    if iid is None:
        drift.add("элемент без id")
        return None
    if isinstance(iid, bool) or not isinstance(iid, (int, str)) or iid == "":
        drift.add("элемент с некорректным id")
        return None
    return str(iid)


def report_screens_drift(
    what: str, drift: set[str], *, logger: logging.Logger | None = None
) -> None:
    """Log `/settings/screens` schema drift at debug level without body contents."""
    if not drift:
        return
    LOGGER = logger or _DEFAULT_LOGGER
    LOGGER.debug(
        "Настройки видимости (%s): непонятная форма (%s) — учли, что смогли",
        what,
        ", ".join(sorted(drift)),
    )


def _collect_typed_hidden_items(
    screen: Any, item_type: str, drift: set[str], result: set[str]
) -> None:
    if not isinstance(screen, dict):
        return
    hidden = screen.get("hidden")
    if not isinstance(hidden, list):
        if "hidden" in screen and screen.get("type") == NEIGHBOR_SCREEN_TYPE:
            drift.add("hidden не список")
        return
    for item in hidden:
        if not isinstance(item, dict) or item.get("type") != item_type:
            continue
        if (item_id := extract_screen_item_id(item, drift)) is not None:
            result.add(item_id)


def _collect_screen_hidden_items(
    screen: Any, screen_type: str, drift: set[str], result: set[str]
) -> None:
    if not isinstance(screen, dict):
        drift.add("запись раздела не словарь")
        return
    stype = screen.get("type")
    if not isinstance(stype, str) or not stype:
        drift.add("раздел без type")
        return
    if stype != screen_type:
        return
    if "hidden" in screen and not isinstance(screen["hidden"], list):
        drift.add("hidden не список")
        return
    for item in screen.get("hidden") or []:
        if isinstance(item, dict) and item.get("type") == NEIGHBOR_ITEM_TYPE:
            continue
        if (item_id := extract_screen_item_id(item, drift)) is not None:
            result.add(item_id)


def extract_hidden_items_of_type(
    screens: Any, item_type: str, *, logger: logging.Logger | None = None
) -> tuple[set[str], bool]:
    """Hidden item IDs of `item_type` in any `/settings/screens` section, and validity."""
    result: set[str] = set()
    drift: set[str] = set()
    raw_screens, _ = extract_screens_list(screens, set())
    for screen in raw_screens:
        _collect_typed_hidden_items(screen, item_type, drift, result)
    report_screens_drift(item_type, drift, logger=logger)
    return result, not drift


def extract_hidden_ids(
    screens: Any, screen_type: str, *, logger: logging.Logger | None = None
) -> tuple[set[str], bool]:
    """Extract hidden IDs for `screen_type` and whether snapshot was valid."""
    result: set[str] = set()
    drift: set[str] = set()
    raw_screens, empty_snapshot = extract_screens_list(screens, drift)
    if empty_snapshot:
        return result, True
    for screen in raw_screens:
        _collect_screen_hidden_items(screen, screen_type, drift, result)
    report_screens_drift(screen_type, drift, logger=logger)
    return result, not drift


def parse_place_screens(
    screens: Any, *, logger: logging.Logger | None = None
) -> PlaceScreens:
    """Parse `/settings/screens` once for cameras, entrances, and neighbors."""
    cameras, cameras_ok = extract_hidden_ids(screens, "PUBLIC_CAMERAS", logger=logger)
    entrances, entrances_ok = extract_hidden_ids(screens, "ACCESS_CONTROLS", logger=logger)
    neighbors, neighbors_ok = extract_hidden_items_of_type(
        screens, NEIGHBOR_ITEM_TYPE, logger=logger
    )
    usable = cameras_ok and entrances_ok and neighbors_ok
    return PlaceScreens(cameras, entrances, neighbors, failed=not usable)


async def _step(coro: Awaitable[Any], default: Any, *, raise_auth: bool) -> Any:
    try:
        return await coro
    except Exception as ex:  # noqa: BLE001
        if raise_auth and (isinstance(ex, ServicePipeBlockError) or is_unauthorized(ex)):
            raise
        return default


async def collect_place_cameras(
    client: CameraListClient,
    place_id: str,
    *,
    raise_auth: bool = False,
    logger: logging.Logger | None = None,
) -> tuple[list[dict[str, Any]], PlaceScreens]:
    """Fetch screens once and collect normalized camera entries for one place_id."""
    try:
        screens = parse_place_screens(
            await client.query_screens_settings(place_id), logger=logger
        )
    except Exception as ex:  # noqa: BLE001
        if raise_auth and (isinstance(ex, ServicePipeBlockError) or is_unauthorized(ex)):
            raise
        screens = PlaceScreens(set(), set(), set(), failed=True)

    ac_raw = await _step(
        operator_list(client.query_access_controls(place_id)), [], raise_auth=raise_auth
    )
    cameras = collect_intercom_cameras(
        place_id, access_control_rows(ac_raw), screens.hidden_entrances
    )
    sections = await _step(
        operator_list(sections_of(client.query_sections(place_id))),
        None,
        raise_auth=raise_auth,
    )
    if sections is not None:
        cameras.extend(
            collect_neighbor_cameras(place_id, sections, screens.hidden_neighbors)
        )
    place_cams = await _step(
        operator_list(client.query_cameras(place_id)), [], raise_auth=raise_auth
    )
    append_camera_entries(cameras, place_id, place_cams, source="place")
    public_cams = await _step(
        operator_list(client.query_public_cameras(place_id)), [], raise_auth=raise_auth
    )
    append_camera_entries(
        cameras, place_id, public_cams, source="public", hidden_ids=screens.hidden_cameras
    )
    return cameras, screens


async def collect_cameras_for_places(
    client: CameraListClient,
    place_ids: Iterable[str],
    *,
    raise_auth: bool = False,
    logger: logging.Logger | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], set[str]]:
    """Collect per-place entries (for D2.3) plus globally ranked deduplicated cameras."""
    all_entries: list[dict[str, Any]] = []
    failed_screens: set[str] = set()
    for pid in place_ids:
        place_str = str(pid)
        entries, screens = await collect_place_cameras(
            client, place_str, raise_auth=raise_auth, logger=logger
        )
        all_entries.extend(entries)
        if screens.failed:
            failed_screens.add(place_str)
    return all_entries, dedupe_cameras(all_entries), failed_screens
