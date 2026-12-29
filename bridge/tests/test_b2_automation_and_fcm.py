"""Tests for Bridge Slice B2: API tokens, SSE, signed webhooks, and dual-brand FCM."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
from pathlib import Path
import stat
import sys
import types
from typing import Any

from aiohttp import ClientSession, web
from myhome_core.brand import MY_HOME, SMART_DOMRU
import pytest

from myhome_bridge import events as events_mod
from myhome_bridge import fcm_listener as fcm_mod
from myhome_bridge import token_routes as token_routes_mod
from myhome_bridge._storage_models import FcmState, OperatorAccount, WebhookRecord, clone_state
from myhome_bridge.auth import SESSION_COOKIE, BridgeAuth, hash_password
from myhome_bridge.config import BridgeConfig
from myhome_bridge.events import (
    MAX_SSE_SUBSCRIBERS,
    MAX_WEBHOOKS,
    SSE_QUEUE_SIZE,
    EventBus,
    sign_webhook_payload,
    validate_webhook_url,
)
from myhome_bridge.fcm_listener import (
    CALL_AUTO_END_SEC,
    FCM_ABORT_AFTER_ERRORS,
    FCM_RETRY_BACKOFFS,
    FcmListener,
    FcmRouteHandler,
    parse_fcm_call_payload,
    resolve_account_brand,
)
from myhome_bridge.storage import AdminAccount, BridgeStorage
from myhome_bridge.token_routes import MAX_API_TOKENS, TokenAndAutomationRouteHandler

from ._helpers import start_tcp_app


def _make_account(brand_hint: str = "ntk", operator_id: str = "1") -> OperatorAccount:
    return OperatorAccount(
        account_id="acc-1", subscriber_id="sub-1", name="Test User",
        operator_id=operator_id, brand_hint=brand_hint,
        access_token="op-access-secret-value", refresh_token="op-refresh-secret-value",
        user_agent={
            "phone_manufacturer": "Google", "phone_model": "Pixel 8", "android_ver": "14",
            "app_version": {"name": "9.13.0", "code": "91300"}, "account_id": "acc-1",
            "operator_id": operator_id, "uuid": "11111111-2222-3333-4444-555555555555",
            "place_id": "place-1", "brand": brand_hint if brand_hint in {"ntk", "erth"} else None,
        },
        auth_status="ok",
    )


def _http_err(cls: type[web.HTTPException], code: str) -> web.HTTPException:
    return cls(text=json.dumps({"error": code}), content_type="application/json")


def _auth_guards(auth: BridgeAuth) -> tuple[Any, Any, Any]:
    def _access(request: web.Request, *, check_csrf: bool = False) -> Any:
        ctx = auth.authenticate_request(request)
        if not ctx.authenticated:
            raise _http_err(web.HTTPUnauthorized, "unauthorized")
        if check_csrf and ctx.csrf_token is not None and not auth.verify_csrf(request, ctx):
            raise _http_err(web.HTTPForbidden, "csrf_invalid")
        return ctx

    def _admin(request: web.Request, *, check_csrf: bool = False) -> Any:
        ctx = _access(request)
        if ctx.role != "admin":
            raise _http_err(web.HTTPForbidden, "admin_required")
        if check_csrf and not auth.verify_csrf(request, ctx):
            raise _http_err(web.HTTPForbidden, "csrf_invalid")
        return ctx

    async def _read_json(request: web.Request) -> dict[str, Any]:
        body = await request.json()
        if not isinstance(body, dict):
            raise _http_err(web.HTTPBadRequest, "bad")
        return body

    return _access, _admin, _read_json


async def _build_b2_app(
    tmp_path: Path, *, session: ClientSession | None = None,
    client_factory: Any = None, clock: Any = None,
) -> dict[str, Any]:
    cfg = BridgeConfig.from_env({
        "BRIDGE_DATA_DIR": str(tmp_path / "data"),
        "BRIDGE_RUNTIME_DIR": str(tmp_path / "runtime"),
        "BRIDGE_HTTP_BIND": "127.0.0.1:0",
    })
    storage = BridgeStorage(cfg.data_dir)
    await storage.async_load_or_init()
    salt, digest = await hash_password("correct-horse-battery")
    await storage.async_set_admin(AdminAccount("admin", salt, digest))
    auth = BridgeAuth(cfg, storage)
    bus = EventBus(storage=storage, session_getter=lambda: session)
    listener = FcmListener(
        storage=storage, event_bus=bus, session_getter=lambda: session,
        client_factory=client_factory, clock=clock or (lambda: 0.0),
    )
    app = web.Application()
    req_access, req_admin, read_json = _auth_guards(auth)
    TokenAndAutomationRouteHandler(storage, bus, req_access, req_admin, read_json).register(
        app.router
    )
    FcmRouteHandler(listener, storage, req_admin, read_json).register(app.router)
    return {
        "app": app, "storage": storage, "auth": auth, "bus": bus, "listener": listener,
        "hdr": {"X-Bridge-CSRF": auth.csrf_token_for("admin")},
        "ck": {SESSION_COOKIE: auth.issue_session_cookie("admin")},
    }


def _install_fake_fcm(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    created: list[Any] = []

    class FakeCfg:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs

    class FakeClient:
        def __init__(
            self, callback: Any, reg: FakeCfg, creds: dict[str, Any] | None,
            on_creds: Any, *, config: FakeCfg, http_client_session: Any = None,
        ) -> None:
            self.callback, self.register_config, self.credentials = callback, reg, creds
            self.credentials_updated, self.config = on_creds, config
            self.started, self.seen_app_data = False, []
            created.append(self)

        def _handle_data_message(self, msg: Any) -> None:
            self.seen_app_data = [(item.key, item.value) for item in msg.app_data]

        async def checkin_or_register(self) -> str:
            return "fake-fcm-token-secret-xyz"

        async def start(self) -> None:
            self.started = True

        async def stop(self) -> None:
            self.started = False

        def is_started(self) -> bool:
            return self.started

    mod = types.ModuleType("firebase_messaging")
    mod.FcmPushClient = FakeClient  # type: ignore[attr-defined]
    mod.FcmPushClientConfig = FakeCfg  # type: ignore[attr-defined]
    mod.FcmRegisterConfig = FakeCfg  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "firebase_messaging", mod)
    return created


class _FakeOp:
    def __init__(self, bind_result: bool = True) -> None:
        self.bind_result, self.registered, self.unregistered = bind_result, [], 0

    async def register_push_device(self, token: str) -> bool:
        self.registered.append(token)
        return self.bind_result

    async def unregister_push_device(self) -> bool:
        self.unregistered += 1
        return True


def test_validate_webhook_url_and_signature() -> None:
    assert validate_webhook_url("http://192.168.1.20:1880/hook") == "http://192.168.1.20:1880/hook"
    assert validate_webhook_url("http://127.0.0.1:8123/api/webhook/abc")
    assert validate_webhook_url("https://n8n.local/webhook?key=1")
    assert validate_webhook_url("http://[::1]:9000/h")
    for bad in (
        "", "ftp://192.168.1.1/h", "file:///etc/passwd", "http://u:p@192.168.1.1/h",
        "https://tok@example.com/h", "http://", "http://bad host/h", "http://1.2.3.4/h\r\nX:1",
    ):
        with pytest.raises(ValueError):
            validate_webhook_url(bad)
    body = b'{"event":"test"}'
    assert sign_webhook_payload("sec", body) == (
        "sha256=" + hmac.new(b"sec", body, hashlib.sha256).hexdigest()
    )


async def test_token_crud_auth_compatibility_and_cap(tmp_path: Path) -> None:
    env = await _build_b2_app(tmp_path)
    runner, base = await start_tcp_app(env["app"])
    hdr, ck = env["hdr"], env["ck"]
    try:
        async with ClientSession() as c:
            url = f"{base}/api/v1/tokens"
            async with c.post(url, json={"name": "A", "scope": "read"}, cookies=ck) as r:
                assert r.status == 403
            for bad in ({"name": "Bad", "scope": "admin"}, {"name": "A\nB", "scope": "read"}):
                async with c.post(url, json=bad, headers=hdr, cookies=ck) as r:
                    assert r.status == 400
            async with c.delete(f"{url}/missing", headers=hdr, cookies=ck) as r:
                assert r.status == 404
            async with c.post(
                url, json={"name": "NR", "scope": "control"}, headers=hdr, cookies=ck
            ) as r:
                assert r.status == 201 and r.headers["Cache-Control"] == "no-store"
                secret = (await r.json())["token"]
            assert secret.startswith("mhb_")
            stored = env["storage"].state.api_tokens[0]
            assert stored.token_hash == hashlib.sha256(secret.encode("utf-8")).hexdigest()
            async with c.get(url, cookies=ck) as r:
                row = (await r.json())["tokens"][0]
                assert "token_hash" not in row and "token" not in row
            async with c.get(url, headers={"Authorization": f"Bearer {secret}"}) as r:
                assert r.status == 403
            for i in range(MAX_API_TOKENS - 1):
                async with c.post(
                    url, json={"name": f"t-{i}", "scope": "read"}, headers=hdr, cookies=ck
                ) as r:
                    assert r.status == 201
            async with c.post(
                url, json={"name": "over", "scope": "read"}, headers=hdr, cookies=ck
            ) as r:
                assert r.status == 409
    finally:
        await env["bus"].async_close()
        await runner.cleanup()


async def test_sse_stream_keepalive_format_and_revoke(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(token_routes_mod, "SSE_KEEPALIVE_SEC", 0.05)
    env = await _build_b2_app(tmp_path)
    runner, base = await start_tcp_app(env["app"])
    try:
        async with ClientSession() as c:
            async with c.post(
                f"{base}/api/v1/tokens", json={"name": "SSE", "scope": "read"},
                headers=env["hdr"], cookies=env["ck"],
            ) as r:
                created = await r.json()
            async with c.get(
                f"{base}/api/v1/events/stream",
                headers={"Authorization": f"Bearer {created['token']}"},
            ) as s:
                assert s.headers["Content-Type"].startswith("text/event-stream")
                assert await s.content.readline() == b": connected\n"
                assert await s.content.readline() == b"\n"
                assert await asyncio.wait_for(s.content.readline(), 1.0) == b": keepalive\n"
                assert await s.content.readline() == b"\n"
                ev = env["bus"].emit("doorbell.ring", {"place_id": "p1"})
                ev_ln = await asyncio.wait_for(s.content.readline(), 1.0)
                id_ln = await asyncio.wait_for(s.content.readline(), 1.0)
                data_ln = await asyncio.wait_for(s.content.readline(), 1.0)
                assert ev_ln == b"event: doorbell.ring\n"
                assert id_ln == f"id: {ev['event_id']}\n".encode()
                assert json.loads(data_ln.decode()[6:])["data"] == {"place_id": "p1"}
                async with c.delete(
                    f"{base}/api/v1/tokens/{created['token_id']}",
                    headers=env["hdr"], cookies=env["ck"],
                ) as d:
                    assert await d.json() == {"ok": True, "closed_streams": 1}
                assert await asyncio.wait_for(s.content.read(), 1.0) == b"\n"
            assert env["bus"].active_subscriber_count == 0
    finally:
        await env["bus"].async_close()
        await runner.cleanup()


async def test_sse_max_subscribers_and_queue_overflow(tmp_path: Path) -> None:
    env = await _build_b2_app(tmp_path)
    bus: EventBus = env["bus"]
    subs = [bus.subscribe(token_id=f"tok-{i}") for i in range(MAX_SSE_SUBSCRIBERS)]
    with pytest.raises(RuntimeError, match="too_many_subscribers"):
        bus.subscribe(token_id="extra")
    runner, base = await start_tcp_app(env["app"])
    try:
        async with ClientSession() as c:
            async with c.get(f"{base}/api/v1/events/stream", cookies=env["ck"]) as r:
                assert r.status == 503
    finally:
        for sub in subs:
            bus.unsubscribe(sub)
        await bus.async_close()
        await runner.cleanup()
    sub = bus.subscribe(token_id="q")
    for idx in range(SSE_QUEUE_SIZE + 5):
        bus.emit("test", {"idx": idx})
    items = [sub.queue.get_nowait() for _ in range(sub.queue.qsize())]
    assert len(items) == SSE_QUEUE_SIZE and items[-1]["data"]["idx"] == SSE_QUEUE_SIZE + 4


async def test_webhook_crud_write_only_secret_and_cap(tmp_path: Path) -> None:
    env = await _build_b2_app(tmp_path)
    runner, base = await start_tcp_app(env["app"])
    hdr, ck, url = env["hdr"], env["ck"], f"{base}/api/v1/webhooks"
    try:
        async with ClientSession() as c:
            bad = {"name": "Bad", "url": "http://u:p@127.0.0.1/h", "events": ["test"]}
            async with c.post(url, headers=hdr, cookies=ck, json=bad) as r:
                assert r.status == 400
            good = {"name": "LAN", "url": "http://192.168.1.10/h", "events": ["doorbell.ring"]}
            async with c.post(url, headers=hdr, cookies=ck, json=good) as r:
                assert r.status == 201 and r.headers["Cache-Control"] == "no-store"
                created = await r.json()
            wh_id = created["webhook_id"]
            assert created["has_secret"] is True and len(created["secret"]) >= 32
            async with c.get(url, cookies=ck) as r:
                row = (await r.json())["webhooks"][0]
                assert row["has_secret"] is True and "secret" not in row
            patch = {"enabled": False, "secret": "rotated-secret-16ch"}
            async with c.patch(f"{url}/{wh_id}", headers=hdr, cookies=ck, json=patch) as r:
                patched = await r.json()
                assert patched["enabled"] is False and "secret" not in patched
            short_patch = {"secret": "too-short"}
            async with c.patch(f"{url}/{wh_id}", headers=hdr, cookies=ck, json=short_patch) as r:
                assert r.status == 400
            for i in range(MAX_WEBHOOKS - 1):
                body = {"name": f"w-{i}", "url": f"http://127.0.0.1/{i}", "events": ["test"]}
                async with c.post(url, headers=hdr, cookies=ck, json=body) as r:
                    assert r.status == 201
            over = {"name": "over", "url": "http://127.0.0.1/x", "events": ["test"]}
            async with c.post(url, headers=hdr, cookies=ck, json=over) as r:
                assert r.status == 409
            async with c.delete(f"{url}/{wh_id}", headers=hdr, cookies=ck) as r:
                assert await r.json() == {"ok": True}
    finally:
        await env["bus"].async_close()
        await runner.cleanup()


def _make_webhook_receiver() -> tuple[web.Application, list[Any], dict[str, int]]:
    received: list[tuple[dict[str, str], bytes]] = []
    counts = {"flaky": 0, "down": 0, "bad": 0, "redir": 0}

    async def _wh(req: web.Request) -> web.Response:
        received.append((dict(req.headers), await req.read()))
        if req.path == "/ok":
            return web.Response(status=200)
        if req.path == "/redir":
            counts["redir"] += 1
            return web.Response(status=302, headers={"Location": "/ok"})
        if req.path == "/bad":
            counts["bad"] += 1
            return web.Response(status=400)
        if req.path == "/flaky":
            counts["flaky"] += 1
            return web.Response(status=503 if counts["flaky"] < 3 else 200)
        counts["down"] += 1
        return web.Response(status=502)

    app = web.Application()
    app.router.add_post("/{tail:.*}", _wh)
    return app, received, counts


async def _wait_until_len(items: list[Any], count: int, timeout: float = 2.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while len(items) < count:
        if asyncio.get_running_loop().time() >= deadline:
            raise AssertionError(f"Expected {count} items, got {len(items)}")
        await asyncio.sleep(0.01)


async def test_webhook_delivery_hmac_redirects_retries_and_redaction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(events_mod, "WEBHOOK_RETRY_DELAYS", (0.0, 0.0))
    caplog.set_level(logging.DEBUG)
    wh_app, received, counts = _make_webhook_receiver()
    wh_runner, wh_base = await start_tcp_app(wh_app)
    async with ClientSession() as session:
        env = await _build_b2_app(tmp_path, session=session)
        runner, base = await start_tcp_app(env["app"])
        try:
            bus, sec = env["bus"], "ultra-webhook-secret-999"
            ev = {"event_id": "evt1", "event": "doorbell.ring", "ts": "t", "data": {}}
            ok_rec = WebhookRecord("w1", "Ok", f"{wh_base}/ok", sec, ["doorbell.ring"])
            assert await bus.deliver_webhook(ok_rec, ev) == (True, 200)
            hdrs, raw = received[0]
            assert hdrs["X-MyHome-Signature"] == sign_webhook_payload(sec, raw)
            assert await bus.deliver_webhook(
                WebhookRecord("w2", "R", f"{wh_base}/redir", sec, ["test"]), ev
            ) == (False, 302)
            assert await bus.deliver_webhook(
                WebhookRecord("w3", "B", f"{wh_base}/bad", sec, ["test"]), ev
            ) == (False, 400)
            assert await bus.deliver_webhook(
                WebhookRecord("w4", "F", f"{wh_base}/flaky", sec, ["test"]), ev
            ) == (True, 200)
            down = f"{wh_base}/down?api_key=QUERYSECRET"
            assert await bus.deliver_webhook(
                WebhookRecord("w5", "D", down, sec, ["test"]), ev
            ) == (False, 502)
            assert (counts["redir"], counts["bad"], counts["flaky"], counts["down"]) == (1, 1, 3, 3)
            await env["storage"].async_mutate(lambda st: clone_state(
                st, webhooks=[WebhookRecord("wt", "T", f"{wh_base}/down", sec, ["test"])]
            ))
            async with session.post(
                f"{base}/api/v1/webhooks/wt/test", headers=env["hdr"], cookies=env["ck"]
            ) as r:
                assert await r.json() == {"ok": False, "status_code": 502}
            assert counts["down"] == 4
            # Verify EventBus.emit() background webhook fan-out completes with payload & HMAC.
            await env["storage"].async_mutate(lambda st: clone_state(
                st, webhooks=[WebhookRecord("we", "Emit", f"{wh_base}/ok", sec, ["doorbell.ring"])]
            ))
            expected_len = len(received) + 1
            bus.emit("doorbell.ring", {"place_id": "p1"})
            await _wait_until_len(received, expected_len)
            emitted_hdrs, emitted_raw = received[-1]
            assert emitted_hdrs["X-MyHome-Event"] == "doorbell.ring"
            assert emitted_hdrs["X-MyHome-Signature"] == sign_webhook_payload(sec, emitted_raw)
            assert json.loads(emitted_raw)["data"] == {"place_id": "p1"}
        finally:
            await env["bus"].async_close()
            await runner.cleanup()
    await wh_runner.cleanup()
    assert "ultra-webhook-secret-999" not in caplog.text and "QUERYSECRET" not in caplog.text


def test_parse_fcm_call_payload_and_brands() -> None:
    assert resolve_account_brand(_make_account("ntk", "1")) is MY_HOME
    assert resolve_account_brand(_make_account("erth", "2")) is SMART_DOMRU
    assert resolve_account_brand(_make_account("unknown", "2")) is SMART_DOMRU
    assert FCM_RETRY_BACKOFFS == (900, 3600, 21600, 86400) and CALL_AUTO_END_SEC == 60.0
    ring = parse_fcm_call_payload({"data": {
        "PushType": "CALL_INCOMING", "Call-ID": "c42", "CameraId": "cam9",
        "PlaceId": "p7", "EntranceId": "e3", "GateName": "Main", "CallInvalidated": "false",
    }})
    assert ring is not None and ring["event"] == "doorbell.ring"
    assert (ring["data"]["call_id"], ring["data"]["camera_id"]) == ("c42", "cam9")
    assert (ring["data"]["place_id"], ring["data"]["entrance_id"]) == ("p7", "e3")
    assert ring["data"]["address"] == "Main"
    inv = parse_fcm_call_payload({"data": {"PushType": "CALL_INCOMING", "CallInvalidated": "true"}})
    assert inv is not None and inv["data"]["reason"] == "invalidated"
    ans = parse_fcm_call_payload({"data": {"PushType": "CALL_END_ANSWERED_MOBILE"}})
    assert ans is not None and ans["data"]["reason"] == "answered_elsewhere"
    assert parse_fcm_call_payload({"data": {"PushType": "UNKNOWN"}}) is None


async def test_fcm_missing_dependency_graceful(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "firebase_messaging", None)
    env = await _build_b2_app(tmp_path)
    await env["storage"].async_mutate(
        lambda st: clone_state(st, account=_make_account(), fcm=FcmState(enabled=True))
    )
    await env["listener"].async_start()
    st = env["listener"].status()
    assert st["available"] is False and st["state"] == "unavailable" and st["brand"] == "ntk"
    await env["listener"].async_stop()
    await env["bus"].async_close()


async def test_fcm_dual_brand_patch_creds_and_routes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    created = _install_fake_fcm(monkeypatch)
    ops: list[_FakeOp] = []
    env = await _build_b2_app(
        tmp_path, client_factory=lambda _a: (ops.append(_FakeOp()) or ops[-1])
    )
    runner, base = await start_tcp_app(env["app"])
    try:
        storage, listener = env["storage"], env["listener"]
        await storage.async_mutate(lambda st: clone_state(
            st, account=_make_account("erth", "2"),
            fcm=FcmState(enabled=True, credentials={"config": {"project_id": "ntk-myhome"}}),
        ))
        await listener.async_start()
        client = created[-1]
        assert client.register_config.kwargs["project_id"] == "myhome-3b9cc"
        assert client.credentials is None
        assert client.config.kwargs["abort_on_sequential_error_count"] == FCM_ABORT_AFTER_ERRORS
        orig = type(client)._handle_data_message
        msg = types.SimpleNamespace(app_data=[
            types.SimpleNamespace(key="crypto-key", value="dh=abc; p256ecdsa=xyz"),
            types.SimpleNamespace(key="encryption", value="salt=abcd"),
        ])
        client._handle_data_message(msg)
        assert client.seen_app_data == [("crypto-key", "dh=abc="), ("encryption", "salt=abcd")]
        assert type(client)._handle_data_message is orig
        creds = {"config": {"project_id": "myhome-3b9cc"}, "s": "do-not-leak-777"}
        client.credentials_updated(creds)
        await listener._drain_bg_tasks()
        assert storage.state.fcm.credentials == creds
        assert stat.S_IMODE(storage.state_path.stat().st_mode) == 0o600
        await _assert_fcm_http_and_disconnect(base, env, listener, storage, client, orig, ops[-1])
    finally:
        await env["listener"].async_stop()
        await env["bus"].async_close()
        await runner.cleanup()
    assert "do-not-leak-777" not in caplog.text and "fake-fcm-token-secret-xyz" not in caplog.text


async def _assert_fcm_http_and_disconnect(
    base: str, env: dict[str, Any], listener: FcmListener,
    storage: BridgeStorage, client: Any, orig: Any, op: _FakeOp,
) -> None:
    saved = storage.state.fcm.credentials
    async with ClientSession() as http:
        async with http.get(f"{base}/api/v1/fcm", cookies=env["ck"]) as r:
            body = await r.json()
        assert body["brand"] == "erth" and body["state"] == "healthy"
        assert "do-not-leak-777" not in json.dumps(body)
        await listener.async_stop()
        assert storage.state.fcm.credentials == saved
        assert client._handle_data_message.__func__ is orig
        async with http.post(
            f"{base}/api/v1/fcm", headers=env["hdr"], cookies=env["ck"], json={"enabled": "bad"}
        ) as r:
            assert r.status == 400
        async with http.post(
            f"{base}/api/v1/fcm", headers=env["hdr"], cookies=env["ck"],
            json={"enabled": False, "reset_credentials": True},
        ) as r:
            assert (await r.json())["enabled"] is False
        assert storage.state.fcm.credentials is None
    await listener.async_on_account_changed()
    assert op.unregistered == 1


async def test_fcm_auto_end_invalidated_and_circuit_breaker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fcm_mod, "CALL_AUTO_END_SEC", 0.05)
    created = _install_fake_fcm(monkeypatch)
    now = [0.0]
    env = await _build_b2_app(
        tmp_path, client_factory=lambda _a: _FakeOp(), clock=lambda: now[0]
    )
    try:
        await env["storage"].async_mutate(
            lambda st: clone_state(st, account=_make_account(), fcm=FcmState(enabled=True))
        )
        sub, listener = env["bus"].subscribe(), env["listener"]
        await listener.async_start()
        client = created[-1]
        client.callback({"data": {"PushType": "CALL_INCOMING", "Call-ID": "c1"}}, "p1")
        ev1 = await asyncio.wait_for(sub.queue.get(), 1.0)
        ev2 = await asyncio.wait_for(sub.queue.get(), 1.0)
        assert ev1 is not None and ev1["event"] == "doorbell.ring"
        assert ev2 is not None and ev2["data"]["reason"] == "timeout"
        client.callback({"data": {"PushType": "CALL_INCOMING", "Call-ID": "c2"}}, "p2")
        client.callback({"data": {"Call-ID": "c2", "CallInvalidated": "true"}}, "p3")
        ev3 = await asyncio.wait_for(sub.queue.get(), 1.0)
        ev4 = await asyncio.wait_for(sub.queue.get(), 1.0)
        assert ev3 is not None and ev4 is not None and ev4["data"]["reason"] == "invalidated"
        await asyncio.sleep(0.08)
        assert sub.queue.empty()
        client.started = False
        await listener._async_watchdog_tick(now[0])
        assert listener.status()["state"] == "suspect"

        async def _fail() -> None:
            listener._client = None

        monkeypatch.setattr(listener, "_async_connect", _fail)
        for delay in (900, 3600, 21600, 86400, 86400):
            await listener._async_watchdog_tick(now[0])
            assert listener.status()["state"] == "open"
            assert listener._next_probe_at == now[0] + delay
            now[0] += delay
    finally:
        await env["listener"].async_stop()
        await env["bus"].async_close()
