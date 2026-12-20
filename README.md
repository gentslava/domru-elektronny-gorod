[English](README.en_EN.md) | [Русский](README.md) · [Сайт и демо](https://gentslava.github.io/domru-elektronny-gorod/) · [Полное руководство](docs/guides/ru.md) · [Поддержать проект](#поддержать-проект)

# Домофон Дом.ру и Электронный город для Home Assistant

Бесплатная интеграция с открытым кодом подключает **домофоны, камеры и замки** Дом.ру (ЭР-Телеком, «Умный Дом.ру») и Электронного города (Новотелеком, «Мой Дом») к Home Assistant. Гость позвонил в дверь — вы мгновенно видите видео, слышите звук, разговариваете и открываете замок одним касанием, дома и удалённо; оператора выбирать не нужно.

<p>
  <a href="https://www.home-assistant.io/integrations/marketplace/"><img src="https://img.shields.io/badge/Marketplace-Home%20Assistant-41BDF5" alt="Home Assistant Marketplace"/></a>
  <a href="https://github.com/gentslava/domru-elektronny-gorod/releases/latest"><img src="https://img.shields.io/github/v/release/gentslava/domru-elektronny-gorod?label=release&color=blue" alt="Release"/></a>
  <img src="https://img.shields.io/badge/Home%20Assistant-2026.12%2B-blue?logo=home-assistant" alt="Home Assistant 2026.12+"/>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/gentslava/domru-elektronny-gorod?color=green" alt="MIT License"/></a>
  <a href="https://boosty.to/gentslava"><img src="https://img.shields.io/badge/Boosty-Поддержать-FF6F31" alt="Поддержать на Boosty"/></a>
  <a href="https://yoomoney.ru/to/410011558436973"><img src="https://img.shields.io/badge/YooMoney-Поддержать-8B3FFD" alt="Поддержать через YooMoney"/></a>
</p>

<table>
  <tr>
    <td align="center" width="50%">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="website/public/assets/wall-panel.jpg" />
        <source media="(prefers-color-scheme: light)" srcset="website/public/assets/wall-panel-light.jpg" />
        <img src="website/public/assets/wall-panel.jpg" alt="Карточка экрана вызова домофона в Home Assistant" width="100%" />
      </picture>
      <sub><b>Экран вызова</b> — видео, звук, микрофон и защищённое открытие двери</sub>
    </td>
    <td align="center" width="50%">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="website/public/assets/history.png" />
        <source media="(prefers-color-scheme: light)" srcset="website/public/assets/history-light.png" />
        <img src="website/public/assets/history.png" alt="Карточка истории принятых и пропущенных вызовов" width="100%" />
      </picture>
      <sub><b>История событий</b> — принятые и пропущенные звонки по всем адресам</sub>
    </td>
  </tr>
</table>

> 🌐 **[Интерактивное демо и мастер установки на сайте](https://gentslava.github.io/domru-elektronny-gorod/)** — отдельные страницы для [Дом.ру](https://gentslava.github.io/domru-elektronny-gorod/domru/) и [Электронного города](https://gentslava.github.io/domru-elektronny-gorod/elektronny-gorod/), 17 готовых [сценариев автоматизаций](https://gentslava.github.io/domru-elektronny-gorod/scenarios/).

## Возможности

- 📹 **[Видео с камер](https://gentslava.github.io/domru-elektronny-gorod/features/video/)** — превью и live-потоки домофонов, двора и соседних подъездов; звук и минимальная задержка через go2rtc.
- 🔓 **[Открытие дверей и калиток](https://gentslava.github.io/domru-elektronny-gorod/features/unlock/)** — сущности `lock` для управления из интерфейса HA, виджетов и автоматизаций.
- 🔔 **[Мгновенное событие звонка](https://gentslava.github.io/domru-elektronny-gorod/features/ring-notifications/)** — push-уведомления через FCM в реальном времени с кадром камеры и кнопкой «Открыть».
- 🗣️ **[Яндекс Станция и Алиса](https://gentslava.github.io/domru-elektronny-gorod/features/alice/)** — объявление звонящей двери, мелодия и голосовые команды «Алиса, открой» и «сброс».
- 📞 **[Двусторонний разговор](https://gentslava.github.io/domru-elektronny-gorod/features/talk/)** — приём вызова по SIP, карточка экрана вызова (`custom:eg-intercom-call-card`) и микрофон браузера даже по 4G.
- 🕘 **[История вызовов](https://gentslava.github.io/domru-elektronny-gorod/features/call-history/)** — карточка `custom:eg-event-history-card` с фильтрами и `event`-сущности для автоматизаций.
- 🎞 **[Архив камер в медиабраузере](https://gentslava.github.io/domru-elektronny-gorod/features/camera-archive/)** — просмотр клипов движения с перемоткой (14 дней для домофонов, 7 для остальных камер).
- 🎥 **[RTSP для Frigate и NVR](https://gentslava.github.io/domru-elektronny-gorod/features/frigate/)** — opt-in публикация стабильных потоков через go2rtc с автообновлением без разрыва.
- 💰 **[Баланс и блокировка](https://gentslava.github.io/domru-elektronny-gorod/features/balance/)** — датчики баланса, дней до блокировки и признака блокировки договора.
- 🔕 **[Режим «Не беспокоить»](https://gentslava.github.io/domru-elektronny-gorod/features/dnd/)** — переключатели для звонков домофона и управляющей компании, удобно ставить по расписанию.
- 🏘 **[Несколько адресов и договоров](https://gentslava.github.io/domru-elektronny-gorod/features/multi-address/)** — любое число аккаунтов и договоров Дом.ру и Электронного города в одном HA.
- 🔑 **[Приглашение в дом и временный доступ](https://gentslava.github.io/domru-elektronny-gorod/features/home-invite/)** — постоянное приглашение и разовые ссылки к выбранным дверям на 1–24 часа.

Все подробности, создаваемые сущности (`camera`, `lock`, `event`, `sensor`, `binary_sensor`, `switch`) и готовые YAML-примеры — в **[полном руководстве](docs/guides/ru.md)** и на **[странице сценариев](https://gentslava.github.io/domru-elektronny-gorod/scenarios/)**.

## Быстрая установка

> ⚠️ Требуется **Home Assistant 2026.12.0+**. При обновлении с 4.x есть breaking changes — см. [`docs/releases/5.0.0.md`](docs/releases/5.0.0.md).

<p>
  <a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=gentslava&repository=domru-elektronny-gorod&category=integration" target="_blank"><img src="https://my.home-assistant.io/badges/hacs_repository.svg" alt="Открыть репозиторий в Marketplace Home Assistant" /></a>
  <a href="https://my.home-assistant.io/redirect/config_flow_start/?domain=elektronny_gorod" target="_blank"><img src="https://my.home-assistant.io/badges/config_flow_start.svg" alt="Начать настройку интеграции в Home Assistant" /></a>
</p>

1. Нажмите кнопку **Marketplace** выше (или откройте **Настройки → Marketplace** и найдите «Дом.ру и Электронный город») и установите интеграцию.
2. При первой установке сразу откроется мастер настройки без перезапуска (последующие обновления применяются после перезапуска).
3. Введите номер телефона или договора, подтвердите вход кодом из SMS (или паролем, если он задан у оператора) и при желании подключите **go2rtc** для звука в камерах.

Для ручной установки скопируйте `custom_components/elektronny_gorod` в `config/custom_components`, перезапустите HA и добавьте интеграцию в **Настройки → Устройства и службы**. Полный список полей формы и параметров go2rtc — в [руководстве по установке и настройке](docs/guides/ru.md#установка-и-настройка).

## Документация и руководства

| Раздел | Что внутри |
|---|---|
| **[Сайт проекта](https://gentslava.github.io/domru-elektronny-gorod/)** | Живое демо карточки, пошаговый мастер установки, 12 страниц возможностей, [17 готовых сценариев](https://gentslava.github.io/domru-elektronny-gorod/scenarios/) с подстановкой ваших сущностей |
| **[Установка и параметры](docs/guides/ru.md#установка-и-настройка)** | Что нужно до начала, ручная установка, все поля формы входа и таблица параметров go2rtc |
| **[Камеры, go2rtc и Frigate](docs/guides/ru.md#подключение-камер-через-go2rtc)** | Звук, низкая задержка через WebRTC Camera / внешний go2rtc и публикация стабильного RTSP |
| **[Звонок (FCM) и YAML-автоматизации](docs/guides/ru.md#событие-звонка-в-домофон-fcm-push-и-автоматизации)** | Примеры 1–3 (пуш с кадром и кнопкой, Яндекс Станция / «Алиса, открой»), баланс, решение проблем с дублями Companion |
| **[Двусторонний звук и экран вызова](docs/guides/ru.md#двусторонний-звук-ответить-и-говорить)** | Карточка `custom:eg-intercom-call-card`, микрофон браузера и [blueprints экрана вызова](docs/features/intercom-two-way-audio/call-screen-setup.md) |
| **[История и архив камер](docs/guides/ru.md#история-событий)** | Карточка истории вызовов, [архив записей в медиабраузере](docs/guides/ru.md#архив-камер-в-медиабраузере) и правила доступа к клипам |
| **[Приглашения и временный доступ](docs/guides/ru.md#приглашение-в-дом)** | `create_home_invite`, разовые ссылки `*_temporary_access`, ограничения прав и приватности |
| **[Релизы и изменения](docs/releases/5.0.0.md)** | Заметки [5.0.0](docs/releases/5.0.0.md), [история версий в гайде](docs/guides/ru.md#история-релизов) и [`CHANGELOG.md`](CHANGELOG.md) |

## Требования, ограничения и удаление

- **Требования:** Home Assistant **2026.12.0+**, номер телефона или договора и SMS/пароль. `go2rtc` не обязателен (без него видео работает без звука); для микрофона в браузере нужен HTTPS-доступ к HA.
- **Как работает и ограничения:** состояние обновляется облачным опросом (раз в 5 минут), звонки приходят мгновенно по FCM push. Используется неофициальное API мобильных приложений `myhome.proptech.ru` — проект не аффилирован с Дом.ру и Новотелекомом. Архив содержит клипы по событиям движения (без личных камер и сплошного таймлайна).
- **Удаление записи:** откройте **Настройки → Устройства и службы → «Дом.ру и Электронный город» → ⋮ → Удалить** — удалятся сущности, устройства и история, а интеграция попытается отвязать push-токен у оператора (best-effort, если сервер доступен). Потоки `eg_<id>` в `go2rtc.yaml` интеграция не удаляет (уберите их вручную при необходимости).
- **Удаление интеграции:** удалите «Дом.ру и Электронный город» в Marketplace (или папку `custom_components/elektronny_gorod` при ручной установке) и перезапустите Home Assistant. Подробнее — [в руководстве](docs/guides/ru.md#удаление).

## Поддержать проект

❤️ **Спасибо всем донатерам**, поддержавшим интеграцию рублём — ваша поддержка мотивирует развивать проект, проверять новые версии приложений операторов и оперативно чинить поломки API.

<p>
  <a href="https://boosty.to/gentslava"><img src="https://img.shields.io/badge/Boosty-Поддержать%20проект-FF6F31?style=for-the-badge" alt="Поддержать проект на Boosty"/></a>
  <a href="https://yoomoney.ru/to/410011558436973"><img src="https://img.shields.io/badge/YooMoney-Перевести-8B3FFD?style=for-the-badge" alt="Перевести через YooMoney"/></a>
</p>

## Проблемы, вклад и благодарности

- Нашли ошибку или есть идея? [Откройте issue](https://github.com/gentslava/domru-elektronny-gorod/issues) на GitHub или присылайте pull request.
- Благодарности: [go2rtc](https://github.com/AlexxIT/go2rtc) для потокового видео и аудио; список типов устройств Apple — [adamawolf/3048717](https://gist.github.com/adamawolf/3048717).
- Лицензия: [MIT](LICENSE).
