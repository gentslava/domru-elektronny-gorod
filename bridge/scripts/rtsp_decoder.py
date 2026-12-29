"""Reusable async single-client RTSP decoder and media quality evaluators."""

from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path
import re
import struct
import tempfile
import time
from typing import Any

_ERROR_LINE_RE = re.compile(
    r"(?:\[(?:http|rtsp|rtmp|flv|tcp|h264|aac|mp3|mov)[^\]]*\].*"
    r"(?:error|fail|refused|reset|invalid|corrupt|403|410|timeout))"
    r"|(?:^error\b)|(?:server returned 4\d\d)|(?:connection refused)|(?:invalid data found)",
    re.IGNORECASE,
)


async def run_command(cmd: list[str], *, timeout: float = 15.0) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return -1, "", "timeout"
    return (
        proc.returncode or 0,
        out.decode("utf-8", errors="replace"),
        err.decode("utf-8", errors="replace"),
    )


async def probe_streams_json(url: str) -> dict[str, Any]:
    """Run ffprobe -show_streams -of json on RTSP or HTTP media URL."""
    code, out, err = await run_command(
        [
            "ffprobe",
            "-v",
            "error",
            "-rtsp_transport",
            "tcp",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            url,
        ],
        timeout=20.0,
    )
    if code != 0:
        return {"ok": False, "error": err.strip()[:300]}
    try:
        parsed = json.loads(out)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    streams = parsed.get("streams", [])
    video = [s for s in streams if s.get("codec_type") == "video"]
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    return {
        "ok": True,
        "video_streams": len(video),
        "audio_streams": len(audio),
        "video_codec": video[0].get("codec_name") if video else None,
        "audio_codec": audio[0].get("codec_name") if audio else None,
        "audio_sample_rate": audio[0].get("sample_rate") if audio else None,
    }


def _pcm_chunk_stats(raw: bytes) -> tuple[int, float, int]:
    sample_count = len(raw) // 2
    if sample_count == 0:
        return 0, 0.0, 0
    peak = 0
    sum_sq = 0.0
    for offset in range(0, sample_count * 2, 2):
        val = struct.unpack_from("<h", raw, offset)[0]
        abs_v = abs(val)
        if abs_v > peak:
            peak = abs_v
        sum_sq += float(val * val)
    return sample_count, sum_sq, peak


def parse_ffmpeg_progress(text: str) -> dict[str, Any]:
    """Extract frames, output media duration, and real protocol/decode errors."""
    frames = max((int(m) for m in re.findall(r"frame=\s*(\d+)", text)), default=0)
    out_us = max((int(m) for m in re.findall(r"out_time_us=\s*(\d+)", text)), default=0)
    error_lines = sum(1 for line in text.splitlines() if _ERROR_LINE_RE.search(line.strip()))
    return {
        "frames_decoded": frames,
        "decoded_media_sec": round(out_us / 1_000_000.0, 2),
        "error_lines": error_lines,
    }


def _validate_audio_metrics(
    *, requested_sec: int, expect_audio: bool, probe: dict[str, Any], audio: dict[str, Any]
) -> tuple[bool, str]:
    if not expect_audio:
        if probe.get("audio_streams", 0) != 0 or audio.get("audio_samples", 0) != 0:
            return False, "unexpected_audio_in_video_only"
        return True, "ok"
    if probe.get("audio_streams", 0) < 1:
        return False, "missing_audio_stream"
    if audio.get("audio_samples", 0) < int(requested_sec * 44100 * 0.80):
        return False, "truncated_audio_samples"
    if not audio.get("non_empty"):
        return False, "silent_or_empty_pcm"
    return True, "ok"


def evaluate_decode_result(
    *,
    exit_code: int,
    requested_sec: int,
    expect_audio: bool,
    probe: dict[str, Any],
    stats: dict[str, Any],
    audio: dict[str, Any],
    min_fps: float = 8.0,
    max_stall_bound: float | None = None,
    max_error_lines: int = 0,
) -> tuple[bool, str]:
    """Enforce real media duration, non-truncated frames, stalls, errors, and audio."""
    if not probe.get("ok"):
        return False, "probe_failed"
    if exit_code != 0:
        return False, f"ffmpeg_exit_{exit_code}"
    if stats.get("error_lines", 0) > max_error_lines:
        return False, f"decoder_error_lines_{stats.get('error_lines', 0)}"
    if max_stall_bound is not None and stats.get("max_stall_sec", 0.0) > max_stall_bound:
        return False, f"stall_exceeded_{stats.get('max_stall_sec', 0.0)}s"
    frames = stats.get("frames_decoded", 0)
    media_sec = stats.get("decoded_media_sec", 0.0)
    min_frames = max(1, int(requested_sec * min_fps))
    if frames < min_frames:
        return False, f"truncated_frames_{frames}_expected_at_least_{min_frames}"
    if media_sec > 0.0 and media_sec < requested_sec * 0.85:
        return False, f"truncated_duration_{media_sec}s_of_{requested_sec}s"
    return _validate_audio_metrics(
        requested_sec=requested_sec, expect_audio=expect_audio, probe=probe, audio=audio
    )


class ContinuousRtspDecoder:
    """Async single-client RTSP decoder draining ffmpeg stdout/stderr and PCM incrementally."""

    def __init__(self, url: str, *, expect_audio: bool, duration_sec: int | None) -> None:
        self.url = url
        self.expect_audio = expect_audio
        self.duration_sec = duration_sec
        self._tmpdir = tempfile.TemporaryDirectory()
        self.pcm_path = Path(self._tmpdir.name) / "audio.s16le"
        self.proc: asyncio.subprocess.Process | None = None
        self.frames = 0
        self.out_time_sec = 0.0
        self._effective_media_us = 0
        self.effective_media_sec = 0.0
        self._last_out_us: int | None = None
        self._last_out_wall: float | None = None
        self.error_lines = 0
        self.first_frame_wall: float | None = None
        self.last_frame_wall: float | None = None
        self._ended_wall: float | None = None
        self.max_stall_sec = 0.0
        self.total_samples = 0
        self.total_sum_sq = 0.0
        self.peak = 0
        self.timeline: list[dict[str, Any]] = []
        self._tasks: list[asyncio.Task[None]] = []
        self._stop_pcm = False
        self._started_wall = 0.0

    async def start(self) -> None:
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-progress", "pipe:1"]
        cmd.extend(["-rtsp_transport", "tcp", "-i", self.url])
        if self.duration_sec is not None:
            cmd.extend(["-t", str(self.duration_sec)])
        cmd.extend(["-map", "0:v:0", "-f", "null", "-"])
        if self.expect_audio:
            if self.duration_sec is not None:
                cmd.extend(["-t", str(self.duration_sec)])
            cmd.extend(
                [
                    "-map",
                    "0:a:0",
                    "-acodec",
                    "pcm_s16le",
                    "-ac",
                    "1",
                    "-ar",
                    "44100",
                    "-f",
                    "s16le",
                    str(self.pcm_path),
                ]
            )
        self._started_wall = time.monotonic()
        self.proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self._tasks = [
            asyncio.create_task(self._drain_progress()),
            asyncio.create_task(self._drain_stderr()),
            asyncio.create_task(self._tail_pcm()),
        ]

    def _record_out_time(self, raw_us: int, now: float) -> None:
        self.out_time_sec = round(raw_us / 1_000_000.0, 2)
        if self._last_out_us is None or self._last_out_wall is None:
            self._last_out_us = raw_us
            self._last_out_wall = now
            self._effective_media_us = raw_us if 0 <= raw_us <= 5_000_000 else 0
            self.effective_media_sec = round(self._effective_media_us / 1_000_000.0, 2)
            return
        delta_us = raw_us - self._last_out_us
        wall_dt = max(0.05, now - self._last_out_wall)
        max_step_us = max(5_000_000, int(wall_dt * 3_000_000))
        if 0 <= delta_us <= max_step_us:
            self._effective_media_us += delta_us
            self.effective_media_sec = round(self._effective_media_us / 1_000_000.0, 2)
        self._last_out_us = raw_us
        self._last_out_wall = now

    def _handle_progress_line(self, line: str, now: float, last_snap: float) -> float:
        if line.startswith("frame="):
            val = line.split("=", 1)[1].strip()
            if val.isdigit() and int(val) > self.frames:
                if self.first_frame_wall is None:
                    self.first_frame_wall = now
                if self.last_frame_wall is not None:
                    self.max_stall_sec = max(self.max_stall_sec, now - self.last_frame_wall)
                self.last_frame_wall = now
                self.frames = int(val)
        elif line.startswith("out_time_us="):
            val = line.split("=", 1)[1].strip()
            if val.isdigit():
                self._record_out_time(int(val), now)
        elif line == "progress=continue" and (now - last_snap) >= 30.0:
            self.timeline.append(self.snapshot())
            return now
        return last_snap

    async def _drain_progress(self) -> None:
        assert self.proc is not None and self.proc.stdout is not None
        last_snap = 0.0
        while True:
            raw = await self.proc.stdout.readline()
            if not raw:
                if self._ended_wall is None:
                    self._ended_wall = time.monotonic()
                return
            last_snap = self._handle_progress_line(
                raw.decode("utf-8", errors="replace").strip(), time.monotonic(), last_snap
            )

    async def _drain_stderr(self) -> None:
        assert self.proc is not None and self.proc.stderr is not None
        while True:
            raw = await self.proc.stderr.readline()
            if not raw:
                return
            line = raw.decode("utf-8", errors="replace").strip()
            if line and _ERROR_LINE_RE.search(line):
                self.error_lines += 1

    async def _tail_pcm(self) -> None:
        if not self.expect_audio:
            return
        offset = 0
        while not self._stop_pcm:
            offset = self._consume_pcm_from(offset)
            await asyncio.sleep(0.5)
        self._consume_pcm_from(offset)

    def _consume_pcm_from(self, offset: int) -> int:
        if not self.pcm_path.exists():
            return offset
        size = self.pcm_path.stat().st_size
        read_len = ((size - offset) // 2) * 2
        if read_len <= 0:
            return offset
        with self.pcm_path.open("rb") as fh:
            fh.seek(offset)
            chunk = fh.read(read_len)
        cnt, ssq, pk = _pcm_chunk_stats(chunk)
        self.total_samples += cnt
        self.total_sum_sq += ssq
        self.peak = max(self.peak, pk)
        return offset + len(chunk)

    def snapshot(self) -> dict[str, Any]:
        ref_now = self._ended_wall if self._ended_wall is not None else time.monotonic()
        tail_stall = (
            max(0.0, ref_now - self.last_frame_wall) if self.last_frame_wall is not None else 0.0
        )
        max_stall = max(self.max_stall_sec, tail_stall)
        first_frame = (
            round(self.first_frame_wall - self._started_wall, 2)
            if self.first_frame_wall is not None and self._started_wall > 0.0
            else None
        )
        rms = math.sqrt(self.total_sum_sq / self.total_samples) if self.total_samples else 0.0
        return {
            "wall_sec": round(ref_now - self._started_wall, 2) if self._started_wall else 0.0,
            "first_frame_sec": first_frame,
            "frames": self.frames,
            "media_sec": round(self._effective_media_us / 1_000_000.0, 2),
            "raw_out_time_sec": self.out_time_sec,
            "audio_samples": self.total_samples,
            "rms": round(rms, 2),
            "peak": self.peak,
            "tail_stall_sec": round(tail_stall, 2),
            "max_stall_sec": round(max_stall, 2),
            "error_lines": self.error_lines,
        }

    async def stop_and_collect(self) -> dict[str, Any]:
        assert self.proc is not None
        if self._ended_wall is None:
            self._ended_wall = time.monotonic()
        if self.proc.returncode is None:
            self.proc.terminate()
        exit_code = await self.proc.wait()
        self._stop_pcm = True
        await asyncio.gather(*self._tasks, return_exceptions=True)
        snap = self.snapshot()
        self._tmpdir.cleanup()
        return {
            "exit_code": exit_code,
            **snap,
            "non_empty": self.peak > 50 and snap["rms"] > 10.0,
            "timeline": self.timeline,
        }
