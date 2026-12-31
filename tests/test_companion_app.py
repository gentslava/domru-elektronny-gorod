"""Tests for HA OS Companion App live detection, 1-click wiring, and routing fixes."""

from __future__ import annotations

import socket
import sys
import types
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.elektronny_gorod.companion_app import (
    CompanionAppInfo,
    async_detect_companion_app,
)
from custom_components.elektronny_gorod.config_flow import (
    ElektronnyGorodConfigFlow,
)
from custom_components.elektronny_gorod.const import (
    CONF_GO2RTC_BASE_URL,
    CONF_GO2RTC_KEEP_WARM,
    CONF_GO2RTC_KEEP_WARM_HIDDEN,
    CONF_GO2RTC_PASSWORD,
    CONF_GO2RTC_RTSP_HOST,
    CONF_GO2RTC_USERNAME,
    CONF_USE_GO2RTC,
    DOMAIN,
)
from custom_components.elektronny_gorod.go2rtc import (
    Go2RtcValidationResult,
    read_go2rtc_call_settings,
)
from custom_components.elektronny_gorod.sip.bridge import AudioBridge, detect_lan_ip


class _FakeSupervisorError(Exception):
    pass


def _fake_hassio_module(
    addons_list: list[SimpleNamespace] | Exception,
    addon_info_map: dict[str, SimpleNamespace] | None = None,
) -> types.ModuleType:
    mod = types.ModuleType("homeassistant.components.hassio")
    mod.SupervisorError = _FakeSupervisorError  # type: ignore[attr-defined]
    client = SimpleNamespace(
        addons=SimpleNamespace(
            list=AsyncMock(side_effect=addons_list)
            if isinstance(addons_list, Exception)
            else AsyncMock(return_value=addons_list),
            addon_info=AsyncMock(
                side_effect=lambda slug: (addon_info_map or {})[slug]
            ),
        )
    )
    mod.get_supervisor_client = MagicMock(return_value=client)  # type: ignore[attr-defined]
    return mod


async def test_detect_companion_app_non_hassio_returns_none(hass: HomeAssistant) -> None:
    assert await async_detect_companion_app(hass) is None


async def test_detect_companion_app_handles_import_and_supervisor_errors(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    hass.config.components.add("hassio")
    monkeypatch.setitem(sys.modules, "homeassistant.components.hassio", None)
    assert await async_detect_companion_app(hass) is None

    err_mod = _fake_hassio_module(_FakeSupervisorError("boom"))
    monkeypatch.setitem(sys.modules, "homeassistant.components.hassio", err_mod)
    assert await async_detect_companion_app(hass) is None


async def test_detect_companion_app_matching_and_endpoints(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    hass.config.components.add("hassio")

    # Empty list and unrelated add-ons
    empty_mod = _fake_hassio_module([SimpleNamespace(slug="core_ssh", state="started")])
    monkeypatch.setitem(sys.modules, "homeassistant.components.hassio", empty_mod)
    assert await async_detect_companion_app(hass) is None

    # Stopped local + started repo-prefixed: prefers started
    addons = [
        SimpleNamespace(slug="local_domru_elektronny_gorod", state="stopped"),
        SimpleNamespace(slug="a1b2c3d4_domru_elektronny_gorod", state="started"),
    ]
    info_map = {
        "a1b2c3d4_domru_elektronny_gorod": SimpleNamespace(
            state="started",
            host_network=False,
            hostname="a1b2c3d4-domru-elektronny-gorod",
        )
    }
    mod = _fake_hassio_module(addons, info_map)
    monkeypatch.setitem(sys.modules, "homeassistant.components.hassio", mod)
    detected = await async_detect_companion_app(hass)
    assert detected == CompanionAppInfo(
        slug="a1b2c3d4_domru_elektronny_gorod",
        state="started",
        host="a1b2c3d4-domru-elektronny-gorod",
        base_url="http://a1b2c3d4-domru-elektronny-gorod:1984",
        rtsp_host="a1b2c3d4-domru-elektronny-gorod",
        is_running=True,
    )

    # Host network returns 127.0.0.1; stopped exact slug falls back cleanly
    stopped_mod = _fake_hassio_module(
        [SimpleNamespace(slug="domru_elektronny_gorod", state="stopped")],
        {
            "domru_elektronny_gorod": SimpleNamespace(
                state="stopped", host_network=True, hostname="ignored"
            )
        },
    )
    monkeypatch.setitem(sys.modules, "homeassistant.components.hassio", stopped_mod)
    stopped = await async_detect_companion_app(hass)
    assert stopped is not None
    assert stopped.host == "127.0.0.1"
    assert stopped.base_url == "http://127.0.0.1:1984"
    assert stopped.is_running is False

    # Missing hostname falls back to slug with hyphens; blank host falls back to slug too
    no_host_mod = _fake_hassio_module(
        [SimpleNamespace(slug="local_domru_elektronny_gorod", state="started")],
        {
            "local_domru_elektronny_gorod": SimpleNamespace(
                state="started", host_network=False, hostname=""
            )
        },
    )
    monkeypatch.setitem(sys.modules, "homeassistant.components.hassio", no_host_mod)
    no_host = await async_detect_companion_app(hass)
    assert no_host is not None
    assert no_host.host == "local-domru-elektronny-gorod"

    blank_mod = _fake_hassio_module(
        [SimpleNamespace(slug="domru_elektronny_gorod", state="started")],
        {
            "domru_elektronny_gorod": SimpleNamespace(
                state="started", host_network=False, hostname="   "
            )
        },
    )
    monkeypatch.setitem(sys.modules, "homeassistant.components.hassio", blank_mod)
    assert await async_detect_companion_app(hass) is not None

    ipv6_mod = _fake_hassio_module(
        [SimpleNamespace(slug="domru_elektronny_gorod", state="started")],
        {
            "domru_elektronny_gorod": SimpleNamespace(
                state="started", host_network=False, hostname="fd00::1"
            )
        },
    )
    monkeypatch.setitem(sys.modules, "homeassistant.components.hassio", ipv6_mod)
    ipv6 = await async_detect_companion_app(hass)
    assert ipv6 is not None and ipv6.base_url == "http://[fd00::1]:1984"

    # Standalone-mode app is skipped and cannot shadow a repo-prefixed ha_companion instance.
    standalone_only = _fake_hassio_module(
        [SimpleNamespace(slug="local_domru_elektronny_gorod", state="started")],
        {
            "local_domru_elektronny_gorod": SimpleNamespace(
                state="started",
                host_network=False,
                hostname="local-domru-elektronny-gorod",
                options={"mode": "standalone"},
            )
        },
    )
    monkeypatch.setitem(sys.modules, "homeassistant.components.hassio", standalone_only)
    assert await async_detect_companion_app(hass) is None

    mixed_mod = _fake_hassio_module(
        [
            SimpleNamespace(slug="local_domru_elektronny_gorod", state="started"),
            SimpleNamespace(slug="a1b2c3d4_domru_elektronny_gorod", state="started"),
        ],
        {
            "local_domru_elektronny_gorod": SimpleNamespace(
                state="started",
                host_network=False,
                hostname="local-domru-elektronny-gorod",
                options={"mode": "standalone"},
            ),
            "a1b2c3d4_domru_elektronny_gorod": SimpleNamespace(
                state="started",
                host_network=False,
                hostname="a1b2c3d4-domru-elektronny-gorod",
                options={"mode": "ha_companion"},
            ),
        },
    )
    monkeypatch.setitem(sys.modules, "homeassistant.components.hassio", mixed_mod)
    picked = await async_detect_companion_app(hass)
    assert picked is not None and picked.slug == "a1b2c3d4_domru_elektronny_gorod"


async def test_config_flow_companion_app_menu_and_one_click(hass: HomeAssistant) -> None:
    app = CompanionAppInfo(
        slug="a1b2c3d4_domru_elektronny_gorod",
        state="started",
        host="a1b2c3d4-domru-elektronny-gorod",
        base_url="http://a1b2c3d4-domru-elektronny-gorod:1984",
        rtsp_host="a1b2c3d4-domru-elektronny-gorod",
        is_running=True,
    )
    flow = ElektronnyGorodConfigFlow()
    flow.hass = hass
    flow.context = {"source": config_entries.SOURCE_USER}
    flow._entry_data = {"name": "Home"}

    with patch(
        "custom_components.elektronny_gorod.config_flow.async_detect_companion_app",
        AsyncMock(return_value=app),
    ):
        menu = await flow.async_step_go2rtc_menu()
    assert menu["type"] is FlowResultType.MENU
    assert menu["menu_options"][0] == "use_companion_app"

    with patch(
        "custom_components.elektronny_gorod.config_flow.validate_go2rtc",
        AsyncMock(return_value=Go2RtcValidationResult(True, rtsp_host=app.rtsp_host)),
    ):
        created = await flow.async_step_use_companion_app()
    assert created["type"] is FlowResultType.CREATE_ENTRY
    assert created["data"][CONF_USE_GO2RTC] is True
    assert created["data"][CONF_GO2RTC_BASE_URL] == app.base_url
    assert created["data"][CONF_GO2RTC_USERNAME] == ""
    assert created["data"][CONF_GO2RTC_PASSWORD] == ""


async def test_config_flow_companion_app_edge_cases(hass: HomeAssistant) -> None:
    flow = ElektronnyGorodConfigFlow()
    flow.hass = hass
    flow.context = {"source": config_entries.SOURCE_USER}
    assert (await flow.async_step_use_companion_app())["type"] is FlowResultType.ABORT

    flow._entry_data = {"name": "Home"}
    with patch(
        "custom_components.elektronny_gorod.config_flow.async_detect_companion_app",
        AsyncMock(return_value=None),
    ):
        fallback = await flow.async_step_use_companion_app()
    assert fallback["type"] is FlowResultType.FORM and fallback["step_id"] == "go2rtc"

    app = CompanionAppInfo(
        slug="a1b2c3d4_domru_elektronny_gorod",
        state="started",
        host="app-host",
        base_url="http://app-host:1984",
        rtsp_host="app-host",
        is_running=True,
    )
    flow._companion_app = app
    with patch(
        "custom_components.elektronny_gorod.config_flow.validate_go2rtc",
        AsyncMock(return_value=Go2RtcValidationResult(False, error="go2rtc_unreachable")),
    ):
        err_form = await flow.async_step_use_companion_app()
    assert err_form["type"] is FlowResultType.FORM
    assert err_form["errors"] == {"base": "go2rtc_unreachable"}


async def test_options_flow_switches_to_companion_and_clears_creds(
    hass: HomeAssistant,
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_USE_GO2RTC: True,
            CONF_GO2RTC_BASE_URL: "http://192.168.1.10:1984",
            CONF_GO2RTC_RTSP_HOST: "192.168.1.10",
            CONF_GO2RTC_USERNAME: "old-user",
            CONF_GO2RTC_PASSWORD: "old-pass",
            CONF_GO2RTC_KEEP_WARM: True,
            CONF_GO2RTC_KEEP_WARM_HIDDEN: False,
        },
    )
    entry.add_to_hass(hass)
    app = CompanionAppInfo(
        slug="a1b2c3d4_domru_elektronny_gorod",
        state="started",
        host="app-host",
        base_url="http://app-host:1984",
        rtsp_host="app-host",
        is_running=True,
    )

    with patch(
        "custom_components.elektronny_gorod.options_flow.async_detect_companion_app",
        AsyncMock(return_value=app),
    ):
        flow = await hass.config_entries.options.async_init(entry.entry_id)
        assert flow["type"] is FlowResultType.MENU
        assert flow["step_id"] == "init_menu"
        assert flow["menu_options"] == ["use_companion_app", "manual_go2rtc"]

        with patch(
            "custom_components.elektronny_gorod.options_flow.validate_go2rtc",
            AsyncMock(return_value=Go2RtcValidationResult(True, rtsp_host="app-host")),
        ):
            done = await hass.config_entries.options.async_configure(
                flow["flow_id"], {"next_step_id": "use_companion_app"}
            )
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_GO2RTC_BASE_URL] == "http://app-host:1984"
    assert entry.options[CONF_GO2RTC_USERNAME] == ""
    assert entry.options[CONF_GO2RTC_PASSWORD] == ""
    assert entry.options[CONF_GO2RTC_KEEP_WARM] is True

    # Bug fix verification: call path no longer inherits stale credentials from entry.data
    call_cfg = read_go2rtc_call_settings(entry)
    assert call_cfg.username is None
    assert call_cfg.password is None
    assert call_cfg.base_url == "http://app-host:1984"

    # Already wired -> goes straight to manual form without redundant menu
    with patch(
        "custom_components.elektronny_gorod.options_flow.async_detect_companion_app",
        AsyncMock(return_value=app),
    ):
        direct = await hass.config_entries.options.async_init(entry.entry_id)
    assert direct["type"] is FlowResultType.FORM and direct["step_id"] == "init"


async def test_options_flow_companion_app_errors_and_stopped_fallback(
    hass: HomeAssistant,
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_USE_GO2RTC: False})
    entry.add_to_hass(hass)
    handler = ElektronnyGorodConfigFlow.async_get_options_flow(entry)
    handler.hass = hass

    with patch(
        "custom_components.elektronny_gorod.options_flow.async_detect_companion_app",
        AsyncMock(return_value=None),
    ):
        form = await handler.async_step_use_companion_app()
    assert form["type"] is FlowResultType.FORM and form["step_id"] == "init"

    app = CompanionAppInfo(
        slug="domru_elektronny_gorod",
        state="started",
        host="app-host",
        base_url="http://app-host:1984",
        rtsp_host="app-host",
        is_running=True,
    )
    handler._companion_app = app
    with patch(
        "custom_components.elektronny_gorod.options_flow.validate_go2rtc",
        AsyncMock(return_value=Go2RtcValidationResult(False, error="go2rtc_unreachable")),
    ):
        err_form = await handler.async_step_use_companion_app()
    assert err_form["type"] is FlowResultType.FORM
    assert err_form["errors"] == {"base": "go2rtc_unreachable"}


def test_detect_lan_ip_target_host_and_ipv6_bracket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    class _FakeSocket:
        def __init__(self, family: int, *_args: object) -> None:
            self.family = family
            self._peer = ""

        def connect(self, sockaddr: tuple[object, ...]) -> None:
            host = str(sockaddr[0])
            calls.append(host)
            if host == "bad.invalid":
                raise OSError("unreachable")
            self._peer = host

        def getsockname(self) -> tuple[str, int]:
            if self._peer == "8.8.8.8":
                return ("192.168.1.50", 0)
            return ("172.30.32.1" if self.family == socket.AF_INET else "fd00::2", 0)

        def close(self) -> None:
            return None

    def _fake_getaddrinfo(host: str, port: int, family: int = 0, type: int = 0):
        if host == "addon-host":
            rows = [
                (socket.AF_INET6, socket.SOCK_DGRAM, 0, "", ("fd00::10", port, 0, 0)),
                (socket.AF_INET, socket.SOCK_DGRAM, 0, "", ("172.30.33.5", port)),
            ]
            return [r for r in rows if family in (0, r[0])]
        if host == "127.0.0.1":
            return [(socket.AF_INET, socket.SOCK_DGRAM, 0, "", ("127.0.0.1", port))]
        if host == "8.8.8.8":
            return [(socket.AF_INET, socket.SOCK_DGRAM, 0, "", ("8.8.8.8", port))]
        if host == "v6-only":
            rows = [(socket.AF_INET6, socket.SOCK_DGRAM, 0, "", ("fd00::10", port, 0, 0))]
            return [r for r in rows if family in (0, r[0])]
        raise OSError("dns fail")

    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo)
    monkeypatch.setattr(socket, "socket", _FakeSocket)

    assert detect_lan_ip("addon-host") == "172.30.32.1"
    assert calls[0] == "172.30.33.5"
    assert detect_lan_ip("127.0.0.1") == "192.168.1.50"
    assert detect_lan_ip("v6-only") == "192.168.1.50"
    assert detect_lan_ip("unresolvable") == "192.168.1.50"

    monkeypatch.setattr(socket, "getaddrinfo", lambda *_a, **_k: (_ for _ in ()).throw(OSError("no net")))
    assert detect_lan_ip("unresolvable") == "127.0.0.1"

    bridge = AudioBridge("fd00::2", 0)
    bridge._port = 40099
    assert bridge.go2rtc_src == "http://[fd00::2]:40099"
    v4_bridge = AudioBridge("172.30.32.1", 0)
    v4_bridge._port = 40099
    assert v4_bridge.go2rtc_src == "http://172.30.32.1:40099"
