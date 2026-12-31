[English](README.en_EN.md) | [Русский](README.md) · [Сайт и демо](https://gentslava.github.io/domru-elektronny-gorod/) · [Установка](#быстрая-установка) · [Полный справочник](docs/guides/ru.md) · [Поддержать проект](#поддержать-проект)

# Домофон Дом.ру и Электронный город для Home Assistant

<p>
  <a href="https://www.home-assistant.io/integrations/marketplace/"><img src="https://img.shields.io/badge/Marketplace-Home%20Assistant-41BDF5?style=flat-square&logo=home-assistant&logoColor=white" alt="Home Assistant Marketplace"/></a>
  <a href="https://github.com/gentslava/domru-elektronny-gorod/releases/latest"><img src="https://img.shields.io/github/v/release/gentslava/domru-elektronny-gorod?style=flat-square&label=release&color=0f8bd0" alt="Последний релиз"/></a>
  <img src="https://img.shields.io/badge/Home%20Assistant-2026.12%2B-0f8bd0?style=flat-square" alt="Home Assistant 2026.12+"/>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/gentslava/domru-elektronny-gorod?style=flat-square&color=2f9e63" alt="Лицензия MIT"/></a>
  <a href="https://boosty.to/gentslava"><img src="https://img.shields.io/badge/Boosty-Поддержать-FF6F31?style=flat-square" alt="Поддержать на Boosty"/></a>
  <a href="https://yoomoney.ru/to/410011558436973"><img src="https://img.shields.io/badge/YooMoney-Поддержать-8B3FFD?style=flat-square" alt="Поддержать через YooMoney"/></a>
</p>

Бесплатная интеграция с открытым кодом подключает **домофоны, камеры, калитки и замки** **Дом.ру** (ЭР-Телеком, приложение **«Умный Дом.ру»**) и **Электронного города** (Новотелеком, приложение **«Мой Дом»**) к **Home Assistant**. Гость позвонил в дверь — вы мгновенно получаете push-событие без опроса, видите живое видео, слышите и разговариваете с гостем прямо из браузера, открываете дверь одним касанием или голосом через **Яндекс Станцию («Алиса, открой»)**. Установка занимает две минуты через **Home Assistant Marketplace**.

<table>
  <tr>
    <td align="center">
      <a href="https://gentslava.github.io/domru-elektronny-gorod/domru/"><img src="docs/assets/logos/domru.png" alt="Дом.ру (ЭР-Телеком)" height="96" /></a>&nbsp;&nbsp;&nbsp;<a href="https://play.google.com/store/apps/details?id=com.ertelecom.smarthome"><img src="https://play-lh.googleusercontent.com/dN4M3FlqpX9a_HacE8jx4QQpnYH8u869U6_SaTaCSY-oZFeI17Zw4ZNlpWxRbe4DxSM=w240-h480-rw" alt="Приложение «Умный Дом.ру»" height="96" /></a><br/>
      <sub><b>Дом.ру</b> · ЭР-Телеком · «Умный&nbsp;Дом.ру»</sub>
    </td>
    <td align="center">
      <a href="https://gentslava.github.io/domru-elektronny-gorod/elektronny-gorod/"><img src="docs/assets/logos/elektronny-gorod.png" alt="Электронный город (Новотелеком)" height="96" /></a>&nbsp;&nbsp;&nbsp;<a href="https://play.google.com/store/apps/details?id=ru.inetra.intercom"><img src="https://play-lh.googleusercontent.com/eCp35NcuGq1V0igXhGrPE6tprf7wGg00dY6TuVvRrqRSiEMTS6yQePuWxEIx3G0EMJ0l=w240-h480-rw" alt="Приложение «Мой Дом»" height="96" /></a><br/>
      <sub><b>Электронный город</b> · Новотелеком · «Мой&nbsp;Дом»</sub>
    </td>
  </tr>
</table>

> 🌐 **[Интерактивное демо и мастер установки на сайте](https://gentslava.github.io/domru-elektronny-gorod/)** — **[Дом.ру](https://gentslava.github.io/domru-elektronny-gorod/domru/)**, **[Электронный город](https://gentslava.github.io/domru-elektronny-gorod/elektronny-gorod/)**, **[все возможности](https://gentslava.github.io/domru-elektronny-gorod/features/)** и **[готовые сценарии](https://gentslava.github.io/domru-elektronny-gorod/scenarios/)**.

---

## Что умеет интеграция

Интеграция повторяет работу официальных мобильных приложений **«Умный Дом.ру»** и **«Мой Дом»** через API `myhome.proptech.ru`: подтягивает все доступные договору адреса, камеры, двери и баланс, а входящие звонки принимает в реальном времени по **FCM push** (без облачного опроса).

### 🔔 Звонки и разговор
- **[Мгновенное событие звонка (FCM)](https://gentslava.github.io/domru-elektronny-gorod/features/ring-notifications/)** — входящий звонок (`ring`) приходит за доли секунды без опроса, а завершение (`ended`) фиксируется при ответе, сбросе или таймауте: удобно строить пуши с кадром камеры и кнопкой «Открыть», включать свет в прихожей или ставить медиа на паузу.
- **[Двусторонний разговор с гостем (SIP)](https://gentslava.github.io/domru-elektronny-gorod/features/talk/)** — приём вызова, видео и голос гостя, микрофон прямо из браузера (дома и по 4G) и готовая карточка экрана вызова с защитным сдвигом открытия двери.
- **[Яндекс Станция и Алиса](https://gentslava.github.io/domru-elektronny-gorod/features/alice/)** — колонка ставит музыку на паузу, называет звонящую дверь, играет мелодию и ждёт голосовые команды **«Алиса, открой»** (открывает именно эту дверь во время звонка и ещё 2 минуты после) или **«Алиса, сброс»**.

<table>
  <tr>
    <td align="center" width="33%"><img src="docs/features/intercom-two-way-audio/screenshots/incoming.png" alt="Входящий вызов домофона в Home Assistant" width="100%"/></td>
    <td align="center" width="33%"><img src="docs/features/intercom-two-way-audio/screenshots/active.png" alt="Разговор с гостем через домофон" width="100%"/></td>
    <td align="center" width="33%"><img src="docs/features/intercom-two-way-audio/screenshots/light-theme.png" alt="Экран вызова в светлой теме Home Assistant" width="100%"/></td>
  </tr>
  <tr>
    <td align="center"><b>Входящий вызов</b><br/><sub>видео до ответа, сдвиг для открытия</sub></td>
    <td align="center"><b>Разговор</b><br/><sub>LIVE, таймер, микрофон и звук</sub></td>
    <td align="center"><b>Светлая тема</b><br/><sub>адаптив от телефона до планшета</sub></td>
  </tr>
</table>

### 📹 Камеры, история и архив
- **[Видео с домофона, двора и соседних подъездов](https://gentslava.github.io/domru-elektronny-gorod/features/video/)** — превью последнего кадра без ожидания и live-потоки всех камер адреса; при подключении **go2rtc** добавляется звук и снижается задержка.
- **[История звонков и открытий ключом](https://gentslava.github.io/domru-elektronny-gorod/features/call-history/)** — готовая карточка группирует принятые и пропущенные вызовы, а также открытия двери ключом (`key_activated`, где их присылает оператор) по дням и устройствам и объединяет несколько адресов в одну ленту.
- **[Архив записей в медиабраузере HA](https://gentslava.github.io/domru-elektronny-gorod/features/camera-archive/)** — просмотр клипов движения с перемоткой прямо в разделе «Мультимедиа» (14 дней для домофонов, 7 для остальных камер), включая идущее прямо сейчас событие с самого начала.
- **[Стабильный RTSP для Frigate и NVR](https://gentslava.github.io/domru-elektronny-gorod/features/frigate/)** — опциональная публикация камер через внешний go2rtc с фоновым обновлением истекающих ссылок оператора каждые 28,5 мин без разрыва потока.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="website/public/assets/history.png" />
    <source media="(prefers-color-scheme: light)" srcset="website/public/assets/history-light.png" />
    <img src="website/public/assets/history.png" alt="Карточка истории звонков в Home Assistant" width="640" />
  </picture>
  <br/>
  <sub><b>История событий</b> — принятые и пропущенные звонки по дням с фильтром по устройствам и адресам</sub>
</p>

### 🔓 Двери, тишина, адреса и гости
- **[Открытие дверей и калиток](https://gentslava.github.io/domru-elektronny-gorod/features/unlock/)** — стандартные сущности `lock`; открытие во время входящего вызова снимает звонок и на панели домофона.
- **[Режим «Не беспокоить»](https://gentslava.github.io/domru-elektronny-gorod/features/dnd/)** — переключатели тишины для домофона и звонков управляющей компании, синхронизированные с сервером оператора (удобно включать по расписанию на ночь).
- **[Баланс и контроль блокировки](https://gentslava.github.io/domru-elektronny-gorod/features/balance/)** — датчики баланса договора, дней до отключения, признака блокировки и атрибуты `amount_sum`, `target_date`, `payment_link`.
- **[Несколько адресов и договоров](https://gentslava.github.io/domru-elektronny-gorod/features/multi-address/)** — квартира, дача, дом родителей: любое число записей Дом.ру и Электронного города работают одновременно в одном Home Assistant.
- **[Приглашение в дом и временный доступ](https://gentslava.github.io/domru-elektronny-gorod/features/home-invite/)** — создание ссылки-приглашения на 30 минут для постоянного доступа члена семьи к адресу (`create_home_invite`) и разовых ссылок к выбранным дверям на 1–24 часа (`create_temporary_access`), доступно только администраторам HA.

---

## Что появится в Home Assistant

| Тип | Что создаётся | Зачем нужно |
|---|---|---|
| `camera` | Камеры домофона, калитки, двора, соседних подъездов + `camera.intercom_call` (при включённом go2rtc) | Просмотр live-видео, снимки в уведомлениях; видео и звук гостя при разговоре (микрофон браузера работает отдельно через WebSocket HA) |
| `lock` | Замки подъезда, калиток и ворот | Открытие из интерфейса, виджетов, пушей и голосом; снятие вызова при открытии |
| `event` | `event.<домофон>_doorbell_call` (`ring` / `ended`), история вызовов и открытий ключом (`key_activated`), движение | Мгновенный запуск автоматизаций по звонку, открытию ключом и учёт пропущенных вызовов |
| `sensor` / `binary_sensor` | Баланс, дни до блокировки, статус блокировки, состояние вызова, аварийный код домофона, RTSP-потоки | Напоминания об оплате, состояние звонка, резервный ПИН-код подъезда и диагностика опубликованных потоков |
| `switch` | «Не беспокоить», «Без звонков с домофона», «Без уведомлений от УК» | Ночная тишина по расписанию или одной кнопкой у кровати |
| **Карточки Lovelace** | `custom:eg-intercom-call-card` и `custom:eg-event-history-card` | Статика раздаётся интеграцией — один раз добавьте `/elektronny_gorod_static/eg-intercom-call-card.js` как JavaScript-модуль в ресурсах Lovelace (подключает обе карточки) |
| **Действия** | `elektronny_gorod.answer`, `hangup`, `create_home_invite`, `*_temporary_access`, `get_temporal_code` | Ответ/отбой звонка из сценариев, приглашение родственников, временные ссылки гостям и аварийный код домофона |
| **Мультимедиа** | Источник архива `Дом.ру и Электронный город` | Воспроизведение и перемотка клипов движения по адресу, камере и дням |

---

## Быстрая установка

> ⚠️ Требуется **Home Assistant 2026.12.0+**. Если обновляетесь с ветки 4.x, посмотрите список breaking changes в [`docs/releases/5.0.0.md`](docs/releases/5.0.0.md).

<p>
  <a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=gentslava&repository=domru-elektronny-gorod&category=integration" target="_blank"><img src="https://my.home-assistant.io/badges/hacs_repository.svg" alt="Открыть репозиторий в Marketplace Home Assistant" /></a>
  <a href="https://my.home-assistant.io/redirect/config_flow_start/?domain=elektronny_gorod" target="_blank"><img src="https://my.home-assistant.io/badges/config_flow_start.svg" alt="Начать настройку интеграции в Home Assistant" /></a>
</p>

1. Нажмите кнопку **Marketplace** выше (или откройте **Настройки → Marketplace** и найдите **«Дом.ру и Электронный город»**) и установите интеграцию.
2. При первой установке из Marketplace сразу откроется мастер настройки без перезапуска (последующие обновления применяются после перезапуска).
3. Введите номер телефона или договора. Если оператор запросит пароль — введите его; иначе выберите договор (если их несколько) и подтвердите вход кодом из SMS.
4. При желании сразу включите **go2rtc** для звука в камерах и видео+звука гостя в `camera.intercom_call` (можно включить и позже в параметрах интеграции; микрофон браузера передаётся через WebSocket HA и от go2rtc не зависит).

<details>
<summary><b>Ручная установка (без Marketplace)</b></summary>

1. Скопируйте папку `custom_components/elektronny_gorod` из [последнего релиза](https://github.com/gentslava/domru-elektronny-gorod/releases/latest) в `config/custom_components/elektronny_gorod`.
2. Перезапустите Home Assistant.
3. Откройте **Настройки → Устройства и службы → Добавить интеграцию**, найдите **«Дом.ру и Электронный город»** и пройдите вход по SMS или паролю.

</details>

<details>
<summary><b>Подключение go2rtc: звук в камерах, двусторонний разговор и Frigate</b></summary>

- **Базовый режим (без go2rtc):** видео и снимки с камер, замки, FCM-звонки, архив, баланс и микрофон браузера через WebSocket работают сразу из коробки; видеопоток камер идёт без звука, а сущность `camera.intercom_call` не создаётся.
- **С go2rtc:** в параметрах интеграции (**Настройки → Устройства и службы → «Дом.ру и Электронный город» → Настроить**) включите **«Использовать go2rtc»**, укажите адрес API go2rtc (например, `http://localhost:1984`) и при необходимости логин/пароль; там же отдельно включается публикация стабильного RTSP для **Frigate / NVR** (нужен внешний go2rtc / WebRTC Camera с портом `8554`, т.к. встроенный go2rtc Home Assistant Core слушает только `127.0.0.1:18554`).
- **Микрофон в браузере:** передаётся по авторизованному WebSocket Home Assistant; для доступа к микрофону HA должен открываться по **HTTPS** (или `localhost`). Подробная таблица всех параметров — в [руководстве по go2rtc](docs/guides/ru.md#подключение-камер-через-go2rtc).

</details>

---

## Популярные сценарии автоматизаций

Полные YAML-рецепты вынесены на сайт (с интерактивной подстановкой ваших `entity_id`) и в [подробный справочник](docs/guides/ru.md#событие-звонка-в-домофон-fcm-push-и-автоматизации):

| Сценарий | Что делает | Готовый YAML |
|---|---|---|
| 🔔 **Пуш с кадром и кнопкой «Открыть»** | При звонке шлёт уведомление в Home Assistant Companion с фото гостя и кнопкой открытия двери | [На&nbsp;сайте](https://gentslava.github.io/domru-elektronny-gorod/scenarios/push-with-camera/) · [В&nbsp;гайде](docs/guides/ru.md#пример-2-пуш-с-кадром-камеры-и-кнопкой-открыть-дверь) |
| 🗣️ **Яндекс Станция + «Алиса, открой»** | Приглушает музыку, объявляет дверь, играет мелодию и открывает дверь или сбрасывает звонок голосом | [На&nbsp;сайте](https://gentslava.github.io/domru-elektronny-gorod/scenarios/yandex-station/) · [В&nbsp;гайде](docs/guides/ru.md#пример-3-яндекс-станция-объявление-мелодия-вызова-и-алиса-открой) |
| 📱 **Автопоказ звонка на настенном планшете** | Открывает экран с `custom:eg-intercom-call-card` при входящем звонке на планшете | [На&nbsp;сайте](https://gentslava.github.io/domru-elektronny-gorod/scenarios/tablet-call-screen/) · [Blueprints](docs/features/intercom-two-way-audio/call-screen-setup.md) |
| 🌙 **Ночная тишина «Не беспокоить»** | Выключает звонки домофона на ночь и возвращает утром по расписанию | [На&nbsp;сайте](https://gentslava.github.io/domru-elektronny-gorod/scenarios/night-dnd/) |
| 💰 **Напоминание о балансе** | Предупреждает, когда до блокировки меньше 3 дней (или баланс опустился ниже 100 ₽ — в гайде) | [На&nbsp;сайте](https://gentslava.github.io/domru-elektronny-gorod/scenarios/days-to-block/) · [В&nbsp;гайде](docs/guides/ru.md#пример-автоматизации-баланс) |

<details>
<summary><b>Мини-пример: как выглядит триггер входящего звонка в YAML</b></summary>

```yaml
triggers:
  - trigger: state
    entity_id: event.YOUR_INTERCOM_doorbell_call
    not_from: [unavailable, unknown]
conditions:
  - condition: template
    value_template: >-
      {{ trigger.from_state is not none and trigger.to_state is not none
         and trigger.to_state.attributes.event_type | default('') == 'ring' }}
actions:
  - action: notify.mobile_app_YOUR_PHONE
    data:
      title: "Звонок в домофон"
      message: "{{ trigger.to_state.attributes.gate_name | default('Домофон') }}"
```

Полные примеры с кадром камеры, кнопкой «Открыть дверь» и Яндекс Станцией — в [гайде автоматизаций](docs/guides/ru.md#событие-звонка-в-домофон-fcm-push-и-автоматизации) и на [странице сценариев](https://gentslava.github.io/domru-elektronny-gorod/scenarios/).

</details>

---

## Справочник и документация

| Раздел | Что внутри |
|---|---|
| **[Установка и параметры](docs/guides/ru.md#установка-и-настройка)** | Все поля формы входа, выбор договора, ручная установка и параметры go2rtc |
| **[Камеры, go2rtc и Frigate](docs/guides/ru.md#подключение-камер-через-go2rtc)** | Подключение go2rtc / WebRTC Camera, звук в камерах и публикация стабильного RTSP для NVR |
| **[Звонок (FCM) и автоматизации](docs/guides/ru.md#событие-звонка-в-домофон-fcm-push-и-автоматизации)** | Примеры 1–3, баланс, атрибуты `event`, решение дублей в Companion |
| **[Двусторонний звук и экран вызова](docs/guides/ru.md#двусторонний-звук-ответить-и-говорить)** | Настройка `custom:eg-intercom-call-card`, HTTPS, blueprints для планшета и телефона |
| **[История событий и архив камер](docs/guides/ru.md#история-событий)** | Карточка `custom:eg-event-history-card`, медиабраузер, сроки хранения 14/7 дней |
| **[Приглашения, временный доступ и аварийный код](docs/guides/ru.md#приглашение-в-дом)** | `create_home_invite`, `*_temporary_access`, [`get_temporal_code`](docs/guides/ru.md#аварийный-код-домофона), права доступа и приватность логов |
| **[Релизы и изменения](docs/releases/5.2.0.md)** | Заметки [5.2.0](docs/releases/5.2.0.md), [история версий](docs/guides/ru.md#история-релизов) и [`CHANGELOG.md`](CHANGELOG.md) |

---

## Частые вопросы, ограничения и удаление

- **Работает ли с «Умный Дом.ру» (ЭР-Телеком) и «Мой Дом» (Новотелеком)?**
  Да, оба оператора работают из коробки в одной интеграции: поддерживаются вход по SMS и паролю и несколько договоров в одном HA ([поддерживаемые устройства](docs/guides/ru.md#поддерживаемые-операторы-и-устройства)).
- **Приходят ли звонки с домофона Дом.ру в реальном времени?**
  Да, входящий звонок приходит сразу по FCM push без облачного опроса (в отличие от старых polling-решений). Состояние аккаунта и баланса обновляется каждые 5 минут ([как обновляются данные](docs/guides/ru.md#как-обновляются-данные)).
- **Как пригласить члена семьи в дом из Home Assistant?**
  Откройте **Инструменты разработчика → Действия**, выберите **«Дом.ру и Электронный город: Пригласить в дом»**, укажите устройство адреса и нажмите «Выполнить действие» (доступно только администраторам HA; подробнее — [на странице функции](https://gentslava.github.io/domru-elektronny-gorod/features/home-invite/)).
- **Какие есть ограничения?**
  Используется неофициальное API мобильных приложений `myhome.proptech.ru` (проект не аффилирован с Дом.ру и Новотелекомом). В архиве доступны только клипы по событиям движения (без личных камер и сплошного таймлайна); для микрофона в браузере нужен HTTPS. При одновременном просмотре архива и клипов буферы оцениваются примерно в ~0,5 GiB ОЗУ (не строгий предел: медленные ответы клипов могут дополнительно удерживать память после вытеснения из кэша; подробнее — в [известных ограничениях](docs/guides/ru.md#известные-ограничения)).
- **Как удалить запись или интеграцию?**
  Откройте **Настройки → Устройства и службы → «Дом.ру и Электронный город» → ⋮ → Удалить** — удалятся сущности, устройства и история, а интеграция попытается отвязать push-токен у оператора (best-effort, если сервер доступен). Потоки `eg_<id>` в `go2rtc.yaml` интеграция не удаляет. Затем удалите интеграцию в Marketplace (или папку `custom_components/elektronny_gorod`) и перезапустите HA. Подробнее — [в разделе удаления](docs/guides/ru.md#удаление).

---

## Поддержать проект

❤️ **Спасибо всем донатерам**, поддержавшим интеграцию рублём! Ваша поддержка мотивирует развивать проект, разбирать обновления приложений операторов и оперативно чинить поломки API.

<p>
  <a href="https://boosty.to/gentslava"><img src="https://img.shields.io/badge/Boosty-Поддержать%20проект-FF6F31?style=for-the-badge" alt="Поддержать проект на Boosty"/></a>
  <a href="https://yoomoney.ru/to/410011558436973"><img src="https://img.shields.io/badge/YooMoney-Перевести-8B3FFD?style=for-the-badge" alt="Перевести через YooMoney"/></a>
</p>

---

## Проблемы, вклад и благодарности

- Нашли баг или хотите предложить функцию? [Откройте issue](https://github.com/gentslava/domru-elektronny-gorod/issues) с версией HA и файлом диагностики (токены автоматически маскируются) или присылайте pull request (см. [`CONTRIBUTING.md`](CONTRIBUTING.md)).
- Благодарности: [go2rtc](https://github.com/AlexxIT/go2rtc) за потоковое видео и аудио; список типов устройств Apple — [adamawolf/3048717](https://gist.github.com/adamawolf/3048717).
- Лицензия: [MIT](LICENSE).
