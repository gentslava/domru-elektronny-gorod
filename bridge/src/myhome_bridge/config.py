"""Runtime configuration parsed strictly from explicit environment variables."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import os
from pathlib import Path
from typing import Literal

BridgeMode = Literal["standalone", "ha_companion"]


def _parse_bool(raw: str | None, *, default: bool) -> bool:
    if raw is None or not raw.strip():
        return default
    lowered = raw.strip().lower()
    if lowered in {"1", "true", "yes", "on"}:
        return True
    if lowered in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"Invalid boolean setting: {raw!r}")


def _parse_mode(raw: str | None, *, ha_app: bool) -> BridgeMode:
    default: BridgeMode = "ha_companion" if ha_app else "standalone"
    if raw is None or not raw.strip():
        return default
    lowered = raw.strip().lower()
    if lowered in {"standalone", "ha_companion"}:
        return lowered  # type: ignore[return-value]
    raise ValueError(f"Invalid BRIDGE_MODE: {raw!r}")


def _parse_port(raw: str | None, *, name: str, allow_zero: bool = False) -> int:
    if raw is None or not raw.strip():
        raise ValueError(f"Missing required port setting: {name}")
    text = raw.strip()
    if not text.isascii() or not text.isdecimal():
        raise ValueError(f"Invalid port {name}: {raw!r}")
    port = int(text)
    min_port = 0 if allow_zero else 1
    if not min_port <= port <= 65535:
        raise ValueError(f"Port {name} out of range {min_port}..65535: {port}")
    return port


def _parse_optional_port(raw: str | None, *, default: int | None, name: str) -> int | None:
    if raw is None:
        return default
    text = raw.strip()
    if not text:
        return None
    return _parse_port(text, name=name)


def _parse_positive_float(raw: str | None, *, default: float, name: str) -> float:
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw.strip())
    except ValueError as err:
        raise ValueError(f"Invalid float setting {name}: {raw!r}") from err
    if value <= 0.0:
        raise ValueError(f"Setting {name} must be positive: {value}")
    return value


def _parse_bind(env: Mapping[str, str]) -> tuple[str, int]:
    raw_bind = (env.get("BRIDGE_HTTP_BIND") or "").strip()
    if raw_bind:
        if ":" in raw_bind and not raw_bind.startswith("["):
            host, port_text = raw_bind.rsplit(":", 1)
            return host or "127.0.0.1", _parse_port(
                port_text, name="BRIDGE_HTTP_BIND", allow_zero=True
            )
        if raw_bind.startswith("[") and "]:" in raw_bind:
            host, port_text = raw_bind[1:].rsplit("]:", 1)
            return host, _parse_port(port_text, name="BRIDGE_HTTP_BIND", allow_zero=True)
        return raw_bind, _parse_port(
            env.get("BRIDGE_PORT", "8080"), name="BRIDGE_PORT", allow_zero=True
        )
    host = (env.get("BRIDGE_HOST") or "127.0.0.1").strip() or "127.0.0.1"
    port = _parse_port(
        env.get("BRIDGE_PORT", "8080"), name="BRIDGE_PORT", allow_zero=True
    )
    return host, port


@dataclass(frozen=True)
class BridgeConfig:
    """Immutable bridge runtime settings."""

    data_dir: Path
    runtime_dir: Path
    http_host: str
    http_port: int
    go2rtc_binary: str
    go2rtc_api_port: int
    rtsp_listen: str
    rtsp_internal_port: int
    rtsp_public_host: str | None
    rtsp_public_port: int | None
    ingress_enabled: bool
    ingress_only: bool
    trusted_proxy_ip: str
    fixture_mode: bool
    fixture_host: str
    fixture_port: int
    fixture_token_ttl: float
    refresh_interval: float
    ui_dir: Path
    mode: BridgeMode = "standalone"
    go2rtc_api_listen: str | None = None
    admin_password_file: Path | None = None

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> BridgeConfig:
        """Build validated configuration from environment mapping."""
        env = os.environ if environ is None else environ
        ha_app = _parse_bool(env.get("BRIDGE_HA_APP"), default=False)
        mode = _parse_mode(env.get("BRIDGE_MODE"), ha_app=ha_app)
        http_host, http_port = _parse_bind(env)
        rtsp_internal = _parse_port(
            env.get("BRIDGE_RTSP_PORT", "8554"), name="BRIDGE_RTSP_PORT"
        )
        rtsp_public = _parse_optional_port(
            env.get("BRIDGE_RTSP_PUBLIC_PORT"),
            default=rtsp_internal,
            name="BRIDGE_RTSP_PUBLIC_PORT",
        )
        pw_file_raw = (env.get("BRIDGE_ADMIN_PASSWORD_FILE") or "").strip()
        api_listen = (env.get("BRIDGE_GO2RTC_API_LISTEN") or "").strip() or None
        if mode == "ha_companion" and api_listen is None:
            api_port = _parse_port(
                env.get("BRIDGE_GO2RTC_API_PORT", "1984"),
                name="BRIDGE_GO2RTC_API_PORT",
            )
            api_listen = f":{api_port}"
        return cls(
            data_dir=Path(env.get("BRIDGE_DATA_DIR", "/data")).expanduser(),
            runtime_dir=Path(
                env.get("BRIDGE_RUNTIME_DIR", "/tmp/myhome-bridge-runtime")
            ).expanduser(),
            http_host=http_host,
            http_port=http_port,
            go2rtc_binary=(env.get("BRIDGE_GO2RTC_BINARY") or "go2rtc").strip(),
            go2rtc_api_port=_parse_port(
                env.get("BRIDGE_GO2RTC_API_PORT", "1984"),
                name="BRIDGE_GO2RTC_API_PORT",
            ),
            rtsp_listen=_resolve_rtsp_listen(env, rtsp_internal, rtsp_public, mode),
            rtsp_internal_port=rtsp_internal,
            rtsp_public_host=(env.get("BRIDGE_RTSP_PUBLIC_HOST") or "").strip() or None,
            rtsp_public_port=rtsp_public,
            ingress_enabled=_parse_bool(env.get("BRIDGE_INGRESS_ENABLED"), default=False),
            ingress_only=_parse_bool(env.get("BRIDGE_INGRESS_ONLY"), default=False),
            trusted_proxy_ip=(env.get("BRIDGE_TRUSTED_PROXY_IP") or "172.30.32.2").strip(),
            fixture_mode=_parse_bool(env.get("BRIDGE_FIXTURE_MODE"), default=False),
            fixture_host=(env.get("BRIDGE_FIXTURE_HOST") or "127.0.0.1").strip(),
            fixture_port=_parse_fixture_port(env.get("BRIDGE_FIXTURE_PORT")),
            fixture_token_ttl=_parse_positive_float(
                env.get("BRIDGE_FIXTURE_TOKEN_TTL"),
                default=180.0,
                name="BRIDGE_FIXTURE_TOKEN_TTL",
            ),
            refresh_interval=_parse_positive_float(
                env.get("BRIDGE_REFRESH_INTERVAL"),
                default=1500.0,
                name="BRIDGE_REFRESH_INTERVAL",
            ),
            ui_dir=Path(__file__).resolve().parent / "ui",
            mode=mode,
            go2rtc_api_listen=api_listen,
            admin_password_file=Path(pw_file_raw).expanduser() if pw_file_raw else None,
        )


def _resolve_rtsp_listen(
    env: Mapping[str, str],
    rtsp_internal: int,
    rtsp_public: int | None,
    mode: BridgeMode,
) -> str:
    default_listen = (
        f":{rtsp_internal}"
        if (mode == "ha_companion" or rtsp_public is not None)
        else f"127.0.0.1:{rtsp_internal}"
    )
    return (env.get("BRIDGE_RTSP_LISTEN") or default_listen).strip()


def _parse_fixture_port(raw: str | None) -> int:
    text = (raw or "0").strip()
    return 0 if text == "0" else _parse_port(text, name="BRIDGE_FIXTURE_PORT")
