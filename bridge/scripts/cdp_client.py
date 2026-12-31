"""Minimal headless Chromium WebSocket CDP helper for D1 browser probes."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import socket
import subprocess
from typing import Any

from aiohttp import ClientSession, WSMsgType


def free_port() -> int:
    """Bind an ephemeral loopback TCP port and return its port number."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class CdpPage:
    """Minimal WebSocket Chrome DevTools Protocol driver."""

    def __init__(self, ws: Any) -> None:
        self._ws = ws
        self._seq = 0

    async def call(self, method: str, params: dict[str, Any] | None = None) -> Any:
        self._seq += 1
        cid = self._seq
        await self._ws.send_str(json.dumps({"id": cid, "method": method, "params": params or {}}))
        while True:
            msg = await self._ws.receive(timeout=20.0)
            if msg.type != WSMsgType.TEXT:
                continue
            payload = json.loads(msg.data)
            if payload.get("id") == cid:
                if "error" in payload:
                    raise RuntimeError(f"CDP {method} failed: {payload['error']}")
                return payload.get("result", {})

    async def eval_js(self, expression: str, *, user_gesture: bool = False) -> Any:
        res = await self.call(
            "Runtime.evaluate",
            {
                "expression": f"(async () => {{ {expression} }})()",
                "awaitPromise": True,
                "returnByValue": True,
                "userGesture": user_gesture,
            },
        )
        if "exceptionDetails" in res:
            raise RuntimeError(f"JS exception: {res['exceptionDetails']}")
        return res.get("result", {}).get("value")


async def wait_for_cdp(session: ClientSession, cdp_port: int) -> str:
    """Poll Chrome /json/list until a page WebSocket debugger URL appears."""
    for _ in range(50):
        try:
            async with session.get(f"http://127.0.0.1:{cdp_port}/json/list") as resp:
                for page in await resp.json():
                    if page.get("type") == "page" and page.get("webSocketDebuggerUrl"):
                        return str(page["webSocketDebuggerUrl"])
        except Exception:
            pass
        await asyncio.sleep(0.2)
    raise RuntimeError("Chrome CDP endpoint did not become ready")


def launch_chrome(chrome_bin: Path, cdp_port: int, profile_dir: str) -> subprocess.Popen[bytes]:
    """Launch isolated headless Chromium/Chrome instance with remote debugging."""
    return subprocess.Popen(
        [
            str(chrome_bin),
            "--headless=new",
            "--no-sandbox",
            "--disable-gpu",
            f"--remote-debugging-port={cdp_port}",
            f"--user-data-dir={profile_dir}",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
