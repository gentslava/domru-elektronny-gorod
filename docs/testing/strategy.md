Status: Active Owner: QA / Testing Agent Last reviewed: 2026-12-27 (A-26: `tests/test_reconfigure_flow.py` — нативный reconfigure flow: SMS/пароль/токен, S-14, S-31, S-40, A-142, A-148; Gold IQS `exception-translations`: `test_exception_translations.py` — AST-сканер переводов HA-исключений, 1-к-1 паритет `strings.json`/`en.json`/`ru.json` и живая загрузка переводов через HA; 2026-12-20: A-142, регрессионные тесты ошибок и повтора на шаге `reauth_confirm`; 2026-12-19: A-166, автоматизации домофона. A-165, маршрутизация микрофона между вызовами; 2026-12-09: ратчет читаемости: `test_readability_gate.py`; канал голоса гостя `guest_audio_route`, A-163: `downlink-player`, `mic-controller-uplink`, `call-card-audio`; 2026-12-08: голос гостя по HA-WS, ADR-0018 / A-162: `test_downlink_ws.py`, `downlink-player`, `call-card-audio`, `call-diagnostics`; гонки микрофона R1/R2; 2026-12-03: минимум HA 2026.12.0: одно ядро вместо матрицы, ядро поверх PHC с обходом импорта до выхода PHC под 2026.12, стаб `typings/` удалён; 2026-12-01: A-151 — отказы входа через штатный config flow; 2026-11-30: регрессии доводки перед 5.0, current-плечо на выпущенном ядре, PyAV в обоих плечах CI; совместимость с HA 2026.11/2026.12; F-06 — защита A-147 только на 2026.12)

Source files:
- `tests/**` (test-модули + `conftest.py`)
- `.github/workflows/python-tests.yaml`
- `.github/workflows/readability.yaml`
- `pytest.ini`, `requirements_test.txt`
- `custom_components/elektronny_gorod/**`
- `frontend/test/**`, `frontend/package.json`
- `website/test/**`, `website/package.json`

Related docs:
- `ha-compatibility.md`
- `quality-scale.md`
- `project-audit.md`
- `quality-gates.md`
- `roadmap.md`

Used by agents:
- QA Agent, HA Expert, Validator

Quality gates:
- TESTS_PASS

---

# Testing Strategy

## Текущее состояние

Здесь нет счётчиков тестов и процентов покрытия: они меняются с каждым PR, и копия в документе устаревает раньше, чем её прочтут. Текущие числа даёт CI-прогон конкретного SHA — лог `python-tests.yaml` (итог pytest, отчёт coverage, строка «модулей: N, ниже порога: 0») и artifact `coverage-*`. Снимок чисел кандидата живёт в PR evidence и сообщении коммита, привязанный к SHA. Документ держит то, что меняется только решением: состав suite по областям, инварианты, которые проверяет CI, и известные gaps.

✅ **Suite реально выполняется и покрывает HA lifecycle, entities, FCM/SIP, camera/go2rtc и security regressions.**

| Область | Состояние |
|---|---|
| Локальный suite | Зелёный на пинах CI: окружение и запуск — в [`runbooks/testing.md`](../aidd/runbooks/testing.md). Пины `PHC_VERSION` и `HA_VERSION` в `env` `python-tests.yaml` общие для всех job-ов; `.venv` обязан им соответствовать: после подъёма пина окружение пересобирают, иначе локальный прогон проверяет другое ядро. Пока PHC под HA 2026.12 не вышел, ядро ставится поверх PHC вторым `pip install`, а suite запускается с тем же обходом импорта плагина PHC, что в шаге «Run pytest» (без него pytest не стартует). PyAV ставится так же, как в CI: версия `av` из manifest интеграции `stream` установленного ядра. Тесты FCM пропускаются, если отсутствует `firebase-messaging`. Тесты с реальным ремультиплексированием пропускаются только в окружениях без PyAV; в CI PyAV стоит, и там они не пропускаются. Статический анализ — `.venv/bin/pyright` без флагов: `pyrightconfig.json` указывает на `.venv`, поэтому типы берутся из того же ядра, что и тесты. Без этого pyright молча резолвит первый `python` в PATH и выдаёт ошибки чужого окружения — на этом уже терялся круг ревью. Стаб `typings/` больше не нужен: интеграция импортирует `probatio` сама (A-140). |
| Test modules | `tests/test_*.py`; общие fixtures в `tests/conftest.py` |
| Frontend | Vitest, `tsc --noEmit`, изолированная сборка и загрузка обеих карточек в Happy DOM. Проверка повторного запроса истории после ошибки WebSocket |
| Product website | Vitest, `tsc --noEmit` и Vite production build (`website/`). Сценарии из каталога выполняются в HA через [тесты рецептов](../../tests/test_website_recipes.py) и [проверки Станции](../../tests/test_station_recipe.py) |
| Config flow / migrations | Реальные PHC-тесты трёх auth-веток, reauth/reconfigure/abort и v1→v2→v3 (A-73 закрыт; A-26 в `test_reconfigure_flow.py`). Reauth и reconfigure: вход в другой аккаунт → abort `wrong_account` без изменения `entry.data`, сверка `account_id`/`subscriber_id` с fallback на legacy `user_agent.account_id`, для полностью без-ID legacy-записи reauth сохраняет путь восстановления, а reconfigure отказывает fail-closed `wrong_account`, переименование аккаунта у оператора не мешает (S-31); устройство (uuid, модель телефона) и pre-A-156 бренд записи сохраняются, а вход по SMS и паролю берёт новый `operator_id` (S-14, A-156); параллельные отправки в один flow сериализуются и не могут сохранить чужой токен после валидации первого (S-40); настройки go2rtc, ключи FCM и `visibility_migration_v2` сохраняются до и после reload, перезагрузка выполняется ровно один раз без предупреждения об update listener — для загруженной (включая смену одного имени с активным go2rtc без поломки live hot-apply `OptionsFlow`), незагруженной и неизменной записи (A-148). Ошибки валидации и API на шагах `reauth_confirm` и `reconfigure` (пустая отправка, некорректный/незарегистрированный телефон, отсутствие договоров, WAF, сетевой сбой, отказ SMS на 307 с откатом бренда, неверный токен, `OperatorMessageError` с обоими placeholder-ами `{account}` и `{message}`) остаются на своём шаге с `{account}`, очищают устаревший `{message}` при следующей ошибке и позволяют успешно завершить поток повторной отправкой на том же `flow_id` (`test_config_flow.py`, `test_reconfigure_flow.py`, `test_config_flow_operator_refusals.py`, A-142). Повторное добавление того же аккаунта (тот же токен или счёт и абонент, в том числе после переименования у оператора) → abort `already_configured` без изменения записи и без перезагрузки; другой абонент того же счёта добавляется (S-14) |
| Вызов: действия и lifecycle | `answer` через сервис: без вызова, без FCM-токена, несостоявшаяся связь, второй ответ во время разговора, гость повесил трубку во время ответа — каждый со своей переведённой причиной, фаза `ended`, а не `error`, на завершённом без нас вызове (A-129, A-130); адресный `idle` панели, чей `ended` ещё не сброшен, когда звонит другая (A-131); отбой при повисшем go2rtc ограничен таймаутом DELETE и не держит `_answer_lock` (A-132); выгруженный контроллер ничего не публикует (A-133); действия переживают выгрузку последней записи |
| Security / crypto | redaction including production-format config-entry title, diagnostics (в т.ч. полная маска `CONF_GO2RTC_BASE_URL` в `TO_REDACT`, A-126/S-30), HTTP no-leak, golden vectors helpers, deterministic secret-log scanner |
| AIDD gates | Canonical secret/reconciliation/complexity/readability hooks (ратчет читаемости — на настоящих Git-коммитах, ESLint и jscpd, пропускается без `frontend/node_modules`); Claude/Codex adapters; candidate-SHA CI, stacked target-ref, role/command/rule parity, thin adapters и path-fence contracts |
| Realtime intercom | FCM, SIP message/register/protocol/dialog/RTP, controller, audio bridge/uplink, cleanup при отмене/`OSError` в `answer`/`accept`/`register_and_hold` без go2rtc `DELETE` для непубликованного моста (A-122) и сброс `call_state` вытесненной панели в `idle` с `(place_id, access_control_id, call_id)` dedup (A-121) |
| Camera / go2rtc | lifecycle, auto-recovery, PATCH-only stream + preload client, manager scheduling/reconcile/dedup, producer health, credential-free diagnostics, call-stream teardown, no-leak sentinel tests для ошибок validation/cleanup и RTSP-пробы (S-17/S-18); сохранение `user_shown`/`we_set_integration` через реальный API и единый разбор `/settings/screens` при сбое/дрейфе по месту без блокировки соседних мест (A-116) |
| Camera discovery (#97 / A-125) | новые camera IDs после setup, привязка к существующему Intercom, повторные обновления без дублей, сохранение disabled/hidden и пользовательского выбора, unload listener; реальный registry event с loop-bound prompt reconcile |
| Производитель устройств (ADR-0017) | производитель — оператор адреса по `place.operatorId` из `subscriber-places` (числовой `place.id`, как в ответе): `test_device_hierarchy.py` перехватывает каждую запись в реестр устройств, а не итог, потому что побеждает последний `DeviceInfo` и порядок платформ не задан; фикстура даёт обоим операторам устройства всех видов (адрес, домофон с камерой, личная, общедомовая и соседняя камеры, баланс). Существующие устройства с прежним производителем обновляются на setup без миграции |
| Durable history | exact captured wire contracts, PII-safe DTO, per-source silent baseline, bounded restart dedup, config-entry EventEntity routing, entity authorization и on-demand previous-page browse; события открытия ключом (`test_access_keys.py`, #167): `GET /api/mh-access-key/mobile/v1/rest/v1/access-keys?placeId=`, word-boundary матчинг по имени и коду без утечки `accessKeyCode` (включая безымянные ключи и `name == accessKeyCode`) и `__repr__`, разбор FCM `data["u"]` (`placeEvent` / `PushEventRaw`), явные типы (`openDoorNotification`, `belatedOpenDoorNotification`, `accessKeyActivated`) и `infoNotification` fallback, дедупликация по `event_id` между FCM и REST-опросом, маршрутизация `sole_intercom`, WS-просмотр и sentinel-проверки на отсутствие утечек `accessKeyCode`/`message` в состояниях, WS, Store и логах |
| Эмуляция клиента | `user_agent`: идентификаторы устройства переживают перезагрузку, версия приложения следует за константой (A-119) |
| Бренд приложения (A-156) | `brand.py`: выбор по оператору и по `place.operatorId` (один оператор / разные / нет), `"null"` бренд не меняет, Firebase-набор не перемешан; бренд в UA, `appId` push POST/DELETE, `app` приглашения, SIP `app-id` (оба пути создания менеджера и байты REGISTER на проводе: протокол и менеджер → настоящий протокол), `FcmRegisterConfig` по бренду, отказ от FCM-ключей чужого проекта и обезличенная строка запуска приёмника; config flow ставит бренд до запроса SMS и по ответу входа, reauth меняет бренд, не устройство; при загрузке бренд досчитывается по адресам и сохраняется без перезагрузки (`test_brand.py`, `test_app_brand_setup.py`) |
| Home invitation | приглашение в дом (`create_home_invite`): контракт запроса против приложения, код бренда `app` записи — 2 у «Мой Дом», 4 у «Умного Дом.ру», без отказа по оператору (Дом.ру, запись по токену), экранирование query, отказ на 401 через настоящий `http.py` без разбора тела как JSON, admin-гейт (`Unauthorized` с `context`/`user_id` для не-администратора, вызова без пользователя и неизвестного `user_id`, A-143), маршрут к записи-владельцу адреса, отказ не-адресу и выгруженной записи, `SupportsResponse.ONLY`, проекция `{link,message}`, отказ на пустую ссылку и на ответ не той формы сквозь настоящий разбор, пин ключа `link` в редакции, sentinel по журналу на транспорте и на действии |
| Temporary access (A-118) | `mh-temp-pass`: транспорт пяти методов (голый массив и обёртка `data`, точное тело POST/DELETE, binary-ветка), выбор срока против `time-to-life` (включая строковый TTL из выпадающего списка `temp_access_ttl`) и дверей через нативный селектор замков `entity_id` (одиночный/список, дедуп входов одного домофона, пусто/`null` → все объекты, структурная изоляция другого адреса/другого аккаунта/чужих и не-замковых сущностей, конфликт `entity_id`+`access_control_ids` до API, проверка против `access-controls` оператора) с обратной совместимостью `access_control_ids`, 404 → «услуга не подключена», прочий отказ/таймаут → request_failed, пустая ссылка, admin-гейт на всех трёх действиях (`Unauthorized` с `context`/`user_id` для не-администратора, вызова без пользователя и неизвестного `user_id`, A-143), перевод отказов и селектора `temp_access_ttl` во всех файлах переводов, `sharedLinkMessage` не в журнале и не в списке, пин ключа `sharedlinkmessage` в редакции, список отдаёт id объектов для выдачи, неизвестный `pass_id` — ошибка ввода до DELETE, отзыв с подтверждением по повторному чтению |
| Emergency door code (`temporal-codes`) | `test_temporal_code.py` + `test_temporal_code_sensor.py`: `GET /rest/v1/temporal-codes?accessControlIds=...` (голый массив и обёртка `data`, выбор элемента по id, экранирование query, binary-отказ), сквозные wire-level sentinel-тесты через настоящий `http.py` и `StreamReader` (успех и 500-ошибка не светят код в логи/str/repr/traceback/`diagnostics.py`, `release()`), `SupportsResponse.ONLY`, проверка прав (`GROUP_ID_USER`, `GROUP_ID_ADMIN` и автоматизация `user_id=None` проходят; `GROUP_ID_READ_ONLY` / без прав → `Unauthorized` до `_lock_entry` и без HTTP-запроса; неизвестный `user_id` → `UnknownUser`), структурная изоляция двух аккаунтов по `entity_registry`, отказы на чужую/не-замковую сущность, выгруженную запись, устаревший замок, `500`+`errorCode: 6000`, пустой/битый код и транспортные ошибки; кэшируемый `RestoreSensor` `sensor.*_emergency_code` (привязка к `Intercom`, дедуп по `(place_id, access_control_id)`, разнесённый холодный старт, сохранение ведущего нуля, восстановление свежего кэша <7 дн без HTTP-запросов до истечения TTL, обновление устаревшего/битого кэша, негативный кэш `500/6000`/`[]` через реальный reload без WARNING-ов, сохранение кода при сетевом сбое и повтор через 1 ч, принудительный `homeassistant.update_entity`, entry-scoped синхронизация от `get_temporal_code`, защита от конкурентного тика и чистая отмена in-flight задачи на unload, переводы сущности и атрибутов) |
| Камеры соседних подъездов (#117 / A-152) | синтетические ответы `screen-sections` (форма из DTO APK 9.12.0, живой непустой ответ не снят): создание из секции `ACCESS_CONTROL_CAMERA`, пропуск без `externalCameraId`, `allowVideo` или `serviceActivated`, другие типы секций и битые строки; отказ и не-список — одна жалоба и строка о возврате, остальные камеры места живы; ранг дублей intercom > place > public > neighbor в любом порядке адресов, общедомовая камера в секции соседей сохраняет скрытие, архив и историю, камера домофона одного адреса побеждает общедомовой дубль другого; архив по `videoDownloadAvailable` на стороне координатора; дрейф скрытого элемента соседа и `hidden` не списком в `NEIGHBOR_CAMERAS` → `screens_failed_places`, скрытый сосед не раскрывается после reload; элемент соседа в `PUBLIC_CAMERAS`/`ACCESS_CONTROLS` не скрывает тёзку по номеру; конверт `sections` и посторонние ключи верхнего уровня видны в схеме; скрытие по `NEIGHBORING_ENTRANCE` в любом разделе и видимость при элементе другого типа; своё устройство под адресом без замка и событий, позднее появление, `hidden_by=INTEGRATION`; архив только с `videoDownloadAvailable`, resolve клипа; соседей нет в фоновом опросе истории; диагностика — счётчики и обезличенная схема по местам (`test_response_schema.py` для краёв маски) и сторож, что ни одна строка, число или ключ-данные синтетического ответа, кроме перечислений, не попадает в выгрузку и debug-строку (мутанты правил маски ловятся); сводка за один цикл и без схемы прошлого опроса (`test_neighbor_cameras.py`, `test_neighbor_camera_entities.py`) |
| Media Source archive | browse hierarchy place → camera → day → event, opaque-ID navigation, signed-URL resolve без persistence, retention/playability errors, hidden-camera exclusion, event→camera binding на resolve (event_id из пути валиден только среди событий этой камеры/дня), transient-vs-no-recording mapping, boundary logging с opaque IDs, multi-entry root |
| Media Source live event (A-124) | идущее событие (окончание позже `now - _LIVE_GRACE_SEC`) в списке дня помечено «● Идёт запись» и играемо, завершённое — прежний заголовок; resolve идущего события делегирует эфир camera media source HA для нужной сущности и `target_media_player`, клип не используется; граница окна grace; нет/выключена сущность или отказ эфира → `Unresolvable` без отката на клип; немокнутый вызов публичного `media_source.async_resolve_media` |
| Media Source archive playback (A-124 шаг 2) | `query_camera_archive_stream`: query в порядке приложения, `data.URL`, `Error`/`ErrorCode` при HTTP 200, HTTP 500 / `11005` и транспортный отказ → `None`, ни ссылки, ни тела в логах через настоящий `http.py`; `TZ` — смещение часового пояса HA в момент события (включая летнее время); идущее событие играется через интеграционный same-origin EVENT HLS (`archive_hls.py`), MIME `application/x-mpegURL`, `#EXT-X-PLAYLIST-TYPE:EVENT` с `#EXT-X-MEDIA-SEQUENCE:0`, `#EXT-X-START:TIME-OFFSET=0.000,PRECISE=YES` и неизменным `#EXT-X-TARGETDURATION`, сохранение начального сегмента при росте плейлиста и `#EXT-X-ENDLIST` при завершении/лимите; кодеки H.264 (+ AAC/MP3) и отсев неподдерживаемых; независимые лимиты байтов и длительности в remux (обрыв до завершения сверхлимитного сегмента); bounded `_BytePipe` и закрытие pipe/upstream на всех терминальных путях remux (включая забитый pipe, таймаут `fut.result` без запоздалой публикации, отмену и зависший upstream); идемпотентная остановка при `hass.async_stop()` без `async_unload_entry`; обеспечение отсутствующего PyAV через `async_get_integration_with_requirements(hass, "stream")` без setup `stream` и откат при ошибке; подписанные URL с непрозрачным `session_id` и привязкой к `(session_id, entry_id, camera_id, event_id)`, действующие ровно пока жива сессия — без срока от выдачи, но не дольше абсолютного предела жизни сессии: опрос до предела `200`, после — `404` и остановка, медиаисточник её не переиспользует (A-136), изоляция scope `"archive"` vs `"clip"` (`clip_proxy.py`), `403` на чужих подписях и `404` на остановленных, вытесненных и выгруженных сессиях; лимит активных сессий (LRU только среди годных: истёкшая по абсолютному пределу уходит первой, даже с более поздним доступом, A-136), idle-таймер, разрыв клиента; переиспользование живой сессии и общий resolve под per-entry lock, независимость двух записей, единый бюджет readiness на проверку PyAV, задержанный минт и первый сегмент, прерывание задержанного минта при выгрузке без запуска эфира/сессии, откат на эфир, проброс `CancelledError`, завершённое событие не запрашивает архив; герметичный end-to-end с реальным PyAV и декодированием видео/аудио-кадров и PTS через `importorskip("av")` |
| Clip proxy (A-123, A-137) | общий таймаут загрузки → `502` без трейсбека; клип, дочитанный после выгрузки записи, отдаётся начатому запросу, но в кэш не попадает; недописанный mp4 (`ftyp, free, mdat(size=0)` без `moov`) не кешируется и повторяется в пределах бюджета подготовки, по исчерпании — 503 без записи в кеш; `_mp4_complete`: `moov` до и после `mdat`, 64-битный размер, `size == 0` у последнего box, усечённые заголовок и box, мусор; фикстуры тела клипа — минимальный валидный mp4 |
| ServicePipe / WAF block (A-92) | санитизированные RFC 5737 HTML-фикстуры (`servicepipe_shape1.html`, `servicepipe_shape2.html`, `servicepipe_403_bot.html`: 3 сигнатуры — `REQUEST-ID`, `id="info"` с `datetime:`/`ip:`, `403` `"if you are not a bot"` включая `403` без `Content-Type` с `X-SP-CRID`) на `403` и `200 text/html` (включая `.text()` fallback и `binary=True`); отсутствие ложного срабатывания на обычный `403` HTML с `X-SP-CRID`; реальный `aiohttp`-сервер (побайтно целый JPEG 633/70633 байт на `200 text/html`, нетронутый поток `403 application/json` с `X-SP-CRID`, закрытие `response.closed` на медленном `403`-блоке без удержания `ClientResponse`); bounded read тела (≤64 KiB) и отсутствие чтения на обычных JSON-ошибках `400`/`500`; `redact_request_id`; no-leak sentinel для IP, datetime, полного HTML, `Set-Cookie`, телефона и Bearer-токена в логах и `str`/`repr`; маппинг auth/profile в `waf_blocked` на всех шагах config flow (`user`/token/`password`/`contract`/`sms`) и ru/en переводы; re-raise `ServicePipeBlockError` в `query_sections`/`query_old_cameras`/`query_event_download` и сохранение `bool`/`None` в helper-методах; `UpdateFailed` без reauth, запись и сброс `last_waf_block` в coordinator и безопасная выгрузка в diagnostics; патологическое тело в 64 KiB, включая один незакрытый `<p` с повторами атрибута `id="REQUEST-ID"`, разбирается без зависания event loop (S-32, порог теста 0,25 с); фикстуры несут только синтетический `X-SP-CRID` (S-33) |
| CI | `python-tests.yaml`: pytest на одном ядре — минимальной HA, она же проверяемая (HA 2026.12.0), с PyAV + coverage artifact |
| Readability CI | `readability.yaml`: тесты ратчета читаемости и проверка `check-readability.py` против базы PR на каждом PR с `custom_components/**` или `frontend/src/**`; отчёт рабочего дерева в логе на каждом запуске |
| Website CI | `website.yml`: typecheck + Vitest + production build перед деплоем в `gh-pages`; `website-preview.yml`: те же проверки и сборка с `SITE_PREVIEW=1` на каждом PR с `website/**` |
| Coverage | Каждый модуль пакета выше 95% — это держит шаг CI «Enforce the per-module coverage floor» (порог `FLOOR` в `python-tests.yaml`): агрегатного было бы мало — модуль, упавший до нуля, прячется за общей цифрой. Текущие проценты — в отчёте coverage последнего CI-прогона (лог шага и artifact `coverage-*`) или канонической командой ниже |

Два сценария таймаута EVENT HLS в `test_media_source.py` задают истечение бюджета явно. Они проверяют откат на эфир до завершения фонового останова и отсутствие второго запроса URL архива после ожидания общей блокировки.
`test_archive_hls.py` проверяет закрытие буфера, когда трейлер MPEG-TS превышает лимит байтов при ротации или завершении последнего сегмента.
Тот же набор проверяет закрытие ресурсов при ошибке открытия MPEG-TS или добавления шаблона потока и начало нового сегмента с ключевого кадра, который прошёл проверку DTS.
`test_media_source.py` воспроизводит вытеснение готовой сессии параллельным запросом другой записи HA во время завершения ожидания первого сегмента. Первый запрос переключается на эфир.
`test_operator_failures.py` проверяет, что повреждённая строка в ответе оператора оставляет доступными исправные камеры всех источников адреса. Параметризованные случаи A-128 покрывают и `null` среди домофонов и подъездов, и `{"data": null}` вместо списка: камеры и замки адреса остаются, а домофон без единого разобранного подъезда не превращается в дверь уровня домофона. Не-список вместо всего ответа домофонов, личных или общедомовых камер — отказ своего вида данных: одна жалоба, повтор её не дублирует, исправный ответ даёт одну строку о возвращении, остальные данные адреса целы.
`test_event.py` проверяет, что камера, появившаяся на обновлении координатора, получает выключенную по умолчанию сущность истории движения (A-139).
`test_api_auth.py` и `test_temporary_access.py` проверяют освобождение ответов без чтения тела (`request_sms_code` — A-55; `delete_temp_pass`, `post_dnd_settings`, `query_contracts` 200/204, `open_lock`, `register_push_device`, `unregister_push_device` — A-141), узкие исключения `api.py` (A-19: `RuntimeError` и `CancelledError` пробрасываются с сохранением идентичности) и сквозные S-34 sentinel-ы ссылки временного доступа (`sharedLinkMessage`/`link`) через настоящий `http.py` и реальный `StreamReader` (create, list и JSON-ошибка).
`test_http.py` дополнительно покрывает A-20 (`OperatorResponseError(ClientResponseError)` с отредактированным URL, без сырых заголовков и без server `reason` — S-39; bounded ≤64 KiB JSON error body включая `text/plain` и немедленный `release()`), A-21/S-10 (application-level retry/backoff 0.5с/1.0с строго для non-auth GET на `502`/`503`/`504`, `ClientConnectionError`, `ClientPayloadError`, `TimeoutError` с освобождением/закрытием каждого ответа; запрет повтора для `POST`/`DELETE`/`/auth/*`/`4xx`/`500`/`531`/WAF и `CancelledError`) и два сценария на реальном локальном сервере: закрытие response и освобождение 1-slot пула при `CancelledError` во время зависшего чтения WAF HTML (REST и binary), и распознавание усечённого `503 text/html` ServicePipe за 1 GET без повторов.
`test_config_flow_operator_refusals.py` проходит вход штатным config flow с подменой только сессии aiohttp, поэтому настоящий ответ оператора идёт через `api.py` и `http.py` (A-151, #116). Каждый класс отказа на подтверждении кода, запросе SMS, пароле и данных абонента получает свою причину в форме: неверный код по HAR — `406` с `errorCode` 3001, `errorCode` 3002 при любом статусе, кроме плановых работ 502–504 (они проверяются раньше), 400/401/403/409/429, сетевой сбой, `ClientResponseError` без статуса, тело не JSON и нечитаемое тело (освобождается). Тот же набор проверяет текст оператора в форме (одна строка, до 200 символов), варианты записи номера (в путь и тело уходят 10 цифр), номер договора без изменений, логин с `/?#` одним экранированным сегментом пути, выбор абонента (гость с `accountId: null` по SMS и при повторном входе, второй договор, повторный вход за чужим абонентом, вход паролем — абонент токена, без запроса профиля, два абонента в ответе без фильтра — дрейф: `unknown_account` и строка WARNING без PII, `unknown_account` вместо записи с `None`) и строку WARNING со статусом и безопасным `errorCode`. Утечки номера, кода, пароля и токена проверяются по записям логгеров интеграции, а не по всему `caplog.text`: короткий маркер совпадал с цифрами в чужих строках (F-08). Границы `normalize_login` — таблица в `test_helpers.py`. `test_config_flow_error_translations.py` собирает ключи ошибок формы из исходников `api.py` и шагов config flow и требует перевод каждого в `strings.json`, `en.json` и `ru.json` (F-13).
`test_media_source.py::test_unload_during_archive_lock_wait_raises_unresolvable_without_live` проверяет границу 0.25 с по самой быстрой из трёх попыток: одна остановка цикла событий под нагрузкой CI перешагивала её на одной попытке (F-14, тот же класс, что F-04). Тот же класс закрыт ещё в двух тестах синхронизацией по событию: `test_sip_manager.py::test_end_resends_answer_while_waiting_for_ack` ждёт повтора `200 OK` по событию из `resend_answer` раньше завершения `async_end`, а не `sleep(0.05)`; `test_archive_hls.py::test_async_ensure_archive_pyav_paths` в шагах 4 и 5 ждёт входа потребителей в `asyncio.shield` общего bootstrap, а не записи пробы импорта в потоке executor-а.

Остающиеся gap-и: нет полностью автоматизированного live-теста против оператора и физического домофона; часть широкого REST API покрыта точечными контрактными тестами. Live/PCAP evidence хранится отдельно в `research/intercom-call-probe/`. Sentinel ссылки временного доступа через настоящий `http.py` (S-34) и освобождение ответа `delete_temp_pass` (A-141) покрыты (PR #149). Обработка отказа `answer`/`hangup` в карточке вызова покрыта в `frontend/test/call-card-service-error.test.ts` (A-146). Защита A-147 (поля `DeviceInfo` задаются в конструкторе, а не ключом) теперь в CI: job pytest идёт на HA 2026.12.0, где запись ключом в dataclass ядро отмечает как устаревшую, и это ловит `test_setup_reports_no_core_usage_of_integration` (прежний gap QA F-06 закрыт подъёмом минимума).

В [тестах автоматизаций домофона](../../tests/test_doorbell_blueprints.py) Home Assistant выполняет оба шаблона через реальный путь `mobile_app.device_action` (с подменой только внешней границы доставки) и YAML сценария Яндекс Станции. Проверяются смена двери, задержанная очистка предыдущего звонка в ту же дверь, немедленный сброс экрана при медленной отправке, восстановление состояния, просроченный звонок, ответ по SIP, защита кнопок и голосовое открытие только объявленной двери. При раннем отбое проверяем пропуск снимка, а при уже начатой отправке снимка — повторное снятие по метке именно этого вызова. Для голоса проверяем переход от `IDLE` к `NONE` или `SPEAKING` и отказ при устаревшем состоянии речи. Фактический показ уведомления проверяется на телефоне.

## Фактическая структура по слоям

```
tests/
├── conftest.py                    # PHC fixtures + optional HA-module mocks
├── test_init.py / test_config_flow.py / test_reconfigure_flow.py / test_options_flow_clear_creds.py / test_reauth_reload.py
├── test_http.py / test_api_push.py / test_api_camera.py / test_api_history.py / test_api_sip.py / test_diagnostics.py
├── test_camera_*.py / test_call_camera*.py / test_go2rtc_*.py
├── test_stream_manager*.py / test_sensor_rtsp_urls.py / test_config_flow_keep_warm.py
├── test_event.py / test_history.py / test_history_ws.py / test_media_source.py / test_archive_hls.py / test_api_media.py / test_clip_proxy.py / test_history_translations.py / test_fcm.py / test_sensor_call_state.py
├── test_sip_*.py / test_uplink_ws.py
├── test_device_hierarchy.py
├── test_neighbor_cameras.py / test_neighbor_camera_entities.py / test_response_schema.py
├── test_secret_log_gate.py / test_audit_reconciliation_gate.py / test_git_tidy.py
├── test_python_complexity_gate.py / test_readability_gate.py
├── test_aidd_contracts.py / test_exception_translations.py
└── entity, visibility, balance, DND, helpers и migration regressions

frontend/test/                      # Vitest: call card/history/mic/i18n/build
website/test/                       # Vitest: compat/wizard/scenario/automations/sync/seo
```

## Coverage checklist по слоям

Список ниже — поддерживаемый checklist сценариев. Точные имена и фактический inventory всегда берутся из `tests/test_*.py`; новые сетевые контракты должны получать отдельный regression-тест до изменения реализации.

### 1. Config flow (`test_config_flow.py`)

**Минимальный happy path:**

- `test_user_phone_sms_skip_go2rtc` — phone → contract → sms → go2rtc_menu → skip → CREATE_ENTRY.
- `test_user_phone_password` — phone (password=true) → password → go2rtc_menu → skip → CREATE_ENTRY.
- `test_user_access_token_advanced` — advanced mode → access_token → go2rtc_menu → skip → CREATE_ENTRY.
- `test_go2rtc_setup_with_validation` — go2rtc_menu → go2rtc → validate ok → CREATE_ENTRY.

**Error cases:**

- `test_invalid_phone` — пустой phone → errors `invalid_phone`.
- `test_unregistered_phone` — 204 от API → errors `unregistered`.
- `test_invalid_login` — 400 → errors `invalid_login`.
- `test_invalid_password` → errors `invalid_password`.
- `test_invalid_sms_code` → errors `invalid_code`.
- `test_sms_rate_limit` — 429 → errors `limit_exceeded`.
- `test_config_flow_operator_refusals.py` — отказы оператора через настоящий `api.py`: `invalid_code` (406/3001 и 3002), `planned_work`, `operator_refused`, `contract_problem`, `operator_message`, `cannot_connect`, `unknown_status`, `unknown_account`; ответ 307 с одним договором — сразу шаг SMS, отказ запроса SMS в форме телефона; тела запроса SMS и подтверждения по моделям приложения (порядок ключей, `profileId` только непустой, без null) и строка формы договоров без значений; договор без `operatorId`/`address` или тело не того вида — `unknown_status`, номера договора null не уходят в тела и не мешают входу (A-151).
- `test_invalid_contract` — несуществующий subscriber_id.
- `test_go2rtc_unreachable` → errors `go2rtc_unreachable`.
- `test_go2rtc_streams_api_failed` → errors `go2rtc_streams_api_failed`.

**Abort cases:**

- `test_already_configured_by_token` — повтор по access_token → abort `already_configured`.
- `test_reauth_by_account_subscriber` — совпадение account+subscriber+name → обновление data → abort `reauth_successful`.
- `test_reauth_into_another_account_leaves_entry_untouched` — нативный reauth в другой аккаунт → abort `wrong_account`, `entry.data` не изменён.
- `test_reauth_keeps_the_stored_device` — нативный reauth сохраняет uuid и модель телефона записи.
- `test_reauth_reload.py` — reauth загруженной записи (с go2rtc и без), с неизменными данными, после неудачного setup, устаревшая ветка повторного добавления и ключи FCM, записанные посреди выгрузки: ровно одна перезагрузка и ни одного отчёта ядра `update listener` (A-148).
- `test_reconfigure_flow.py` — нативный reconfigure (`SOURCE_RECONFIGURE`, A-26): `supports_reconfigure`, happy-ветки (access_token, SMS 307 и multi-contract, пароль, переименование у оператора, legacy с `user_agent.account_id`, подтверждённый по `subscriber_id` гость с `accountId=None` и обогащением пустого счёта из SMS-договора), fail-closed `wrong_account` на чужом госте (`accountId=None`) по токену и SMS-договору без `subscriberId` на legacy UA-only записи, на конфликтующем непустом `accountId` профиля при SMS, на полностью без-ID legacy-записи при сохранении reauth-восстановления и на чужом multi-contract SMS с нулём перезагрузок (S-31), защита от гонки параллельных и межшаговых отправок (токен+токен, 307 SMS+отложенный токен без мутации бренда, двойной 307 и двойной выбор договора с одним SMS POST, пароль, SMS, `user`, S-40), сохранение go2rtc / FCM / `visibility_migration_v2` (до и после reload) / устройства и pre-A-156 бренда Дом.ру (S-14, A-156), ошибки формы и `OperatorMessageError` на шаге `reconfigure` с `{account}` / `{message}` (A-142), откат бренда при отказе 307-SMS, одна перезагрузка для загруженной (включая name-only при актуальном `APP_VERSION` и здоровом go2rtc строго через `RECONFIGURE_RELOAD_DATA`, с очисткой при `UNLOAD_IN_PROGRESS` и сохранением live hot-apply `OptionsFlow`), незагруженной и неизменной записи (A-148), переводы `config.step.reconfigure` в `strings.json` и `translations/{en,ru}.json`.
- `test_missing_phone_abort` — переход в password без phone → abort `missing_phone`.
- `test_missing_contract_abort` → abort `missing_contract`.

### 2. Options flow (`test_options_flow_clear_creds.py`)

- `test_options_enable_go2rtc_valid_url` — happy path.
- `test_options_enable_go2rtc_invalid_url` → errors.
- `test_options_disable_go2rtc` → CREATE_ENTRY (options).

External RTSP options (`test_config_flow_keep_warm.py`): both flags default false; hidden publication depends on the main option; skip/disable normalizes both to false; initial and options flows persist both keys without changing config-entry `VERSION`.

### 3. Init / migrations (`test_init.py`)

- v1 → v3, v2 → v3 и актуальный v3 no-op без потери entry data.
- Failed FCM stop блокирует обычный unload/reload и сохраняет owner.
- Setup-unwind через HA core удаляет owner только после successful stop; failed stop сохраняет его и блокирует replacement на следующей регистрации.
- Surviving owner не заменяется: entry загружается с остальными платформами, FCM остаётся degraded с Repairs и не создаёт HA setup-retry loop.
- FCM claim/start отложены до последнего fallible setup-await.
- Removal после failed unload повторяет stop старого owner; повторный failure сохраняет ownership и возвращает HA `require_restart`.
- Поздний FCM callback после terminal stop не публикует событие звонка.
- Удаление entry очищает только его persistent FCM Repair до best-effort remote cleanup.

### 4. Coordinator (`test_coordinator_no_double_http.py` + entity regressions)

С mocked `ElektronnyGorodAPI`:

- `test_query_screens_settings_called_once_per_refresh`.
- `test_query_access_controls_called_once_per_refresh`.
- `test_data_still_correct_after_dedup`.

### 5. API / HTTP (`test_http.py`, `test_api_auth.py`, `test_api_push.py`, `test_api_history.py`, `test_api_sip.py`, `test_temporary_access.py`)

С mocked aiohttp responses и локальными `aiohttp`/TCP серверами:

- `OperatorResponseError(ClientResponseError)` (A-20) и S-39 sentinel: отредактированный URL, пустые заголовки/reason, bounded ≤64 KiB JSON error body (`application/json`, `+json`, `text/plain`), обязательный `release()` на каждом отказе и `close()` на `CancelledError`/обрыве.
- Bounded GET retry/backoff (A-21/S-10): 2 повтора (`0.5s`, `1.0s`) строго для non-auth GET на `502`/`503`/`504`, `ClientConnectionError`, `ClientPayloadError`, `TimeoutError`; запрет повторов для `POST`/`DELETE`/`/auth/*`/`4xx`/`500`/`531`/ServicePipe WAF (включая усечённый `503 text/html` WAF на реальном сокете — 1 GET).
- Реальный `aiohttp` `TCPConnector(limit=1)`: отмена зависшего WAF HTML чтения закрывает response и освобождает единственный слот пула для следующего запроса (REST и binary).
- Узкие исключения `api.py` (A-19): `RuntimeError` и `CancelledError` не перехватываются; `ServicePipeBlockError` пробрасывается по A-92.
- Освобождение ответов без чтения тела (`delete_temp_pass` — A-141, `request_sms_code` — A-55, `post_dnd_settings`, `query_contracts` 200/204, `open_lock`, push) и S-34 wire-level sentinel временного доступа через `StreamReader`.

- `test_query_contracts_status_300_returns_contracts`.
- `test_query_contracts_status_200_password_required`.
- `test_query_contracts_status_204_unregistered`.
- `test_query_contracts_status_400_invalid_login`.
- `test_verify_password_success`.
- `test_verify_password_400_invalid`.
- `test_request_sms_code_429_limit_exceeded`.
- `test_wrong_sms_code` (406 → `invalid_code`).
- `test_expired_token_on_subscriber` (401 на `subscriber-places` → `unauthorized`).
- `test_query_balance_returns_data`.
- Без тела `content-type` не объявляется (POST, DELETE); с телом POST и DELETE объявляют JSON (как Retrofit; HAR `guests/link`, отписка push).
- History contract: exact `/events/search` POST body/sort encoding and exact forpost camera-event query; typed DTO intentionally excludes backend message and preserves requested camera identity separately from internal `CameraID`.

### 6. Durable history (`test_history.py`, `test_history_ws.py`, `test_event.py`, `test_history_translations.py`)

- Silent first baseline per source, later newest-first overlap and chronological emit; discovering another source does not replay its old rows.
- Per-stream bounded opaque-ID watermark round-trip prevents restart duplicates.
- General/camera failures degrade independently; private camera source excluded; disabled camera-history entities make no camera API request.
- `HistoryManager` persists only ID lists, cancels interval on unload and skips overlapping ticks instead of queueing API cycles.
- Access/camera EventEntity routing uses config-entry-scoped signals, stable IDs, allowlisted state attrs and ru/en translations for every declared event type.
- Access history and call-state entity setup preserve operator IDs when selecting one entrance per access control. The WebSocket browse target keeps its normalized string lookup.
- Browse WebSocket verifies EventEntity read permission, config-entry/source binding, page bounds and exact sanitized previous-page response.
- The entity registered by HA setup can be browsed under its existing ID. The address and the visible events stay scoped to that entity.
- Frontend model tests exact command shape, untrusted/cross-entity response rejection, overlap dedup, partial-refresh feed preservation, date groups, time formatting and RU/EN labels.

### 7. go2rtc and external RTSP manager

Files: `test_go2rtc_validate.py`, `test_go2rtc_upsert.py`, `test_go2rtc_client.py`, `test_go2rtc_audio.py`, `test_options_flow_clear_creds.py`, `test_stream_manager.py`, `test_stream_manager_reconcile.py`, `test_stream_manager_scheduler.py`, `test_stream_manager_lifecycle.py`, `test_sensor_rtsp_urls.py`.

- `test_validate_go2rtc_happy_path` — GET 200 + PUT 200 + DELETE cleanup.
- `test_validate_go2rtc_unreachable` — connection error.
- `test_validate_go2rtc_streams_api_failed` — PUT 500.
- S-17/S-18 no-leak sentinel regressions (`test_go2rtc_validate.py`): validation PUT/cleanup HTTP errors log only `HTTP <status>` without reading response bodies, `ClientError` cleanup logs only `type(err).__name__`, and RTSP probe failure logs only parsed `host:port` without URL credentials or query tokens.
- `test_normalize_base_url_strips_slash`.
- `test_derive_rtsp_host`.
- Explicitly empty options override stored values for stream publication. Call-camera setup and SIP retain their fallback to stored endpoints and credentials while honoring an explicitly disabled option.
- Operator-camera source writes remain PATCH-only: errors never fall back to streams PUT. Dedicated preload list/PUT/DELETE stores only stable names; parsed producer snapshots strip the raw source URL.
- Initial operator mint + PATCH + preload is deduplicated across HA-open/ background/recovery reasons and uses HA-managed task lifecycle.
- Active-preload refresh performs mint+PATCH without replacing its consumer; preload failure retries only after minting another one-time URL.
- Publishability/eligibility matrix covers main-off, disabled, hidden and hidden-sub-option. Disabled always wins; hidden policy controls only background publication and preload ownership.
- Before visibility sync, background work for an API-hidden camera performs zero operator mint, go2rtc PATCH and preload calls; a persisted user-shown override remains publishable. Explicit HA-open/recovery for an enabled hidden camera performs lazy mint/PATCH without preload both during setup and after manager startup, even when background publication is off.
- Scheduler covers deterministic cold-start jitter, short 0.5-second interactive policy-on ramp, 28:30 success cadence, 15..300s retry and idempotent stop.
- Reconcile restores missing streams/preloads after go2rtc restart, re-arms an inactive producer within the next minute and removes preload before deciding whether external consumers require deferred stream deletion.
- Config-entry lifecycle proves visibility sync precedes manager start; option-off startup removes preloads and idle streams but preserves active viewers, while unload leaves no task/listener/timer ownership.
- Compatible publication-option saves update the existing manager without config-entry reload, preload disable/enable, PATCH or operator mint. Main off cleans in place, main on schedules missing cameras, and transport/auth changes retain the reload fallback.
- A late background mint cannot PATCH after an option-off policy transition; if PATCH was already running, the existing consumer-aware cleanup path is retained without adding a separate on-demand polling loop.
- Stop waits for a running reconcile and removes a pending preload whose request was cancelled after it may already have reached go2rtc.
- Entity proactive refresh skips background-eligible manager streams so a preload consumer cannot synchronize every camera into a 28:30 burst.
- Diagnostic sensor counts only eligible+present+preloaded+active+fresh streams and excludes operator URL, token, password and authenticated RTSP URL.

Mocked tests prove policy and orchestration, not end-to-end playback. Before merge, run the nine revised live scenarios in [`go2rtc-stream-manager/design.md`](../features/go2rtc-stream-manager/design.md): especially `>1h idle -> external RTSP without HA-open`, active consumer across PATCH and go2rtc restart recovery within 60 seconds.

### 8. Helpers (`test_helpers.py`)

- `test_hash_password_golden`, `test_hash_password_matches_reference_algorithm`.
- `test_hash_password_timestamp_golden`, `test_hash_password_timestamp_varies_with_time`.
- `test_contains`.
- `test_dedupe_by_id_keeps_first_occurrence`, `test_dedupe_by_id_with_rank_keeps_the_best_at_the_first_position`.
- `test_append_unique_skips_existing_id`.
- `test_capped_exponential_backoff_avoids_overflow`.
- `test_normalize_login` — таблица границ.

### 9. Realtime intercom (`test_fcm.py`, `test_sip_*.py`, `test_call_camera*.py`)

- FCM parsing и dispatcher lifecycle; bounded watchdog state machine `HEALTHY → SUSPECT → VERIFYING → OPEN → VERIFYING → HEALTHY`.
- Вызов общего домофона (`test_fcm.py`, `test_event.py`): `ring` и `ended` получают адрес текущего аккаунта при однозначном совпадении панели. Неизвестная или неоднозначная панель сохраняет исходный `PlaceId`, как и известный адрес при неполном списке замков. Пуш гостевой записи не меняет event-сущность и SIP-вызов записи владельца.
- Разбор Web Push заголовков `crypto-key`/`encryption`: реальная http_ece-криптография без мока, на форме, снятой с прода (`dh=<87>; p256ecdsa=<87>`). Проверяются обе исторические ошибки — `binascii.Error` без padding и `Invalid EC key.` с ним — и то, что нормализация их снимает. Плюс выбор сегмента по метке независимо от порядка, восстановление метки у значения без неё, правка `app_data` на настоящем protobuf и изоляция патча: соседний клиент того же класса остаётся нетронутым. Тесты с реальной зависимостью берут её в обход `conftest`-мока и скипаются, если её нет.
- Конечный `abort_on_sequential_error_count`: сам факт передачи значения в `FcmPushClientConfig` и полный проход terminated-клиента до OPEN. Отключённый предохранитель делает этот путь недостижимым и подвешивает event loop.
- Capped 15m/1h/6h/24h backoff, quiet OPEN до deadline, persistent Repairs create/retain/delete, multi-entry isolation, removal cleanup и no-secret output.
- Startup/check-in/operator-bind/watchdog/unload races serialized per entry; pre-start clients are discarded without dependency `stop()`, while a failed started-client stop retains ownership and blocks replacement on both ordinary reload and setup-unwind.
- REGISTER profile: FCM `Call-Id`, `Accept: application/sdp`, Contact push-params без лишнего `transport` parameter.
- INVITE pre-answer: немедленный `100 Trying`; `200 OK` только в `accept()`.
- `CANCEL`/`487`, `BYE`, detach/release и malformed-network-input cleanup.
- Call-ID guards, held caller switching, FCM-ended во время живого разговора.
- Отбой на панели (A-120): держимый вызов `200 OK` → `ACK` → `BYE`, `BYE` уходит и без `ACK` и при отмене/сбое; повтор `200 OK` с удвоением интервала (T1, 2·T1, …; снимается с таймаутов ожидания, не с часов); ACK чужого Call-ID ответ не подтверждает; `487` не уходит на CANCEL после нашего `200 OK`. Тихий release — при выгрузке, FCM `ended`, смене звонящего и держимом плече без вызова.
- Открытие двери (A-120): успешный `lock.unlock` через `SIGNAL_DOOR_OPENED` гасит вызов той же панели, другой панели и отказ оператора — не трогает; открытие, дождавшееся лока при звонке другой панели, ничего не меняет; звонок другой панели во время ожидания ACK не теряется, дубль `ring` снимаемого вызова его не оживляет; сбой сети при отбое не оставляет экран звонить. Hold, завершившийся после звонка другой панели или FCM `ended`, отпускает устаревшее плечо тихо и не мешает hold нового вызова; ответ без held-плеча оставляет разговор за принятым вызовом. Hold, завершившийся после истечения окна ответа, тоже отпускает плечо тихо. `ring` во время ответа (подъём моста, `accept`, fallback) игнорируется: принимаемое плечо не отвязывается и не снимается, «Разговор» идёт с идентификаторами принятого вызова; после прерванного ответа звонки снова принимаются.
- При проверке сигнала открытия замка `test_lock.py` дожидается обработчиков HA после вызова сервиса. Проверка учитывает и отправленный сигнал, и его отсутствие при отказе оператора.
- RTP G.711, AudioBridge downlink, UplinkSink/WebSocket uplink.
- One-build-per-call, concurrent first-open dedup, shared producer и teardown.
- Камера вызова на настоящих `Camera` и `Stream` ядра (`test_call_camera_lifecycle.py`, A-155): после настоящего setup без звонка она `idle` без `STREAM`, HA Stream не создаётся, HTTP-снимок отдаёт JPEG-заглушку без обращений к оператору и go2rtc. Звонок идёт публичным путём контроллера (FCM `ring` → `async_answer`); `STREAM` публикуется при готовом media, и в момент публикации WebRTC-провайдер уже выбран. Отбой и BYE с панели, с preload и без, останавливают и отсоединяют HA Stream, не меняя настройку пользователя; следующий звонок получает новый Stream; выгрузка во время звонка тоже не оставляет worker. Поздний ответ сети после отбоя — на шаге видео и на шаге upsert, с preload и без, и BYE между сборкой и пробуждением ждущего HLS-открытия — не оставляет ни стрима в go2rtc, ни Stream у камеры; конец звонка во время выбора провайдера не оставляет `STREAM` и провайдера. Конец звонка, пока настоящий `WebRTCProvider` go2rtc ядра ещё регистрирует камеру (REST `preload.list`, при preload — `preload.enable`), при отбое, BYE и выгрузке записи не оставляет ни провайдера, ни preload; то же для выбора провайдера, который ядро само ставит задачей на публикации `STREAM`, когда первая сборка источника сорвалась, а повторная в этой задаче прошла; подменён только REST-клиент go2rtc. Если аудио-мост не поднялся, камера несёт `video_unavailable`. Сам worker подменён заглушкой, которая держит «соединение» до просьбы ядра выйти. Карточка поверх этого — `frontend/test/call-card-dom.test.ts`: настоящий рендер в happy-dom, full и compact, с подменённым `ha-camera-stream`, который, как фронтенд, читает capabilities только при смене сущности; плеер камеры вызова появляется только со `STREAM`, в том числе когда состояния приходят одной пачкой, снимается на `ended` и для следующего звонка создаётся заново.
- Микрофон при повторном использовании подписки (`tests/test_uplink_ws.py`, A-165). После смены аккаунта или перезагрузки записи кадры получает контроллер текущего вызова. Между вызовами кадры отбрасываются.
- Подписка микрофона карточки (`frontend/test/mic-controller-uplink.test.ts`, A-161) на фейке соединения, который, как home-assistant-js-websocket, при переподключении ставит в `socket` новый WebSocket, а между ними `undefined`: повторный `start()` на новом сокете подписывается заново и шлёт кадры с новым `handler_id` в новый сокет; на том же сокете второй подписки нет; переподключение посреди разговора даёт одну переподписку, до её ответа кадры не уходят; ошибка подписки на старте и посреди разговора останавливает микрофон без отправки кадров. WebAudio и `getUserMedia` подменены. Один владелец запуска (ревью A-161, R1/R2) через публичные `start()`/`stop()`: `stop()` во время ожидания подписки — захват не оживает, дорожки и AudioContext освобождены, полученный handler переиспользуется следующим запуском на том же сокете; два `start()` до ответа — один захват и одна подписка. На `43b9c0c` R1 и R2 падают.
- Голос гостя по HA-WS (ADR-0018, A-162). Бэкенд — `tests/test_downlink_ws.py` на настоящем `DoorbellCallController` (SipManager и мост подменены, соединение HA — мок): подписка без вызова — `no_active_call`; кадры идут подписчику пакетами по 2 кадра с верным base64 и форматом; unsubscribe и разрыв снимают подписчика, не трогая остальные приёмники; отбой и BYE досылают остаток и `ended`, дальше тишина; следующий вызов подписчиков не наследует; мост не поднялся — голос всё равно доходит; мост и подписчик получают одни и те же кадры; несколько подписчиков; упавший подписчик не лишает кадров остальных. Карточка — `frontend/test/downlink-player.test.ts`: таблица μ-law против `audioop.ulaw2lin` (опорные байты и сумма модулей), апсемплинг, расписание буферов (первый кусок с запасом, встык, опоздание и разрыв — заново запас, пачка после затора — потолок и выброс, догон), подписка `resubscribe: false`, `ended`, один владелец запуска, переподписка на новом сокете по `ready` и её отсутствие на том же сокете или без сокета, блокировка звука без жеста и пробуждение в жесте, громкость. Настоящий рендер — `frontend/test/call-card-audio.test.ts`: видео всегда без звука, «Звук» управляет голосом гостя, «Принять» будит AudioContext синхронно в тапе, CTA без жеста и его снятие тапом, компактный вид без голоса, LIVE только при растущем `currentTime` (настоящий сторож с таймером), двойной тап настоящей кнопки микрофона и удаление карточки во время подписки (R1/R2, падают на `43b9c0c`). Сторож кадров — `frontend/test/call-video.test.ts` (`VideoWatch`).
- Обрыв соединения и жизненный цикл карточки (ревью PR #138, раунд 1). Фейк соединения в `downlink-player.test.ts` повторяет hajs 9.9.0: `drop()` — сокета нет, подписки в полёте отклонены `connectionLost()`; `reopen()` — новый сокет, затем `ready`. Разрыв до ответа первой подписки и до ответа переподписки не останавливает плеер — подписка на следующем сокете; отказ сервера останавливает с читаемой ошибкой. То же для микрофона в `mic-controller-uplink.test.ts`. В `call-card-audio.test.ts`: HA скрыл и показал ту же карточку (с новым hass и без) — голос гостя подписывается заново; карточку сняли, пока ждали `Permissions.query` (отложенный и сразу разрешённый) — захвата и кадров нет; `diagnostics: false` посреди звонка — ни одной новой записи. `ha-ws.test.ts` — распознавание разрыва и текст ошибок hajs. Все эти тесты красные на `d92c76b`. Раунд 2 (HA-R2-01): скрытая карточка получает hass `active` — ни подписки, ни AudioContext, ни записей диагностики, после показа — ровно одна подписка; звонок кончился, пока карточка скрыта, — после показа ничего не поднимается (красный на `638485f` — первый сценарий); `diagnostics: false` сразу после ухода карточки — последний снимок не уходит (R2-B, красный на `638485f`), и `CallDiagnostics.cancel()` после `stop()`. Ревью CodeRabbit: `tests/test_downlink_ws.py` — неполный пакет уходит по сроку при разрыве RTP, полный пакет и unsubscribe снимают срок, конец разговора досылает остаток один раз; `call-video.test.ts` — кадры стоят при растущем `currentTime` → не LIVE, счётчик кадров на нуле → запасной `currentTime`; `call-card-audio.test.ts` — MJPEG-плеер без LIVE и без чипа, CTA звука над заглушкой «Загрузка видео…», подсказка про HTTPS остаётся после тапа микрофона на HTTP, отбой снимает подписку ровно один раз; `mic-controller-uplink.test.ts` — `stop()` сразу освобождает дорожку незавершённого запуска, отказ до первого `await` сообщается карточке; `call-diagnostics.test.ts` — без повторной записи пакета, который забрал тик, последняя запись `stop()` последняя, `cancel()` в том же стеке, что `stop()`.
- Канал голоса гостя `guest_audio_route` (A-163, ADR-0018 §7). `downlink-player.test.ts`: `resolveGuestAudioRoute` (умолчание `auto`: `call` только при `Android` в User-Agent, на iPhone, iPad с десктопным User-Agent, Windows и Mac — `media`, явные `media` и `call` перекрывают); при `media` захват второго контекста не создаёт, свой контекст — без опций; `call` — без захвата второго контекста нет и голос сразу в своём, захват открыт — новый контекст с `latencyHint: "playback"`, голос в нём встык за запасом своего (`rebase`); пока браузер этот контекст не запустил — голос в своём; выключение микрофона глушит и закрывает контекст `call`, голос в своём, повторное включение — новый контекст; микрофон выключили, пока свой контекст доигрывает хвост, — новые куски встают за хвостом без наложения (ревью R1, красный на `7004e17`); смена опции на `media` посреди разговора закрывает `call`; отбой закрывает `call`; «Звук» глушит оба, в том числе созданный при выключенном звуке; `dispose()` закрывает оба; компактный вид (плеер не запущен) контекст не создаёт; поля диагностики `route`, `ctx_src`, `after_capture`, `latency_hint`, `ctx_rate`, `base_ms`, `out_ms`. `mic-controller-uplink.test.ts`: `onCapture(true)` сразу после `getUserMedia` (подписка ещё в полёте), `onCapture(false)` при `stop()` до остановки дорожек и один раз, отказ `getUserMedia` — без сигнала, сбой подписки после захвата — открытие и закрытие. `call-card-audio.test.ts` на настоящем рендере: валидация опции (`auto`, `media`, `call`), итоговый канал по User-Agent и явное значение поверх него, `media` при включённом микрофоне третьего контекста нет и голос в контексте тапа; в `call` порядок «контекст тапа → захват → контекст голоса («playback») → контекст микрофона» и голос в контексте голоса, а не микрофона; выключение микрофона кнопкой — оба контекста закрыты, голос в своём, повторное включение — новый контекст «playback»; отказ в доступе — голос сразу как в `media`; `dl` в снимке диагностики (`route`, `route_cfg`). Без `latencyHint` или без `floor` падают пять тестов `call`.
- Диагностика звонка (ADR-0018) — `frontend/test/call-diagnostics.test.ts`: сводка `getStats` без адресов, портов и URL (тип пары кандидатов, входящие видео и звук, Firefox `selected`), `scrub()` на вложенных ключах и строках-адресах, краткий UA (Android WebView и iOS WKWebView приложения HA, десктоп), поиск peer connection по общему треку, частота 2 с, склейка событий в 0,5 с, не больше двух записей в секунду, последний снимок и тишина после `stop`, устойчивость к ошибкам сбора и отправки. В `call-card-audio.test.ts` — запись `system_log.write` (info, logger карточки) на активном звонке без адресов и сущностей, остановка на отбое и при удалении карточки, `diagnostics: false`.
- Локализация устройства камеры вызова (A-144) — `tests/test_call_camera.py` и `tests/test_call_camera_lifecycle.py`: `DeviceInfo.translation_key="intercom_call"` без хардкод-имени, переводы `device.intercom_call.name` в `strings.json` и `translations/{en,ru}.json`, разрешение имени устройства и `friendly_name` по `hass.config.language` (`en` → «Intercom call» / `camera.intercom_call`, `ru` → «Вызов домофона» / `camera.vyzov_domofona`) и сохранение прежнего `entity_id` у существующих записей реестра.
- Отказы сервисов `answer`/`hangup` в карточке вызова (A-146) — `frontend/test/call-card-service-error.test.ts`: отсутствие unhandled rejection, локальное состояние соединения и его сброс при отказе (включая `connecting` с сохранением `Retry` после закрытия баннера), изоляция ожидания и ошибок по `(sensorEntityId, call_id)` при смене домофона или нового `call_id` на той же панели, блокировка `Answer`/`Retry` во время `hangup` в полёте при сохранении `Cancel` во время `answer`, локализованный текст по `translation_domain`/`translation_key` (RU/EN + fallback) в full и compact раскладках.

## Тестовые зависимости и команды

Конфигурация хранится в `pytest.ini`, зависимости — в `requirements_test.txt` и пинах `env` CI (`PHC_VERSION`, `HA_VERSION`). Канонические локальные команды:

```bash
PYTHONPATH=. .venv/bin/pytest tests/ -q
PYTHONPATH=. .venv/bin/pytest tests/ \
  --cov=custom_components/elektronny_gorod \
  --cov-report=term-missing -q
```

## CI workflow

Реализован: [`.github/workflows/python-tests.yaml`](../../.github/workflows/python-tests.yaml).

Правки только в `blueprints/**` или в `website/src/data/automations.ts` запускают ту же проверку HA для pull request и push в `master`.

Архитектурные решения, отличные от изначального дизайн-наброска:

- **Одно ядро вместо матрицы.** Минимум интеграции (`hacs.json`) и проверяемая версия совпадают — HA 2026.12.0, — поэтому плечо одно, а не min/current. Пины PHC и ядра — в `env` workflow (`PHC_VERSION`, `HA_VERSION`), общие для pytest и pyright; совпадение `HA_VERSION` с `hacs.json`, имя job-а и установку из общих пинов в обоих job-ах держит `test_ci_jobs_check_the_declared_minimum_core`. Когда минимум и выпущенное ядро снова разойдутся, матрица возвращается.
- **Ядро поверх PHC до выхода PHC под 2026.12.** Последняя сборка PHC закреплена на HA 2026.10.4, сборки под 2026.12 нет (решение владельца: не ждать её). PHC ставится первым, затем `requirements_test.txt`, затем `homeassistant==${{ env.HA_VERSION }}`: ядро своими точными пинами поднимает зависимости, которых требует 2026.12. pip печатает конфликт с пином PHC и завершается успешно; следующая строка шага проверяет, что стоит именно объявленное ядро. Плагин PHC на 2026.12 без обхода не загружается, поэтому шаг «Run pytest» запускает pytest из `python -` с двумя обходами до загрузки плагина: `import homeassistant` раньше `respx` (ядро подменяет `httpx` на `httpx2` и падает, если `httpx` уже импортирован) и `_clear_logger_overwrites`, переехавший в `homeassistant.components.logger.helpers`. Обоснование каждой строки — комментарием в workflow. **Когда выйдет PHC под 2026.12:** `PHC_VERSION` поднимается до неё, `HA_VERSION` и установка ядра поверх, оба обхода и локальная копия обхода в runbook удаляются, запуск снова — plain `pytest`.
- **PHC ставится отдельным `pip install` перед `requirements_test.txt`** — версия PHC из `env`, не из файла. Собственных зависимостей у `requirements_test.txt` больше нет: PHC тянет pytest, pytest-cov и coverage сам.
- **turbojpeg mock** в `tests/conftest.py` — `pytest-homeassistant-custom-component` не тянет optional HA-extras, нужно для `homeassistant.components.camera.img_util`.
- **Path-filter на push и pull_request** — docs-only коммиты CI не запускают.
- **Проверяемое ядро — выпущенное.** Пин `HA_VERSION` — финальный релиз, не бета: прежний пин current-плеча молча ставил бету, и gate «current HA» проверял не то ядро, которое получат пользователи (A-140).
- **go2rtc-client по пину ядра.** Тесты камеры вызова с настоящим WebRTC-провайдером go2rtc ядра (`test_call_end_during_go2rtc_registration_leaves_no_provider`, A-155) импортируют `homeassistant.components.go2rtc`, а тот — `go2rtc-client`, которого PHC не тянет. Шаг CI ставит требование `go2rtc-client==…` из manifest интеграции `go2rtc` установленного ядра и импортирует пакет, как с PyAV: без него тесты ушли бы в `importorskip`. Локально — по [`runbooks/testing.md`](../aidd/runbooks/testing.md).
- **PyAV по пину ядра.** PHC PyAV не тянет, и без неё remux-тесты `test_archive_hls.py` молча уходили в `importorskip`. Шаг CI читает требование `av==…` из manifest интеграции `stream` установленного ядра (после установки ядра поверх PHC) и ставит ровно его, затем импортирует `av` — сломанное колесо роняет шаг, а не превращает тесты в skip. Так job проверяет ту PyAV, с которой работает его версия HA, и пин не поднимается руками вместе с ядром.
- **Отдельный job `pyright`** — статический анализ не смешан с прогоном тестов: у него своя установка (HA-типы берутся из ядра, поэтому окружение то же, что в job-е pytest, из тех же пинов `env`) и своё условие падения. pyright ставится через pip, а не сторонним экшеном. Стаб `typings/voluptuous/__init__.pyi`, которым CI закрывал подмену `voluptuous` на `probatio` на HA 2026.10, удалён вместе с записью в `.gitignore`: интеграция импортирует `probatio` сама (A-140).
- **Ruff** отдельным job проверяет production-код на изменяемые значения аргументов по умолчанию, замыкания на переменные цикла и отдельные блокирующие вызовы в async-функциях. Точный набор и версия закреплены в workflow.
- **Проверка сложности Python** внутри Ruff job сравнивает точный head PR с merge-base. Новый C901 от 10 или рост существующей функции до этого уровня и выше дают ошибку. Высокая функция с прежней или меньшей оценкой проходит. Сценарии самого гейта проверяются на временных Git-репозиториях.
- **Coverage artifact** `coverage-py<v>-ha<v>` содержит XML и HTML. В `htmlcov/index.html` видны непокрытые переходы. Помодульный порог по-прежнему проверяет `line-rate`; покрытие ветвей используется при ревью.

## Проверка ценности теста

Перед изменением набора сформулируйте, какую ошибку заметит пользователь или потребитель API. Для ревью достаточно короткого ответа на три вопроса. При каких входных данных проявится ошибка? По какому результату её можно обнаружить? Какую безопасную правку тест должен пережить?

[Правила выбора и удаления тестов](../../.agents/rules/test-coverage.md) действуют для интеграции, карточки, сайта и автоматизаций. Примеры ниже показывают, где именно наблюдать результат.

| Что защищаем | Действие и наблюдаемый результат | Что можно свободно менять |
|---|---|---|
| Музыка при звонке | Воспроизвести событие звонка в HA для играющей и молчащей колонок. Проверить фактические адресаты паузы, возврат прежней громкости и отсутствие запуска музыки на молчавшей колонке | Имена локальных переменных, комментарии, группировку действий |
| Замок | При звонке B отправить запоздалые завершение и нажатие от A. Убедиться, что B остаётся активной. Допустимая кнопка B вызывает открытие только B, старая кнопка A не вызывает открытие | Порядок независимых условий и формат шаблона |
| Карточка вызова | Смонтировать карточку, сменить фазу и проверить доступное действие и параметры вызова HA. После отключения проверить освобождение ресурсов | Внутренние имена, структуру вспомогательных функций, текст декоративной подписи |
| Сборка карточки | Проверить загружаемость итогового модуля в окружении без разрешения внешних npm-импортов и регистрацию элементов | Имя переменной сборщика, способ минификации, комментарии |
| Настройка интеграции | Ввести ошибочные данные, получить конкретную ошибку, исправить ввод в том же потоке и проверить созданную запись и её идентификатор | Разбиение валидации на функции |
| Защита персональных данных | Передать различимые синтетические значения, пройти реальный путь вывода, проверить отсутствие секретов и наличие ожидаемой безопасной части | Структуру функций очистки и имена локальных переменных |

### Результаты исследования

В изолированной копии до рефакторинга воспроизведены две пары изменений. У рецепта Станции синхронное переименование `raised` в YAML и обеих копиях README ломало проверку последовательности строк. При инверсии условия перед `media_pause` тот же набор тестов рецептов оставался зелёным. У сборки карточки достаточно было оставить комментарий с `bundle.replace(...)`, чтобы тест опций упал. При отключении упаковки зависимостей тест прошёл, хотя в сгенерированном модуле остался внешний импорт `lit`. Эти пробы объясняют, почему проверка текста исходника плохо защищала оба сценария.

Для повторения возьмите изолированную копию и выполните исходный набор до изменений. Внесите только безопасную правку, проверьте результат и верните исходный вариант. Затем внесите только поломку. Проверка должна указать на потерянный эффект. Ошибка парсера, импорта тестового окружения или синхронизации README не доказывает, что потеря паузы обнаружена. Результаты прогонов и конкретные ревизии фиксируются в PR.

После замены проверок обе безопасные правки прошли. Инверсия условия паузы вызвала сбой тестов Станции. При отключении упаковки Lit не загрузился изолированный модуль. Сокращение двухминутного окна до секунды обнаружилось при проверке открытия перед истечением срока.

### Границы проверок

- Загрузчик [`website_recipes.py`](../../tests/website_recipes.py) поддерживает статические YAML-литералы каталога. Если рецепты станут вычисляемыми, передавайте в HA результат их формирования. Подстановку пользовательских ID и копирование итогового кода отдельно проверяет Vitest.
- Таймауты ожиданий колонок сокращаются в копии конфигурации. Окно голосового открытия проверяется с исходной длительностью. Тесты не подтверждают работу прошивки, реальное воспроизведение на Станции или физическую доставку пуша.
- Happy DOM проверяет взаимодействие с элементами. Вёрстку, размеры кнопок и читаемость текста проверяйте на [предпросмотре](../../website/docs/sync.md). Точное совпадение текста подсказки, имена CSS-классов и комментарии не служат подтверждением этих свойств.

### Основания решений

- [Home Assistant — написание тестов](https://contributors.home-assistant.io/core/development/tests/) и [проверка config flow](https://contributors.home-assistant.io/core/quality-scale/config-flow-test-coverage/) рекомендуют проходить путь пользователя через интерфейсы ядра и подменять внешнюю библиотеку. Отдельно проверяется восстановление после ошибки.
- [Google Testing Blog — тесты, которые лишь замечают изменение](https://testing.googleblog.com/2015/01/testing-on-toilet-change-detector-tests.html) и [выбор между настоящим компонентом, упрощённой реализацией и mock](https://testing.googleblog.com/2024/02/increase-test-fidelity-by-avoiding-mocks.html) помогают определить, когда тест повторяет код продукта или исключает из проверки главное решение.
- [Testing Library](https://testing-library.com/docs/guiding-principles/) и [Playwright](https://playwright.dev/docs/best-practices#test-user-visible-behavior) связывают проверку UI с действиями пользователя. Точный текст нужен, если он сам является требованием, например доступное имя или вывод предписанного предупреждения.
- [Inozemtseva и Holmes, ICSE 2014](https://cs.uwaterloo.ca/~rtholmes/papers/icse_2014_inozemtseva.pdf) обнаружили слабую или умеренную связь покрытия и обнаружения дефектов при контроле размера набора на исследованных Java-проектах. Порог CI остаётся полезным для поиска пропущенного кода. Он не оценивает силу конкретного утверждения.
- [Just и соавторы, FSE 2014](https://homes.cs.washington.edu/~mernst/pubs/mutation-effectiveness-fse2014-abstract.html) нашли связь между обнаружением искусственных и реальных дефектов. [Stryker](https://stryker-mutator.io/docs/mutation-testing-elements/equivalent-mutants/) показывает ограничение метода — часть изменений эквивалентна исходному коду. Поэтому для спорных случаев выбираем осмысленные поломки и разбираем причину результата. Нового численного порога для CI нет.

## Mock-стратегия

| Что мокаем | Чем |
|---|---|
| HTTP-вызовы к API | прямой mock `session.*` через `patch` на `async_get_clientsession` |
| Окружение HA | `pytest-homeassistant-custom-component` предоставляет настоящее ядро, `hass` и `MockConfigEntry`. Для автоматизаций подменяем только внешние действия |
| `async_setup_entry` для config-flow тестов | как в текущем `conftest.py` через patch |
| go2rtc | direct mocked aiohttp context managers for exact method/query/error assertions |
| Время / UUID | `freezegun`, `unittest.mock.patch("uuid.uuid4")` |

`DeviceInfo` в тестах читается атрибутами: с HA 2026.11 это dataclass, и на 2026.12 чтение ключом из фрейма теста поднимает `RuntimeError` (A-147); фикстура `device_info_fields` удалена вместе с минимумом ниже 2026.12. Перед подъёмом `HA_VERSION` suite прогоняется на новом ядре локально тем же харнессом, что в CI (ядро поверх PHC и обход импорта, если PHC под новую линию ещё нет), — см. [`ha-compatibility.md`](../architecture/ha-compatibility.md#устаревшие-api-ядра).

## Acceptance Coverage

| Уровень | Минимум |
|---|---|
| Bronze | config_flow happy path + abort already_configured + миграции |
| Silver | + coordinator + api основные endpoints + edge cases |
| Gold | + entity state transitions + repair flow + reconfigure |

## Definition of done для TESTS_PASS gate

- [x] `PYTHONPATH=. .venv/bin/pytest tests/ -q` зелёный локально на обоих пинах; числа прогона — в выводе pytest и в PR evidence кандидата, не здесь.
- [x] `frontend`: Vitest, TypeScript check and production build green.
- [ ] Перед релизом проверить зелёный `.github/workflows/python-tests.yaml` на master.
- [x] Перед заявлением coverage-процента выполнить свежий coverage-run и сохранить evidence.
- [x] Все миграции v1→2, v2→3, chained покрыты.
- [x] `tests/test_config_flow.py` — реальные PHC-тесты, scaffold-stub отсутствует.
- [x] Изменённый SIP-контракт покрыт на register/protocol/manager/controller слоях.
- [x] External RTSP A-96 принят live; остаточный A-84 config-persistence check остаётся отдельным follow-up и не подменяется mocked suite.

## Risks

| Риск | Mitigation |
|---|---|
| pytest-homeassistant-custom-component требует совместимую версию HA | пока PHC под 2026.12 нет — ядро `HA_VERSION` ставится поверх `PHC_VERSION` с обходом импорта плагина; совпадение `HA_VERSION` с `hacs.json` и общие пины обоих job-ов держит `test_ci_jobs_check_the_declared_minimum_core` |
| reverse-engineered crypto может молча сломаться при изменении API оператора | golden vectors в `test_helpers.py` + integration тест с реальным сервером (опционально, на dev-машине) |
| Mock-объекты «расходятся» с реальным API | периодически (раз в N релизов) запускать «smoke»-сценарий вручную |
| Инструменты `research/scripts/apk/` без тестов: `apk-contract.py` уже однажды молча выдал пустоту на новой сборке, `apk-cert.py` решает доверие к APK с зеркала | открытый пробел: отдельный research-модуль вне suite — синтетический декомпилят для `apk-contract.py` (оба написания аннотаций, `@HTTP`, «подстрока есть, вызова нет» → ошибка) и негативные векторы для `apk-cert.py` (байт содержимого, байт `signed data`, вставка перед central directory, обрезанный EOCD); для `apk-contract.py` ещё короткое имя аннотации через импорт `RequestFactory` и необфусцированный Retrofit без получателя у `parseHttpMethodAndPath` |

## Next reading

- For HA-rules: `ha-compatibility.md`
- For IQS-targets: `quality-scale.md`
- For roadmap: `roadmap.md`
- For gate criteria: `quality-gates.md`
