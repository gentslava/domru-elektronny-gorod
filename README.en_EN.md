[English](README.en_EN.md) | [Русский](README.md) · [Website & Demo (RU)](https://gentslava.github.io/domru-elektronny-gorod/) · [Full Guide](docs/guides/en.md) · [Support the Project](#support-the-project)

# Dom.ru and Elektronny Gorod Intercom for Home Assistant

A free, open-source integration that connects **intercoms, cameras, and locks** from Dom.ru (ER-Telecom, Umnyy Dom.ru app) and Elektronny Gorod (Novotelecom, My Home app) to Home Assistant. When a visitor rings the bell, you instantly see live video, hear audio, talk back, and unlock the door with one tap — at home or away — with no need to pick the operator.

<p>
  <a href="https://www.home-assistant.io/integrations/marketplace/"><img src="https://img.shields.io/badge/Marketplace-Home%20Assistant-41BDF5" alt="Home Assistant Marketplace"/></a>
  <a href="https://github.com/gentslava/domru-elektronny-gorod/releases/latest"><img src="https://img.shields.io/github/v/release/gentslava/domru-elektronny-gorod?label=release&color=blue" alt="Release"/></a>
  <img src="https://img.shields.io/badge/Home%20Assistant-2026.12%2B-blue?logo=home-assistant" alt="Home Assistant 2026.12+"/>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/gentslava/domru-elektronny-gorod?color=green" alt="MIT License"/></a>
  <a href="https://boosty.to/gentslava"><img src="https://img.shields.io/badge/Boosty-Support-FF6F31" alt="Support on Boosty"/></a>
  <a href="https://yoomoney.ru/to/410011558436973"><img src="https://img.shields.io/badge/YooMoney-Support-8B3FFD" alt="Support via YooMoney"/></a>
</p>

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/features/intercom-two-way-audio/screenshots/en/wall-panel.png" alt="Intercom call screen card in Home Assistant" width="100%" />
      <sub><b>Call screen card</b> — live video, audio, microphone &amp; slide-to-open</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/features/mobile-app-parity/screenshots/en/history.png" alt="Answered and missed intercom call history card" width="100%" />
      <sub><b>Event history card</b> — answered &amp; missed calls across all places</sub>
    </td>
  </tr>
</table>

> 🌐 **[Interactive demo & install wizard on the website](https://gentslava.github.io/domru-elektronny-gorod/)** (in Russian) — dedicated pages for [Dom.ru](https://gentslava.github.io/domru-elektronny-gorod/domru/) and [Elektronny Gorod](https://gentslava.github.io/domru-elektronny-gorod/elektronny-gorod/), plus 17 ready-to-use [automation scenarios](https://gentslava.github.io/domru-elektronny-gorod/scenarios/).

## Capabilities

- 📹 **[Live camera video](https://gentslava.github.io/domru-elektronny-gorod/features/video/)** — previews and live streams for intercom, yard, and neighbouring-entrance cameras, with audio and low latency via go2rtc.
- 🔓 **[Door & gate unlocking](https://gentslava.github.io/domru-elektronny-gorod/features/unlock/)** — `lock` entities controllable from the HA UI, phone widgets, and automations.
- 🔔 **[Real-time doorbell events](https://gentslava.github.io/domru-elektronny-gorod/features/ring-notifications/)** — instant FCM push calls for snapshot notifications with an "Open door" action button.
- 🗣️ **[Yandex Station & Alice](https://gentslava.github.io/domru-elektronny-gorod/features/alice/)** — announces which door is ringing, plays a ringtone, and unlocks or drops calls by voice.
- 📞 **[Two-way intercom audio](https://gentslava.github.io/domru-elektronny-gorod/features/talk/)** — SIP call answering, `custom:eg-intercom-call-card`, and browser microphone uplink even over 4G.
- 🕘 **[Call history](https://gentslava.github.io/domru-elektronny-gorod/features/call-history/)** — `custom:eg-event-history-card` with multi-place filters plus `event` entities for automations.
- 🎞 **[Camera archive in Media Browser](https://gentslava.github.io/domru-elektronny-gorod/features/camera-archive/)** — seekable motion-event clips (14 days for intercoms, 7 days for other cameras).
- 🎥 **[External RTSP for Frigate & NVRs](https://gentslava.github.io/domru-elektronny-gorod/features/frigate/)** — opt-in persistent go2rtc streams with seamless background source refresh.
- 💰 **[Account balance & status](https://gentslava.github.io/domru-elektronny-gorod/features/balance/)** — balance, days until blocking, and blocked status sensors for payment reminders.
- 🔕 **[Do Not Disturb controls](https://gentslava.github.io/domru-elektronny-gorod/features/dnd/)** — switches for intercom and management-company calls, easy to schedule at night.
- 🏘 **[Multiple addresses & contracts](https://gentslava.github.io/domru-elektronny-gorod/features/multi-address/)** — add as many Dom.ru and Elektronny Gorod accounts or contracts as needed.
- 🔑 **[Home invites & temporary access](https://gentslava.github.io/domru-elektronny-gorod/features/home-invite/)** — permanent address invitations and time-limited (1–24 h) links for selected doors.

Full technical details, created entity types (`camera`, `lock`, `event`, `sensor`, `binary_sensor`, `switch`), and YAML recipes live in the **[Full Guide](docs/guides/en.md)** and on the **[scenarios page](https://gentslava.github.io/domru-elektronny-gorod/scenarios/)**.

## Quick Installation

> ⚠️ Requires **Home Assistant 2026.12.0+**. Upgrading from 4.x includes breaking changes — see [`docs/releases/5.0.0.md`](docs/releases/5.0.0.md) (in Russian).

<p>
  <a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=gentslava&repository=domru-elektronny-gorod&category=integration" target="_blank"><img src="https://my.home-assistant.io/badges/hacs_repository.svg" alt="Open repository in Home Assistant Marketplace" /></a>
  <a href="https://my.home-assistant.io/redirect/config_flow_start/?domain=elektronny_gorod" target="_blank"><img src="https://my.home-assistant.io/badges/config_flow_start.svg" alt="Start setting up the integration in Home Assistant" /></a>
</p>

1. Click the **Marketplace** button above (or open **Settings → Marketplace** and search for "Дом.ру и Электронный город") and install the integration.
2. Initial setup opens immediately with no restart required (future updates apply after a restart).
3. Enter your phone or contract number, verify with an SMS code (or your operator password if set), and optionally enable **go2rtc** for camera audio.

For a manual install, copy `custom_components/elektronny_gorod` into `config/custom_components`, restart Home Assistant, and add the integration under **Settings → Devices & Services**. Every config-flow field and go2rtc option is documented in the [Installation & Configuration guide](docs/guides/en.md#installation-and-configuration).

## Documentation & Guides

| Section | What's inside |
|---|---|
| **[Project Website (RU)](https://gentslava.github.io/domru-elektronny-gorod/)** | Interactive call card demo, step-by-step wizard, 12 feature pages, [17 ready scenarios](https://gentslava.github.io/domru-elektronny-gorod/scenarios/) with entity autofill |
| **[Setup & Parameters](docs/guides/en.md#installation-and-configuration)** | Prerequisites, manual install, all config-flow fields, and the go2rtc parameters table |
| **[Cameras, go2rtc & Frigate](docs/guides/en.md#camera-connection-via-go2rtc)** | Audio & low-latency video via WebRTC Camera or external go2rtc, plus opt-in external RTSP publishing |
| **[Doorbell (FCM) & YAML Automations](docs/guides/en.md#doorbell-call-event-fcm-push-and-automations)** | Examples 1–3 (snapshot + open button push, Yandex Station / "Alice, open"), low balance, Companion troubleshooting |
| **[Two-Way Audio & Call Card](docs/guides/en.md#call-screen-card)** | `custom:eg-intercom-call-card` layouts, HTTPS/go2rtc requirements, and [call screen setup](docs/features/intercom-two-way-audio/call-screen-setup.md) |
| **[Event History & Camera Archive](docs/guides/en.md#event-history)** | History card configuration, [Media Browser archive](docs/guides/en.md#camera-archive-in-the-media-browser), and signed-link access notes |
| **[Home Invitations & Temporary Access](docs/guides/en.md#home-invitation)** | `create_home_invite`, `*_temporary_access` actions, admin restrictions, and trace/debug-log privacy notes |
| **[Releases & Changelog](docs/releases/5.0.0.md)** | [5.0.0 release notes](docs/releases/5.0.0.md), [version highlights in the guide](docs/guides/en.md#release-highlights), and [`CHANGELOG.md`](CHANGELOG.md) |

## Requirements, Limitations & Removal

- **Requirements:** Home Assistant **2026.12.0+**, an operator phone or contract number with SMS or password access. `go2rtc` is optional (without it cameras work without audio); browser microphone uplink requires HTTPS access to Home Assistant.
- **Data updates & limitations:** account state uses cloud polling (every 5 minutes), while doorbell rings arrive in real time via FCM push. The integration uses the unofficial mobile app API (`myhome.proptech.ru`) and is not affiliated with Dom.ru or Novotelecom. The archive exposes motion-event clips only (no personal cameras or continuous timeline).
- **Removing an entry:** go to **Settings → Devices & Services → "Дом.ру и Электронный город" → ⋮ → Delete** — entities, devices, and state history are deleted and the integration attempts to unbind the push token at the operator (best-effort when reachable). Streams named `eg_<camera_id>` stay in `go2rtc.yaml` and can be removed manually if unused.
- **Removing the integration:** remove "Дом.ру и Электронный город" in the Marketplace (or delete `custom_components/elektronny_gorod` for a manual install) and restart Home Assistant. Full details are in the [Removal guide](docs/guides/en.md#removal).

## Support the Project

❤️ **Thank you to all the donors** who support the integration — your backing keeps development going, helps test new operator app updates, and funds fast fixes whenever the upstream API changes.

<p>
  <a href="https://boosty.to/gentslava"><img src="https://img.shields.io/badge/Boosty-Support%20the%20project-FF6F31?style=for-the-badge" alt="Support the project on Boosty"/></a>
  <a href="https://yoomoney.ru/to/410011558436973"><img src="https://img.shields.io/badge/YooMoney-Donate-8B3FFD?style=for-the-badge" alt="Donate via YooMoney"/></a>
</p>

## Issues, Contributions & Credits

- Found a bug or have a feature request? [Open an issue](https://github.com/gentslava/domru-elektronny-gorod/issues) on GitHub or submit a pull request.
- Credits: [go2rtc](https://github.com/AlexxIT/go2rtc) for video and audio streaming; Apple device types list — [adamawolf/3048717](https://gist.github.com/adamawolf/3048717).
- License: [MIT](LICENSE).
