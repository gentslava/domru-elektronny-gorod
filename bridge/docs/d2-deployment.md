# MyHome Bridge — этап D2.4 (маршруты UI и единая сборка Docker)

Внутренняя документация по развёртыванию и проверке этапа `D2.4`: подключение панели оператора поверх `D2.2`/`D2.3`, единая сборка пакетов `myhome-proptech-core` + `myhome-bridge` в Docker из одного снимка и локальный переход `D1 -> D2`.

## Контекст сборки Docker (`bridge/Dockerfile`, `bridge/Dockerfile.dockerignore`)

- Корень репозитория используется как build context (без копирования `_core` в `bridge/`), а `bridge/Dockerfile.dockerignore` строго ограничивает входы только необходимыми файлами:
  - общим ядром (`pyproject.toml`, `MANIFEST.in`, `LICENSE`, `custom_components/elektronny_gorod/_core/**`);
  - пакетом Bridge (`bridge/pyproject.toml`, `bridge/src/**`, `bridge/packaging/**`).
- Нативная интеграция HA (`custom_components/elektronny_gorod/*.py`), `frontend/`, `tests/` и секреты в контекст и образ не попадают.
- Стадия `wheels` собирает оба wheel без сетевого скачивания зависимостей сверх закреплённых `requirements-build.lock` и `requirements-runtime.lock`: сначала `myhome-proptech-core`, затем `myhome-bridge` (оба используют только `aiohttp` и `yarl`).
- В финальном образе `pip install --no-cache-dir --no-index --no-deps /wheels/*.whl` и `pip check` проверяют совместимость без `homeassistant`, `probatio` и `aiomqtt` (опциональные зависимости FCM `firebase-messaging` / `http-ece` закреплены с хешами в `requirements-runtime.lock` для dual-brand слушателя вызовов).

## Воспроизводимые команды сборки и запуска

```bash
# 1. Сборка через Compose (из корня репозитория или чистого git archive)
docker compose -f bridge/compose.yaml build

# 2. Сборка standalone для linux/arm64, linux/amd64 и цели ha-app
docker buildx build -f bridge/Dockerfile --platform linux/arm64 --target final --load -t myhome-bridge:d2-arm64 .
docker buildx build -f bridge/Dockerfile --platform linux/amd64 --target final --load -t myhome-bridge:d2-amd64 .
docker buildx build -f bridge/Dockerfile --platform linux/arm64 --target ha-app --load -t myhome-bridge:d2-ha-app .

# 3. Промышленный standalone-запуск (BRIDGE_FIXTURE_MODE=0, read-only rootfs, постоянный /data)
docker volume create myhome-bridge-data
docker run -d --name myhome-bridge --read-only --cap-drop ALL --security-opt no-new-privileges \
  --tmpfs /tmp:rw,noexec,nosuid,size=128m,mode=1777 -v myhome-bridge-data:/data \
  -p 127.0.0.1:8080:8080/tcp -p 127.0.0.1:8554:8554/tcp \
  -e BRIDGE_HTTP_BIND=0.0.0.0:8080 -e BRIDGE_RTSP_PUBLIC_HOST=127.0.0.1 -e BRIDGE_RTSP_PUBLIC_PORT=8554 \
  myhome-bridge:d2-arm64
```

- Первичный код администратора читается из `/data/bootstrap.secret`; настройка администратора (`/api/v1/setup`) отделена от подключения договора оператора (`ui/onboarding.js` -> `/api/v1/onboarding/*`, `/api/v1/account`).
- Выход из панели (`Выйти`, `POST /api/v1/auth/logout`) сохраняет подключение договора и опубликованные потоки RTSP; отключение договора выполняется явно кнопкой «Отключить договор» (`DELETE /api/v1/account`).

## Маршруты API (`onboarding_routes.py`) и совместимость Ingress

- Все маршруты аккаунта и каталога (`/api/v1/account`, `/api/v1/onboarding/{start,contract,password,sms,cancel}`, `/api/v1/catalog/sync`) требуют роль `admin` и (для `POST`/`DELETE`) заголовок `X-Bridge-CSRF`. В `/api/v1/onboarding/start` нестроковые значения `mode` (например `[]` или `123`) отклоняются с `400 invalid_mode`.
- До аутентификации `/api/v1/health` и `/api/v1/auth/session` не содержат PII абонента, адресов, камер и деталей `waf_blocked`.
- Статика панели (`/`, `/styles.css`, `/onboarding.js`, `/app.js`) и запросы `./api/v1/...` используют относительные пути для прямой работы в LAN и под префиксом Ingress (`/api/hassio_ingress/<token>/`).
- Переключение шагов в `ui/onboarding.js` синхронно управляет формами (`op-password-form`, `op-contract-form`, `op-sms-form`), удерживает фокус активного поля (в том числе после ошибки) и ограничивает обход `Tab` видимым шагом.
- Панель предпросмотра (`#preview-panel`) расположена над списком камер, при открытии переводится в видимую область и защищена монотонным `previewSeq` (поздний ответ освобождает только свой `preview_id` без подмены плеера и состояния звука); при наличии звуковой дорожки `#preview-badge`, текст `#unmute-btn` и `aria-pressed` синхронно отслеживают `video.muted` через `syncUnmuteButton()`.
- `catalog.sanitize_id()` дополнительно отклоняет `"."` и `".."`.

## Переход `D1 -> D2` и откат

- Существующий `state.json` из `D1` (без ключа `account`) загружается с сохранением `admin`, `cookie_secret`, `rtsp` и `read_tokens`; в `BRIDGE_FIXTURE_MODE=0` фикстурные `published_cameras` не запрашиваются у оператора до явного подключения и синхронизации.
- Для отката на совместимый образ `D1` рекомендуется резервная копия каталога `/data` (`state.json` с правами `0600`) до смены образа; локальная проверка отката проверяет восстановление этой резервной копии, а не запуск отдельного исторического бинарника `D1`.
