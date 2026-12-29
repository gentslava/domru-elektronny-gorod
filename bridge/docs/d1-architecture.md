# MyHome Bridge — этап D1 (воспроизводимое медиа в Docker)

Внутренняя документация разработчика для локальной сборки, тестирования и воспроизводимой проверки этапа `D1`.

## Зафиксированные бинарные зависимости образа

- Базовый образ Python: `python:3.14.7-slim-bookworm@sha256:82bc3c539b8813ada9d68c63b40158fa002f7f33de9bf3312a3dfdc0620dff56`
- Встроенный `go2rtc`: `alexxit/go2rtc:1.9.15@sha256:e098de5c2f8040dc3d4784ed2d5cfdac3b0979f9349afe587ef6a670a14b9f4d`
- Встроенный `FFmpeg`: Debian Bookworm `ffmpeg=7:5.1.9-0+deb12u1` (`amd64` и `arm64`, с `apt-mark hold`)
- Зависимости Python: `aiohttp`, `yarl` по lock-файлу `bridge/packaging/requirements-runtime.lock` (`--require-hashes --only-binary=:all:`); без `homeassistant`, `firebase-messaging`, `http-ece`, `aiomqtt`.

## Безопасность и режимы запуска

- Прод-запуск (`BRIDGE_FIXTURE_MODE=0`, по умолчанию): фикстуры отключены, камеры пустые (`[]`), `published_cameras=[]`, секреты `bootstrap.secret` и `state.json` с правами `0600` не выводятся в stdout и логи.
- Изолированный тестовый стенд (`BRIDGE_FIXTURE_MODE=1`): локальный FLV-сервер `SyntheticFlvFixture` на `127.0.0.1` генерирует два управляемых потока (`cam_door_audio` — `H.264 + MP3 mono 44100 Hz` с транскодом в `AAC`; `cam_lift_video_only` — `H.264` без звука и без добавления тишины) с истекающими подписанными URL.
- Браузерный предпросмотр работает через относительные маршруты `./api/v1/cameras/{id}/live/ws` (основной транспорт WS MSE/fMP4) с fallback `./api/v1/cameras/{id}/live/hls/stream.m3u8?preview_id=...` (scoped HLS-сессия `playlist.m3u8?id=` -> `init.mp4`/`segment.m4s`, привязанная к камере, владельцу сессии и конкретному `preview_id` просмотра при отсутствии подходящего MSE и наличии нативного HLS) и последним резервом `./api/v1/cameras/{id}/live.mp4` без циклов переподключения; предпросмотр использует token-owned и per-preview lease, так что закрытие одного просмотра сохраняет параллельный просмотр и NVR-публикацию (`preload`).
- Ограничения безопасности `D1`: `/api/v1/setup` защищён `asyncio.Lock` и rate-limit; `/api/v1/auth/logout` требует `admin` + `X-Bridge-CSRF`; UI запрашивает `include_credentials=1` только по явному клику «Скопировать RTSP»; WS проверяет `Origin`; `go2rtc.yaml` удаляется при остановке; `runtime_dir` создаётся с правами `0o700`; имя камеры в Frigate YAML санитизируется.
- Надёжность lifecycle (`C1–C4`): `async_stop()` дожидается остановки активных WS/MP4-ретрансляций, дочерних `_forward_ws` и фоновых задач `refresh`, откатывая частично поднятые ресурсы при ошибке старта, не обрывая NVR при закрытии вкладки и не пересоздавая поток после остановки.

## Команды проверки D1

```bash
# 1. Изолированная проверка wheel вне checkout и юнит-тесты
python3.14 -m venv /tmp/bridge-test-venv
/tmp/bridge-test-venv/bin/python -m pip install -r bridge/requirements_test.txt ./bridge
(cd /tmp && /tmp/bridge-test-venv/bin/python -c "import importlib.util, myhome_bridge; assert importlib.util.find_spec('homeassistant') is None")
/tmp/bridge-test-venv/bin/pytest bridge/tests --cov=myhome_bridge --cov-report=term-missing -v
ruff check bridge/src bridge/tests bridge/scripts bridge/packaging/container_entrypoint.py --config bridge/pyproject.toml

# 2. Сборка образов для linux/arm64 (native на Apple Silicon) и linux/amd64 (QEMU)
# (начиная с D2.4 контекстом является корень снимка `.` с `-f bridge/Dockerfile` и `bridge/Dockerfile.dockerignore`)
docker buildx build --platform linux/arm64 --target final --load -t myhome-bridge:d1-arm64 ./bridge
docker buildx build --platform linux/amd64 --target final --load -t myhome-bridge:d1-amd64 ./bridge

# 3. 5+5 мин декодирование в каждом образе (например, с нестандартным внешним портом 18554 при занятом 8554)
/tmp/bridge-test-venv/bin/python bridge/scripts/media_probe.py --base-url http://127.0.0.1:18080 --rtsp-host 127.0.0.1 --bootstrap-secret "<SECRET>" --audio-seconds 300 --video-only-seconds 300 --arch-label arm64-native

# 4. 40-минутный real-time прогон без ручного refresh (BRIDGE_FIXTURE_TOKEN_TTL=1800, BRIDGE_REFRESH_INTERVAL=1710)
/tmp/bridge-test-venv/bin/python bridge/scripts/media_probe.py --base-url http://127.0.0.1:18080 --rtsp-host 127.0.0.1 --bootstrap-secret "<SECRET>" --audio-seconds 0 --video-only-seconds 0 --skip-preview-isolation --rotation-seconds 2400 --arch-label arm64-normal-soak-40m

# 5. Отдельный эксперимент с настоящим upstream EOF после expire + PATCH (--run-fault-probe)
/tmp/bridge-test-venv/bin/python bridge/scripts/media_probe.py --base-url http://127.0.0.1:18080 --rtsp-host 127.0.0.1 --bootstrap-secret "<SECRET>" --audio-seconds 0 --video-only-seconds 0 --run-fault-probe --arch-label arm64-eof-recovery

# 6. Реальный браузер (LAN + mock-Ingress префикс, 10 мин аудио + параллельный RTSP и 5 мин video-only) и negative WS drop
/tmp/bridge-test-venv/bin/python bridge/scripts/browser_probe.py --base-url http://127.0.0.1:18080 --audio-seconds 600 --video-only-seconds 300 --parallel-rtsp-url "<RTSP_URL>"
/tmp/bridge-test-venv/bin/python bridge/scripts/browser_probe.py --base-url http://127.0.0.1:18080 --negative-ws-drop
```

## Границы проверяемости D1

- Различаются `probe_duration_sec` (длительность `ffprobe`) и `first_frame_sec` (момент первого декодированного кадра), а также TTL для новых HTTP `GET` (`410 Gone`), сохранение открытой HTTP FLV-сессии до upstream EOF и фоновое обновление `PATCH`.
- Локальные пробы `D1` охватывают headless Chromium (Chrome CDP) на `127.0.0.1` и mock-Ingress префикс `/api/hassio_ingress/test/`, RTSP через `ffmpeg`, и node-проверку выбора транспорта UI (`WS MSE -> HLS native -> HTTP fMP4`). Реальный Safari/iOS, Firefox, удалённый хост LAN, живой HA OS Supervisor (`Этап 3`), реальные операторские аккаунты (`Этап 2`) и прослушивание человеком в `D1` **не проверялись**.

## Вынесено перед публикацией (`Bridge CI`)

- Добавить `.github/workflows/bridge-tests.yaml` (path-фильтры по `bridge/**`, сборка `amd64`/`arm64`, smoke без HA, `ruff`/типы/сложность/покрытие/читаемость на `bridge/src` и `bridge/tests`, проверка декодирования) и расширить `.agents/hooks/check-secret-logs.sh` на `bridge/src/**`.
