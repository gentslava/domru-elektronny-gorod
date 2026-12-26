# Умный Дом.ру 9.13.0 — APK diff против 9.12.0 и сверка с «Мой Дом» 9.13.0

Status: Completed (static-only; runtime capture «Умный Дом.ру» 9.13.0 не снимался)

Date: 2026-12-26. Scope: «Умный Дом.ру» (`com.ertelecom.smarthome`), Play split-набор XAPK. Сверка — с предыдущей версией «Умный Дом.ру» 9.12.0 (`research/apk/umnydom-9.12.0-original.xapk`, [`umnydom-9.12.0-analysis.md`](umnydom-9.12.0-analysis.md)) и с «Мой Дом» 9.13.0 (`research/apk/myhome-9.13.0-arm64-original.apks`, [`9.13.0-analysis.md`](9.13.0-analysis.md)).

Процедура — [`.agents/commands/analyze-apk.md`](../../.agents/commands/analyze-apk.md), скрипты — [`research/scripts/apk/`](../scripts/apk/).

## Artifact verification

| Что | Значение | Evidence |
|---|---|---|
| `versionName` | `9.13.0` | подписанный base APK, `apktool d -f -s`; совпадает с карточкой RuStore (зафиксировано в [`9.13.0-analysis.md`](9.13.0-analysis.md)) |
| `versionCode` | `91300000` | тот же манифест; совпадает с RuStore `verCode` и с «Мой Дом» 9.13.0 |
| `package` | `com.ertelecom.smarthome` | манифест base APK |
| `targetSdk` | `37` | манифест; как в 9.12.0 |
| `minSdk` варианта | `32` | свойство скачанного набора (как в XAPK 9.12.0); минимум приложения на устройстве не проверен — ловушка шага 5 процедуры |
| Сплиты | `config.arm64_v8a.apk`, `config.mdpi.apk` | состав XAPK (`23196643` и `1675105` байт) |
| XAPK bytes | `45871141` | скачанный оригинал (`43.75 МБ`) |
| XAPK SHA-256 | `c37a6be2808de63be456ae86aacda17a3d3967f3487119f0b59dcadebf6159fc` | локальный `shasum -a 256` |
| Base APK bytes | `20981907` | распакованный `com.ertelecom.smarthome.apk` |
| Base APK SHA-256 | `fef18710e71b581c105116ca581356c1d04654312c57d4e9155ba3ad56255937` | локальный `shasum -a 256` |
| Подписант SHA-256 | `3cadb6065430b94ec436dfac6b13b0f2714019354f7015439cb5d814f430980d` | `apk-cert.py`; совпал с 9.12.0 (и с эталоном 9.3.0 / 9.9.0) |

Источник файла: APKPure, `https://d-ru.apkpure.net/b/XAPK/com.ertelecom.smarthome?version=latest` (HTTP 200 без CAPTCHA; ссылка `latest` изменчива — идентичность файла задают хеши и подписанный манифест выше). Оригинал сохранён локально в `research/apk/umnydom-9.13.0-original.xapk` (gitignored). Эталон — `umnydom-9.12.0-original.xapk` из той же директории (base APK SHA-256 `7bc557fed3ab224be3d260222862ea32724a8508e94c2871c29812bb56fb2248`). Декомпиляция выполнялась во временном каталоге вне репозитория; из пакета ничего не исполнялось.

После распаковки обоих контейнеров проверены base APK 9.12.0 и 9.13.0, затем base APK и оба сплита 9.13.0:

```text
✅ <scratch>/u912/com.ertelecom.smarthome.apk
   подпись v2 сходится, дайджест содержимого сходится
   SHA-256 сертификата 3cadb6065430b94ec436dfac6b13b0f2714019354f7015439cb5d814f430980d
✅ <scratch>/u913/com.ertelecom.smarthome.apk
   подпись v2 сходится, дайджест содержимого сходится
   SHA-256 сертификата 3cadb6065430b94ec436dfac6b13b0f2714019354f7015439cb5d814f430980d

✅ подписант один и тот же
```

У обоих сплитов (`config.arm64_v8a.apk` SHA-256 `30c7253d67d9c735105dd265bdba85d8a994b821a9a336253038b2aefe61dd00` и `config.mdpi.apk` SHA-256 `16b8f949e7d4e3f86c05ab077721ae06aa97b804fd0566030f4a09de4dec6f8c`) также сошлись подпись v2, дайджест содержимого и тот же полный отпечаток. `manifest.json` контейнера XAPK как доказательство манифеста или подписанта не использовался.

## Главный вывод: та же сборка общего кода, что у «Мой Дом» 9.13.0

`apk-endpoints.py` между base APK «Мой Дом» 9.13.0 и «Умный Дом.ру» 9.13.0: по 98 путей, добавлено 0, удалено 0.

Оба base APK декомпилированы `jadx -j 4 --no-res` (по 12313 классов и 263 частичные ошибки декомпиляции у каждого, exit 3; выводы не основаны на телах методов, которые JADX не восстановил). В метаданных Crashlytics (`com.google.firebase.crashlytics.version_control_info` в `res/values/strings.xml`) у обеих сборок 9.13.0 указан один и тот же git-коммит: `adf93bc45c28bb52d8e6558910234216a262d77a` (в 9.12.0 был `dd99d4341186c19476e0fecdf7ed283a6657d190`).

Деревья исходников совпадают по составу (18868 файлов у каждого; различается только `R.java` пакета: `ru/inetra/intercom/R.java` против `com/ertelecom/smarthome/R.java`). Обфусцированные имена классов одинаковые. После нормализации того, что различается по построению — импорта и ссылок `R`, id ресурсов, суффикса модуля `_ntkRelease` / `_erthRelease`, идентификатора карты R8 (`r8-map-id`) — различаются ровно 29 файлов, и ни один не относится к sync, auth, камерам, событиям, FCM, STOMP или SIP:

- бренд (2 файла): `h41.a = zzc.NTK` у «Мой Дом» против `zzc.ERTH` у «Умный Дом.ру»; энум `zzc` одинаков (`ERTH(4, "erth")`, `NTK(2, "com.novotelecom.domophone")`), различается только комментарий JADX `Fake field`;
- `applicationId`, authority `FileProvider` и тип аккаунта `AccountManager` (5 файлов): `App`, `h54`, `jn6`, `mu`, `n60` (`ru.inetra.intercom` / `com.ertelecom.smarthome`);
- канал чата Genesys и push-провайдер чата (10 файлов): `c02`, `dt8`, `gy1`, `n87`, `p0`, `q45`, `r60`, `vr3`, `xz1`, `yw1` (`smartntk_chat` / `smartdom_chat`, `SmartNTK_chat` / `SmartDom_chat`, `mh_ntk` / `mh_erth`);
- ключ AppMetrica (1 файл): `qkd`;
- цветовые константы темы Compose (1 файл): `q92`;
- артефакты/недетерминированность JADX (10 файлов): комментарий имени APK в `DebugProbesKt` и перестановка блоков `synchronized`/`try` в Room, ExoPlayer, OkHttp, AppCompat и Linphone (`bm7`, `j1a`, `jg`, `lp5`, `nw7`, `o35`, `xo9`, `Http2Connection`, `MediastreamerAndroidContext`).

Все 147 Retrofit-деклараций и все 316 сгенерированных Moshi-адаптеров (`*JsonAdapter.java`) у «Мой Дом» 9.13.0 и «Умный Дом.ру» 9.13.0 совпадают полностью (0 отличий в путях, методах, параметрах, именах полей на проводе и типах/nullability).

В `res/values/strings.xml` у «Мой Дом» 9.13.0 и «Умный Дом.ру» 9.13.0 нет ни одной уникальной строки; различаются только 12 значений: 3 отображаемых имени бренда (`app_name`, `call_notification_title`, `open_door_external_device_name_title`), `com.google.firebase.crashlytics.mapping_file_id` и 8 параметров Firebase `google-services`.

## Diff 9.12.0 → 9.13.0

### Пути, Retrofit и DTO

`apk-endpoints.py <base-9.12.0.apk> <base-9.13.0.apk>`:

```text
<scratch>/u912/com.ertelecom.smarthome.apk: 98
<scratch>/u913/com.ertelecom.smarthome.apk: 98

── добавлено (0) ──
── удалено (0) ──
```

Обе версии декомпилированы `jadx -j 4 --no-res` (261 ошибка в 9.12.0, 263 в 9.13.0; exit 3).

- **Retrofit:** сопоставлены все 147 деклараций (135 уникальных пар `(verb, route)`: 123 с префиксами `api/`, `rest/`, `auth/`, `public/` и 12 остальных — `registration/`, `ucs-history/`, `genesys`, `.cgi`). HTTP-методы, пути, число параметров, аннотации path/query/header/body и имена DTO не изменились (0 отличий против 9.12.0 и 0 отличий против «Мой Дом» 9.13.0).
- **Moshi (`JsonReader.Options`):** 316 `*JsonAdapter.java` (221 уникальная таблица `JsonReader.Options`) в обеих версиях — 0 добавленных, 0 удалённых и 0 изменённых имён полей на проводе.
- **Единственное изменение типа/nullability по всем 316 адаптерам:** в `shared/events/data/status/api/entity/EventStatusRawJsonAdapter` поле `timestamp` сменилось с `Long.TYPE` (required, non-null) на `Long.class` (nullable). Адаптер используется в `POST rest/v1/events/statuses`, куда `EventStatusWorker` отправляет статусы доставки/нажатия пушей событий; в 9.13.0 обработчик пушей `la4` передаёт `displayedAt`. Интеграция этот эндпоинт не вызывает.

### Бренд, User-Agent, Firebase, ErID, STOMP и FCM

- **Бренд:** `h41.a = zzc.ERTH`, `zzc` — `ERTH(4, "erth")`, `NTK(2, "com.novotelecom.domophone")` (без изменений).
- **User-Agent:** `mv7.toString()` без структурных изменений, обновились только версия и код: `9.13.0 (91300000)`.
- **Firebase (`res/values/strings.xml`, `google-services`):** без изменений против 9.12.0 и полностью совпадает с `SMART_DOMRU` в [`brand.py`](../../custom_components/elektronny_gorod/brand.py):
  - `project_id`: `myhome-3b9cc`
  - `google_app_id`: `1:1024394110794:android:aeead8f4e9e57a23`
  - `gcm_defaultSenderId`: `1024394110794`
  - `google_api_key`: `AIzaSyDzAFxlGvy2IUkW896Kxpq3CZ-SqlUBy9s` (публичный клиентский ключ Firebase, см. ADR-0011)
- **ErID / Keycloak:** домен `id.dom.ru` в бинарнике и ресурсах не зашит (0 вхождений; URL Keycloak по-прежнему приходит с сервера в `AUTH_PROVIDER.erid`). `EntrypointParamsRaw` (`AUTH_PROVIDER`, `UPDATE_BANNER`, `MOBILE_URL`), `ErIdInfoRaw(url, clientId, showInWebView)`, `AuthTypeRaw`, `ErIdWebAuthActivity` и redirect `smarthome://com.ertelecom.smarthome/success-auth` (`d44`, `m44`) без изменений против 9.12.0 и совпадают с «Мой Дом» 9.13.0.
- **STOMP:** `SocketPayloadAdapter` по-прежнему читает `type` и `payload` (без изменений).
- **Звонковый FCM-обработчик (`cc1`):** те же значения `PushType` (`CALL_INCOMING`, `CALL_END`) и ключи (`Call-ID`, `PlaceId`, `AccessControlId`, `GateName`, `IsSystem`, `PushTitle`), без изменений.

### Клиентские изменения (UI / уведомления / манифест)

Полностью совпадают с [`9.13.0-analysis.md`](9.13.0-analysis.md):

- **Каналы уведомлений Android:** в `App.onCreate` создаётся группа `com.ertelecom.smarthome.notification.group.events` (`events_notification_group_title` — «События») и четыре канала (`ha4`):
  - `DEFAULT` (importance 3) — `event_title_notification_channel`;
  - `OPEN_BY_KEY` (importance 4) — `open_by_key_notification_channel`, для `eventTypeName == "openDoorNotification"`;
  - `TEMP_PASS` (importance 4) — `temp_pass_notification_channel`, для `eventTypeName == "tempPassOpenDoorNotification"`;
  - `EMERGENCY` (importance 4) — `emergency_notification_channel`, для `eventTypeName == "emergencyNotification"`.
- **`AndroidManifest.xml`:** сезонная новогодняя иконка и splash-тема (`ic_launcher_new_year`, `ic_launcher_new_year_round`, `Theme.App.Starting.NewYear`); удалена `androidx.compose.ui.tooling.PreviewActivity`; переупорядочены две записи `ComponentDiscoveryService`. Новых Activity, Service, Receiver, Provider или разрешений нет.
- **`strings.xml`:** +7 строк (4 названия группы/каналов уведомлений + 3 строки диалога `unsuitable_agreement_logout_dialog_*`), 0 удалено, 28 изменено (26 правок копирайта: пробел перед `₽`, `30 дней за %s₽` → `за %s ₽ в месяц`, `е` → `ё`, формулировка SMS восстановления пароля + 2 служебные строки Crashlytics `mapping_file_id` и `version_control_info`).

## Для интеграции

- Паритет обоих приложений на версии `9.13.0` (`91300000`) подтверждён по ADR-0006: «Мой Дом» 9.13.0 и «Умный Дом.ру» 9.13.0 собраны из одного коммита (`adf93bc45c28bb52d8e6558910234216a262d77a`) и не отличаются ни в одном сетевом контракте.
- Изменений в REST, STOMP, FCM, SIP, бренд-константах (`SMART_DOMRU` в `brand.py`) или ErID/auth, затрагивающих `custom_components/elektronny_gorod/`, нет.
- `APP_VERSION` в [`const.py`](../../custom_components/elektronny_gorod/const.py) обновлён: `9.12.0` / `91200000` → `9.13.0` / `91300000` (для обоих брендов). Новых findings для `project-audit.md` нет.
