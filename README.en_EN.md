[English](README.en_EN.md) | [Русский](README.md) · [Website & Demo (RU)](https://gentslava.github.io/domru-elektronny-gorod/) · [Installation](#quick-installation) · [Full Guide](docs/guides/en.md) · [Support the Project](#support-the-project)

# Dom.ru and Elektronny Gorod Intercom for Home Assistant

A free, open-source integration that connects **intercoms, cameras, gates, and locks** from **Dom.ru** (ER-Telecom, **Umnyy Dom.ru** app) and **Elektronny Gorod** (Novotelecom, **My Home** app) to **Home Assistant**. When a visitor rings the bell, Home Assistant receives an instant **FCM push event** with no polling, lets you watch live video, talk back over **SIP** from your browser, and unlock the door with one tap or by voice via **Yandex Station ("Alice, open")**. The operator is detected automatically, and installation takes two minutes via the **Home Assistant Marketplace**.

> [!IMPORTANT]
> Requires **Home Assistant 2026.12.0+**. Upgrading from 4.x includes breaking changes — see [`docs/releases/5.0.0.md`](docs/releases/5.0.0.md) (in Russian). Jump to **[Quick Installation](#quick-installation)**.

<p>
  <a href="https://www.home-assistant.io/integrations/marketplace/"><img src="https://img.shields.io/badge/Marketplace-Home%20Assistant-41BDF5?style=flat-square&logo=home-assistant&logoColor=white" alt="Home Assistant Marketplace"/></a>
  <a href="https://github.com/gentslava/domru-elektronny-gorod/releases/latest"><img src="https://img.shields.io/github/v/release/gentslava/domru-elektronny-gorod?style=flat-square&label=release&color=0f8bd0" alt="Latest release"/></a>
  <img src="https://img.shields.io/badge/Home%20Assistant-2026.12%2B-0f8bd0?style=flat-square" alt="Home Assistant 2026.12+"/>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/gentslava/domru-elektronny-gorod?style=flat-square&color=2f9e63" alt="MIT License"/></a>
  <a href="https://boosty.to/gentslava"><img src="https://img.shields.io/badge/Boosty-Support-FF6F31?style=flat-square" alt="Support on Boosty"/></a>
  <a href="https://yoomoney.ru/to/410011558436973"><img src="https://img.shields.io/badge/YooMoney-Support-8B3FFD?style=flat-square" alt="Support via YooMoney"/></a>
</p>

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/features/intercom-two-way-audio/screenshots/en/wall-panel.png" alt="Intercom call screen card eg-intercom-call-card in Home Assistant" width="100%" />
      <sub><b>Call screen card</b> — live video, audio, browser mic &amp; slide-to-open</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/features/mobile-app-parity/screenshots/en/history.png" alt="Answered and missed intercom call history card eg-event-history-card" width="100%" />
      <sub><b>Event history card</b> — answered &amp; missed calls across all addresses</sub>
    </td>
  </tr>
</table>

> 🌐 **[Interactive demo & install wizard on the website](https://gentslava.github.io/domru-elektronny-gorod/)** (in Russian) — dedicated pages for **[Dom.ru](https://gentslava.github.io/domru-elektronny-gorod/domru/)** and **[Elektronny Gorod](https://gentslava.github.io/domru-elektronny-gorod/elektronny-gorod/)**, walkthroughs of **[all 12 features](https://gentslava.github.io/domru-elektronny-gorod/features/)**, and **[17 ready-to-use scenarios](https://gentslava.github.io/domru-elektronny-gorod/scenarios/)** with entity autofill.

---

## Key Capabilities

The integration mirrors the official **Umnyy Dom.ru** and **My Home** mobile apps over the `myhome.proptech.ru` API: it discovers every address, camera, door, and contract balance automatically, while incoming doorbell calls arrive in real time via **FCM push** with zero polling delay.

### 🔔 Doorbell Calls & Two-Way Audio
- **[Real-time doorbell events (FCM)](https://gentslava.github.io/domru-elektronny-gorod/features/ring-notifications/)** — Home Assistant receives `ring` and `ended` within a second, ready to fire snapshot push notifications with an "Open door" button, hallway lighting, or media pause.
- **[Two-way intercom conversation (SIP)](https://gentslava.github.io/domru-elektronny-gorod/features/talk/)** — answer incoming calls with live guest video, speaker audio, browser microphone uplink (even over 4G), and the built-in `custom:eg-intercom-call-card` with slide-to-open protection.
- **[Yandex Station & Alice](https://gentslava.github.io/domru-elektronny-gorod/features/alice/)** — pauses music, announces which door is ringing, plays a chime, and listens for voice unlock (during the call and 2 minutes after) or voice hangup.
- **[Call history](https://gentslava.github.io/domru-elektronny-gorod/features/call-history/)** — `custom:eg-event-history-card` groups answered and missed calls by day and device and merges multiple addresses into one timeline.

### 📹 Cameras & Archive
- **[Intercom, yard & neighbouring-entrance cameras](https://gentslava.github.io/domru-elektronny-gorod/features/video/)** — instant last-frame previews and live streams for every camera on the contract; connecting **go2rtc** adds audio and reduces latency.
- **[Camera archive in Media Browser](https://gentslava.github.io/domru-elektronny-gorod/features/camera-archive/)** — seekable motion-event clips directly inside Home Assistant's Media Browser (14 days for intercoms, 7 days for other cameras), including in-progress motion events from the beginning.
- **[Persistent RTSP for Frigate & NVRs](https://gentslava.github.io/domru-elektronny-gorod/features/frigate/)** — opt-in stream publishing to an external go2rtc instance with automatic background refresh of expiring operator URLs every 28.5 minutes without dropping viewers.

### 🔓 Locks, Silence, Multi-Address & Guests
- **[Door & gate unlocking](https://gentslava.github.io/domru-elektronny-gorod/features/unlock/)** — standard `lock` entities; unlocking during an incoming call also stops the ringing on the outdoor panel.
- **[Do Not Disturb controls](https://gentslava.github.io/domru-elektronny-gorod/features/dnd/)** — switches for intercom and management-company calls synced with the operator server (great for automatic night schedules).
- **[Balance & blocking sensors](https://gentslava.github.io/domru-elektronny-gorod/features/balance/)** — balance, days until blocking, blocked binary sensor, plus `amount_sum`, `target_date`, and `payment_link` attributes.
- **[Multiple addresses & contracts](https://gentslava.github.io/domru-elektronny-gorod/features/multi-address/)** — apartment, country house, parents' home: run any number of Dom.ru and Elektronny Gorod accounts side by side.
- **[Home invitations & temporary access](https://gentslava.github.io/domru-elektronny-gorod/features/home-invite/)** — issue permanent family invite links (`create_home_invite`) and time-limited 1–24 h links to selected doors (`create_temporary_access`), restricted to Home Assistant administrators.

---

## What Gets Created in Home Assistant

| Type | Entities / Components | Purpose |
|---|---|---|
| `camera` | Intercom, gate, yard, neighbouring-entrance cameras + `camera.intercom_call` | Live video, notification snapshots, and guest video+audio during an active call |
| `lock` | Entrance door, gate, and barrier locks | Unlock from dashboards, widgets, notifications, or voice; stops ringing on panel |
| `event` | `event.<door>_doorbell_call` (`ring` / `ended`), call history, motion events | Instant doorbell automations and missed-call tracking |
| `sensor` / `binary_sensor` | Balance, days to block, blocked status, call state, published RTSP streams | Payment reminders, active call state, and external RTSP diagnostics |
| `switch` | Do Not Disturb master toggle, no intercom calls, no management calls | Nighttime silence schedules or bedside mute button |
| **Lovelace cards** | `custom:eg-intercom-call-card` and `custom:eg-event-history-card` | Registered automatically — no manual Lovelace resource setup needed |
| **Actions (services)** | `elektronny_gorod.answer`, `hangup`, `create_home_invite`, `*_temporary_access` | Scripted call answering/hangup, family invites, and guest door links |
| **Media Source** | `Дом.ру и Электронный город` archive source | Browse and scrub motion clips by place, camera, and day in Media Browser |

---

## Quick Installation

<p>
  <a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=gentslava&repository=domru-elektronny-gorod&category=integration" target="_blank"><img src="https://my.home-assistant.io/badges/hacs_repository.svg" alt="Open repository in Home Assistant Marketplace" /></a>
  <a href="https://my.home-assistant.io/redirect/config_flow_start/?domain=elektronny_gorod" target="_blank"><img src="https://my.home-assistant.io/badges/config_flow_start.svg" alt="Start setting up the integration in Home Assistant" /></a>
</p>

1. Click the **Marketplace** button above (or open **Settings → Marketplace** and search for **"Дом.ру и Электронный город"**) and install the integration.
2. Initial installation via Marketplace launches the setup wizard immediately with no restart required (future updates apply after a restart).
3. Enter your phone or contract number. If the operator prompts for a password, enter it; otherwise pick your contract (if you have multiple) and confirm via SMS code.
4. Optionally configure **go2rtc** for camera audio and two-way talk (you can also enable or adjust it later in the integration options).

<details>
<summary><b>Manual installation (without Marketplace)</b></summary>

1. Copy `custom_components/elektronny_gorod` from the [latest release](https://github.com/gentslava/domru-elektronny-gorod/releases/latest) into `config/custom_components/elektronny_gorod`.
2. Restart Home Assistant.
3. Open **Settings → Devices & Services → Add Integration**, search for **"Дом.ру и Электронный город"**, and sign in via SMS or password.

</details>

<details>
<summary><b>Connecting go2rtc: camera audio, two-way talk &amp; Frigate</b></summary>

- **Without go2rtc:** camera previews and live video, locks, FCM rings, archive clips, and balance work out of the box, with video-only camera streams.
- **With go2rtc:** under **Settings → Devices & Services → "Дом.ру и Электронный город" → Configure**, choose **Home Assistant Core built-in go2rtc**, an **external go2rtc / WebRTC Camera** (e.g. `http://localhost:1984`), or opt-in persistent RTSP publishing (`rtsp://…:8554/eg_<id>`) for **Frigate / NVRs**.
- **Browser microphone:** talking back to a visitor requires accessing Home Assistant over **HTTPS** (or `localhost`). Full options table is in the [go2rtc guide](docs/guides/en.md#camera-connection-via-go2rtc).

</details>

---

## Popular Automation Scenarios

Complete copy-paste YAML recipes live on the interactive website (with entity autofill) and in the [Full Guide](docs/guides/en.md#doorbell-call-event-fcm-push-and-automations):

| Scenario | What it does | Ready YAML |
|---|---|---|
| 🔔 **Snapshot push with "Open door" button** | Sends a Home Assistant Companion notification with a camera snapshot and unlock action button | [Website (RU)](https://gentslava.github.io/domru-elektronny-gorod/scenarios/push-with-camera/) · [Guide](docs/guides/en.md#example-2-push-with-a-camera-snapshot-and-an-open-door-button) |
| 🗣️ **Yandex Station + voice unlock** | Pauses music, announces the door, plays a ringtone, and unlocks or hangs up by voice | [Website (RU)](https://gentslava.github.io/domru-elektronny-gorod/scenarios/yandex-station/) · [Guide](docs/guides/en.md#example-3-yandex-station-announcement-ringtone-and-alice-open) |
| 📱 **Auto-open call screen on a wall tablet** | Pops up `custom:eg-intercom-call-card` when someone rings and returns to your dashboard after hangup | [Website (RU)](https://gentslava.github.io/domru-elektronny-gorod/scenarios/tablet-call-screen/) · [Blueprints](docs/features/intercom-two-way-audio/call-screen-setup.md) |
| 🌙 **Scheduled nighttime Do Not Disturb** | Silences intercom rings overnight and re-enables them automatically in the morning | [Website (RU)](https://gentslava.github.io/domru-elektronny-gorod/scenarios/night-dnd/) |
| 💰 **Low-balance reminder** | Alerts you 3 days before contract blocking with a direct payment link | [Website (RU)](https://gentslava.github.io/domru-elektronny-gorod/scenarios/days-to-block/) · [Guide](docs/guides/en.md#automation-example-balance) |

<details>
<summary><b>Minimal example: triggering on an incoming doorbell call</b></summary>

```yaml
triggers:
  - trigger: state
    entity_id: event.YOUR_INTERCOM_doorbell_call
    not_from: [unavailable, unknown]
conditions:
  - condition: template
    value_template: "{{ trigger.to_state.attributes.event_type | default('') == 'ring' }}"
actions:
  - action: notify.mobile_app_YOUR_PHONE
    data:
      title: "Intercom call"
      message: "{{ trigger.to_state.attributes.gate_name | default('Intercom') }}"
```

Full examples with camera snapshots, actionable unlock buttons, and Yandex Station live in the [Automations Guide](docs/guides/en.md#doorbell-call-event-fcm-push-and-automations) and on the [scenarios page](https://gentslava.github.io/domru-elektronny-gorod/scenarios/).

</details>

---

## Support the Project

❤️ **Thank you to all the donors** who support the integration — your backing keeps development moving, funds testing against new operator app releases, and helps ship fast fixes whenever upstream APIs change.

<p>
  <a href="https://boosty.to/gentslava"><img src="https://img.shields.io/badge/Boosty-Support%20the%20project-FF6F31?style=for-the-badge" alt="Support the project on Boosty"/></a>
  <a href="https://yoomoney.ru/to/410011558436973"><img src="https://img.shields.io/badge/YooMoney-Donate-8B3FFD?style=for-the-badge" alt="Donate via YooMoney"/></a>
</p>

---

## Documentation & Reference

| Section | What's inside |
|---|---|
| **[Installation & Configuration](docs/guides/en.md#installation-and-configuration)** | Prerequisites, manual setup, every config-flow field, and go2rtc parameters |
| **[Cameras, go2rtc & Frigate](docs/guides/en.md#camera-connection-via-go2rtc)** | Built-in vs external go2rtc, WebRTC Camera, and persistent RTSP for NVRs |
| **[Doorbell (FCM) & Automations](docs/guides/en.md#doorbell-call-event-fcm-push-and-automations)** | Examples 1–3, balance reminders, event attributes, Companion duplicate troubleshooting |
| **[Two-Way Audio & Call Card](docs/guides/en.md#call-screen-card)** | `custom:eg-intercom-call-card` layouts, HTTPS requirements, tablet & mobile blueprints |
| **[Event History & Camera Archive](docs/guides/en.md#event-history)** | `custom:eg-event-history-card`, Media Browser archive, 14/7-day retention |
| **[Home Invites & Temporary Access](docs/guides/en.md#home-invitation)** | `create_home_invite`, `*_temporary_access`, admin restrictions & debug-log privacy notes |
| **[Releases & Changelog](docs/releases/5.0.0.md)** | [5.0.0 release notes](docs/releases/5.0.0.md) (RU), [version highlights](docs/guides/en.md#release-highlights), and [`CHANGELOG.md`](CHANGELOG.md) |

---

## FAQ, Limitations & Removal

- **Does it work with both Umnyy Dom.ru (ER-Telecom) and My Home (Novotelecom)?**
  Yes — both operators work out of the box in one integration with automatic operator detection, SMS or password login, and unlimited contracts in a single Home Assistant instance.
- **Do Dom.ru doorbell calls arrive in real time?**
  Yes — incoming calls arrive immediately via FCM push without cloud polling. Account data and balances refresh every 5 minutes.
- **How do I invite a family member from Home Assistant?**
  Open **Developer Tools → Actions**, pick **"Дом.ру и Электронный город: Пригласить в дом"** (`elektronny_gorod.create_home_invite`), select the place device, and run the action (Home Assistant administrators only).
- **What are the known limitations?**
  The integration relies on the unofficial `myhome.proptech.ru` mobile app API and is not affiliated with Dom.ru or Novotelecom. The archive provides motion-event clips only (no personal cameras or continuous timeline); browser microphone uplink requires HTTPS.
- **How do I remove an entry or the integration?**
  Go to **Settings → Devices & Services → "Дом.ру и Электронный город" → ⋮ → Delete** — entities, devices, and state history are deleted and the integration attempts to unbind the push token at the operator (best-effort when reachable). Custom `eg_<camera_id>` streams in `go2rtc.yaml` are not removed automatically. Then remove the integration in Marketplace (or delete `custom_components/elektronny_gorod`) and restart Home Assistant. Full details are in the [Removal guide](docs/guides/en.md#removal).

---

## Issues, Contributions & Credits

- Found a bug or have an idea? [Open an issue](https://github.com/gentslava/domru-elektronny-gorod/issues) with your HA version and a diagnostics export (tokens are automatically redacted), or submit a pull request.
- Credits: [go2rtc](https://github.com/AlexxIT/go2rtc) for video and audio streaming; Apple device types list — [adamawolf/3048717](https://gist.github.com/adamawolf/3048717).
- License: [MIT](LICENSE).
