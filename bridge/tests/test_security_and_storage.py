"""Tests for config, fail-closed storage, auth, CSRF, Ingress trust, and entrypoint."""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
import sys
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer
import pytest

from myhome_bridge.auth import SESSION_COOKIE, BridgeAuth
from myhome_bridge.config import BridgeConfig
from myhome_bridge.storage import BridgeStorage, StorageCorruptError

from ._helpers import async_build_bridge_stack


def test_config_defaults_and_optional_rtsp(tmp_path: Path) -> None:
    cfg = BridgeConfig.from_env({"BRIDGE_DATA_DIR": str(tmp_path)})
    assert cfg.http_host == "127.0.0.1"
    assert cfg.http_port == 8080
    assert cfg.rtsp_public_host is None
    assert cfg.rtsp_public_port == 8554
    assert cfg.ingress_enabled is False
    assert cfg.fixture_mode is False

    disabled = BridgeConfig.from_env(
        {"BRIDGE_DATA_DIR": str(tmp_path), "BRIDGE_RTSP_PUBLIC_PORT": ""}
    )
    assert disabled.rtsp_public_port is None
    assert disabled.rtsp_listen == "127.0.0.1:8554"


@pytest.mark.asyncio
async def test_storage_initial_fail_closed_and_shielded(tmp_path: Path) -> None:
    storage = BridgeStorage(tmp_path / "data")
    state = await storage.async_load_or_init()
    assert state.published_cameras == []
    assert state.admin is None
    assert (storage.state_path.stat().st_mode & 0o777) == 0o600

    # Shielded save survives outer cancellation once scheduled.
    state.published_cameras = ["cam_1"]
    save_task = asyncio.create_task(storage.async_save())
    await asyncio.sleep(0)
    save_task.cancel()
    await asyncio.gather(save_task, return_exceptions=True)
    await asyncio.sleep(0.05)
    reloaded = await BridgeStorage(tmp_path / "data").async_load_or_init()
    assert reloaded.published_cameras == ["cam_1"]

    # Corrupt state.json must fail closed and NOT overwrite existing file.
    storage.state_path.write_text("{corrupt", encoding="utf-8")
    with pytest.raises(StorageCorruptError):
        await BridgeStorage(tmp_path / "data").async_load_or_init()
    assert storage.state_path.read_text(encoding="utf-8") == "{corrupt"


@pytest.mark.asyncio
async def test_ingress_spoofing_and_setup_csrf_lifecycle(tmp_path: Path) -> None:
    stack = await async_build_bridge_stack(
        tmp_path, "http://127.0.0.1:1984", extra_env={"BRIDGE_INGRESS_ENABLED": "false"}
    )
    try:
        assert stack.auth.ensure_bootstrap_secret() is True
        secret = stack.storage.bootstrap_path.read_text(encoding="utf-8").strip()
        assert (stack.storage.bootstrap_path.stat().st_mode & 0o777) == 0o600
        async with TestClient(TestServer(stack.server.app)) as tc:
            spoof = await tc.get(
                "/api/v1/cameras",
                headers={"X-Ingress-Path": "/api/hassio_ingress/fake", "X-Forwarded-Prefix": "/x"},
            )
            assert spoof.status == 401
            bad_setup = await tc.post(
                "/api/v1/setup",
                json={"bootstrap_secret": "wrong", "username": "admin", "password": "password123"},
            )
            assert bad_setup.status == 403
            ok_setup = await tc.post(
                "/api/v1/setup",
                json={"bootstrap_secret": secret, "username": "admin", "password": "password123"},
            )
            assert ok_setup.status == 200
            assert (await ok_setup.json())["csrf_token"]
            assert not stack.storage.bootstrap_path.exists()
            assert (await tc.post("/api/v1/rtsp/rotate")).status == 403
    finally:
        await stack.session.close()


@pytest.mark.asyncio
async def test_readonly_token_restrictions_and_logout_restart(tmp_path: Path) -> None:
    stack = await async_build_bridge_stack(
        tmp_path, "http://127.0.0.1:1984", admin_password="password123"
    )
    try:
        stack.auth.add_read_token_hash("ro1", "readonly-token-value")
        ro_headers = {"Authorization": "Bearer readonly-token-value"}
        async with TestClient(TestServer(stack.server.app)) as tc:
            assert (
                await tc.get("/api/v1/cameras?include_credentials=1", headers=ro_headers)
            ).status == 403
            assert (
                await tc.get("/api/v1/nvr/frigate-config?include_credentials=1", headers=ro_headers)
            ).status == 403
            assert (await tc.get("/api/v1/cameras", headers=ro_headers)).status == 200
            login = await tc.post(
                "/api/v1/auth/login", json={"username": "admin", "password": "password123"}
            )
            csrf = (await login.json())["csrf_token"]
            jar_cookies = tc.session.cookie_jar.filter_cookies(tc.make_url("/"))
            saved_cookie = jar_cookies[SESSION_COOKIE].value
            assert (
                await tc.post("/api/v1/rtsp/rotate", headers={"X-Bridge-CSRF": csrf})
            ).status == 200
            assert (
                await tc.post("/api/v1/auth/logout", headers={"X-Bridge-CSRF": csrf})
            ).status == 200
        restarted_storage = BridgeStorage(stack.cfg.data_dir)
        await restarted_storage.async_load_or_init()
        assert BridgeAuth(stack.cfg, restarted_storage)._verify_cookie(saved_cookie) is None
    finally:
        await stack.session.close()


@pytest.mark.asyncio
async def test_trusted_ingress_proxy_priority(tmp_path: Path) -> None:
    stack = await async_build_bridge_stack(
        tmp_path,
        "http://127.0.0.1:1984",
        admin_password="password123",
        extra_env={
            "BRIDGE_INGRESS_ENABLED": "true",
            "BRIDGE_INGRESS_ONLY": "true",
            "BRIDGE_TRUSTED_PROXY_IP": "127.0.0.1",
        },
    )
    try:
        async with TestClient(TestServer(stack.server.app)) as tc:
            assert (await tc.get("/api/v1/cameras")).status == 403
            assert (await tc.get("/api/v1/health")).status == 200
            sess = await tc.get(
                "/api/v1/auth/session",
                headers={
                    "X-Forwarded-Prefix": "/api/hassio_ingress/new_tok",
                    "X-Ingress-Path": "/api/hassio_ingress/old_tok",
                },
            )
            assert sess.status == 200
            payload = await sess.json()
            assert payload["via_ingress"] is True
            assert payload["ingress_prefix"] == "/api/hassio_ingress/new_tok"
    finally:
        await stack.session.close()


def test_container_entrypoint_no_discovery_and_nullable_ports(tmp_path: Path) -> None:
    ep_path = Path(__file__).resolve().parents[1] / "packaging" / "container_entrypoint.py"
    spec = importlib.util.spec_from_file_location("bridge_entrypoint", ep_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["bridge_entrypoint"] = mod
    spec.loader.exec_module(mod)
    options_file = tmp_path / "options.json"
    options_file.write_text('{"mode": "ha_companion", "rtsp_public_host": ""}', encoding="utf-8")

    with patch.object(
        mod, "supervisor_port_mappings", return_value={"8080/tcp": None, "8554/tcp": None}
    ):
        env = mod.launch_environment(
            {
                "BRIDGE_HA_APP": "1",
                "SUPERVISOR_TOKEN": "super-secret",
                "HASSIO_TOKEN": "also-secret",
            },
            options_path=options_file,
        )
    assert "SUPERVISOR_TOKEN" not in env
    assert "HASSIO_TOKEN" not in env
    assert env["BRIDGE_INGRESS_ENABLED"] == "true"
    assert env["BRIDGE_INGRESS_ONLY"] == "true"
    assert env["BRIDGE_RTSP_PUBLIC_PORT"] == ""

    with patch.object(
        mod, "supervisor_port_mappings", return_value={"8080/tcp": None, "8554/tcp": 18554}
    ):
        with pytest.raises(ValueError, match="ha_companion"):
            mod.launch_environment(
                {"BRIDGE_HA_APP": "1", "SUPERVISOR_TOKEN": "tok"},
                options_path=options_file,
            )

    options_file.write_text('{"mode": "standalone", "rtsp_public_host": ""}', encoding="utf-8")
    with patch.object(
        mod, "supervisor_port_mappings", return_value={"8080/tcp": None, "8554/tcp": 18554}
    ):
        mapped = mod.launch_environment(
            {"BRIDGE_HA_APP": "1", "SUPERVISOR_TOKEN": "tok"},
            options_path=options_file,
        )
    assert mapped["BRIDGE_RTSP_PUBLIC_PORT"] == "18554"
    assert mapped["BRIDGE_RTSP_LISTEN"] == ":8554"
