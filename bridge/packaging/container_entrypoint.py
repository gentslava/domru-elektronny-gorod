"""Resolve container runtime privileges, HA App options, and Supervisor port mappings."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import ExitStack
import ctypes
import json
import os
from pathlib import Path
import platform
import stat
import sys
from typing import Any
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

SUPERVISOR_INFO_URL = "http://supervisor/addons/self/info"
MAX_INFO_BYTES = 1_048_576
BRIDGE_UID = 1000
BRIDGE_GID = 1000
PR_SET_NO_NEW_PRIVS = 38
_VALID_MODES = frozenset({"ha_companion", "standalone"})


def _open_data_file(directory: int, name: str) -> int | None:
    """Open one regular private-data file without following links."""
    try:
        descriptor = os.open(
            name,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
            dir_fd=directory,
        )
    except FileNotFoundError:
        if name == "options.json":
            raise ValueError(
                "The Home Assistant app requires /data/options.json"
            ) from None
        return None
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise ValueError("Unsafe private-data file: " + name)
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def _initialize_app_data() -> None:
    """Repair /data ownership for HA App without touching unrelated files."""
    with ExitStack() as cleanup:
        directory = os.open(
            "/data", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        )
        cleanup.callback(os.close, directory)
        files: dict[str, int] = {}
        for name in ("options.json", "state.json", "bootstrap.secret"):
            descriptor = _open_data_file(directory, name)
            if descriptor is not None:
                cleanup.callback(os.close, descriptor)
                files[name] = descriptor
        os.fchown(directory, BRIDGE_UID, BRIDGE_GID)
        os.fchmod(directory, 0o700)
        os.fchmod(files["options.json"], 0o644)
        for name in ("state.json", "bootstrap.secret"):
            descriptor = files.get(name)
            if descriptor is not None:
                os.fchown(descriptor, BRIDGE_UID, BRIDGE_GID)
                os.fchmod(descriptor, 0o600)


def _prevent_new_privileges() -> None:
    """Set PR_SET_NO_NEW_PRIVS before dropping privileges."""
    libc = ctypes.CDLL(None, use_errno=True)
    prctl = libc.prctl
    prctl.argtypes = [ctypes.c_int, *([ctypes.c_ulong] * 4)]
    prctl.restype = ctypes.c_int
    if prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        raise OSError(
            ctypes.get_errno(), "Cannot restrict Home Assistant app privileges"
        )


def initialize_identity(environment: Mapping[str, str]) -> None:
    """Initialize /data as root in HA App mode, then drop permanently to 1000:1000."""
    if os.geteuid() != 0:
        return
    if environment.get("BRIDGE_HA_APP") != "1" or platform.system() != "Linux":
        raise ValueError(
            "Root startup is supported only by the Linux Home Assistant app"
        )
    _initialize_app_data()
    _prevent_new_privileges()
    os.setgroups([])
    os.setgid(BRIDGE_GID)
    os.setuid(BRIDGE_UID)


class NoRedirect(HTTPRedirectHandler):
    """Reject redirects so Supervisor Bearer credentials cannot be leaked."""

    def redirect_request(
        self, req: Request, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        return None


def _mapped_port(value: object, name: str) -> int | None:
    """Accept disabled mappings (None) or a valid published TCP port."""
    if value is None:
        return None
    if isinstance(value, str) and len(value) <= 5 and value.isascii() and value.isdecimal():
        value = int(value)
    if type(value) is not int or not 1 <= value <= 65535:
        raise ValueError("Invalid " + name + " mapping in the app Network settings")
    return value


def _read_app_options(options_path: Path = Path("/data/options.json")) -> tuple[str, str]:
    """Read validated `(mode, rtsp_public_host)` from HA App options.json."""
    try:
        raw = json.loads(options_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise ValueError("Cannot read /data/options.json") from err
    if not isinstance(raw, dict):
        raise ValueError("/data/options.json must be a JSON object")
    mode = str(raw.get("mode") or "ha_companion").strip().lower()
    if mode not in _VALID_MODES:
        raise ValueError(f"Unsupported app mode: {mode!r}")
    rtsp_host = str(raw.get("rtsp_public_host") or "").strip()
    return mode, rtsp_host


def supervisor_port_mappings(token: str) -> dict[str, object]:
    """Fetch only this app's port mappings from Supervisor (never fails if absent)."""
    request = Request(SUPERVISOR_INFO_URL, headers={"Authorization": "Bearer " + token})
    opener = build_opener(ProxyHandler({}), NoRedirect())
    try:
        with opener.open(request, timeout=5) as response:
            raw = response.read(MAX_INFO_BYTES + 1)
        if len(raw) > MAX_INFO_BYTES:
            raise ValueError("Supervisor self-info response is too large")
        payload = json.loads(raw)
    except (URLError, OSError, ValueError):
        return {}
    if not isinstance(payload, dict) or payload.get("result") != "ok":
        return {}
    data = payload.get("data")
    network = data.get("network") if isinstance(data, dict) else None
    return dict(network) if isinstance(network, dict) else {}


def launch_environment(
    environment: Mapping[str, str],
    *,
    options_path: Path = Path("/data/options.json"),
) -> dict[str, str]:
    """Configure HA App env without Discovery and allowing disabled external ports."""
    result = dict(environment)
    if result.get("BRIDGE_HA_APP") != "1":
        return result
    token = result.pop("SUPERVISOR_TOKEN", "")
    result.pop("HASSIO_TOKEN", None)
    mode, rtsp_public_host = _read_app_options(options_path)
    network = supervisor_port_mappings(token) if token else {}
    rtsp_port = _mapped_port(network.get("8554/tcp"), "8554/tcp")
    http_port = _mapped_port(network.get("8080/tcp"), "8080/tcp")
    result.update(
        BRIDGE_DATA_DIR="/data",
        BRIDGE_RUNTIME_DIR="/tmp/myhome-bridge-runtime",
        BRIDGE_GO2RTC_BINARY="/usr/local/bin/go2rtc",
        BRIDGE_HTTP_BIND="0.0.0.0:8080",
        BRIDGE_INGRESS_ENABLED="true",
        BRIDGE_MODE=mode,
    )
    if mode == "ha_companion":
        if rtsp_port is not None:
            raise ValueError(
                "8554/tcp cannot be exposed in ha_companion mode (unauthenticated); "
                "leave disabled or switch mode to standalone"
            )
        result.update(
            BRIDGE_INGRESS_ONLY="true",
            BRIDGE_GO2RTC_API_LISTEN=":1984",
            BRIDGE_RTSP_LISTEN=":8554",
            BRIDGE_RTSP_PUBLIC_HOST=rtsp_public_host,
            BRIDGE_RTSP_PUBLIC_PORT="",
        )
    else:
        result.update(
            BRIDGE_INGRESS_ONLY="true" if http_port is None else "false",
            BRIDGE_GO2RTC_API_LISTEN="127.0.0.1:1984",
            BRIDGE_RTSP_LISTEN=":8554" if rtsp_port is not None else "127.0.0.1:8554",
            BRIDGE_RTSP_PUBLIC_HOST=rtsp_public_host,
            BRIDGE_RTSP_PUBLIC_PORT=str(rtsp_port) if rtsp_port is not None else "",
        )
    return result


def main() -> int:
    """Drop privileges if HA App, then exec the requested command."""
    try:
        initialize_identity(os.environ)
        environment = launch_environment(os.environ)
    except (OSError, ValueError) as err:
        print("MyHome Bridge startup: " + str(err), file=sys.stderr)
        return 1
    command = sys.argv[1:] or ["myhome-bridge"]
    os.execvpe(command[0], command, environment)


if __name__ == "__main__":
    sys.exit(main())
