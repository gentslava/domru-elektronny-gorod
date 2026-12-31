"""Milestone 2 tests: HA Companion mode, packaging contracts, setup atomicity, and 5.1.0 core."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
from unittest.mock import AsyncMock, MagicMock, patch

from aiohttp import ClientSession
from aiohttp.test_utils import TestClient, TestServer
import pytest

from myhome_bridge.account import build_confirmed_account, brand_hint_for_operator
from myhome_bridge.auth import BridgeAuth
from myhome_bridge.catalog import OperatorCameraCatalog
from myhome_bridge.companion_runtime import CompanionApplication
from myhome_bridge.config import BridgeConfig
from myhome_bridge.storage import BridgeStorage
from myhome_bridge.supervisor import render_go2rtc_config

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_entrypoint():
    path = _REPO_ROOT / "bridge" / "packaging" / "container_entrypoint.py"
    spec = importlib.util.spec_from_file_location("container_entrypoint", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["container_entrypoint"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_ha_app_config_and_compose_contracts() -> None:
    """HA App config.yaml avoids Supervisor discovery traps and port 8554 conflicts."""
    cfg_text = (
        _REPO_ROOT / "bridge" / "ha-app" / "domru_elektronny_gorod" / "config.yaml"
    ).read_text(encoding="utf-8")
    assert "discovery:" not in cfg_text
    assert 'slug: "domru_elektronny_gorod"' in cfg_text
    assert 'image: "ghcr.io/gentslava/domru-elektronny-gorod-app"' in cfg_text
    assert "host_network: false" in cfg_text
    assert "8080/tcp: null" in cfg_text
    assert "8554/tcp: null" in cfg_text
    assert "1984/tcp" not in cfg_text
    assert "backup: cold" in cfg_text
    assert "tmpfs: true" in cfg_text
    assert 'mode: "ha_companion"' in cfg_text

    compose_text = (_REPO_ROOT / "bridge" / "compose.yaml").read_text(encoding="utf-8")
    assert 'BRIDGE_HTTP_BIND: "0.0.0.0:8080"' in compose_text
    assert "${BRIDGE_HOST_BIND:-0.0.0.0}" in compose_text
    assert "read_only: true" in compose_text
    assert "cap_drop: [ALL]" in compose_text

    dockerfile_text = (_REPO_ROOT / "bridge" / "Dockerfile").read_text(encoding="utf-8")
    assert "BRIDGE_HTTP_BIND=0.0.0.0:8080" in dockerfile_text
    assert "python:3.14-slim-bookworm" in dockerfile_text
    assert "GO2RTC_IMAGE=alexxit/go2rtc:latest-slim" in dockerfile_text
    assert '".[fcm]"' in dockerfile_text
    assert "@sha256:" not in dockerfile_text
    assert "requirements-runtime.lock" not in dockerfile_text
    assert "aiomqtt" not in dockerfile_text


def test_entrypoint_dual_mode_strips_supervisor_tokens_and_allows_null_rtsp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Entrypoint supports ha_companion and standalone without crashing on null 8554."""
    ep = _load_entrypoint()
    opts = tmp_path / "options.json"
    opts.write_text(json.dumps({"mode": "ha_companion", "rtsp_public_host": ""}), encoding="utf-8")
    monkeypatch.setattr(
        ep, "supervisor_port_mappings", lambda _tok: {"8080/tcp": None, "8554/tcp": None}
    )

    env = ep.launch_environment(
        {
            "BRIDGE_HA_APP": "1",
            "SUPERVISOR_TOKEN": "sup-secret",
            "HASSIO_TOKEN": "legacy-secret",
        },
        options_path=opts,
    )
    assert "SUPERVISOR_TOKEN" not in env
    assert "HASSIO_TOKEN" not in env
    assert env["BRIDGE_MODE"] == "ha_companion"
    assert env["BRIDGE_INGRESS_ONLY"] == "true"
    assert env["BRIDGE_GO2RTC_API_LISTEN"] == ":1984"
    assert env["BRIDGE_RTSP_LISTEN"] == ":8554"

    opts.write_text(
        json.dumps({"mode": "standalone", "rtsp_public_host": "nas.local"}), encoding="utf-8"
    )
    env2 = ep.launch_environment(
        {"BRIDGE_HA_APP": "1", "SUPERVISOR_TOKEN": "sup-secret"}, options_path=opts
    )
    assert env2["BRIDGE_MODE"] == "standalone"
    assert env2["BRIDGE_GO2RTC_API_LISTEN"] == "127.0.0.1:1984"
    assert env2["BRIDGE_RTSP_LISTEN"] == "127.0.0.1:8554"
    assert env2["BRIDGE_RTSP_PUBLIC_HOST"] == "nas.local"

    opts.write_text(json.dumps({"mode": "invalid"}), encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported app mode"):
        ep.launch_environment({"BRIDGE_HA_APP": "1"}, options_path=opts)


def test_companion_go2rtc_yaml_contract() -> None:
    """Companion go2rtc config keeps default modules, allowlists ffmpeg, disables webrtc."""
    rendered = render_go2rtc_config(
        api_port=1984,
        api_username="",
        api_password="",
        rtsp_listen=":8554",
        rtsp_username="",
        rtsp_password="",
        companion_mode=True,
        api_listen=":1984",
    )
    assert "modules:" not in rendered
    assert "allow_paths:" in rendered
    assert '"ffmpeg"' in rendered
    assert "webrtc:" in rendered
    assert 'listen: ""' in rendered
    assert 'listen: ":1984"' in rendered
    assert 'listen: ":8554"' in rendered
    assert "password:" not in rendered


async def test_companion_runtime_health_and_ingress_gate(tmp_path: Path) -> None:
    """Companion runtime serves health and blocks non-Ingress access to status page."""
    cfg = BridgeConfig.from_env(
        {
            "BRIDGE_DATA_DIR": str(tmp_path / "data"),
            "BRIDGE_RUNTIME_DIR": str(tmp_path / "runtime"),
            "BRIDGE_HTTP_BIND": "127.0.0.1:0",
            "BRIDGE_MODE": "ha_companion",
            "BRIDGE_INGRESS_ENABLED": "true",
            "BRIDGE_INGRESS_ONLY": "true",
            "BRIDGE_TRUSTED_PROXY_IP": "127.0.0.1",
        }
    )
    app = CompanionApplication(cfg)
    fake_sup = MagicMock()
    fake_sup.is_running = True
    fake_sup.status = "running"
    fake_sup.go2rtc_version = "1.10.0"
    fake_sup.api_base_url = "http://127.0.0.1:1984"
    app.supervisor = fake_sup
    app.session = ClientSession()
    try:
        from aiohttp import web

        web_app = web.Application()
        web_app.router.add_get("/api/v1/health", app._handle_health)
        web_app.router.add_get("/", app._handle_status_page)
        async with TestClient(TestServer(web_app)) as client:
            health = await client.get("/api/v1/health")
            assert health.status == 200
            payload = await health.json()
            assert payload["mode"] == "ha_companion"
            assert payload["go2rtc_version"] == "1.10.0"

            denied = await client.get("/")
            assert denied.status == 403

            with patch.object(app, "_active_stream_count", AsyncMock(return_value=3)):
                ok = await client.get(
                    "/", headers={"X-Forwarded-Prefix": "/api/hassio_ingress/abc"}
                )
            assert ok.status == 200
            text = await ok.text()
            assert "HA Companion Media Engine" in text
            assert "1.10.0" in text
            assert ">3<" in text
    finally:
        await app.session.close()


async def test_headless_admin_password_file_and_erth_brand(tmp_path: Path) -> None:
    """Password file initializes admin cleanly without leaving bootstrap.secret behind."""
    pw_file = tmp_path / "admin.pw"
    pw_file.write_text("super-strong-pass-123\n", encoding="utf-8")
    cfg = BridgeConfig.from_env(
        {
            "BRIDGE_DATA_DIR": str(tmp_path / "data"),
            "BRIDGE_ADMIN_PASSWORD_FILE": str(pw_file),
        }
    )
    storage = BridgeStorage(cfg.data_dir)
    await storage.async_load_or_init()
    auth = BridgeAuth(cfg, storage)
    auth.ensure_bootstrap_secret()
    assert await auth.async_ensure_admin_from_password_file() is True
    assert storage.state.admin is not None
    assert storage.state.admin.username == "admin"
    assert not storage.bootstrap_path.exists()

    # Core 5.1.0 brand propagation: Дом.ру (operatorId=23) sends `| erth |` and `app_id=4`
    from myhome_core import UserAgent

    ua = UserAgent()
    assert brand_hint_for_operator(23) == "erth"
    acct = build_confirmed_account(
        account_id="A1",
        subscriber_id="S1",
        name="User",
        operator_id="23",
        last_places=None,
        access_token="tok",
        refresh_token=None,
        ua=ua,
    )
    assert acct.brand_hint == "erth"
    assert ua.app.app_id == 4
    assert "| erth |" in str(ua)


async def test_catalog_collects_linked_locks() -> None:
    """Catalog captures intercom locks alongside cameras with linked camera_id."""
    cat = OperatorCameraCatalog()
    client = MagicMock()
    client.http = MagicMock()
    client.http.user_agent = MagicMock(place_id="0")
    client.query_places = AsyncMock(
        return_value=[{"place": {"id": 10, "address": "Street 1", "operatorId": 23}}]
    )
    client.query_screens_settings = AsyncMock(return_value={})
    client.query_access_controls = AsyncMock(
        return_value=[
            {
                "id": 55,
                "name": "Main Door",
                "entrances": [
                    {
                        "id": 7,
                        "name": "Entrance 1",
                        "externalCameraId": "cam_55",
                        "allowOpen": True,
                    }
                ],
            }
        ]
    )
    client.query_sections = AsyncMock(return_value={"sections": []})
    client.query_cameras = AsyncMock(return_value=[])
    client.query_public_cameras = AsyncMock(return_value=[])

    await cat.async_refresh(client, expected_account_id="A1", expected_subscriber_id="S1")
    locks = cat.list_locks(place_id="10")
    assert len(locks) == 1
    assert locks[0].lock_id == "10_55_7"
    assert locks[0].camera_id == "cam_55"
    assert locks[0].operator_id == "23"
    assert cat.get_lock("10_55_7") == locks[0]
