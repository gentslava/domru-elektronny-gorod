"""Entrypoint wiring runtime storage, go2rtc supervisor, optional fixture, and HTTP server."""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
from typing import Any

from aiohttp import ClientSession

from .auth import BridgeAuth
from .config import BridgeConfig
from .events import EventBus
from .fcm_listener import FcmListener
from .fixture import SyntheticFlvFixture
from .go2rtc_client import Go2RtcClient
from .intercom_service import IntercomService
from .media_proxy import ScopedMediaProxy
from .server import BridgeHttpServer
from .storage import BridgeStorage
from .streams import BridgeStreamManager
from .supervisor import Go2RtcSupervisor
from .telegram_bot import TelegramBotService

_LOGGER = logging.getLogger(__name__)


async def _empty_source_provider(camera_id: str) -> str:
    raise KeyError(camera_id)


class BridgeApplication:
    """Lifecycle coordinator for the standalone D1/D2 media bridge."""

    def __init__(self, config: BridgeConfig, *, api_base_url: str | None = None) -> None:
        self.config = config
        self._api_base_url = api_base_url
        self.storage = BridgeStorage(config.data_dir)
        self.auth = BridgeAuth(config, self.storage)
        self.session: ClientSession | None = None
        self.supervisor: Go2RtcSupervisor | None = None
        self.fixture: SyntheticFlvFixture | None = None
        self.streams: BridgeStreamManager | None = None
        self.onboarding: Any = None
        self.operator_media: Any = None
        self.event_bus: EventBus | None = None
        self.intercom: IntercomService | None = None
        self.fcm: FcmListener | None = None
        self.telegram: TelegramBotService | None = None
        self.server: BridgeHttpServer | None = None

    async def _resolve_source_provider(self, camera_id: str) -> str:
        if self.fixture is not None:
            return await self.fixture.async_issue_source_url(camera_id)
        if self.operator_media is not None:
            return await self.operator_media.async_issue_source_url(camera_id)
        return await _empty_source_provider(camera_id)

    async def _on_account_connected(self, mode: Any, account: Any) -> None:
        if self.intercom is not None:
            self.intercom.clear_caches()
        if self.operator_media is not None:
            await self.operator_media.async_on_account_connected(mode, account)
        if self.fcm is not None:
            await self.fcm.async_on_account_changed()

    async def _on_disconnect_prepare(self) -> None:
        if self.intercom is not None:
            self.intercom.clear_caches()
        if self.fcm is not None:
            await self.fcm.async_on_disconnect()
        if self.operator_media is not None:
            await self.operator_media.async_prepare_disconnect()

    def _create_onboarding_service(self) -> Any:
        try:
            from .onboarding import OperatorAccountService
        except ModuleNotFoundError as err:
            if err.name == "myhome_core":
                return None
            raise
        assert self.session is not None
        return OperatorAccountService(
            storage=self.storage,
            session=self.session,
            streams=self.streams,
            on_disconnect_media=self._restart_go2rtc_on_disconnect,
            on_account_connected=self._on_account_connected,
            on_disconnect_prepare=self._on_disconnect_prepare,
            api_base_url=self._api_base_url,
        )

    def _create_operator_media(self) -> Any:
        if self.config.fixture_mode or self.onboarding is None or self.streams is None:
            return None
        from .operator_provider import OperatorMediaService

        return OperatorMediaService(
            storage=self.storage,
            streams=self.streams,
            onboarding=self.onboarding,
        )

    async def _restart_go2rtc_on_disconnect(self) -> None:
        if self.supervisor is not None and self.session is not None:
            rtsp = self.storage.state.rtsp
            await self.supervisor.async_restart_with_credentials(
                self.session,
                rtsp_username=rtsp.username,
                rtsp_password=rtsp.password,
            )

    async def async_start(self) -> None:
        """Initialize storage, go2rtc child, optional fixture, streams, and HTTP API."""
        state = await self.storage.async_load_or_init()
        if not await self.auth.async_ensure_admin_from_password_file():
            self.auth.ensure_bootstrap_secret()
        self.config.runtime_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.config.runtime_dir, 0o700)
        self.session = ClientSession()
        try:
            await self._start_fixture()
            await self._start_media_stack(state.rtsp.username, state.rtsp.password)
            self.onboarding = self._create_onboarding_service()
            self.operator_media = self._create_operator_media()
            self.event_bus = EventBus(
                storage=self.storage, session_getter=lambda: self.session
            )
            if self.onboarding is not None and self.operator_media is not None:
                self.intercom = IntercomService(
                    onboarding=self.onboarding,
                    catalog=self.operator_media.catalog,
                    storage=self.storage,
                    event_bus=self.event_bus,
                )
                self.fcm = FcmListener(
                    storage=self.storage,
                    event_bus=self.event_bus,
                    session_getter=lambda: self.session,
                    api_base_url=self._api_base_url,
                )
            self.telegram = TelegramBotService(
                storage=self.storage,
                event_bus=self.event_bus,
                intercom=self.intercom,
            )
            if self.operator_media is not None:
                await self.operator_media.async_startup_sync()
            if self.fcm is not None:
                await self.fcm.async_start()
            await self.telegram.async_start()
            assert self.supervisor is not None and self.streams is not None
            await self.streams.async_start()
            proxy = ScopedMediaProxy(
                auth=self.auth,
                streams=self.streams,
                session=self.session,
                api_base_url=self.supervisor.api_base_url,
                api_username=self.supervisor.api_username,
                api_password=self.supervisor.api_password,
            )
            self.server = BridgeHttpServer(
                config=self.config,
                storage=self.storage,
                auth=self.auth,
                supervisor=self.supervisor,
                streams=self.streams,
                media_proxy=proxy,
                fixture=self.fixture,
                onboarding=self.onboarding,
                operator_media=self.operator_media,
                event_bus=self.event_bus,
                intercom=self.intercom,
                fcm_listener=self.fcm,
                telegram_service=self.telegram,
            )
            await self.server.async_start()
        except BaseException:
            await self.async_stop()
            raise

    async def _start_fixture(self) -> None:
        if not self.config.fixture_mode:
            return
        self.fixture = SyntheticFlvFixture(
            host=self.config.fixture_host,
            port=self.config.fixture_port,
            token_ttl=self.config.fixture_token_ttl,
        )
        await self.fixture.async_start()

    async def _start_media_stack(self, rtsp_user: str, rtsp_pass: str) -> None:
        assert self.session is not None
        self.supervisor = Go2RtcSupervisor(
            binary=self.config.go2rtc_binary,
            runtime_dir=self.config.runtime_dir,
            api_port=self.config.go2rtc_api_port,
            rtsp_listen=self.config.rtsp_listen,
            rtsp_username=rtsp_user,
            rtsp_password=rtsp_pass,
            on_restart=self._on_go2rtc_restart,
        )
        await self.supervisor.async_start(self.session)
        client = Go2RtcClient(
            base_url=self.supervisor.api_base_url,
            session=self.session,
            username=self.supervisor.api_username,
            password=self.supervisor.api_password,
        )
        self.streams = BridgeStreamManager(
            storage=self.storage,
            client=client,
            source_provider=self._resolve_source_provider,
            refresh_interval=self.config.refresh_interval,
        )
        if self.fixture is not None:
            self.streams.register_cameras(self.fixture.descriptors())

    async def _on_go2rtc_restart(self) -> None:
        if self.operator_media is not None:
            await self.operator_media.async_on_go2rtc_restart()
        elif self.streams is not None:
            await self.streams.async_reconcile()

    async def async_stop(self) -> None:
        """Stop HTTP server, bots, FCM, event bus, media stack, fixture, and session."""
        server, self.server = self.server, None
        telegram, self.telegram = self.telegram, None
        fcm, self.fcm = self.fcm, None
        event_bus, self.event_bus = self.event_bus, None
        self.intercom = None
        onboarding, self.onboarding = self.onboarding, None
        operator_media, self.operator_media = self.operator_media, None
        streams, self.streams = self.streams, None
        supervisor, self.supervisor = self.supervisor, None
        fixture, self.fixture = self.fixture, None
        session, self.session = self.session, None
        for component in (
            server,
            telegram,
            fcm,
            onboarding,
            operator_media,
            streams,
            supervisor,
            fixture,
        ):
            if component is not None:
                try:
                    await component.async_stop()
                except Exception as err:
                    _LOGGER.warning("Error stopping %s: %s", type(component).__name__, err)
        if event_bus is not None:
            try:
                await event_bus.async_close()
            except Exception as err:
                _LOGGER.warning("Error closing EventBus: %s", err)
        if session is not None and not session.closed:
            await session.close()


async def async_run(config: BridgeConfig) -> int:
    """Run companion or standalone bridge until SIGINT or SIGTERM."""
    if config.mode == "ha_companion":
        from .companion_runtime import CompanionApplication

        app: BridgeApplication | CompanionApplication = CompanionApplication(config)
    else:
        app = BridgeApplication(config)
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass
    try:
        await app.async_start()
        _LOGGER.info(
            "Dom.ru & EG Bridge started mode=%s on http://%s:%s",
            config.mode,
            config.http_host,
            app.server.bound_port
            if isinstance(app, BridgeApplication) and app.server is not None
            else app.bound_port
            if not isinstance(app, BridgeApplication)
            else config.http_port,
            
        )
        await stop_event.wait()
    finally:
        await app.async_stop()
    return 0


def main() -> int:
    """CLI entrypoint for `myhome-bridge`."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        config = BridgeConfig.from_env()
        return asyncio.run(async_run(config))
    except KeyboardInterrupt:
        return 0
    except Exception as err:
        print(f"MyHome Bridge error: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
