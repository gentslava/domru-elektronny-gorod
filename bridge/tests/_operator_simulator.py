"""Stateful loopback simulator of myhome.proptech.ru operator auth and places."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from aiohttp import ClientSession, web
from myhome_core import hash_password

from myhome_bridge.onboarding import OperatorAccountService
from myhome_bridge.storage import BridgeStorage

from ._helpers import start_tcp_app


@dataclass
class SimulatorState:
    """Mutable configuration and request ledger for the operator HTTP simulator."""

    password_accounts: dict[str, dict[str, Any]] = field(
        default_factory=lambda: {
            "9990000001": {
                "password": "ntk-pass-1",
                "operatorId": 1,
                "accountId": "ACC-NTK-1",
                "subscriberId": "SUB-NTK-1",
                "name": "NTK Password User",
                "places": [101],
            },
            "1000001": {
                "password": "ntk-contract-pass",
                "operatorId": 1,
                "accountId": "ACC-NTK-C1",
                "subscriberId": "SUB-NTK-C1",
                "name": "NTK Contract User",
                "places": [102],
            },
            "9990000002": {
                "password": "erth-pass-2",
                "operatorId": 23,
                "accountId": "ACC-ERTH-2",
                "subscriberId": "SUB-ERTH-2",
                "name": "Domru Password User",
                "places": [202],
            },
        }
    )
    single_contracts: dict[str, dict[str, Any]] = field(
        default_factory=lambda: {
            "9990000003": {
                "contract": {
                    "operatorId": 1,
                    "accountId": None,
                    "address": "Single St 1",
                    "profileId": None,
                    "subscriberId": None,
                    "placeId": 303,
                },
                "sms_code": "1111",
                "accountId": "ACC-SINGLE-3",
                "subscriberId": "SUB-SINGLE-3",
                "name": "Single Guest User",
                "places": [303],
            }
        }
    )
    multi_contracts: dict[str, dict[str, Any]] = field(
        default_factory=lambda: {
            "9990000004": {
                "contracts": [
                    {
                        "operatorId": 1,
                        "accountId": "ACC-M1",
                        "address": "Multi NTK 1",
                        "profileId": None,
                        "subscriberId": "SUB-M1",
                        "placeId": 401,
                    },
                    {
                        "operatorId": 23,
                        "accountId": None,
                        "address": "Multi Domru 2",
                        "profileId": None,
                        "subscriberId": "SUB-M2",
                        "placeId": 402,
                    },
                ],
                "sms_code": "2222",
                "by_subscriber": {
                    "SUB-M1": {
                        "operatorId": 1,
                        "accountId": "ACC-M1",
                        "subscriberId": "SUB-M1",
                        "name": "Multi NTK User",
                        "places": [401],
                    },
                    "SUB-M2": {
                        "operatorId": 23,
                        "accountId": "ACC-M2",
                        "subscriberId": "SUB-M2",
                        "name": "Multi Domru User",
                        "places": [402],
                    },
                },
            }
        }
    )
    tokens: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    revoked_tokens: set[str] = field(default_factory=set)
    place_data: dict[str, dict[str, Any]] = field(default_factory=dict)
    place_faults: dict[tuple[str, str], tuple[int, Any]] = field(default_factory=dict)
    video_urls: dict[str, str | None] = field(default_factory=dict)
    video_faults: dict[str, list[tuple[int, Any]]] = field(default_factory=dict)
    video_waf_cameras: set[str] = field(default_factory=set)
    video_requests: list[tuple[str, str | None]] = field(default_factory=list)
    place_ua_history: list[tuple[str, str, str]] = field(default_factory=list)
    single_use_flv_hits: dict[str, int] = field(default_factory=dict)
    flv_audio_by_camera: dict[str, bool] = field(default_factory=dict)
    requests: list[tuple[str, str, Any]] = field(default_factory=list)
    delay_sec: float = 0.0
    next_fault: tuple[int, Any] | None = None
    waf_next: bool = False
    sms_wrong_error_code: str = "3002"
    issued_seq: int = 0
    stream_seq: int = 0


def _places_payload(
    *, account_id: str, subscriber_id: str, name: str, operator_id: int, place_ids: list[int]
) -> list[dict[str, Any]]:
    return [
        {
            "subscriber": {"id": subscriber_id, "accountId": account_id, "name": name},
            "place": {"id": pid, "address": f"Addr {pid}", "operatorId": operator_id},
        }
        for pid in place_ids
    ]


class OperatorSimulator:
    """Stateful aiohttp simulator implementing NTK & Dom.ru myhome.proptech.ru contracts."""

    def __init__(self, state: SimulatorState | None = None) -> None:
        self.state = state or SimulatorState()
        self.app = web.Application()
        self._register_routes()
        self._runner: web.AppRunner | None = None
        self.base_url: str = ""

    def _register_routes(self) -> None:
        r = self.app.router
        r.add_get("/auth/v2/login/{login}", self._handle_login)
        r.add_post("/auth/v2/auth/{login}/password", self._handle_password)
        r.add_post("/auth/v2/confirmation/{login}", self._handle_sms_request)
        r.add_post("/auth/v3/auth/{login}/confirmation", self._handle_sms_confirm)
        r.add_get("/rest/v3/subscriber-places", self._handle_places)
        r.add_get(
            "/api/mh-customer/mobile/v1/customers/places/{place_id}/settings/screens",
            self._handle_screens,
        )
        r.add_get("/rest/v1/places/{place_id}/accesscontrols", self._handle_accesscontrols)
        r.add_get("/rest/v1/places/{place_id}/screen-sections", self._handle_sections)
        r.add_get("/rest/v1/places/{place_id}/cameras", self._handle_place_cameras)
        r.add_get("/rest/v2/places/{place_id}/public/cameras", self._handle_public_cameras)
        r.add_get("/rest/v1/forpost/cameras/{camera_id}/video", self._handle_camera_video)
        r.add_get("/sim-flv/{camera_id}", self._handle_sim_flv)

    async def start(self) -> str:
        self._runner, self.base_url = await start_tcp_app(self.app)
        return self.base_url

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    async def _maybe_inject(self, path: str, body: Any = None) -> web.Response | None:
        self.state.requests.append((path, "call", body))
        if self.state.delay_sec > 0:
            await asyncio.sleep(self.state.delay_sec)
        if self.state.waf_next:
            self.state.waf_next = False
            return web.Response(
                status=403,
                content_type="text/html",
                headers={"X-SP-CRID": "sp-sim-999111"},
                text=(
                    '<html><body><p id="REQUEST-ID">req-sim-123</p>'
                    "if you are not a bot</body></html>"
                ),
            )
        if self.state.next_fault is not None:
            status, payload = self.state.next_fault
            self.state.next_fault = None
            return web.json_response(payload, status=status)
        return None

    async def _handle_login(self, request: web.Request) -> web.Response:
        login = unquote(request.match_info["login"])
        if (injected := await self._maybe_inject(request.path)) is not None:
            return injected
        if login in self.state.password_accounts:
            return web.json_response({}, status=200)
        if login in self.state.single_contracts:
            return web.json_response(self.state.single_contracts[login]["contract"], status=307)
        if login in self.state.multi_contracts:
            return web.json_response(self.state.multi_contracts[login]["contracts"], status=300)
        return web.Response(status=204)

    def _issue_auth_response(
        self, token_prefix: str, refresh_prefix: str, profile: dict[str, Any]
    ) -> web.Response:
        self.state.issued_seq += 1
        token = f"{token_prefix}-{self.state.issued_seq}-{profile['subscriberId']}"
        refresh = f"{refresh_prefix}-{self.state.issued_seq}"
        self.state.tokens[token] = _places_payload(
            account_id=profile["accountId"],
            subscriber_id=profile["subscriberId"],
            name=profile["name"],
            operator_id=profile["operatorId"],
            place_ids=profile["places"],
        )
        return web.json_response(
            {
                "accessToken": token,
                "refreshToken": refresh,
                "operatorId": profile["operatorId"],
            }
        )

    async def _read_json_or_inject(
        self, request: web.Request
    ) -> tuple[dict[str, Any], web.Response | None]:
        body = json.loads(await request.text())
        return body, await self._maybe_inject(request.path, body)

    async def _handle_password(self, request: web.Request) -> web.Response:
        login = unquote(request.match_info["login"])
        body, injected = await self._read_json_or_inject(request)
        if injected is not None:
            return injected
        acct = self.state.password_accounts.get(login)
        if acct is None or body.get("hash1") != hash_password(acct["password"]):
            return web.json_response({"errorCode": "1001"}, status=406)
        return self._issue_auth_response("sim-tok", "sim-ref", acct)

    async def _handle_sms_request(self, request: web.Request) -> web.Response:
        _body, injected = await self._read_json_or_inject(request)
        return injected if injected is not None else web.json_response({}, status=200)

    async def _handle_sms_confirm(self, request: web.Request) -> web.Response:
        login = unquote(request.match_info["login"])
        body, injected = await self._read_json_or_inject(request)
        if injected is not None:
            return injected
        entry, profile = self._resolve_sms_profile(login, body)
        if entry is None or profile is None:
            return web.json_response({"errorCode": "3001"}, status=400)
        if body.get("confirm1") != entry["sms_code"] or body.get("confirm2") != entry["sms_code"]:
            return web.json_response({"errorCode": self.state.sms_wrong_error_code}, status=406)
        return self._issue_auth_response("sim-sms-tok", "sim-sms-ref", profile)

    def _resolve_sms_profile(
        self, login: str, body: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        if login in self.state.single_contracts:
            item = self.state.single_contracts[login]
            return item, {**item, "operatorId": item["contract"]["operatorId"]}
        if login in self.state.multi_contracts:
            item = self.state.multi_contracts[login]
            sub_id = str(body.get("subscriberId") or "")
            return item, item["by_subscriber"].get(sub_id)
        return None, None

    def _authorize_bearer(self, request: web.Request) -> str | None:
        auth = request.headers.get("Authorization", "")
        token = auth.removeprefix("Bearer ").strip() if auth.startswith("Bearer ") else ""
        if not token or token in self.state.revoked_tokens or token not in self.state.tokens:
            return None
        return token

    async def _handle_places(self, request: web.Request) -> web.Response:
        if (injected := await self._maybe_inject(request.path)) is not None:
            return injected
        token = self._authorize_bearer(request)
        if token is None:
            return web.json_response({"errorCode": "401"}, status=401)
        return web.json_response({"data": self.state.tokens[token]})

    async def _place_endpoint(
        self, request: web.Request, kind: str, default: Any
    ) -> web.Response:
        if (injected := await self._maybe_inject(request.path)) is not None:
            return injected
        if self._authorize_bearer(request) is None:
            return web.json_response({"errorCode": "401"}, status=401)
        place_id = request.match_info["place_id"]
        self.state.place_ua_history.append(
            (place_id, kind, request.headers.get("User-Agent", ""))
        )
        if (fault := self.state.place_faults.pop((place_id, kind), None)) is not None:
            return web.json_response(fault[1], status=fault[0])
        pdata = self.state.place_data.get(place_id)
        if pdata is None or kind not in pdata:
            return web.Response(status=404)
        return web.json_response(pdata[kind] if pdata[kind] is not None else default)

    async def _handle_screens(self, request: web.Request) -> web.Response:
        return await self._place_endpoint(request, "screens", {"screens": []})

    async def _handle_accesscontrols(self, request: web.Request) -> web.Response:
        return await self._place_endpoint(request, "accesscontrols", {"data": []})

    async def _handle_sections(self, request: web.Request) -> web.Response:
        return await self._place_endpoint(request, "sections", {"sections": []})

    async def _handle_place_cameras(self, request: web.Request) -> web.Response:
        return await self._place_endpoint(request, "cameras", {"data": []})

    async def _handle_public_cameras(self, request: web.Request) -> web.Response:
        return await self._place_endpoint(request, "public_cameras", {"data": []})

    async def _handle_camera_video(self, request: web.Request) -> web.Response:
        camera_id = request.match_info["camera_id"]
        self.state.video_requests.append((camera_id, request.headers.get("Authorization")))
        if (injected := await self._maybe_inject(request.path)) is not None:
            return injected
        if self._authorize_bearer(request) is None:
            return web.json_response({"errorCode": "401"}, status=401)
        if camera_id in self.state.video_waf_cameras:
            self.state.video_waf_cameras.discard(camera_id)
            return web.Response(
                status=403,
                content_type="text/html",
                headers={"X-SP-CRID": "sp-vid-777"},
                text='<html><body><p id="REQUEST-ID">req-v-1</p>if you are not a bot</body></html>',
            )
        faults = self.state.video_faults.get(camera_id)
        if faults:
            st, payload = faults.pop(0)
            return web.json_response(payload, status=st)
        if camera_id in self.state.video_urls:
            return web.json_response({"data": {"URL": self.state.video_urls[camera_id]}})
        self.state.stream_seq += 1
        nonce = f"{camera_id}-{self.state.stream_seq}"
        return web.json_response(
            {"data": {"URL": f"{self.base_url}/sim-flv/{camera_id}?once={nonce}"}}
        )

    async def _handle_sim_flv(self, request: web.Request) -> web.StreamResponse:
        nonce = request.query.get("once", "")
        hits = self.state.single_use_flv_hits.get(nonce, 0) + 1
        self.state.single_use_flv_hits[nonce] = hits
        if hits > 1:
            return web.Response(status=410, text="Single-use stream URL already consumed")
        cam_id = request.match_info["camera_id"]
        has_audio = self.state.flv_audio_by_camera.get(cam_id, False)
        return web.Response(
            status=200,
            content_type="video/x-flv",
            body=b"FLV\x01" + (b"AUDIO" if has_audio else b"VIDEO"),
        )


@asynccontextmanager
async def open_onboarding_env(
    tmp_path: Path,
    *,
    pending_ttl_sec: float = 600.0,
    tokens: dict[str, list[dict[str, Any]]] | None = None,
) -> AsyncIterator[tuple[OperatorSimulator, BridgeStorage, ClientSession, OperatorAccountService]]:
    """Start local OperatorSimulator, BridgeStorage, session, and onboarding service."""
    sim = OperatorSimulator()
    if tokens:
        sim.state.tokens.update(tokens)
    base_url = await sim.start()
    storage = BridgeStorage(tmp_path / "data")
    await storage.async_load_or_init()
    session = ClientSession()
    svc = OperatorAccountService(
        storage=storage,
        session=session,
        pending_ttl_sec=pending_ttl_sec,
        api_base_url=base_url,
    )
    try:
        yield sim, storage, session, svc
    finally:
        await svc.async_stop()
        await session.close()
        await sim.stop()
