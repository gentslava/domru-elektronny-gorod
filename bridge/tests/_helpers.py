"""Shared test builders and TCP app helpers for bridge test suites."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
import importlib.util
from pathlib import Path
import sys
from typing import Any

from aiohttp import ClientSession, CookieJar, web

from myhome_bridge.auth import BridgeAuth, hash_password
from myhome_bridge.config import BridgeConfig
from myhome_bridge.go2rtc_client import Go2RtcClient
from myhome_bridge.media_proxy import ScopedMediaProxy
from myhome_bridge.server import BridgeHttpServer
from myhome_bridge.storage import AdminAccount, BridgeStorage
from myhome_bridge.streams import BridgeStreamManager, CameraDescriptor


class FakeSupervisor:
    """Minimal stand-in for Go2RtcSupervisor in unit tests."""

    is_running = True
    status = "running"
    api_base_url = "http://127.0.0.1:1984"
    api_username = "api"
    api_password = "secret"
    go2rtc_version: str | None = None
    restarted: tuple[str, str] | None = None

    async def async_restart_with_credentials(
        self, session: ClientSession, *, rtsp_username: str, rtsp_password: str
    ) -> None:
        self.restarted = (rtsp_username, rtsp_password)


@dataclass
class BridgeTestStack:
    """Bundled bridge runtime components for unit and HTTP tests."""

    cfg: BridgeConfig
    storage: BridgeStorage
    auth: BridgeAuth
    streams: BridgeStreamManager
    proxy: ScopedMediaProxy
    server: BridgeHttpServer
    session: ClientSession
    supervisor: FakeSupervisor


async def start_tcp_app(app: web.Application) -> tuple[web.AppRunner, str]:
    """Start an aiohttp test application and return runner + bound loopback base URL."""
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site.port or int(runner.addresses[0][1])
    return runner, f"http://127.0.0.1:{port}"


async def default_source_provider(camera_id: str) -> str:
    """Return a deterministic fake upstream FLV source URL."""
    return f"http://127.0.0.1:9999/flv/{camera_id}?token=abc"


async def _init_storage_and_auth(
    tmp_path: Path,
    extra_env: dict[str, str] | None,
    admin_password: str | None,
) -> tuple[BridgeConfig, BridgeStorage, BridgeAuth]:
    cfg = BridgeConfig.from_env(
        {
            "BRIDGE_DATA_DIR": str(tmp_path / "data"),
            "BRIDGE_RUNTIME_DIR": str(tmp_path / "runtime"),
            "BRIDGE_HTTP_BIND": "127.0.0.1:0",
            "BRIDGE_RTSP_PUBLIC_HOST": "192.168.1.50",
            "BRIDGE_RTSP_PUBLIC_PORT": "18554",
            **(extra_env or {}),
        }
    )
    storage = BridgeStorage(cfg.data_dir)
    await storage.async_load_or_init()
    if admin_password is not None:
        salt_hex, hash_hex = await hash_password(admin_password)
        storage.state.admin = AdminAccount("admin", salt_hex, hash_hex)
    return cfg, storage, BridgeAuth(cfg, storage)


async def async_build_bridge_stack(
    tmp_path: Path,
    go2rtc_url: str,
    *,
    extra_env: dict[str, str] | None = None,
    cameras: list[CameraDescriptor] | None = None,
    admin_password: str | None = None,
    api_username: str = "api",
    api_password: str = "secret",
    cookie_jar: CookieJar | None = None,
    source_provider: Callable[[str], Awaitable[str]] | None = None,
) -> BridgeTestStack:
    """Build an initialized config/storage/auth/streams/proxy/http test stack."""
    cfg, storage, auth = await _init_storage_and_auth(tmp_path, extra_env, admin_password)
    session = ClientSession(cookie_jar=cookie_jar)
    client = Go2RtcClient(base_url=go2rtc_url, session=session)
    streams = BridgeStreamManager(
        storage=storage,
        client=client,
        source_provider=source_provider or default_source_provider,
        refresh_interval=1500.0,
    )
    streams.register_cameras(cameras or [CameraDescriptor("cam1", "Cam 1", True)])
    proxy = ScopedMediaProxy(
        auth=auth,
        streams=streams,
        session=session,
        api_base_url=go2rtc_url,
        api_username=api_username,
        api_password=api_password,
    )
    sup = FakeSupervisor()
    server = BridgeHttpServer(
        config=cfg,
        storage=storage,
        auth=auth,
        supervisor=sup,  # type: ignore[arg-type]
        streams=streams,
        media_proxy=proxy,
    )
    return BridgeTestStack(cfg, storage, auth, streams, proxy, server, session, sup)


def load_script_module(name: str, filename: str) -> Any:
    """Load a helper module from bridge/scripts cleanly without mutating working files."""
    scripts_dir = str(Path(__file__).resolve().parents[1] / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    spec = importlib.util.spec_from_file_location(name, Path(scripts_dir) / filename)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod
