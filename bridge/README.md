# Дом.ру и Электронный город — Standalone Bridge и HA Companion App

Один образ и общая кодовая база (`myhome-proptech-core` без зависимости от Home Assistant) закрывают два сценария:

1. **Standalone Bridge** (`ghcr.io/gentslava/domru-elektronny-gorod`, `mode: "standalone"`) — самостоятельный шлюз для **NAS / Frigate / Scrypted / Synology / Node-RED / Telegram** без Home Assistant.
2. **HA OS Companion App** (`ghcr.io/gentslava/domru-elektronny-gorod-app`, `mode: "ha_companion"`) — готовый движок `go2rtc` + `ffmpeg` для нативной интеграции Home Assistant: без второго входа в аккаунт оператора, без ручной настройки YAML и с сохранением всех функций интеграции (FCM, SIP, двусторонняя связь, Media Source).

## Быстрый старт (Standalone Docker)

```bash
docker compose -f bridge/compose.yaml up -d
docker compose -f bridge/compose.yaml exec bridge cat /data/bootstrap.secret
```

Откройте `http://<ip-вашего-сервера>:8080`, задайте логин/пароль администратора с кодом из `/data/bootstrap.secret` и подключите договор оператора (телефон + пароль / SMS / запасной токен).

Для headless-запуска можно передать файл пароля администратора через `BRIDGE_ADMIN_PASSWORD_FILE`.

### Что умеет Standalone Bridge

- **Видео и аудио (`go2rtc` + `ffmpeg`):** транскодинг `MP3 → AAC`, автообновление ссылок, `preload`, живой плеер в браузере (`WS MSE → HLS → fMP4`) со звуком. Базовый образ `python:3.14-slim-bookworm`, `go2rtc:latest-slim` (переопределяется через `GO2RTC_IMAGE`) и `ffmpeg` из Debian Bookworm автоматически получают patch/security-обновления при пересборке.
- **Два бренда:** «Электронный город / Мой Дом» (`ntk`, `app_id=2`, `ntk-myhome`) и «Умный Дом.ру» (`erth`, `app_id=4`, `myhome-3b9cc`).
- **Интеграции NVR:** вкладка с готовыми сниппетами **Frigate YAML**, **Generic RTSP** и **Scrypted** только для явно опубликованных камер.
- **Домофония и кабинет:** открытие дверей (подъезды/мультиадреса, без автоповтора), снимки камер и домофонов с fallback `A-48` (JPEG, кэш 5 с, `?fresh=1`), аварийный код домофона (кэш 7 дн. / негативный 1 ч, не пишется в логи и `state.json`), баланс / блокировка / дни до отключения, переключатели DND (с сохранением всего списка настроек).
- **Автоматизация:** scoped API-токены (`read` / `control`, секрет показывается один раз, хранится SHA-256), SSE-поток событий (`GET /api/v1/events/stream`, мгновенный разрыв при отзыве токена) и подписанные **HMAC-SHA256** вебхуки (`X-MyHome-Signature: sha256=<hex>`, без редиректов, 3 попытки).
- **Мгновенные вызовы (dual-brand FCM):** опциональный слушатель `firebase-messaging` с circuit breaker и хранением ключей в `0600 /data/state.json`.
- **Встроенный Telegram-бот (0 лишних зависимостей, чистый `aiohttp`):** уведомления `doorbell.ring` с бюджетом 2.5 с на снимок и одноразовой кнопкой `🔓 Открыть дверь` (TTL 60 с, cooldown 5 с), строгий allowlist `allowed_chat_ids`, команды `/open`, `/snap`, `/code` (только при явном opt-in `allow_emergency_code`), `/balance`, `/dnd`, `/help`, маскирование токена во всех логах и ошибках.

## HA OS Companion App (упрощённый `go2rtc`)

Манифест приложения находится в [`ha-app/domru_elektronny_gorod/config.yaml`](ha-app/domru_elektronny_gorod/config.yaml).

- Режим по умолчанию: `mode: "ha_companion"`.
- `host_network: false`, `ports: {"8080/tcp": null, "8554/tcp": null}`, порт `:1984` наружу не пробрасывается.
- Второй вход в аккаунт оператора **не нужен**: нативная интеграция автоматически находит установленный Companion App через live API Supervisor (`get_supervisor_client(hass)`) и подключается в один клик.
- `SUPERVISOR_TOKEN` и `HASSIO_TOKEN` удаляются из окружения перед запуском Python/`go2rtc`.

## Безопасность

- Контейнер standalone работает от UID `1000:1000` с `read_only: true`, `cap_drop: [ALL]` и временным `/tmp`.
- Чувствительные файлы пишутся атомарно с `O_NOFOLLOW` и правами `0600`.
- По умолчанию камеры **не публикуются** в RTSP до явного выбора пользователем.
- Токены, пароли, SMS-коды, аварийные коды домофона, HMAC-секреты и `bot_token` не пишутся в логи и не возвращаются через read/GET эндпоинты.

## Публикация образов

Workflow [`.github/workflows/bridge-publish.yaml`](../.github/workflows/bridge-publish.yaml) публикует multi-arch образы (`linux/amd64`, `linux/arm64`) только в **GHCR** по тегам `bridge-v*` или `workflow_dispatch`. GitHub Releases в этом репозитории для Bridge намеренно не создаются (ADR-0017 §4), чтобы не затрагивать HACS-релизы нативной интеграции.

## Статус проверки

- **Проверено локально:** изолированный venv без Home Assistant (`pytest bridge/tests/`), Ruff, ратчет читаемости, сканер секретов в логах, реальные CDP-тесты браузерного UI, сборка и smoke-проверка обоих Docker-таргетов (`final` и `ha-app`).
- **Требует отдельной полевой приёмки:** живой прогон против реальных договоров «Электронного города» и «Дом.ру» (включая входящий `CALL_INCOMING` на контракте Дом.ру), установка на реальном Home Assistant OS с Supervisor и 24-часовой soak-тест с Frigate.
