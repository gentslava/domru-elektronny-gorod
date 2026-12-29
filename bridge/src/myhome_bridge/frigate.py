"""Frigate YAML generator for explicitly published bridge cameras."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
import json
import re
from typing import Any

_SAFE_CAMERA_KEY_RE = re.compile(r"^[A-Za-z0-9._-]+$")


@dataclass(frozen=True)
class FrigateCameraEntry:
    """Metadata needed to render one Frigate camera block."""

    camera_id: str
    name: str
    stream_name: str
    rtsp_url: str
    has_audio: bool | None


def _sanitize_yaml_comment(value: str) -> str:
    cleaned = "".join(" " if (ord(ch) < 32 or ord(ch) == 127) else ch for ch in value)
    return " ".join(cleaned.split())


def render_frigate_yaml(entries: Iterable[FrigateCameraEntry]) -> str:
    """Render minimal, valid Frigate configuration snippet for published cameras."""
    lines = ["cameras:"]
    items = list(entries)
    if not items:
        return "cameras: {}\n"
    for item in items:
        if not _SAFE_CAMERA_KEY_RE.fullmatch(item.camera_id):
            raise ValueError("Invalid camera_id for Frigate YAML")
        safe_name = _sanitize_yaml_comment(item.name) or item.camera_id
        key = f"myhome_{item.camera_id}"
        if item.has_audio is True:
            audio_comment = "# audio: AAC transcoded from upstream MP3"
        elif item.has_audio is False:
            audio_comment = "# video-only camera (no upstream audio)"
        else:
            audio_comment = "# audio: auto-detected when stream active"
        lines.extend(
            [
                f"  {key}:  # {safe_name}",
                f"    {audio_comment}",
                "    ffmpeg:",
                "      inputs:",
                f"        - path: {json.dumps(item.rtsp_url)}",
                "          roles:",
                "            - detect",
                "            - record",
            ]
        )
    return "\n".join(lines) + "\n"


def _validated_camera_name(item: FrigateCameraEntry) -> str:
    if not _SAFE_CAMERA_KEY_RE.fullmatch(item.camera_id):
        raise ValueError("Invalid camera_id for integration snippet")
    return _sanitize_yaml_comment(item.name) or item.camera_id


def render_generic_rtsp_entries(entries: Iterable[FrigateCameraEntry]) -> list[dict[str, Any]]:
    """Render generic RTSP camera entries with sanitized display names."""
    result: list[dict[str, Any]] = []
    for item in entries:
        result.append(
            {
                "camera_id": item.camera_id,
                "name": _validated_camera_name(item),
                "stream_name": item.stream_name,
                "rtsp_url": item.rtsp_url,
                "has_audio": item.has_audio,
            }
        )
    return result


def render_scrypted_snippet(entries: Iterable[FrigateCameraEntry]) -> str:
    """Render valid JSON snippet ready for the Scrypted RTSP Camera plugin."""
    payload = {
        "plugin": "@scrypted/rtsp",
        "cameras": [
            {
                "id": f"myhome_{item.camera_id}",
                "name": _validated_camera_name(item),
                "rtspUrl": item.rtsp_url,
                "audio": item.has_audio is not False,
            }
            for item in entries
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
