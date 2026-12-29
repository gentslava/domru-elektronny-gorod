"""Isolated synthetic FLV media producer for local D1 verification only."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import hmac
import hashlib
import secrets
import time
from typing import Any
from urllib.parse import urlencode

from aiohttp import ClientSession, web

from .streams import CameraDescriptor


@dataclass(frozen=True)
class IssuedToken:
    """Signed temporary upstream token matching operator expiring FLV URL behavior."""

    camera_id: str
    token: str
    expires_at: float


class SyntheticFlvFixture:
    """Loopback-only HTTP FLV generator with H.264+MP3 and video-only cameras."""

    def __init__(self, *, host: str = "127.0.0.1", port: int = 0, token_ttl: float = 180.0) -> None:
        self._host = host
        self._port = port
        self._token_ttl = token_ttl
        self._secret = secrets.token_bytes(32)
        self._tokens: dict[str, IssuedToken] = {}
        self._issued_order: dict[str, list[str]] = {}
        self._app = web.Application()
        self._app.router.add_get("/flv/{camera_id}", self._handle_flv)
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None
        self.bound_port: int = 0
        self._active_procs: set[asyncio.subprocess.Process] = set()
        self._active_procs_by_camera: dict[str, set[asyncio.subprocess.Process]] = {}
        self.expired_rejections: int = 0
        self.served_requests: int = 0
        self.served_requests_by_camera: dict[str, int] = {}

    @staticmethod
    def descriptors() -> list[CameraDescriptor]:
        """Return the two controlled synthetic camera profiles."""
        return [
            CameraDescriptor(
                camera_id="cam_door_audio",
                name="Подъезд (H.264 + MP3 44.1kHz)",
                has_audio=True,
                provider="fixture",
            ),
            CameraDescriptor(
                camera_id="cam_lift_video_only",
                name="Лифт (H.264 без звука)",
                has_audio=False,
                provider="fixture",
            ),
        ]

    async def async_start(self) -> None:
        """Start loopback synthetic FLV HTTP server."""
        self._runner = web.AppRunner(self._app, access_log=None)
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, self._host, self._port)
        await self._site.start()
        self.bound_port = self._site.port or int(self._runner.addresses[0][1])

    async def async_stop(self) -> None:
        """Stop HTTP server and terminate any active ffmpeg fixture processes."""
        for proc in list(self._active_procs):
            if proc.returncode is None:
                proc.terminate()
        if self._active_procs:
            await asyncio.gather(
                *(p.wait() for p in list(self._active_procs)), return_exceptions=True
            )
            self._active_procs.clear()
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    async def async_issue_source_url(self, camera_id: str) -> str:
        """Mint a fresh expiring signed FLV URL for the given camera."""
        if camera_id not in {"cam_door_audio", "cam_lift_video_only"}:
            raise KeyError(camera_id)
        nonce = secrets.token_hex(8)
        expires_at = time.time() + self._token_ttl
        sig = hmac.new(
            self._secret,
            f"{camera_id}:{nonce}:{expires_at:.3f}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()[:16]
        token = f"{nonce}.{sig}"
        self._tokens[token] = IssuedToken(
            camera_id=camera_id, token=token, expires_at=expires_at
        )
        self._issued_order.setdefault(camera_id, []).append(token)
        query = urlencode({"token": token})
        return f"http://{self._host}:{self.bound_port}/flv/{camera_id}?{query}"

    async def async_verify_expiry_status(
        self, camera_id: str, session: ClientSession
    ) -> dict[str, Any]:
        """Report sanitized token cadence stats and probe whether prior URL returns 410."""
        order = self._issued_order.get(camera_id, [])
        latest = self._tokens.get(order[-1]) if order else None
        prev = self._tokens.get(order[-2]) if len(order) >= 2 else None
        now = time.time()
        prev_expired = prev is not None and prev.expires_at <= now
        prev_status: int | None = None
        if prev_expired and prev is not None and self.bound_port:
            qs = urlencode({"token": prev.token})
            url = f"http://{self._host}:{self.bound_port}/flv/{camera_id}?{qs}"
            async with session.get(url) as resp:
                prev_status = resp.status
        return {
            "camera_id": camera_id,
            "issued_count": len(order),
            "served_requests": self.served_requests_by_camera.get(camera_id, 0),
            "active_streams": len(self._active_procs_by_camera.get(camera_id, ())),
            "token_ttl": self._token_ttl,
            "expired_rejections": self.expired_rejections,
            "latest_expires_in_sec": round(latest.expires_at - now, 2) if latest else None,
            "previous_expired": prev_expired,
            "previous_probe_status": prev_status,
        }

    def drop_open_streams(self, camera_id: str) -> int:
        """Terminate open FLV subprocesses for camera_id (simulates upstream drop)."""
        procs = list(self._active_procs_by_camera.get(camera_id, ()))
        dropped = 0
        for proc in procs:
            if proc.returncode is None:
                proc.terminate()
                dropped += 1
        return dropped

    def expire_camera_tokens(self, camera_id: str) -> int:
        """Force-expire active tokens for a camera to simulate real upstream TTL expiry."""
        count = 0
        past = time.time() - 5.0
        for tok, info in list(self._tokens.items()):
            if info.camera_id == camera_id:
                self._tokens[tok] = IssuedToken(
                    camera_id=info.camera_id, token=info.token, expires_at=past
                )
                count += 1
        return count

    async def _handle_flv(self, request: web.Request) -> web.StreamResponse:
        camera_id = request.match_info["camera_id"]
        token = request.query.get("token", "")
        record = self._tokens.get(token)
        if record is None or record.camera_id != camera_id:
            return web.Response(status=403, text="Invalid fixture token")
        if record.expires_at <= time.time():
            self.expired_rejections += 1
            return web.Response(
                status=410,
                headers={"X-Fixture-Expired": "1"},
                text="Fixture URL expired",
            )
        self.served_requests += 1
        self.served_requests_by_camera[camera_id] = (
            self.served_requests_by_camera.get(camera_id, 0) + 1
        )
        return await self._stream_generated_flv(
            request, camera_id, has_audio=(camera_id == "cam_door_audio")
        )

    async def _stream_generated_flv(
        self, request: web.Request, camera_id: str, *, has_audio: bool
    ) -> web.StreamResponse:
        args = _build_ffmpeg_flv_args(has_audio=has_audio)
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        self._active_procs.add(proc)
        cam_procs = self._active_procs_by_camera.setdefault(camera_id, set())
        cam_procs.add(proc)
        response = web.StreamResponse(
            status=200,
            headers={"Content-Type": "video/x-flv", "Cache-Control": "no-store"},
        )
        await response.prepare(request)
        try:
            assert proc.stdout is not None
            while True:
                chunk = await proc.stdout.read(16384)
                if not chunk:
                    break
                await response.write(chunk)
            await response.write_eof()
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            self._active_procs.discard(proc)
            cam_procs.discard(proc)
            if proc.returncode is None:
                proc.terminate()
                await proc.wait()
        return response


def _build_ffmpeg_flv_args(*, has_audio: bool) -> list[str]:
    args = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-re",
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=640x360:rate=15",
    ]
    if has_audio:
        args.extend(["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100"])
    args.extend(
        [
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-tune",
            "zerolatency",
            "-pix_fmt",
            "yuv420p",
            "-profile:v",
            "baseline",
            "-g",
            "30",
            "-keyint_min",
            "30",
        ]
    )
    if has_audio:
        args.extend(["-c:a", "libmp3lame", "-ac", "1", "-ar", "44100", "-b:a", "64k"])
    else:
        args.append("-an")
    args.extend(["-f", "flv", "pipe:1"])
    return args
