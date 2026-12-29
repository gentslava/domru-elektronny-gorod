"""Managed go2rtc child process supervisor with 0600 config and sanitized logs."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable, Iterable
import json
import logging
from pathlib import Path
import re
import secrets
import time
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout

from .go2rtc_client import go2rtc_auth_headers
from .storage import write_secret_file_atomic

_LOGGER = logging.getLogger(__name__)

_FFMPEG_SRC_RE = re.compile(r"ffmpeg:[^\s\"'<>]+", re.IGNORECASE)
_URL_RE = re.compile(r"\b(?:https?|rtsps?|rtmps?|tcp|udp)://[^\s\"'<>]+", re.IGNORECASE)
_AUTH_HEADER_RE = re.compile(
    r"\b(?:Basic|Bearer)\s+[A-Za-z0-9._~+/=-]+", re.IGNORECASE
)
_KV_SECRET_RE = re.compile(
    r"((?:token|password|passwd|secret|auth|key|signature)\s*[=:]\s*)[^\s&\"',;]+",
    re.IGNORECASE,
)

_MAX_SANITIZED_LOG_LINES = 80
_READY_TIMEOUT_SEC = 10.0
_STOP_TIMEOUT_SEC = 5.0
_RESTART_DELAYS = (1.0, 2.0, 4.0)
_RESTART_WINDOW_SEC = 60.0


def sanitize_media_log_line(line: str, *, extra_secrets: Iterable[str] = ()) -> str:
    """Strip upstream URLs, ffmpeg sources, auth headers, and known secrets."""
    cleaned = _FFMPEG_SRC_RE.sub("[redacted-source]", line)
    cleaned = _URL_RE.sub("[redacted-url]", cleaned)
    cleaned = _AUTH_HEADER_RE.sub("[redacted-auth]", cleaned)
    cleaned = _KV_SECRET_RE.sub(r"\1***", cleaned)
    for secret in extra_secrets:
        if secret and secret in cleaned:
            cleaned = cleaned.replace(secret, "***")
    return cleaned.strip()


def render_go2rtc_config(
    *,
    api_port: int,
    api_username: str,
    api_password: str,
    rtsp_listen: str,
    rtsp_username: str,
    rtsp_password: str,
    companion_mode: bool = False,
    api_listen: str | None = None,
) -> str:
    """Render block YAML so go2rtc can locate and update runtime entries cleanly."""
    if companion_mode:
        config_obj: dict[str, Any] = {
            "api": {"listen": api_listen or f":{api_port}"},
            "exec": {"allow_paths": ["ffmpeg"]},
            "rtsp": {"listen": rtsp_listen},
            "webrtc": {"listen": ""},
            "log": {"level": "error"},
            "streams": {},
        }
    else:
        config_obj = {
            "api": {
                "listen": api_listen or f"127.0.0.1:{api_port}",
                "username": api_username,
                "password": api_password,
            },
            "rtsp": {
                "listen": rtsp_listen,
                "username": rtsp_username,
                "password": rtsp_password,
            },
            "log": {"level": "error"},
            "streams": {},
        }
    lines: list[str] = []
    for section, values in config_obj.items():
        lines.append(f"{section}:")
        if not values:
            continue
        for key, value in values.items():
            if isinstance(value, list):
                lines.append(f"  {key}:")
                for item in value:
                    lines.append(f"    - {json.dumps(item, ensure_ascii=False)}")
            else:
                lines.append(f"  {key}: {json.dumps(value, ensure_ascii=False)}")
    return "\n".join(lines) + "\n"


class Go2RtcSupervisor:
    """Own bundled go2rtc lifecycle, ephemeral config, bounded recovery, and sanitized pipes."""

    def __init__(
        self,
        *,
        binary: str,
        runtime_dir: Path,
        api_port: int,
        rtsp_listen: str,
        rtsp_username: str,
        rtsp_password: str,
        on_restart: Callable[[], Awaitable[None]] | None = None,
        companion_mode: bool = False,
        api_listen: str | None = None,
    ) -> None:
        self._binary = binary
        self._runtime_dir = runtime_dir
        self._config_path = runtime_dir / "go2rtc.yaml"
        self.companion_mode = companion_mode
        self._api_listen = api_listen
        self.api_port = api_port
        self.api_base_url = f"http://127.0.0.1:{api_port}"
        self.api_username = "" if companion_mode else f"mhb_api_{secrets.token_hex(4)}"
        self.api_password = "" if companion_mode else secrets.token_urlsafe(24)
        self._rtsp_listen = rtsp_listen
        self._rtsp_username = rtsp_username
        self._rtsp_password = rtsp_password
        self._on_restart = on_restart
        self._process: asyncio.subprocess.Process | None = None
        self._pipe_tasks: list[asyncio.Task[None]] = []
        self._watch_task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self._restart_times: deque[float] = deque()
        self._sanitized_logs: deque[str] = deque(maxlen=_MAX_SANITIZED_LOG_LINES)
        self._started = False
        self._status = "stopped"
        self.go2rtc_version: str | None = None

    @property
    def is_running(self) -> bool:
        return self._process is not None and self._process.returncode is None

    @property
    def status(self) -> str:
        return self._status

    def recent_sanitized_logs(self) -> list[str]:
        return list(self._sanitized_logs)

    async def async_start(self, session: ClientSession) -> None:
        """Start go2rtc child and crash watcher."""
        async with self._lock:
            if self._started:
                return
            self._status = "starting"
            try:
                await self._start_child(session)
            except BaseException:
                await self._stop_child()
                self._status = "failed"
                raise
            self._restart_times.clear()
            self._started = True
            self._status = "running"
            self._watch_task = asyncio.create_task(self._watch_child(session))

    async def async_stop(self) -> None:
        """Stop watcher and go2rtc child cleanly."""
        async with self._lock:
            self._started = False
            watch = self._watch_task
            self._watch_task = None
            if watch is not None:
                watch.cancel()
                await asyncio.gather(watch, return_exceptions=True)
            await self._stop_child()
            self._status = "stopped"

    async def async_restart_with_credentials(
        self,
        session: ClientSession,
        *,
        rtsp_username: str,
        rtsp_password: str,
    ) -> None:
        """Restart go2rtc cleanly with rotated RTSP credentials."""
        async with self._lock:
            self._rtsp_username = rtsp_username
            self._rtsp_password = rtsp_password
            watch = self._watch_task
            self._watch_task = None
            if watch is not None:
                watch.cancel()
                await asyncio.gather(watch, return_exceptions=True)
            await self._stop_child()
            self._status = "starting"
            try:
                await self._start_child(session)
            except BaseException:
                await self._stop_child()
                self._started = False
                self._status = "failed"
                raise
            self._started = True
            self._status = "running"
            self._watch_task = asyncio.create_task(self._watch_child(session))
        if self._on_restart is not None:
            await self._on_restart()

    async def _start_child(self, session: ClientSession) -> None:
        rendered = render_go2rtc_config(
            api_port=self.api_port,
            api_username=self.api_username,
            api_password=self.api_password,
            rtsp_listen=self._rtsp_listen,
            rtsp_username=self._rtsp_username,
            rtsp_password=self._rtsp_password,
            companion_mode=self.companion_mode,
            api_listen=self._api_listen,
        )
        await asyncio.to_thread(write_secret_file_atomic, self._config_path, rendered)
        self._process = await asyncio.create_subprocess_exec(
            self._binary,
            "-config",
            str(self._config_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self._pipe_tasks = [
            asyncio.create_task(self._drain_pipe(self._process.stdout, "stdout")),
            asyncio.create_task(self._drain_pipe(self._process.stderr, "stderr")),
        ]
        await self._wait_ready(session)

    async def _wait_ready(self, session: ClientSession) -> None:
        headers = (
            {}
            if self.companion_mode
            else go2rtc_auth_headers(self.api_username, self.api_password)
        )
        deadline = time.monotonic() + _READY_TIMEOUT_SEC
        url = f"{self.api_base_url}/api"
        while time.monotonic() < deadline:
            if not self.is_running:
                raise RuntimeError("Bundled go2rtc exited before becoming ready")
            try:
                async with session.get(
                    url, headers=headers, timeout=ClientTimeout(total=1.0)
                ) as response:
                    if response.status == 200:
                        try:
                            info = await response.json(content_type=None)
                            ver = info.get("version") if isinstance(info, dict) else None
                            if isinstance(ver, str) and ver.strip():
                                self.go2rtc_version = ver.strip()
                        except (ValueError, ClientError):
                            pass
                        return
            except (ClientError, asyncio.TimeoutError):
                pass
            await asyncio.sleep(0.1)
        raise TimeoutError("Bundled go2rtc API did not become ready in time")

    async def _stop_child(self) -> None:
        proc = self._process
        self._process = None
        if proc is not None and proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=_STOP_TIMEOUT_SEC)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
        tasks = list(self._pipe_tasks)
        self._pipe_tasks.clear()
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        try:
            self._config_path.unlink(missing_ok=True)
        except OSError:
            pass

    async def _drain_pipe(
        self, stream: asyncio.StreamReader | None, source: str
    ) -> None:
        if stream is None:
            return
        extra = () if self.companion_mode else (self.api_password, self._rtsp_password)
        while True:
            raw = await stream.readline()
            if not raw:
                return
            line = sanitize_media_log_line(
                raw.decode("utf-8", errors="replace"),
                extra_secrets=extra,
            )
            if line:
                self._sanitized_logs.append(f"{source}: {line}")
                _LOGGER.debug("go2rtc %s: %s", source, line)

    async def _watch_child(self, session: ClientSession) -> None:
        while self._started:
            proc = self._process
            if proc is None:
                return
            code = await proc.wait()
            if not self._started:
                return
            _LOGGER.warning("Bundled go2rtc exited unexpectedly with code %s", code)
            if not await self._attempt_bounded_restart(session):
                self._status = "degraded"
                self._started = False
                return
            if self._on_restart is not None:
                try:
                    await self._on_restart()
                except Exception as err:  # noqa: BLE001
                    _LOGGER.warning("go2rtc on_restart hook failed (%s)", type(err).__name__)

    async def _attempt_bounded_restart(self, session: ClientSession) -> bool:
        now = time.monotonic()
        while self._restart_times and now - self._restart_times[0] > _RESTART_WINDOW_SEC:
            self._restart_times.popleft()
        if len(self._restart_times) >= len(_RESTART_DELAYS):
            return False
        delay = _RESTART_DELAYS[len(self._restart_times)]
        self._restart_times.append(now)
        self._status = "restarting"
        await asyncio.sleep(delay)
        async with self._lock:
            if not self._started:
                return False
            await self._stop_child()
            try:
                await self._start_child(session)
            except (OSError, RuntimeError, TimeoutError):
                await self._stop_child()
                return False
            self._status = "running"
            return True
