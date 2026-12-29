"""Tests for the HA-free `_core` / `myhome_core` package and HA adapters."""

from __future__ import annotations

import importlib.metadata
import json
import logging
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiohttp import ClientError, ClientResponse, ClientResponseError, RequestInfo
from multidict import CIMultiDict, CIMultiDictProxy
from pytest_homeassistant_custom_component.common import MockConfigEntry
from yarl import URL

from custom_components.elektronny_gorod import _core, const as eg_const
from custom_components.elektronny_gorod._core import (
    CoreHTTP,
    CoreOperatorClient,
    OperatorMessageError,
    OperatorResponseError,
    ServicePipeBlockError,
    Time,
    UserAgent,
    async_query_temporal_code,
    brand_for_operator,
    brand_for_places,
    capped_exponential_backoff,
    collect_cameras_for_places,
    collect_locks_for_place,
    collect_place_cameras,
    dedupe_by_id,
    hash_password,
    hash_password_timestamp,
    is_temporal_code_unavailable_error,
    normalize_login,
    parse_place_screens,
    parse_temporal_code_payload,
    redact,
    redact_path,
    redact_secrets_in_text,
)
from custom_components.elektronny_gorod._core.helpers import append_unique, contains
from custom_components.elektronny_gorod.api import ElektronnyGorodAPI
from custom_components.elektronny_gorod.const import DOMAIN
from custom_components.elektronny_gorod.coordinator import (
    ElektronnyGorodUpdateCoordinator,
)
from custom_components.elektronny_gorod.http import HTTP

_REPO_ROOT = Path(__file__).resolve().parents[1]
_CORE_DIR = _REPO_ROOT / "custom_components" / "elektronny_gorod" / "_core"
_RUNTIME_DEPS = (
    "aiohttp",
    "yarl",
    "aiohappyeyeballs",
    "aiosignal",
    "attrs",
    "frozenlist",
    "idna",
    "multidict",
    "propcache",
)


def _resp(
    status: int = 200,
    payload: Any = None,
    *,
    headers: dict[str, str] | None = None,
    raw_body: bytes | None = None,
    url: str = "https://myhome.proptech.ru/rest/v1/ok",
) -> MagicMock:
    response = MagicMock(spec=ClientResponse)
    response.status = status
    response.ok = 200 <= status < 300
    response.method = "GET"
    response.url = URL(url)
    response.reason = "OK" if response.ok else "ERR"
    response.headers = headers or {}
    response.json = AsyncMock(return_value=payload)
    response.read = AsyncMock(return_value=raw_body or b"")
    response.release = MagicMock()
    response.close = MagicMock()
    return response


def _status_err(status: int, payload: Any = None) -> OperatorResponseError:
    return OperatorResponseError(
        status,
        method="GET",
        endpoint="/rest/v1/ok",
        error_body=payload if isinstance(payload, dict) else None,
    )


def _copy_non_ha_deps(target_site: Path) -> None:
    target_site.mkdir(parents=True, exist_ok=True)
    for pkg in _RUNTIME_DEPS:
        dist = importlib.metadata.distribution(pkg)
        for rel in dist.files or ():
            src = Path(str(dist.locate_file(rel)))
            if not src.exists() or src.is_dir():
                continue
            dst = target_site / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)


def test_core_imports_without_homeassistant_or_probatio(tmp_path: Path) -> None:
    """`myhome_core` imports and instantiates cleanly with zero HA or probatio."""
    pkg_root = tmp_path / "pkg"
    deps_dir = tmp_path / "deps"
    shutil.copytree(_CORE_DIR, pkg_root / "myhome_core")
    _copy_non_ha_deps(deps_dir)
    script = (
        "import importlib.util, myhome_core\n"
        "assert importlib.util.find_spec('homeassistant') is None\n"
        "assert importlib.util.find_spec('probatio') is None\n"
        "assert importlib.util.find_spec('custom_components') is None\n"
        "ua = myhome_core.UserAgent()\n"
        "http = myhome_core.CoreHTTP(lambda: None, ua, None, None, None)\n"
        "client = myhome_core.CoreOperatorClient(http)\n"
        "assert myhome_core.hash_password('secret')\n"
        "assert myhome_core.Time().get_timestamp().endswith('Z')\n"
        "assert client.http is http\n"
    )
    base_py = getattr(sys, "_base_executable", sys.executable)
    env = {"PATH": "", "PYTHONPATH": f"{pkg_root}:{deps_dir}"}
    result = subprocess.run(
        [base_py, "-S", "-c", script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout


async def test_http_late_async_get_clientsession_monkeypatch(hass, monkeypatch) -> None:
    """Patched `http.async_get_clientsession` works even when patched after init."""
    http = HTTP(hass, UserAgent(), "tok-secret", "ref-secret", "1")
    mock_session = MagicMock()
    mock_session.get = AsyncMock(return_value=_resp(200, {"data": []}))
    patched = MagicMock(return_value=mock_session)
    monkeypatch.setattr(
        "custom_components.elektronny_gorod.http.async_get_clientsession", patched
    )

    resp = await http.get("/rest/v3/subscriber-places")

    assert isinstance(resp, ClientResponse) and resp.status == 200
    patched.assert_called_once_with(hass)
    assert mock_session.get.await_args.kwargs["headers"]["authorization"] == "Bearer tok-secret"


async def test_api_monkeypatch_targets_and_const_compatibility(hass, monkeypatch) -> None:
    """`APP_VERSION`, `UserAgent` round-trip, and late `api.*` patches keep working."""
    assert eg_const.APP_VERSION == _core.APP_VERSION
    ua = UserAgent()
    ua.place_id = "42"
    restored = UserAgent()
    restored.from_json(ua.json())
    assert restored.json() == ua.json()
    assert restored.app_version == _core.APP_VERSION
    assert str(_core.APP_VERSION["name"]) in str(ua)

    api = ElektronnyGorodAPI(hass, ua, "tok", "ref", "1")
    monkeypatch.setattr(
        api.http,
        "get",
        AsyncMock(
            side_effect=[
                _resp(200, {"data": [{"id": 10, "subscriber": {"id": 99}}]}),
                _resp(200, {"data": [{"id": 1}]}),
                _resp(200, {"data": [{"id": 2}]}),
                _resp(200, {"sections": []}),
                _resp(200, {"screens": []}),
                _resp(200, {"data": [{"id": 3}]}),
            ]
        ),
    )
    assert (await api.query_places())[0]["id"] == 10
    assert (await api.query_cameras("10"))[0]["id"] == 1
    assert (await api.query_public_cameras("10"))[0]["id"] == 2
    assert await api.query_sections("10") == {"sections": []}
    assert await api.query_screens_settings("10") == {"screens": []}
    assert (await api.query_access_controls("10"))[0]["id"] == 3

    monkeypatch.setattr(api, "query_places", AsyncMock(return_value=[{"subscriber": {"id": 7}}]))
    assert await api.query_login_subscriber() == {"id": 7}


async def test_fetch_camera_stream_strict_vs_ha_query_camera_stream(hass, caplog) -> None:
    """`fetch_camera_stream` propagates errors without leaking URL; HA wrapper returns None."""
    secret_url = "https://stream.invalid/super-secret-stream-token/live.flv"
    api = ElektronnyGorodAPI(hass, UserAgent(), "tok", "ref", "1")
    api.http.get = AsyncMock(return_value=_resp(200, {"data": {"URL": secret_url}}))
    with caplog.at_level(logging.DEBUG):
        assert await api.fetch_camera_stream("cam-1") == secret_url
    assert secret_url not in caplog.text

    api.http.get = AsyncMock(return_value=_resp(200, {"data": {}}))
    assert await api.fetch_camera_stream("cam-1") is None
    api.http.get = AsyncMock(return_value=_resp(200, None))
    assert await api.fetch_camera_stream("cam-1") is None

    req_info = RequestInfo(URL("https://myhome.proptech.ru/"), "GET", CIMultiDictProxy(CIMultiDict()))
    for exc in (
        ClientResponseError(req_info, (), status=401),
        ServicePipeBlockError(403, request_id="sp-123456"),
        ClientError("network_down"),
    ):
        api.http.get = AsyncMock(side_effect=exc)
        with pytest.raises(type(exc)):
            await api.fetch_camera_stream("cam-1")
        assert await api.query_camera_stream("cam-1") is None


async def test_core_http_standalone_default_logger_and_waf(caplog) -> None:
    """Standalone `CoreHTTP` works with default logger, binary reads, and WAF checks."""
    session = MagicMock()
    session.get = AsyncMock(
        side_effect=[
            _resp(200, raw_body=b"bin-ok"),
            _resp(
                403,
                headers={"Content-Type": "text/html"},
                raw_body=b"<html>if you are not a bot</html>",
            ),
            _resp(404, payload={}),
        ]
    )
    http = CoreHTTP(lambda: session, UserAgent(), "secret-tok-123", None, "1")
    with caplog.at_level(logging.DEBUG):
        assert await http.get("/rest/v1/blob", binary=True) == b"bin-ok"
        with pytest.raises(ServicePipeBlockError):
            await http.get("/rest/v1/blocked")
        with pytest.raises(ClientError):
            await http.get("/rest/v1/missing", binary=True)
    assert "secret-tok-123" not in caplog.text


def _place10_fixture() -> dict[str, Any]:
    return {
        "screens": {
            "screens": [
                {"type": "PUBLIC_CAMERAS", "hidden": [{"id": "cam_pub_hidden"}]},
                {"type": "ACCESS_CONTROLS", "hidden": [{"id": 110}]},
            ]
        },
        "ac": [
            {
                "id": 101,
                "name": "P10 Entrance",
                "entrances": [{"id": 11, "name": "Door 10", "externalCameraId": "cam_shared_1"}],
            },
            {"id": 102, "name": "Bad", "entrances": ["not-a-dict"]},
        ],
        "sections": {"sections": []},
        "cameras": [{"id": "cam_place_10", "name": "Place 10"}],
        "public": [
            {"externalCameraId": "cam_shared_2", "name": "Shared2 Pub"},
            {"externalCameraId": "cam_pub_hidden", "name": "Hidden Pub"},
        ],
    }


def _place20_fixture() -> dict[str, Any]:
    neighbor_ent = {
        "externalCameraId": "cam_neighbor",
        "name": "Neighbor",
        "accessControlId": 303,
        "allowVideo": True,
        "serviceActivated": True,
        "videoDownloadAvailable": True,
    }
    return {
        "screens": {
            "screens": [
                {"type": "NEIGHBOR_CAMERAS", "hidden": [{"type": "NEIGHBORING_ENTRANCE", "id": 303}]}
            ]
        },
        "ac": [
            {
                "id": 202,
                "name": "P20 Entrance",
                "entrances": [{"id": 22, "name": "Door 20", "externalCameraId": "cam_shared_2"}],
            }
        ],
        "sections": {
            "sections": [
                {
                    "type": "ACCESS_CONTROL_CAMERA",
                    "entities": [neighbor_ent, {"externalCameraId": None, "allowVideo": True}],
                }
            ]
        },
        "cameras": [],
        "public": [{"externalCameraId": "cam_shared_1", "name": "Shared1 Pub"}],
    }


def _dual_place_fixtures() -> dict[str, dict[str, Any]]:
    return {"10": _place10_fixture(), "20": _place20_fixture()}


def _mock_dual_api(order: list[str], data: dict[str, dict[str, Any]]) -> tuple[MagicMock, UserAgent]:
    ua = UserAgent()
    ua.place_id = "999"
    api = MagicMock()
    api.http = MagicMock()
    api.http.user_agent = ua
    places = [
        {
            "subscriber": {"id": "S1", "accountId": "A1", "name": "Test"},
            "place": {"id": int(pid), "address": f"Addr {pid}", "operatorId": 1},
        }
        for pid in order
    ]
    api.query_places = AsyncMock(return_value=places)
    api.query_screens_settings = AsyncMock(side_effect=lambda pid: data[str(pid)]["screens"])
    api.query_access_controls = AsyncMock(side_effect=lambda pid: data[str(pid)]["ac"])
    api.query_sections = AsyncMock(side_effect=lambda pid: data[str(pid)]["sections"])
    api.query_cameras = AsyncMock(side_effect=lambda pid: data[str(pid)]["cameras"])
    api.query_public_cameras = AsyncMock(side_effect=lambda pid: data[str(pid)]["public"])
    api.query_balance = AsyncMock(return_value={"amount": 100})
    api.query_dnd_settings = AsyncMock(return_value=[])
    return api, ua


@pytest.mark.parametrize("order", [["10", "20"], ["20", "10"]])
async def test_two_address_both_orders_equivalence_and_membership(hass, order: list[str]) -> None:
    """`_core` discovery matches HA coordinator in both orders, preserves place membership, and leaves UA untouched."""
    fixtures = _dual_place_fixtures()
    ha_api, _ = _mock_dual_api(order, fixtures)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "access_token": "tok",
            "refresh_token": "ref",
            "operator_id": 1,
            "user_agent": json.dumps(UserAgent().json()),
        },
    )
    entry.add_to_hass(hass)
    with patch(
        "custom_components.elektronny_gorod.coordinator.ElektronnyGorodAPI",
        return_value=ha_api,
    ):
        coord = ElektronnyGorodUpdateCoordinator(hass, entry=entry)
    ha_data = await coord._async_update_data()

    core_api, core_ua = _mock_dual_api(order, fixtures)
    all_entries, core_deduped, core_failed = await collect_cameras_for_places(core_api, order)

    assert core_ua.place_id == "999"
    assert core_failed == set(ha_data.get("screens_failed_places", [])) == set()
    by_id_ha = {str(cam["id"]): {**cam, "place_id": str(cam["place_id"])} for cam in ha_data["cameras"]}
    by_id_core = {str(cam["id"]): cam for cam in core_deduped}
    assert by_id_core == by_id_ha
    assert by_id_core["cam_shared_1"]["source"] == "intercom"
    assert by_id_core["cam_shared_1"]["place_id"] == "10"
    assert by_id_core["cam_shared_2"]["source"] == "intercom"
    assert by_id_core["cam_shared_2"]["place_id"] == "20"
    assert by_id_core["cam_neighbor"]["archive"] is True
    assert by_id_core["cam_neighbor"]["hidden"] is True
    assert {(e["place_id"], e["id"]) for e in all_entries} >= {
        ("10", "cam_shared_1"),
        ("20", "cam_shared_1"),
        ("10", "cam_shared_2"),
        ("20", "cam_shared_2"),
    }
    assert core_api.query_screens_settings.await_count == 2
    assert core_api.query_access_controls.await_count == 2


async def test_core_cameras_partial_failures_and_auth_propagation() -> None:
    """Partial errors degrade per place/section; 401/WAF propagate when `raise_auth=True`."""
    bad_screens = parse_place_screens(["not-a-dict"])
    assert bad_screens.failed is True
    missing_key = parse_place_screens({"other": []})
    assert missing_key.failed is True
    bad_hidden = parse_place_screens({"screens": [{"type": "NEIGHBOR_CAMERAS", "hidden": "x"}]})
    assert bad_hidden.failed is True

    client = MagicMock()
    client.query_screens_settings = AsyncMock(side_effect=ClientError("screens_down"))
    client.query_access_controls = AsyncMock(return_value=[{"id": 1, "name": 12.5, "externalCameraId": "c1"}])
    client.query_sections = AsyncMock(side_effect=ClientError("sections_down"))
    client.query_cameras = AsyncMock(return_value="not-a-list")
    client.query_public_cameras = AsyncMock(return_value=[])
    entries, screens = await collect_place_cameras(client, "55", raise_auth=False)
    assert screens.failed is True
    assert [e["id"] for e in entries] == ["c1"]

    client.query_screens_settings = AsyncMock(side_effect=ServicePipeBlockError(403))
    with pytest.raises(ServicePipeBlockError):
        await collect_cameras_for_places(client, ["55"], raise_auth=True)

    client.query_screens_settings = AsyncMock(return_value={})
    client.query_access_controls = AsyncMock(side_effect=_status_err(401))
    with pytest.raises(ClientError):
        await collect_cameras_for_places(client, ["55"], raise_auth=True)


async def test_core_auth_refusals_contract_variants_and_no_leak(caplog) -> None:
    """`CoreOperatorClient` handles 200/204/300/307/403/406/3002/WAF without leaking PII."""
    session = MagicMock()
    client = CoreOperatorClient(CoreHTTP(lambda: session, UserAgent(), None, None, "1"))
    with pytest.raises(ValueError, match="missing_phone"):
        await client.verify_password("ts", "h1", "h2")

    secret_phone = "9991112233"
    secret_code = "654321"
    with caplog.at_level(logging.WARNING):
        client.http.get = AsyncMock(return_value=_resp(200, {}))
        assert await client.query_contracts(secret_phone) == {"password": True, "contracts": []}

        client.http.get = AsyncMock(return_value=_resp(307, {"operatorId": 2, "address": "St 1", "accountId": None}))
        single = await client.query_contracts("999/1?2#3")
        assert single["single"] is True and single["contracts"][0]["operatorId"] == 2

        client.http.get = AsyncMock(return_value=_resp(204, None))
        with pytest.raises(ValueError, match="unregistered"):
            await client.query_contracts(secret_phone)

        client.http.post = AsyncMock(side_effect=_status_err(406, {"errorCode": "3002"}))
        with pytest.raises(ValueError, match="invalid_code"):
            await client.verify_sms_code({"operatorId": 1, "subscriberId": 5}, secret_code)

        client.http.post = AsyncMock(side_effect=_status_err(403, {"errorMessage": "Доступ\n запрещён"}))
        with pytest.raises(OperatorMessageError) as msg_err:
            await client.request_sms_code({"operatorId": 1, "address": "Addr"})
        assert msg_err.value.message == "Доступ запрещён"

        client.http.get = AsyncMock(
            return_value=_resp(200, {"data": [{"subscriber": {"id": 1}}, {"subscriber": {"id": 2}}]})
        )
        with pytest.raises(ValueError, match="unknown_account"):
            await client.query_login_subscriber()

    assert redact_path("/auth/v2/login/999%2F1") == "/auth/v2/login/***"
    assert secret_phone not in caplog.text
    assert secret_code not in caplog.text


def test_core_pure_helpers_time_and_tuple_redaction() -> None:
    """Pure `_core` helpers, timestamps, and tuple redaction stay functional."""
    items = [{"id": "a"}]
    assert contains(items, lambda x: x["id"] == "a") is True
    append_unique(items, {"id": "a"})
    append_unique(items, {"id": "b"})
    assert [x["id"] for x in items] == ["a", "b"]
    assert dedupe_by_id([{"id": ""}, {"id": "1"}, {"id": "1"}]) == [{"id": "1"}]
    assert normalize_login("+7 (999) 111-22-33") == "9991112233"
    assert normalize_login("9991112233") == "9991112233"
    assert normalize_login("contract-id") == "contract-id"
    assert len(hash_password("pw")) > 0
    assert len(hash_password_timestamp("u", "pw", "t")) == 32
    assert capped_exponential_backoff(0, 1.0, 10.0) == 1.0
    assert capped_exponential_backoff(10, 1.0, 10.0, max_exponent=5) == 10.0
    t = Time()
    assert t.get_timestamp().endswith("Z")
    assert len(t.get_simpletime()) == 14
    assert redact((1, {"password": "secret"})) == (1, {"password": "***"})
    assert redact_secrets_in_text(
        "https://api.telegram.org/bot123456:AAH_secret_tok/sendPhoto"
    ) == "https://api.telegram.org/bot<REDACTED>/sendPhoto"
    assert redact_path(
        "https://api.telegram.org/bot999:tok_xyz/getUpdates?timeout=30"
    ) == "https://api.telegram.org/bot<REDACTED>/getUpdates?timeout=30"


async def test_core_brand_and_intercom_helpers() -> None:
    """`_core.brand` and `_core.intercom_api` work cleanly without Home Assistant."""
    assert brand_for_operator(1) is _core.MY_HOME
    assert brand_for_operator(23) is _core.SMART_DOMRU
    assert brand_for_operator("null") is None
    assert brand_for_places([{"place": {"operatorId": 23}}]) is _core.SMART_DOMRU
    assert (
        brand_for_places([{"place": {"operatorId": 1}}, {"place": {"operatorId": 23}}])
        is None
    )

    ua = UserAgent()
    ua.brand = _core.SMART_DOMRU
    assert "| erth |" in str(ua)
    assert "9.13.0" in str(ua)
    assert ua.app.fcm_project_id == "myhome-3b9cc"

    locks = collect_locks_for_place(
        "10",
        [{"id": 1, "name": "AC1", "entrances": [{"id": 2, "name": "E2", "allowOpen": True}]}],
        {"2"},
    )
    assert locks == [{
        "place_id": "10",
        "access_control_id": 1,
        "entrance_id": 2,
        "name": "E2",
        "ac_name": "AC1",
        "openable": True,
        "hidden": True,
    }]

    session = MagicMock()
    client = CoreOperatorClient(CoreHTTP(lambda: session, ua, "tok", None, "23"))
    client.http.get = AsyncMock(side_effect=[
        b"\xff\xd8jpg",
        _resp(200, [{"accessControlId": 77, "code": "12345", "type": "BEWARD"}]),
    ])
    assert await client.query_intercom_snapshot("10", "77", "2") == b"\xff\xd8jpg"
    raw_code = await async_query_temporal_code(client.http, 77)
    assert parse_temporal_code_payload(raw_code) == {
        "code": "12345",
        "type": "BEWARD",
        "update_date": None,
    }
    assert is_temporal_code_unavailable_error(_status_err(500, {"errorCode": "6000"}))
    assert not is_temporal_code_unavailable_error(_status_err(500, {"errorCode": "9999"}))
