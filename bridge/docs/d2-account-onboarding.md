# MyHome Bridge — этап D2.2 (подключение аккаунта оператора)

Внутренняя документация разработчика по серверному слою хранения аккаунта и state-машины входа `D2.2`.
Публичные HTTP-маршруты, экран входа в UI, выбор/потоки камер (`D2.3`) и сборка общего Docker-образа (`D2.4`) в `D2.2` не входят.

## Архитектура и границы модулей

- `bridge/src/myhome_bridge/storage.py`: добавлен `OperatorAccount` и опциональное поле `BridgeState.account: OperatorAccount | None = None` (`_STATE_VERSION = 1`).
  - Старые файлы `state.json` из `D1` (без `account`) загружаются без потери `admin`, `cookie_secret`, `rtsp`, `read_tokens` и `published_cameras`; в штатном режиме `BRIDGE_FIXTURE_MODE=0` прежние фикстурные ID не публикуются.
  - Первичное подтверждённое подключение (`connect`) очищает устаревшие `published_cameras`; повторный вход (`reauth`) их сохраняет.
  - Мутации `BridgeStorage` (`_async_mutate`) выполняются строго под `self._lock` над копией состояния и обновляют `self._state` / `on_committed` после `os.replace`. При ошибке до `os.replace` память, снимок и диск сохраняют прежний подтверждённый аккаунт и публикации; если `os.replace` уже заменил `state.json`, а `fsync` каталога бросил `OSError`, поднимается `DurabilitySyncError` (`OSError`), а `self._state`, hooks (`cancel_onboarding` возвращает `False`), и повторная загрузка остаются согласованными с диском. Для фонового ожидания `await_shielded_task` исключает необработанные ошибки при внешней отмене задачи.
  - Повреждённые поля `account` (некорректный `auth_status`, `brand_hint`, управляющие символы в токенах или неполный `user_agent`) отвергаются с `StorageCorruptError` без перезаписи `state.json`.
- `bridge/src/myhome_bridge/account.py`: тонкий адаптер над `myhome_core` (`CoreHTTP`, `CoreOperatorClient`, `UserAgent`, `OperatorMessageError`, `ServicePipeBlockError`), кэширующий `last_places` в одном запросе `query_login_subscriber()`, маппинг `brand_hint` (`"ntk"` для `operatorId=1`, `"erth"` для `operatorId>1`, вывод по `place.operatorId` при едином операторе для входа токеном и `"unknown"` иначе), валидация токена против header injection (`\r`, `\n`, `\x00`) и сверка `S-31` (`is_same_account`).
- `bridge/src/myhome_bridge/onboarding.py`: `OperatorAccountService` (`start_login`, `select_contract`, `submit_password`, `submit_sms`, `cancel_onboarding`, `disconnect_account`, `async_stop`).
  - Пустой список договоров на ответе `300` немедленно завершается ошибкой `no_contracts` без перехода к выбору договора; `401` на `/rest/v3/subscriber-places` сохраняется как `unauthorized` (без подмены на `unknown_status`), при этом подтверждённый `state.account` и `published_cameras` не изменяются.
  - Промежуточная сессия `PendingOnboarding` (с TTL) хранится **только в оперативной памяти** и не переживает перезапуск процесса.
  - Монотонный `_epoch`, трекинг активных задач и `_commit_lock` обеспечивают детерминированного единственного победителя при конкурентном завершении (`onboarding_busy` / `onboarding_superseded`). Отмена, `async_stop` или замещение до старта `write_secret_file_atomic` прерывают попытку без записи на диск; если атомарная запись в потоке уже стартовала, `cancel_onboarding` / `async_stop` / `start_login` ожидают её завершения, гарантируя согласованный результат с диском (`False` + `done` / `DurabilitySyncError` при замене файла, `True` + прежнее состояние при ошибке до `os.replace`), а `async_wait_pending()` завершает фоновую запись при внешней отмене задачи.
  - При `disconnect_account` сначала отменяются задачи входа, ожидается незавершённая запись и вызывается `streams.abort_pending_publishes()`, затем под `_commit_lock` атомарно обнуляются `account = None` и `published_cameras = []` в `state.json`. При ошибке до `os.replace` потоки и аккаунт сохраняются нетронутыми; при успехе (включая `DurabilitySyncError` после фактического `os.replace`) `streams.async_revoke_all(clear_cameras=True)` под `_lifecycle_lock` со сменой `_generation` и проверками поколения в `async_publish` через lock/preload/persistence отзывает все таймеры, камеры и потоки, после чего `_on_disconnect_media` перезапускает `go2rtc` (а `DurabilitySyncError` пробрасывается вызывающему), исключая восстановление публикаций и таймеров при `async_reconcile()` и поздних уведомлениях рестарта. Вход администратора (`BridgeAuth`) сохраняется.
- `bridge/src/myhome_bridge/streams.py`: `async_unpublish` снимает таймер обновления и выполняет очистку `preload` / неиспользуемого потока только после фиксации удаления на диске (включая `DurabilitySyncError` после фактического `os.replace`, пробрасывая её наружу и сохраняя активный предпросмотр); при ранней ошибке до `os.replace` публикация, `preload` и таймер обновления сохраняются неизменными.

## Упаковка `myhome_core` в `D2.2`

- `bridge/pyproject.toml` сохраняет базовые runtime-зависимости `aiohttp` и `yarl` (чтобы автономная сборка `D1` из `bridge/Dockerfile` и `pip check` оставались работоспособны до `D2.4`) и объявляет `[project.optional-dependencies] operator = ["myhome-proptech-core>=0.1.0,<0.2"]`.
- `BridgeApplication` подключает `OperatorAccountService` при наличии `myhome_core` и корректно завершает его в `async_stop()`.

## Поддержанные профили операторов и пределы доказательств

| Оператор | Профиль входа в `D2.2` | Что подтверждено в `D2.2` | Что не проверялось (`outside D2.2`) |
|---|---|---|---|
| **«Мой Дом» / ЭГ (`operatorId = 1`, `ntk`)** | Телефон/договор + пароль (`200`), один договор + SMS (`307` + `null` ID), несколько договоров (`300`), резервный токен | Stateful HTTP-симулятор `bridge/tests/_operator_simulator.py` поверх реального `CoreHTTP` / `aiohttp` (`test_d2_onboarding_flows.py`, `test_d2_account_lifecycle.py`) | Живые запросы к `myhome.proptech.ru`, реальные SMS, выбор/потоки камер (`D2.3`), маршруты/UI (`D2.4`) |
| **«Умный Дом.ру» (`operatorId > 1`, `erth`)** | Телефон + пароль (`200`), договор из списка (`300`, в т.ч. `accountId: null`) + SMS, резервный токен (`place.operatorId`) | Локальный HTTP-симулятор (`operatorId=23/45`) и определение `brand_hint="erth"` / `"unknown"` | Живой вход на договоре Дом.ру (профиль `erth` User-Agent и сценарии `erid` вне `PR #131` не переносились) |

## Команды воспроизводимой проверки `D2.2`

```bash
# 1. Сборка обоих sdist -> wheel и изолированная установка без HA/probatio
# (пример: /tmp/d22-bridge-venv из D2.2, после установки test-зависимостей bridge)
/tmp/d22-bridge-venv/bin/python -m pytest bridge/tests --cov=myhome_bridge --cov-branch --cov-report=term-missing -v
/tmp/bridge-test-venv/bin/ruff check bridge/src bridge/tests --config bridge/pyproject.toml
node ~/.cache/pyright-python/1.1.414/node_modules/pyright/index.js --pythonpath /tmp/d22-bridge-venv/bin/python -p bridge/pyproject.toml
bash .agents/hooks/check-secret-logs.sh
```
