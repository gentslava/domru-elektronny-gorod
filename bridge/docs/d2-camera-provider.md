# MyHome Bridge — этап D2.3 (каталог адресов и провайдер камер)

Внутренняя документация разработчика по модулям `D2.3`, связывающим `OperatorAccountService` и `myhome_core` с `BridgeStreamManager` и `go2rtc`. Публичные HTTP-маршруты онбординга, UI входа и сборка единого Docker-образа с wheel `myhome-proptech-core` относятся к `D2.4`.

## Точки данных и владение HTTP-сессией

- **Единый владелец сессии:** `BridgeApplication` (`bridge/src/myhome_bridge/__main__.py`) создаёт и закрывает общую `aiohttp.ClientSession`. `OperatorAccountService.build_account_client()` передаёт `lambda: self._session` в `myhome_core.CoreHTTP` и изолирует `UserAgent` под конкретный проход без переноса состояния между аккаунтами или адресами.
- **Каталог нескольких адресов (`bridge/src/myhome_bridge/catalog.py`):**
  - `OperatorCameraCatalog.async_refresh()` делает один запрос `query_places()` на обновление и
    обходит адреса последовательно с установкой `client.http.user_agent.place_id = place_id`.
  - Через `_TrackedPlaceClient` поверх `myhome_core.collect_place_cameras()` выполняются одиночные
    запросы `settings/screens`, `accesscontrols`, `screen-sections`, `cameras`, `public/cameras`.
  - Видимые (`not hidden`) записи каждого адреса определяются после внутриадресного ранжирования
    `CAMERA_SOURCE_RANK` (`intercom < place < public < neighbor`), чтобы скрытая приоритетная
    запись не раскрывалась дублем низшего ранга при сохранении независимой видимости на других
    адресах; одинаковые ID в разных аккаунтах сбрасываются при смене `(account_id, subscriber_id)`.
  - Адреса нормализуются по контракту `address.visibleAddress` с откатом на `place.name` и
    безопасным `"Place <id>"`; ошибки сети/`5xx`/повреждённого `screens` или не-list `sections`
    удерживают прежние записи отказавшего `(place_id, source)` и не смешиваются с подтверждённым
    пустым списком `200`.

## Потоки, аудио и восстановление

- **Ленивое определение аудио (`_stream_models.py`, `go2rtc_client.py`, `streams.py`, `server.py`):**
  - При регистрации операторские камеры получают `audio_mode="auto"`, `has_audio=None`; ссылки
    `/forpost/cameras/*/video` при перечислении не запрашиваются.
  - При `preview` или `publish` используется одно открытие источника через `build_ffmpeg_source`
    (`#video=copy#audio=aac`), а `Go2RtcClient._parse_stream_info` извлекает `has_audio: bool | None`
    только из метаданных `medias`/`receivers`, отбрасывая `url`, `source` и `sdp`. Для видео без звука
    искусственная тишина не создаётся; при закрытии и повторном открытии состояние сбрасывается в
    `"auto"` и перепроверяется заново.
- **Провайдер и жизненный цикл (`operator_provider.py`, `onboarding.py`, `__main__.py`):**
  - Пустые/некорректные ссылки вызывают `EmptyStreamUrlError` без запуска `go2rtc PATCH` / `ffmpeg`.
  - Временные отказы повторяются с возрастающим ограниченным интервалом; при восстановлении
    сохранённой публикации на запуске (`async_reconcile()`) единичный временный отказ (`503`/transport)
    переводит конкретную камеру на ограниченный повтор с последующим включением `preload`, не срывая
    запуск приложения и доступность остальных камер, тогда как `401` переводит аккаунт в
    `reauth_required` и несовместимый `go2rtc` (`404` preload) по-прежнему прерывает старт.
  - `ServicePipeBlockError` отмечает `auth_status="waf_blocked"` с замедленным backoff; `401`
    переводит аккаунт в `reauth_required`, очищает таймеры обновления и ставит `async_reconcile()`
    на паузу до успешного `reauth`. При ошибке сохранения `reauth_required` до `os.replace` или
    отмене вызывающей задачи во время записи в `BridgeStorage` текущий runtime всё равно
    удерживает паузу и блокирует повторные запросы до `reauth` (либо до перезапуска, если файл на
    диске не был перезаписан), не подменяя сохранённое состояние `state.json`.
  - При ошибке `DurabilitySyncError` после фактического `os.replace` (`connect`/`reauth`)
    подключение провайдера выполняется до возврата исходного `DurabilitySyncError`, а при раннем
    отказе до `os.replace` новый аккаунт не включается.
  - Идентичность учётной записи включает поколение, `access_token` и монотонный in-memory
    `BridgeStorage.account_epoch`: `_mark_reauth_required` и `_set_auth_status_if` применяют
    побочные эффекты только после проверки `expected_access_token`/`expected_account_epoch` внутри
    сериализованного `storage._lock`, так что поздний `401` (в том числе поставленный в очередь на
    запись во время `connect`/`reauth` до или после `os.replace`) не отменяет новый сеанс, а
    медленный ответ каталога не сбрасывает активный `reauth_required`.
  - При запуске (`BRIDGE_FIXTURE_MODE=0`) `OperatorMediaService.async_startup_sync()` сверяет
    каталог до `streams.async_start()`, подтверждённо удалённые камеры снимаются с публикации, а при
    временном отказе `/rest/v3/subscriber-places` выбор `published_cameras` сохраняется без
    непроверенной публикации до восстановления связи. Отмена и `disconnect_account` (в том числе в
    полёте) повышают поколение и отбрасывают поздние ответы и `go2rtc` restart callbacks.
- **Санитизация Frigate (`frigate.py`):** управляющие символы (`\r`, `\n`, `\x00`) в именах камер удаляются при нормализации каталога и дополнительно нейтрализуются в `render_frigate_yaml()`.

## Поддержанные профили операторов (`D2.3`)

| Оператор | Сценарий и метод входа | Что подтверждено в `D2.3` | Что вне приёмки (`outside D2.3`) |
|---|---|---|---|
| **«Мой Дом» / ЭГ (`operatorId = 1`, `ntk`)** | Пароль (`200`), мульти-адресные списки (`[A, B]`/`[B, A]`) | Юнит-тесты + реальный `go2rtc 1.9.15` / `ffmpeg`: `1x` FLV, WS MSE + RTSP аудио/видео-only, смена дорожек, `401 -> reauth` | Живой договор `myhome.proptech.ru`, UI входа и Docker wheel (`D2.4`) |
| **«Умный Дом.ру» (`operatorId = 23`, `erth`)** | Выбор договора (`300`) + SMS (`202`), мульти-адреса | Юнит-тесты + реальный `go2rtc 1.9.15` / `ffmpeg`: `1x` FLV, WS MSE + RTSP аудио/видео-only, смена дорожек, `401 -> reauth` | Живой договор Дом.ру, профили `erid` / `PR #131` и `D2.4` |
