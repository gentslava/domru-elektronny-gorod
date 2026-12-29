"""Local mock HA Supervisor Ingress reverse proxy helper for verification scripts."""

from __future__ import annotations

import asyncio
from typing import Any

from aiohttp import ClientSession, WSMsgType, web


async def _relay_ws_msg(src: Any, dst: Any) -> None:
    async for msg in src:
        if msg.type == WSMsgType.TEXT:
            await dst.send_str(msg.data)
        elif msg.type == WSMsgType.BINARY:
            await dst.send_bytes(msg.data)
        elif msg.type in {WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.ERROR}:
            return


async def _proxy_ws_ingress(
    request: web.Request, session: ClientSession, ws_target: str, headers: dict[str, str]
) -> web.WebSocketResponse:
    ws_client = web.WebSocketResponse()
    await ws_client.prepare(request)
    fwd_headers = {
        k: v
        for k, v in headers.items()
        if k.lower()
        not in {
            "connection",
            "upgrade",
            "sec-websocket-key",
            "sec-websocket-version",
            "sec-websocket-extensions",
        }
    }
    async with session.ws_connect(ws_target, headers=fwd_headers) as ws_up:
        await asyncio.wait(
            {
                asyncio.create_task(_relay_ws_msg(ws_client, ws_up)),
                asyncio.create_task(_relay_ws_msg(ws_up, ws_client)),
            },
            return_when=asyncio.FIRST_COMPLETED,
        )
    return ws_client


async def _proxy_http_ingress(
    request: web.Request, session: ClientSession, target_url: str, headers: dict[str, str]
) -> web.StreamResponse:
    body = await request.read()
    async with session.request(request.method, target_url, headers=headers, data=body) as resp:
        ctype = resp.headers.get("Content-Type", "application/octet-stream")
        if ctype.startswith("video/"):
            out = web.StreamResponse(status=resp.status, headers={"Content-Type": ctype})
            await out.prepare(request)
            async for chunk in resp.content.iter_chunked(16384):
                await out.write(chunk)
            await out.write_eof()
            return out
        return web.Response(
            status=resp.status, body=await resp.read(), content_type=ctype.split(";")[0]
        )


async def start_mock_ingress_proxy(
    session: ClientSession, *, target_base: str, prefix: str = "/api/hassio_ingress/test"
) -> tuple[web.AppRunner, str]:
    """Start local reverse proxy rewriting prefix and injecting X-Forwarded-Prefix."""

    async def handle_any(request: web.Request) -> web.StreamResponse:
        rel = request.path[len(prefix) :] if request.path.startswith(prefix) else request.path
        rel = rel if rel.startswith("/") else "/" + rel
        if request.query_string:
            rel = f"{rel}?{request.query_string}"
        headers = {k: v for k, v in request.headers.items() if k.lower() != "host"}
        headers["X-Forwarded-Prefix"] = prefix
        headers["X-Forwarded-Host"] = request.host
        if request.headers.get("Upgrade", "").lower() == "websocket":
            ws_target = target_base.replace("http://", "ws://", 1) + rel
            return await _proxy_ws_ingress(request, session, ws_target, headers)
        return await _proxy_http_ingress(request, session, f"{target_base}{rel}", headers)

    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", handle_any)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site.port or int(runner.addresses[0][1])
    return runner, f"http://127.0.0.1:{port}{prefix}/"
