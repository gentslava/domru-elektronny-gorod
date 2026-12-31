"""Multi-place operator camera discovery, per-place membership, and rank dedupe."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import logging
import re
from typing import Any

from aiohttp import ClientError
from myhome_core import (
    CAMERA_SOURCE_RANK,
    ServicePipeBlockError,
    access_control_rows,
    collect_locks_for_place,
    collect_place_cameras,
    extract_hidden_ids,
    is_unauthorized,
)

from ._stream_models import CameraDescriptor
from .account import BridgeOperatorClient

_LOGGER = logging.getLogger(__name__)
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_SOURCES = ("intercom", "neighbor", "place", "public")


def sanitize_id(raw: object) -> str | None:
    """Validate and stringify an operator camera/place/control identifier."""
    if raw is None or isinstance(raw, bool) or not isinstance(raw, (str, int)):
        return None
    text = str(raw).strip()
    if not text or text in {".", ".."}:
        return None
    return text if _SAFE_ID_RE.fullmatch(text) else None


def sanitize_camera_name(raw: object, fallback_id: str) -> str:
    """Strip control characters and normalize whitespace for camera display names."""
    if raw is None or isinstance(raw, bool) or not isinstance(raw, (str, int, float)):
        return f"Camera {fallback_id}"
    cleaned = "".join(" " if (ord(ch) < 32 or ord(ch) == 127) else ch for ch in str(raw))
    collapsed = " ".join(cleaned.split())
    return collapsed or f"Camera {fallback_id}"


@dataclass(frozen=True)
class PlaceInfo:
    """Validated subscriber place metadata."""

    place_id: str
    address: str
    operator_id: str | None = None


@dataclass(frozen=True)
class PlaceCameraMembership:
    """Camera membership within one specific place context."""

    camera_id: str
    place_id: str
    place_address: str
    operator_id: str | None
    source: str
    name: str
    access_control_id: str | None = None
    entrance_id: str | None = None
    neighbor_access_control_id: str | None = None
    archive: bool = False
    hidden: bool = False


@dataclass(frozen=True)
class CatalogLock:
    """Validated intercom door lock linked to place and optional camera."""

    lock_id: str
    place_id: str
    place_address: str
    operator_id: str | None
    access_control_id: str
    entrance_id: str | None
    name: str
    ac_name: str
    openable: bool
    camera_id: str | None = None
    hidden: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serialize lock metadata for HTTP/UI responses."""
        return {
            "lock_id": self.lock_id,
            "place_id": self.place_id,
            "place_address": self.place_address,
            "operator_id": self.operator_id,
            "access_control_id": self.access_control_id,
            "entrance_id": self.entrance_id,
            "name": self.name,
            "ac_name": self.ac_name,
            "openable": self.openable,
            "camera_id": self.camera_id,
        }


@dataclass(frozen=True)
class CatalogCamera:
    """Account-unique camera backed by one or more per-place visible memberships."""

    camera_id: str
    name: str
    source: str
    primary_place_id: str
    memberships: tuple[PlaceCameraMembership, ...]

    def to_descriptor(self) -> CameraDescriptor:
        """Convert to BridgeStreamManager descriptor with unknown audio until opened."""
        return CameraDescriptor(
            camera_id=self.camera_id,
            name=self.name,
            has_audio=None,
            provider="operator",
            audio_mode="auto",
        )


@dataclass(frozen=True)
class CatalogSyncResult:
    """Outcome of one multi-place operator catalog refresh."""

    places: tuple[PlaceInfo, ...]
    cameras: tuple[CatalogCamera, ...]
    removed_camera_ids: tuple[str, ...]
    partial_failure: bool
    failed_places: tuple[str, ...]


class _TrackedPlaceClient:
    """CameraListClient proxy recording per-endpoint transient failures cleanly."""

    def __init__(self, inner: BridgeOperatorClient) -> None:
        self._inner = inner
        self.failed_sources: set[str] = set()
        self.last_screens: Any = None
        self.last_access_controls: list[dict[str, Any]] | None = None

    async def _call(self, source_key: str, coro: Any) -> Any:
        try:
            return await coro
        except Exception as err:
            if isinstance(err, ServicePipeBlockError) or is_unauthorized(err):
                raise
            self.failed_sources.add(source_key)
            raise

    async def query_screens_settings(self, place_id: str) -> Any:
        res = await self._call("screens", self._inner.query_screens_settings(place_id))
        self.last_screens = res
        return res

    async def query_access_controls(self, place_id: str) -> list[dict[str, Any]]:
        res = await self._call("intercom", self._inner.query_access_controls(place_id))
        if not isinstance(res, list):
            self.failed_sources.add("intercom")
        else:
            self.last_access_controls = res
        return res

    async def query_sections(self, place_id: str) -> Any:
        res = await self._call("neighbor", self._inner.query_sections(place_id))
        if res and (not isinstance(res, dict) or not isinstance(res.get("sections"), list)):
            self.failed_sources.add("neighbor")
        return res

    async def query_cameras(self, place_id: str) -> list[dict[str, Any]]:
        res = await self._call("place", self._inner.query_cameras(place_id))
        if not isinstance(res, list):
            self.failed_sources.add("place")
        return res

    async def query_public_cameras(self, place_id: str) -> list[dict[str, Any]]:
        res = await self._call("public", self._inner.query_public_cameras(place_id))
        if not isinstance(res, list):
            self.failed_sources.add("public")
        return res


def _opt_str_id(raw: object) -> str | None:
    if raw is None or isinstance(raw, bool):
        return None
    text = str(raw).strip()
    return text or None


def _rank_of(source: str) -> int:
    return CAMERA_SOURCE_RANK.get(source, len(CAMERA_SOURCE_RANK))


def _clean_text(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    cleaned = "".join(" " if (ord(ch) < 32 or ord(ch) == 127) else ch for ch in raw)
    return " ".join(cleaned.split()) or None


def _extract_place_address(place: Mapping[str, Any], place_id: str) -> str:
    raw_addr = place.get("address")
    if isinstance(raw_addr, Mapping):
        raw_addr = raw_addr.get("visibleAddress")
    for candidate in (raw_addr, place.get("name")):
        if (label := _clean_text(candidate)) is not None:
            return label
    return f"Place {place_id}"


def _membership_from_entry(
    entry: Mapping[str, Any], place: PlaceInfo
) -> PlaceCameraMembership | None:
    cam_id = sanitize_id(entry.get("id"))
    source = str(entry.get("source") or "")
    if cam_id is None or source not in _SOURCES:
        return None
    return PlaceCameraMembership(
        camera_id=cam_id,
        place_id=place.place_id,
        place_address=place.address,
        operator_id=place.operator_id,
        source=source,
        name=sanitize_camera_name(entry.get("name"), cam_id),
        access_control_id=_opt_str_id(entry.get("access_control_id")),
        entrance_id=_opt_str_id(entry.get("entrance_id")),
        neighbor_access_control_id=_opt_str_id(entry.get("neighbor_access_control_id")),
        archive=bool(entry.get("archive") is True),
        hidden=bool(entry.get("hidden")),
    )


def _extract_places(raw_places: object) -> list[PlaceInfo]:
    if not isinstance(raw_places, list):
        return []
    places: list[PlaceInfo] = []
    seen: set[str] = set()
    for row in raw_places:
        place = row.get("place") if isinstance(row, Mapping) else None
        if not isinstance(place, Mapping):
            continue
        pid = sanitize_id(place.get("id"))
        if pid is None or pid in seen:
            continue
        seen.add(pid)
        addr = _extract_place_address(place, pid)
        op_id = _opt_str_id(place.get("operatorId"))
        places.append(PlaceInfo(place_id=pid, address=addr, operator_id=op_id))
    return places


def _dedupe_place_memberships(
    memberships: Iterable[PlaceCameraMembership],
) -> list[PlaceCameraMembership]:
    best: dict[str, PlaceCameraMembership] = {}
    for item in memberships:
        cur = best.get(item.camera_id)
        if cur is None or _rank_of(item.source) < _rank_of(cur.source):
            best[item.camera_id] = item
    return list(best.values())


class OperatorCameraCatalog:
    """In-memory multi-place camera catalog isolated per operator account."""

    def __init__(self) -> None:
        self._account_key: tuple[str | None, str | None] | None = None
        self._places: list[PlaceInfo] = []
        self._memberships: dict[str, dict[str, list[PlaceCameraMembership]]] = {}
        self._locks_by_place: dict[str, list[CatalogLock]] = {}
        self._cameras: dict[str, CatalogCamera] = {}

    def clear(self) -> None:
        """Erase all cached places, memberships, locks, and camera records."""
        self._account_key = None
        self._places.clear()
        self._memberships.clear()
        self._locks_by_place.clear()
        self._cameras.clear()

    def has_camera(self, camera_id: str) -> bool:
        return camera_id in self._cameras

    def list_cameras(self) -> list[CatalogCamera]:
        return list(self._cameras.values())

    def camera_membership(self, camera_id: str) -> PlaceCameraMembership | None:
        """Return primary visible membership for a camera, if known."""
        cam = self._cameras.get(camera_id)
        return cam.memberships[0] if (cam is not None and cam.memberships) else None

    def list_places(self) -> list[PlaceInfo]:
        return list(self._places)

    def list_locks(self, *, place_id: str | None = None) -> list[CatalogLock]:
        """Return visible intercom locks, optionally scoped to one place."""
        if place_id is not None:
            return [lk for lk in self._locks_by_place.get(place_id, ()) if not lk.hidden]
        return [
            lk
            for place in self._places
            for lk in self._locks_by_place.get(place.place_id, ())
            if not lk.hidden
        ]

    def get_lock(self, lock_id: str) -> CatalogLock | None:
        """Lookup a lock across all cached places by stable lock_id."""
        for items in self._locks_by_place.values():
            for lk in items:
                if lk.lock_id == lock_id:
                    return lk
        return None

    def cameras_for_place(self, place_id: str) -> list[PlaceCameraMembership]:
        """Return visible camera memberships scoped strictly to `place_id`."""
        by_src = self._memberships.get(place_id)
        if not by_src:
            return []
        combined = [m for src in _SOURCES for m in by_src.get(src, ())]
        return [m for m in _dedupe_place_memberships(combined) if not m.hidden]

    def _rebuild_cameras(self) -> None:
        by_id_members: dict[str, list[PlaceCameraMembership]] = {}
        by_id_winner: dict[str, PlaceCameraMembership] = {}
        for place in self._places:
            for item in self.cameras_for_place(place.place_id):
                by_id_members.setdefault(item.camera_id, []).append(item)
                cur = by_id_winner.get(item.camera_id)
                if cur is None or _rank_of(item.source) < _rank_of(cur.source):
                    by_id_winner[item.camera_id] = item
        rebuilt: dict[str, CatalogCamera] = {}
        for cid, winner in by_id_winner.items():
            rebuilt[cid] = CatalogCamera(
                camera_id=cid,
                name=winner.name,
                source=winner.source,
                primary_place_id=winner.place_id,
                memberships=tuple(by_id_members[cid]),
            )
        self._cameras = rebuilt

    def _merge_place_entries(
        self,
        place: PlaceInfo,
        entries: list[dict[str, Any]],
        failed_sources: set[str],
        *,
        had_prior: bool,
    ) -> None:
        if "screens" in failed_sources and had_prior:
            return
        grouped: dict[str, list[PlaceCameraMembership]] = {src: [] for src in _SOURCES}
        for raw in entries:
            member = _membership_from_entry(raw, place)
            if member is not None:
                grouped[member.source].append(member)
        bucket = self._memberships.setdefault(place.place_id, {})
        for src in _SOURCES:
            if src not in failed_sources:
                bucket[src] = grouped[src]

    def _partial_fallback(self) -> CatalogSyncResult:
        return CatalogSyncResult(
            places=tuple(self._places),
            cameras=tuple(self._cameras.values()),
            removed_camera_ids=(),
            partial_failure=True,
            failed_places=(),
        )

    def _update_place_locks(
        self,
        place: PlaceInfo,
        raw_ac: list[dict[str, Any]] | None,
        raw_screens: Any,
        failed_sources: set[str],
    ) -> None:
        if raw_ac is None or "intercom" in failed_sources:
            return
        hidden_ent, ok = extract_hidden_ids(raw_screens, "ACCESS_CONTROLS", logger=_LOGGER)
        if not ok and place.place_id in self._locks_by_place:
            hidden_ent = {
                lk.entrance_id
                for lk in self._locks_by_place[place.place_id]
                if lk.hidden and lk.entrance_id is not None
            }
        cam_map = {
            (m.access_control_id, m.entrance_id): m.camera_id
            for m in self._memberships.get(place.place_id, {}).get("intercom", ())
        }
        locks: list[CatalogLock] = []
        for row in collect_locks_for_place(place.place_id, access_control_rows(raw_ac), hidden_ent):
            ac_id = sanitize_id(row.get("access_control_id"))
            if ac_id is None:
                continue
            ent_id = sanitize_id(row.get("entrance_id"))
            lock_id = (
                f"{place.place_id}_{ac_id}_{ent_id}" if ent_id else f"{place.place_id}_{ac_id}"
            )
            ac_name = sanitize_camera_name(row.get("ac_name"), ac_id)
            name = sanitize_camera_name(row.get("name") or ac_name, ent_id or ac_id)
            locks.append(
                CatalogLock(
                    lock_id=lock_id,
                    place_id=place.place_id,
                    place_address=place.address,
                    operator_id=place.operator_id,
                    access_control_id=ac_id,
                    entrance_id=ent_id,
                    name=name,
                    ac_name=ac_name,
                    openable=row.get("openable") is not False,
                    camera_id=cam_map.get((ac_id, ent_id)),
                    hidden=bool(row.get("hidden")),
                )
            )
        self._locks_by_place[place.place_id] = locks

    async def _sync_one_place(self, client: BridgeOperatorClient, place: PlaceInfo) -> bool:
        had_prior = place.place_id in self._memberships
        tracker = _TrackedPlaceClient(client)
        client.http.user_agent.place_id = place.place_id
        entries, screens = await collect_place_cameras(
            tracker, place.place_id, raise_auth=True, logger=_LOGGER
        )
        if screens.failed:
            tracker.failed_sources.add("screens")
        self._merge_place_entries(place, entries, tracker.failed_sources, had_prior=had_prior)
        self._update_place_locks(
            place, tracker.last_access_controls, tracker.last_screens, tracker.failed_sources
        )
        return bool(tracker.failed_sources)

    async def async_refresh(
        self,
        client: BridgeOperatorClient,
        *,
        expected_account_id: str | None,
        expected_subscriber_id: str | None,
    ) -> CatalogSyncResult:
        """Fetch places once and refresh per-place visible cameras sequentially."""
        account_key = (expected_account_id, expected_subscriber_id)
        if self._account_key != account_key:
            self.clear()
            self._account_key = account_key
        prev_ids = set(self._cameras)
        try:
            raw_places = await client.query_places()
        except Exception as err:
            if isinstance(err, ServicePipeBlockError) or is_unauthorized(err):
                raise
            if not isinstance(err, (TimeoutError, OSError, ClientError, ValueError, TypeError)):
                raise
            return self._partial_fallback()
        if not isinstance(raw_places, list):
            return self._partial_fallback()
        places = _extract_places(raw_places)
        active_pids = {p.place_id for p in places}
        for stale_pid in list(self._memberships):
            if stale_pid not in active_pids:
                self._memberships.pop(stale_pid, None)
                self._locks_by_place.pop(stale_pid, None)
        failed_places = [
            place.place_id for place in places if await self._sync_one_place(client, place)
        ]
        self._places = places
        self._rebuild_cameras()
        removed = tuple(sorted(prev_ids - set(self._cameras)))
        return CatalogSyncResult(
            places=tuple(self._places),
            cameras=tuple(self._cameras.values()),
            removed_camera_ids=removed,
            partial_failure=bool(failed_places),
            failed_places=tuple(failed_places),
        )
