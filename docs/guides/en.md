[← Back to README](../../README.en_EN.md) · [Руководство на русском](ru.md) · [Project website (RU)](https://gentslava.github.io/domru-elektronny-gorod/)

# Full Guide: Dom.ru and Elektronny Gorod for Home Assistant

Complete reference covering installation, setup parameters, go2rtc and external RTSP publishing, real-time doorbell events (FCM), YAML automation examples, two-way audio and call cards, call history, camera archive, home invitations, temporary access links, and removal.

> ⚠️ Requires **Home Assistant 2026.12.0+**; upgrading from 4.x includes breaking changes — see [`docs/releases/5.0.0.md`](../releases/5.0.0.md) (in Russian).

## Contents

- [Installation and configuration](#installation-and-configuration)
  - [Before you start](#before-you-start)
  - [Manual installation](#manual-installation)
  - [Configuration and setup fields](#configuration-and-setup-fields)
  - [go2rtc parameters](#go2rtc-parameters)
- [Detailed capabilities and entity types](#detailed-capabilities-and-entity-types)
- [Supported operators and devices](#supported-operators-and-devices)
- [Data updates](#data-updates)
- [Camera connection via go2rtc](#camera-connection-via-go2rtc)
  - [How to connect](#how-to-connect)
  - [External RTSP in the 4.0 line](#external-rtsp-in-the-40-line)
- [Doorbell call event (FCM push) and automations](#doorbell-call-event-fcm-push-and-automations)
  - [Example 1. Push on call](#example-1-push-on-call)
  - [Example 2. Push with a camera snapshot and an "Open door" button](#example-2-push-with-a-camera-snapshot-and-an-open-door-button)
  - [Example 3. Yandex Station: announcement, ringtone and "Alice, open"](#example-3-yandex-station-announcement-ringtone-and-alice-open)
  - [Automation example: balance](#automation-example-balance)
- [Call screen card](#call-screen-card)
- [Event history](#event-history)
- [Camera archive in the media browser](#camera-archive-in-the-media-browser)
- [Home invitation](#home-invitation)
- [Temporary access by link](#temporary-access-by-link)
- [Emergency intercom code](#emergency-intercom-code)
- [Known limitations](#known-limitations)
- [Removal](#removal)
- [Release highlights](#release-highlights)
  - [What's new in 5.2.0](#whats-new-in-520)
  - [What's new in 5.1.0](#whats-new-in-510)
  - [What's new in 5.0.0](#whats-new-in-500)
  - [What was in 4.1.0](#what-was-in-410)
  - [Highlights of the 4.0 line](#highlights-of-the-40-line)

---

## Installation and configuration

Quick Marketplace installation is in [README](../../README.en_EN.md#quick-installation). Below are prerequisites, manual installation, and every setup and go2rtc parameter.

### Before you start

A phone or contract number registered with the operator, and access to SMS on that number. If the operator has a password set for your account, the SMS step is skipped and the password is asked instead.

go2rtc is optional. Without it cameras work but have no audio; see [Camera connection via go2rtc](#camera-connection-via-go2rtc).

### Manual installation

1. Copy the `custom_components/elektronny_gorod` directory to your Home Assistant `config/custom_components` directory:

   ```bash
   git clone https://github.com/gentslava/domru-elektronny-gorod.git
   cp -r domru-elektronny-gorod/custom_components/elektronny_gorod YOUR_HASS_CONFIG_DIR/custom_components/
   ```

2. Restart Home Assistant.
3. Go to **Settings → Devices & Services → Add Integration**, search for "Elektronny" (or "Дом.ру"), select «Дом.ру и Электронный город» and complete the setup.

### Configuration and setup fields

<a href="https://my.home-assistant.io/redirect/config_flow_start/?domain=elektronny_gorod" target="_blank"><img src="https://my.home-assistant.io/badges/config_flow_start.svg" alt="Open your Home Assistant instance and start setting up a new integration." /></a>

or manually:

1. Go to the Home Assistant UI.
2. Navigate to **Settings → Devices & Services → Add Integration**.
3. Search for "Elektronny" (or "Дом.ру") and select «Дом.ру и Электронный город» — the list shows the Russian name in every UI language.
4. Follow the on-screen instructions to complete the integration setup.

#### What the setup asks for

| Step | Field | What to enter |
|---|---|---|
| Sign in | Phone or contract number | The number registered with the operator |
| Sign in → Advanced | Access token | Optional. With a token on hand the SMS step is skipped — the field sits in a collapsed section |
| Contract | Contract | Picked from the ones found for the number; address and account number are shown |
| SMS code | Code | Four digits from the operator's message |
| Password | Password | Asked instead of SMS when the operator has a password set |
| go2rtc | — | A menu: configure go2rtc now, or skip and add it later |

The same account can be added more than once — one entry per contract.

### go2rtc parameters

Set during setup and changed later via "Configure" on the integration entry.

| Parameter | Default | What it does |
|---|---|---|
| Use go2rtc | off | Adds audio to camera streams. Without it video works, audio does not |
| go2rtc API URL | `http://127.0.0.1:1984` | Where the integration fetches streams from. Validated on save |
| go2rtc username | empty | Only if authentication is enabled on go2rtc |
| go2rtc password | empty | Only if authentication is enabled on go2rtc |
| Publish enabled cameras for external RTSP | off | Keeps streams up so they can be pulled from outside — Frigate, for example |
| Also publish hidden cameras | off | Works only together with the previous one. Entities disabled in Home Assistant are never published |

External publishing is opt-in and off by default: permanently running streams load both the operator and go2rtc.

## Detailed capabilities and entity types

- Integration with Elektronny Gorod and Dom.ru services (works with My Home and Umnyy Dom.ru apps). To the operator the integration looks like the subscriber's own app: Umnyy Dom.ru for a Dom.ru contract, My Home for an Elektronny Gorod contract.
- View available contracts and add as much as you need.
- Request and enter an SMS code or password for authentication.
- Add available intercoms, cameras and locks.
- Get previews and streams from intercoms and cameras.
- **Neighbouring-entrance cameras** — the ones the app shows in its "Neighbouring entrances" («Соседние подъезды») section. Each is a separate device under the address device, with no lock and no doorbell. Only cameras whose video the app actually shows are added: if the operator asks you to subscribe to a plan or the camera is unavailable, there is no entity. A neighbour hidden in the app is hidden in Home Assistant too after the integration is reloaded or Home Assistant restarts.
- Manage the opening of locks in real time.
- **Real-time doorbell call events** (FCM push) — an `event` entity for notifications and automations (show the camera, open the door).
- **Two-way intercom audio** — answer/hang up, guest video and sound in one card, and talk through the browser microphone.
- **Answered and missed call history** — one entity per place plus a combined Lovelace card with filters and pagination.
- **Camera recordings archive in the media browser** — browse motion events by day and play clips with seeking (see [the section below](#camera-archive-in-the-media-browser)).
- **Home invitation** — the `create_home_invite` action returns a link that makes a family member or a guest a user of the address (see [below](#home-invitation)).
- **Temporary access by link** — `create_temporary_access` / `list_temporary_access` / `revoke_temporary_access`: one-off access to selected doors with a lifetime (see [below](#temporary-access-by-link)).
- **Emergency intercom code** — a cached `sensor.<intercom>_emergency_code` entity on each intercom device plus the on-demand `get_temporal_code` action (see [below](#emergency-intercom-code)).
- Account health: balance, days until blocking and blocked status.
- Do-not-disturb controls for intercom and management-company calls.

Entity types created: `camera` (regular and active-call video), `lock` (open the door), `event` (calls and history), `sensor` (balance, days-to-block and call state), `binary_sensor`, and `switch`.

> **go2rtc:** The integration can use an existing
> [go2rtc](https://github.com/AlexxIT/go2rtc) instance. If you do not have one,
> the easiest option is to install
> [WebRTC Camera](https://github.com/AlexxIT/WebRTC) through the Marketplace: the component
> downloads and runs go2rtc inside Home Assistant automatically.

## Supported operators and devices

### Operators and mobile apps

The integration connects through the `myhome.proptech.ru` cloud API and supports both operators side by side in a single Home Assistant instance (with any number of contracts and addresses):

| Operator | Mobile app | Emulated app profile |
|---|---|---|
| **Dom.ru** (ER-Telecom) | **Umnyy Dom.ru** (`com.ertelecom.smarthome`) | Umnyy Dom.ru |
| **Elektronny Gorod** (Novotelecom) | **My Home** (`ru.inetra.intercom`) | My Home |

### Supported device classes

- **Intercom panels:** live camera (`camera`), door lock (`lock`), real-time doorbell call event (`event`, device class `doorbell`), call phase sensor (`sensor`), answered/missed call history (`event`), and two-way SIP audio.
- **Cameras:** intercom cameras, place/personal cameras (when returned by the operator), yard/courtyard/public cameras, lift cameras, and neighbouring-entrance cameras (for neighbouring-entrance cameras, entities are created only when the operator allows video playback and the required tariff/service is active).
- **Entrance doors, gates, and barriers:** standard `lock` entities for real-time unlocking; unlocking during an incoming call also stops ringing on the outdoor panel.
- **Contract telemetry and Do Not Disturb:** contract balance (`sensor`), days until blocking (`sensor`), account blocked status (`binary_sensor`), and Do Not Disturb switches (`switch`) for intercom and management-company calls.

### Not supported

- **Private personal indoor cameras** returned by the operator are created as live `camera` entities, but are excluded from the Media Browser archive, and personal camera settings (sensitivity, volume, PTZ, recording) are not supported.
- **Neighbouring-entrance cameras** without active operator video playback permission or tariff eligibility in the mobile app are skipped.

## Data updates

The integration combines scheduled cloud polling, instant push events, and on-demand requests:

- **Cloud polling every 5 minutes (`DataUpdateCoordinator`):** refreshes the account snapshot per config entry — places/addresses, cameras (intercom, place/personal, public, and neighbouring-entrance, including newly added cameras without reloading the integration), locks, Do Not Disturb switches, and balance/finance (contract balance, days until blocking, blocked status). Visibility synchronization (`hidden_by`) for existing entities runs on config entry setup and reload only, not on every 5-minute poll.
- **Real-time incoming doorbell calls (FCM push + local end timer):** incoming `ring` events arrive via Firebase Cloud Messaging in under a second without polling. `ended` arrives via push when the call is answered on another device, whereas on panel hangup or answer timeout Home Assistant emits `ended` locally using `call_invalidated` from the push payload or a ~35-second fallback timer. FCM runs under graceful degradation: transient disconnects or rejected push binding retry in the background, and a persistent Repair issue is created when FCM degrades and opens the circuit breaker; regular polling for cameras, locks, DND, and balance continues unaffected.
- **On-demand / lazy operations:**
  - **Live camera stream URLs and snapshots:** expiring operator URLs are fetched lazily when a camera stream or snapshot is requested. When go2rtc external RTSP publishing is enabled, streams are refreshed in the background every **28 minutes 30 seconds** without dropping active viewers.
  - **SIP two-way audio (register-on-ring):** SIP credentials and registration are performed only when an incoming call arrives rather than maintaining a permanent idle registration.
  - **Durable call, key-opening, and motion history:** answered and missed calls plus access-key door openings (`key_activated`, where sent by the operator) are polled on a separate 5-minute schedule with restart-safe deduplication, while key-opening events also arrive in real time via FCM (`placeEvent`) without duplicates; per-camera motion history event entities are **disabled by default** and make zero API requests until you explicitly enable the motion history entity for a camera. Older pages in the history card load on demand over WebSocket.
  - **Archive clips (Media Source):** day/event listings, on-demand MP4 rendering, and HLS remuxing for in-progress motion events run only when you browse or play clips in Media Browser.
  - **Emergency intercom code:** cached via `RestoreSensor` for up to 7 days without 5-minute background polling, and refreshed on demand via `elektronny_gorod.get_temporal_code` or `homeassistant.update_entity`.

## Camera connection via go2rtc

The integration supports [go2rtc](https://github.com/AlexxIT/go2rtc) for both Elektronny Gorod and Dom.ru cameras. It provides:

- Audio from camera streams.
- Faster and more stable video (low latency and fewer disconnects).
- Optionally publish ready-to-use streams at stable RTSP addresses for NVRs, media players and other local clients.

### How to connect

The integration needs access to a go2rtc instance with an HTTP API and RTSP port. You do not need to add the cameras to `go2rtc.yaml` manually: streams are created and refreshed automatically.

#### If go2rtc is already installed

You can use an existing go2rtc instance, such as an add-on, container or server on your local network:

1. Make sure Home Assistant can reach the go2rtc HTTP API (usually `http://HOST:1984`) and RTSP port `8554`.
2. Select **Configure go2rtc** while adding the integration and enter the API URL.
3. If go2rtc uses Basic Auth, enter its username and password in the same form.

For a separate container or server, use a hostname or local IP address that is reachable from Home Assistant. Use `127.0.0.1` only when go2rtc runs in the same environment as Home Assistant Core.

#### If you do not have go2rtc: install WebRTC Camera through the Marketplace

[WebRTC Camera](https://github.com/AlexxIT/WebRTC) downloads and runs its own go2rtc automatically, so you do not need a separate add-on or a manually installed binary:

1. Open **Settings → Marketplace**, search for **WebRTC**, and install the component.
2. Restart Home Assistant.
3. Open **Settings → Devices & services → Add integration → WebRTC**.
4. Enable go2rtc in the integration settings for your operator account and keep the default address `http://127.0.0.1:1984`.

The component also provides a low-latency Lovelace card with audio:

```yaml
type: custom:webrtc-camera
entity: camera.YOUR_INTERCOM
```

Replace `camera.YOUR_INTERCOM` with the entity ID of the camera you want to display. If you manage Lovelace resources in YAML mode, follow the [additional installation step in the WebRTC Camera documentation](https://github.com/AlexxIT/WebRTC#installation).

#### If the integration is already configured

Open its options and enable go2rtc. You do not need to add the account or its devices again.

**Note:** Use current versions of go2rtc, WebRTC Camera and Home Assistant for audio and low-latency streaming.

### External RTSP in the 4.0 line

The go2rtc integration settings now contain two separate options:

- **“Publish enabled cameras for external RTSP”** creates stable streams only for camera entities that are enabled in Home Assistant.
- **“Also publish hidden cameras”** additionally includes hidden entities and works only with the main publishing option. Disabled camera entities are never published.

Both options are off by default. For every published camera, the integration immediately starts a background go2rtc consumer so the operator's one-time source cannot expire before the first viewer connects. The source is refreshed every 28 minutes 30 seconds without disconnecting an active viewer. The diagnostic **“Published RTSP streams”** entity exposes ready stream addresses and their actual state without putting go2rtc credentials in its attributes.

Publishing settings control background keep-warm only. Explicitly opening an enabled hidden camera in Home Assistant still works without a persistent preload. The integration does not expose the RTSP port to the Internet; network access, firewall/VPN policy and go2rtc security remain the user's responsibility.

## Doorbell call event (FCM push) and automations

The integration receives **doorbell calls in real time** via FCM push — exactly like the mobile app, without cloud polling. For every intercom an `event` entity with device class `doorbell` is created:

- **`event.<intercom>_doorbell_call`** — fires `ring` on an incoming call and `ended` when the call finishes (answered on another device or the answer window timed out).
- Event attributes: `event_type` (`ring`/`ended`), `gate_name` (intercom), `apartment`, `call_id`, `allow_open`, `reason`.

Build automations on top of it: a push with a camera snapshot and an "Open door" button, show the video, unlock the door. Seventeen ready-to-use scenarios with interactive entity substitution are also on the [website scenarios page](https://gentslava.github.io/domru-elektronny-gorod/scenarios/) (in Russian).

> The channel is private FCM reception (the `firebase-messaging` dependency is installed automatically). The whole FCM flow runs under graceful degradation: if it fails, the rest of the integration (cameras, locks, balance) keeps working.
>
> In Developer Tools, find your intercom entities under States and the `notify.mobile_app_…` action under Actions. Use them in place of the examples containing `YOUR_INTERCOM` and `YOUR_PHONE`. The snapshot and action buttons require the **Home Assistant Companion** app (Android/iOS).

### Example 1. Push on call

```yaml
automation:
  - alias: "Doorbell: call notification"
    mode: parallel
    triggers:
      - trigger: state
        entity_id: event.YOUR_INTERCOM_doorbell_call
        not_from: [unavailable, unknown]
    conditions:
      - >-
          {{ trigger.from_state is not none and trigger.to_state is not none
             and trigger.to_state.attributes.event_type | default('') == 'ring' }}
    actions:
      - action: notify.mobile_app_YOUR_PHONE
        data:
          title: "🔔 Doorbell call"
          message: >-
            {{ trigger.to_state.attributes.gate_name }}
            {%- if trigger.to_state.attributes.apartment | default(none) %} · apt. {{ trigger.to_state.attributes.apartment }}{% endif %}
```

### Example 2. Push with a camera snapshot and an "Open door" button

This example covers one door with a camera. Select the event, camera and lock for that door. Replace `lock.YOUR_INTERCOM` with the same lock ID in the button code, the event handler and the unlock action.

```yaml
automation:
  # 1) Notification with a camera preview and an action button
  - alias: "Doorbell: push with camera and open"
    mode: parallel
    triggers:
      - trigger: state
        entity_id: event.YOUR_INTERCOM_doorbell_call
        not_from: [unavailable, unknown]
    conditions:
      - >-
          {{ trigger.from_state is not none and trigger.to_state is not none
             and trigger.to_state.attributes.event_type | default('') == 'ring' }}
    actions:
      - action: notify.mobile_app_YOUR_PHONE
        data:
          title: "🔔 Doorbell call"
          message: "{{ trigger.to_state.attributes.gate_name }}"
          data:
            image: "/api/camera_proxy/camera.YOUR_INTERCOM"
            tag: "doorbell"
            actions:
              - action: "EG_OPEN_lock.YOUR_INTERCOM"
                title: "🔓 Open door"

  # 2) Button handler: unlock the intercom door
  - alias: "Doorbell: open door from push button"
    mode: parallel
    triggers:
      - trigger: event
        event_type: mobile_app_notification_action
        event_data:
          action: "EG_OPEN_lock.YOUR_INTERCOM"
    actions:
      - action: lock.unlock
        target:
          entity_id: lock.YOUR_INTERCOM
```

> **Push reaches only some phones?** Check the device names in Companion. Two phones of the same model register under the same default name, for example `A065`. Home Assistant addresses pushes by that name, so both share one `notify.mobile_app_a065` and only the phone that registered last gets the notification. A `mobile_app` device action does not help either: the second phone drops out of the target list entirely. Rename one of them in Companion: Settings → Companion app → Servers & devices → your server → Device name.

### Example 3. Yandex Station: announcement, ringtone and "Alice, open"

Alice announces which of your doors is ringing and plays a ringtone until the door is opened, the call is dropped or it ends. While the call is ringing and for two minutes after, "Алиса, открой" ("Alice, open") opens exactly the door that rang. If the call was answered in the operator's app, Home Assistant cannot see when the conversation ended: the two minutes count from the answer.

The Russian phrase "Алиса, сброс" ends the call in Home Assistant and on the intercom panel. If the integration cannot establish a SIP connection, the panel may keep ringing until it times out. Use your phone or the [call screen card](#call-screen-card) to speak to the visitor. The speaker microphone is unavailable.

Requirements:

1. The [Yandex.Station](https://github.com/AlexxIT/YandexStation) integration (from the Marketplace) with the speakers in local mode, so they can play a file from Home Assistant.
2. A ringtone: any mp3 about a minute long; the call ends earlier on its own. Upload it as `doorbell_ring.mp3`: Media → My media → Manage → Add media. The speaker gets it through Home Assistant, so there is no address to fill in.
3. Two scenarios in the "Дом с Алисой" app. For each one: Scenarios → +, "If" — "Phrase", "Then" — your speaker → "Run command" with the text `ничего не делай` ("do nothing"). The command then reaches Home Assistant silently as a `yandex_scenario` event. The answer to "Alice, open" comes from the speaker chosen in "Then". The scenario name must match the name in the automation:
   - «Домофон открыть» — phrases «открой», «открой дверь», «открывай»;
   - «Домофон отбой» — use the phrase «сброс». Alice may treat «отбой» as a system command.

To test the voice scenarios without opening the door, listen for `yandex_scenario` in Developer Tools → Events before enabling the automations. Say both phrases and check that `scenario_name` matches the names above.

Several doors: list the doorbell events of all of them in the trigger of the first automation, one per line. Nothing else needs to be filled in: on a new call, the automation clears the previous door immediately and remembers the new door's lock only after all listed speakers report that speech has started. If any listed speaker is unavailable, was busy before the announcement, or the speakers do not all report speech within three seconds, voice opening stays disabled for that call. You can still open the door in Home Assistant. The automations ask the integration whether a call is on, so "Alice, open" works for the announced door even if the integration was reloaded after the call.

Several speakers: list them the same way, one per line in place of `media_player.YOUR_STATION`. All available speakers announce the call and play the ringtone, and "Алиса, открой" and "Алиса, сброс" stop it everywhere.

Before the announcement, the automation pauses music and raises the volume to 40% if needed. Each speaker returns to its previous volume after the call. Only speakers that were playing music resume playback. The song may restart from the beginning. Enable the call state sensor on each door device for announcements.

The `script.doorbell_open_and_confirm` script opens the door and asks Alice to say “Открываю” (“Opening”). After the ringtone stops, the automation waits up to 10 seconds for Alice to finish speaking and the available speakers to report `IDLE`. If the wait times out, the automation restores the volume and skips music playback.

```yaml
timer:
  # Two minutes after the call ends. The timer is not restored after a Home
  # Assistant restart: without a call the door does not open by voice
  doorbell_voice_open:
    duration: "00:02:00"

input_text:
  # The lock of the door that rang last and was announced on a speaker:
  # "Alice, open" unlocks it. The field alone does not open the door: a call
  # must be on or the timer above must be running
  doorbell_last_lock:
    name: "Doorbell: lock of the ringing door"
    # An ID can be longer than 100 characters, the field's default limit;
    # the field would reject it and keep the previous door's lock
    max: 255
    initial: ""

script:
  # Keep the music paused while the door opens and Alice starts speaking.
  doorbell_open_and_confirm:
    alias: "Doorbell: open and confirm"
    sequence:
      - variables:
          # The lock of the door that rang last and has already been announced.
          # The time of doorbell events or of call phase sensors cannot tell the
          # door: a late end of an earlier call of another door and a reload of
          # the integration move it
          door_lock: "{{ states('input_text.doorbell_last_lock') }}"
          # Is a call on: the call phase of any of the integration's doors
          calling: >-
            {{ integration_entities('elektronny_gorod') | select('match', 'sensor\.')
               | expand | selectattr('state', 'in', ['ringing', 'connecting', 'active'])
               | list | count > 0 }}
      # Open only a lock of this integration: the field can be edited by hand too
      - if: >-
          {{ door_lock in integration_entities('elektronny_gorod')
             and door_lock.startswith('lock.')
             and ((calling and device_entities(device_id(door_lock))
                   | expand | selectattr('state', 'in', ['ringing', 'connecting', 'active'])
                   | list | count > 0)
                  or (not calling and is_state('timer.doorbell_voice_open', 'active'))) }}
        then:
          - action: lock.unlock
            target:
              entity_id: "{{ door_lock }}"
          - action: media_player.play_media
            target:
              entity_id: "{{ speaker }}"
            data:
              media_content_type: text
              media_content_id: "Открываю"
          - alias: "Wait for Alice to start speaking"
            wait_template: "{{ state_attr(speaker, 'alice_state') in ['NONE', 'SPEAKING'] }}"
            timeout: 3
        else:
          - condition: template
            value_template: "{{ not calling }}"
          - action: media_player.play_media
            target:
              entity_id: "{{ speaker }}"
            data:
              media_content_type: text
              media_content_id: "Сейчас никто не звонит в домофон"

automation:
  # 1) A call from any of your doors: announcement and ringtone until the
  # call is over. The list of doorbell events below is the only place where
  # the doors are listed: the automations find everything else themselves
  - alias: "Doorbell: clear the previous door on a new call"
    mode: restart
    triggers: &doorbell_triggers
      - trigger: state
        # doorbell events of all your doors, one per door
        entity_id:
          - event.YOUR_INTERCOM_doorbell_call
        # a state restored after a reload is not a new call
        not_from:
          - unavailable
          - unknown
    conditions: &doorbell_conditions
      # Keep the current door selected during a conversation.
      - >-
          {{ integration_entities('elektronny_gorod') | select('match', 'sensor\.')
             | expand | selectattr('state', 'in', ['connecting', 'active']) | list | count == 0 }}
      - "{{ trigger.from_state is not none and trigger.to_state is not none and trigger.to_state.attributes.event_type | default('') == 'ring' }}"
      - >-
          {% set deadline = as_timestamp(trigger.to_state.attributes.call_invalidated | default(none), none) %}
          {{ deadline is none or deadline > as_timestamp(now()) }}
    actions:
      # Until the new call is announced on a speaker, neither it nor the previous door can be opened
      - action: input_text.set_value
        target:
          entity_id: input_text.doorbell_last_lock
        data:
          value: ""
      - action: timer.cancel
        target:
          entity_id: timer.doorbell_voice_open

  # Announcements run in queue order; the lock is stored only after all listed speakers
  # report that speech has started.
  - alias: "Doorbell: Alice announces the call"
    mode: queued
    triggers: *doorbell_triggers
    conditions: *doorbell_conditions
    actions:
      # The lock of the ringing door is on the same device as its doorbell event
      - variables:
          door_lock: >-
            {{ device_entities(device_id(trigger.entity_id))
               | select('match', 'lock\.') | first | default('') }}
          call_sensors: >-
            {{ device_entities(device_id(trigger.entity_id)) | select('match', 'sensor\.') | list }}
      # Yield if a newer call is already queued or the door has no lock
      - condition: template
        value_template: >-
          {{ door_lock.startswith('lock.')
             and state_attr(this.entity_id, 'current') | int(1) == 1 }}
      - alias: "Check that the call is still ringing"
        wait_template: &still_ringing >-
          {% set deadline = as_timestamp(trigger.to_state.attributes.call_invalidated | default(none), none) %}
          {{ not is_state(door_lock, 'unlocked')
             and states(trigger.entity_id) == trigger.to_state.state
             and state_attr(trigger.entity_id, 'event_type') == 'ring'
             and call_sensors | select('is_state', 'ringing') | list | count > 0
             and (deadline is none or deadline > as_timestamp(now())) }}
        timeout: 2
        continue_on_timeout: false
      - variables:
          stations: &doorbell_stations
            - media_player.YOUR_STATION
          available_stations: >-
            {{ stations | reject('is_state', 'unavailable') | reject('is_state', 'unknown') | list }}
          playing: "{{ available_stations | select('is_state', 'playing') | list }}"
          quiet: >-
            {{ expand(available_stations) | selectattr('attributes.volume_level', 'number')
               | selectattr('attributes.volume_level', 'lt', 0.4) | map(attribute='entity_id') | list }}
          volumes: "{{ dict(zip(quiet, quiet | map('state_attr', 'volume_level'))) }}"
      - condition: template
        value_template: "{{ available_stations | count > 0 }}"
      - if: "{{ playing | count > 0 }}"
        then:
          - action: media_player.media_pause
            continue_on_error: true
            target: {entity_id: "{{ playing }}"}
          - alias: "Wait for playback to pause before raising the volume"
            wait_template: "{{ playing | reject('is_state', 'paused') | list | count == 0 }}"
            timeout: 3
      # Keep the original volume on speakers that did not confirm the pause.
      - variables:
          unpaused: "{{ playing | reject('is_state', 'paused') | list }}"
          raised: "{{ quiet | reject('in', unpaused) | list }}"
      - if: "{{ raised | count > 0 }}"
        then:
          - action: media_player.volume_set
            continue_on_error: true
            target: {entity_id: "{{ raised }}"}
            data: {volume_level: 0.4}
      - variables:
          notified: []
          ready_for_voice: true
      - if:
          - *still_ringing
          - "{{ state_attr(this.entity_id, 'current') == 1 }}"
        then:
          - repeat:
              for_each: "{{ available_stations }}"
              sequence:
                - sequence:
                    - variables:
                        ready_for_voice: "{{ ready_for_voice and is_state_attr(repeat.item, 'alice_state', 'IDLE') }}"
                    - action: media_player.play_media
                      target:
                        entity_id: "{{ repeat.item }}"
                      data:
                        media_content_type: text
                        media_content_id: "Звонок в домофон. {{ trigger.to_state.attributes.gate_name }}"
                    - variables:
                        notified: "{{ notified + [repeat.item] }}"
                  continue_on_error: true
      - if: "{{ notified | count > 0 }}"
        then:
          - alias: "Wait for speech to start on the speakers"
            wait_template: >-
              {{ notified | map('state_attr', 'alice_state')
                 | reject('in', ['NONE', 'SPEAKING']) | list | count == 0
                 or state_attr(this.entity_id, 'current') > 1 }}
            timeout: 3
          - if:
              - "{{ wait.completed and ready_for_voice and notified | count == stations | count and state_attr(this.entity_id, 'current') == 1 }}"
              - *still_ringing
            then:
              - action: input_text.set_value
                target:
                  entity_id: input_text.doorbell_last_lock
                data:
                  value: "{{ door_lock }}"
          - alias: "Allow time for the announcement while the call is ringing"
            wait_template: &ring_finished >-
              {{ is_state(door_lock, 'unlocked')
                 or states(trigger.entity_id) != trigger.to_state.state
                 or state_attr(trigger.entity_id, 'event_type') != 'ring'
                 or call_sensors | select('is_state', 'ringing') | list | count == 0
                 or state_attr(this.entity_id, 'current') | int(1) > 1 }}
            timeout: 3
          - if: "{{ not wait.completed }}"
            then:
              - action: media_player.play_media
                continue_on_error: true
                target:
                  entity_id: "{{ stations }}"
                data:
                  media_content_type: music
                  media_content_id: "media-source://media_source/local/doorbell_ring.mp3"
              - alias: "Wait for the door to open or the call to be answered or ended"
                wait_template: *ring_finished
                timeout: 75
              - action: media_player.media_stop
                continue_on_error: true
                target:
                  entity_id: "{{ stations }}"
              - alias: "Wait for the ringtone to stop"
                wait_template: "{{ stations | select('is_state', 'playing') | list | count == 0 }}"
                timeout: 3
      - alias: "Wait for Alice to finish speaking"
        wait_template: >-
          {{ is_state('script.doorbell_open_and_confirm', 'off')
             and stations | reject('is_state', 'unavailable') | reject('is_state', 'unknown')
                 | reject('is_state_attr', 'alice_state', 'IDLE') | list | count == 0
             and stations | select('is_state', 'playing') | list | count == 0 }}
        timeout: 10
      - repeat:
          for_each: "{{ raised }}"
          sequence:
            - action: media_player.volume_set
              continue_on_error: true
              target: {entity_id: "{{ repeat.item }}"}
              data: {volume_level: "{{ volumes[repeat.item] }}"}
      # If the wait timed out, skip play. The volume is already restored.
      - condition: template
        value_template: "{{ wait.completed }}"
      # The standard Play button can restart the ringtone MP3.
      - repeat:
          for_each: "{{ playing }}"
          sequence:
            - action: yandex_station.send_command
              continue_on_error: true
              target: {entity_id: "{{ repeat.item }}"}
              data: {command: play}

  # 2) "Alice, open": opens the door that rang last, while the call is on and
  # for two minutes after it ends.
  # Home Assistant sees an answer in the operator's app as the end of the call:
  # then the two minutes count from the answer
  - alias: "Doorbell: Alice, open"
    triggers:
      - trigger: event
        event_type: yandex_scenario
        event_data:
          scenario_name: Домофон открыть
    variables:
      stations: *doorbell_stations
    conditions:
      - "{{ trigger.event.data.entity_id | default('') in stations }}"
    actions:
      - action: script.doorbell_open_and_confirm
        data:
          speaker: "{{ trigger.event.data.entity_id }}"

  # 3) "Алиса, сброс": stop the ringtone and drop the call in Home Assistant
  - alias: "Doorbell: Алиса, сброс"
    triggers:
      - trigger: event
        event_type: yandex_scenario
        event_data:
          scenario_name: Домофон отбой
    actions:
      - action: elektronny_gorod.hangup
        continue_on_error: true

  # 4) The call is over: two more minutes for "Alice, open". No list of
  # doors here: fires when none of the integration's doors is in the ringing,
  # connecting or active call phase any more
  - alias: "Doorbell: call ended"
    triggers:
      - trigger: template
        value_template: >-
          {{ integration_entities('elektronny_gorod') | select('match', 'sensor\.')
             | expand | selectattr('state', 'in', ['ringing', 'connecting', 'active'])
             | list | count == 0 }}
    actions:
      - action: timer.start
        target:
          entity_id: timer.doorbell_voice_open
```

The operator sends the full address in `gate_name`: Alice cannot read it within three seconds, and the ringtone cuts the announcement off, so increase `timeout: 3` under `wait_template: &ring_finished`. The speaker hears "Алиса, …" over the ringtone. A scenario with the phrase «открой» catches only that exact phrase, so "Алиса, открой YouTube" works as before.

> Anyone the speaker can hear can open the door by voice, a TV included, and so can any family member through the "Дом с Алисой" app, even away from home. That is why the window is limited to two minutes after a call; make it shorter if that is too long.

### Automation example: balance

Fill in your balance sensor ID and your phone’s notification action. You’ll receive a notification when the balance drops below 100 rubles.

```yaml
automation:
  - alias: "Low balance notification"
    triggers:
      - trigger: numeric_state
        entity_id: sensor.YOUR_PLACE_account_balance
        below: 100
    conditions:
      - "{{ trigger.from_state is not none and is_number(trigger.from_state.state) }}"
    actions:
      - action: notify.mobile_app_YOUR_PHONE
        data:
          message: "Your account balance in Elektronny Gorod is below 100 rubles."
```

## Call screen card

Ready-to-use Lovelace card `custom:eg-intercom-call-card` — the whole call on one screen: guest video, "Open door" with a protected gesture, accept/hang up, microphone. Driven by `sensor.<intercom>_call_state`, styled with Home Assistant theme tokens (dark/light), responsive from phone to wall panel.

<table>
  <tr>
    <td align="center" width="33%"><img src="../features/intercom-two-way-audio/screenshots/en/incoming.png" alt="Incoming call" width="100%"/></td>
    <td align="center" width="33%"><img src="../features/intercom-two-way-audio/screenshots/en/active.png" alt="In call" width="100%"/></td>
    <td align="center" width="33%"><img src="../features/intercom-two-way-audio/screenshots/en/light-theme.png" alt="Light theme" width="100%"/></td>
  </tr>
  <tr>
    <td align="center"><b>Incoming call</b><br/><sub>video before answering, answer window, slide-to-open</sub></td>
    <td align="center"><b>In call</b><br/><sub>LIVE, timer, mic / sound / hang up</sub></td>
    <td align="center"><b>Light theme</b><br/><sub>out of the box, HA tokens</sub></td>
  </tr>
</table>

<table>
  <tr>
    <td align="center" width="33%"><img src="../features/intercom-two-way-audio/screenshots/en/mic-permission.png" alt="No microphone access" width="100%"/></td>
    <td align="center" width="33%"><img src="../features/intercom-two-way-audio/screenshots/en/connection-lost.png" alt="Connection lost" width="100%"/></td>
    <td align="center" width="33%"><img src="../features/intercom-two-way-audio/screenshots/en/idle.png" alt="No active call" width="100%"/></td>
  </tr>
  <tr>
    <td align="center"><b>No microphone access</b><br/><sub>banner + “Allow”</sub></td>
    <td align="center"><b>Connection lost</b><br/><sub>placeholder + “Retry”</sub></td>
    <td align="center"><b>No active call</b><br/><sub>placeholder + access points</sub></td>
  </tr>
</table>

<table>
  <tr>
    <td align="center"><img src="../features/intercom-two-way-audio/screenshots/en/wall-panel.png" alt="Wall panel / desktop" width="760"/><br/><b>Wall panel / desktop</b> — two columns: video hero + controls (slider centered, buttons pinned to the bottom)</td>
  </tr>
  <tr>
    <td align="center"><img src="../features/intercom-two-way-audio/screenshots/en/compact.png" alt="Compact card" width="440"/><br/><b>Compact card</b> (<code>layout: compact</code>) — single row: mini-preview + status + quick buttons</td>
  </tr>
</table>

Installation and HTTPS/go2rtc requirements: [`call-card-install.md`](../features/intercom-two-way-audio/call-card-install.md). Step-by-step call screen setup (blueprints, helpers, dashboard, mic): [`call-screen-setup.md`](../features/intercom-two-way-audio/call-screen-setup.md) (in Russian).

## Event history

Browse answered and missed calls plus access-key door openings (`key_activated`) in a dedicated Home Assistant card and use them in automations.

<p align="center">
  <img src="../features/mobile-app-parity/screenshots/en/history.png" alt="Answered and missed intercom call history card" width="860"/>
</p>

The history card is included in the same JavaScript bundle as the call screen. Add the resource once:

```text
/elektronny_gorod_static/eg-intercom-call-card.js
```

Then select the generated place-history entity:

```yaml
type: custom:eg-event-history-card
entity: event.account_123456_place_7890_event_history
title: Events
```

Use `entities:` to merge multiple places or configured accounts into one timeline. Device filters remain account-aware. On accounts and plans where the operator sends key-opening events (primarily Dom.ru with key notifications enabled), `key_activated` events arrive in real time over FCM and reconcile on the 5-minute history poll without duplicates; when a key has a name in the operator app, it is exposed in `key_name` and shown in the card as "Opened with key: <Name>". Raw operator text (`message`), physical key codes (`accessKeyCode`), and personal data never enter Home Assistant states, attributes, logs, or diagnostics.

Configuration and limitations: [`history-card.md`](../features/mobile-app-parity/history-card.md).

## Camera archive in the media browser

Motion-event recordings live under **Media → Дом.ру и Электронный город**. The tree mirrors the mobile app: account → address → camera → day → events. Every event is labelled with its time and recording length; entries that cannot be played are marked and stay closed.

Depth follows the operator's retention: **14 days** for intercoms and **7 days** for other cameras. A request outside that window produces a clear message rather than a generic camera error.

A clip opens on click and supports seeking. The operator renders the mp4 on demand, so the first click on a fresh event takes a few seconds — the integration waits for it instead of failing.

**What to know about access.** The link the browser receives points at Home Assistant itself, is valid for a limited time and **opens without signing in again**. This is the same approach Home Assistant uses for its built-in camera and TTS proxies: a `<video>` tag cannot attach a session, so access is proven by the signature in the link. The practical consequence: do not forward such a link to anyone else. The operator's own signed URL never leaves the server and is never logged.

Cameras hidden via the "Visible on dashboard" toggle are excluded from the archive entirely.

Recordings of neighbouring-entrance cameras are listed only when the operator allows downloading video from that camera.

**Current slice limitations:** motion-event clips only (no continuous timeline scrubbing), event thumbnails are not exposed, and personal cameras are not supported.

## Home invitation

This is how you invite a family member or a guest: whoever accepts the link becomes a user of the chosen address in the operator's app, with everything that follows from it there. In the app this is People → selected address → Add guest; an address can be used by the contract owner and up to four invited people.

> **This is not temporary access.** Time-limited access to selected doors is a separate set of actions, [below](#temporary-access-by-link).

The `elektronny_gorod.create_home_invite` action returns the link and a ready-made share message:

```yaml
action: elektronny_gorod.create_home_invite
data:
  device_id: <place device>
response_variable: invite
```

`{{ invite.link }}` and `{{ invite.message }}` can then go to a messenger, a notification or a QR code.

**What to know about access.**

- The link is good for 30 minutes, and anyone who sees it can walk in. Send it to one person.
- Only a Home Assistant **administrator** can issue it. Automations deliberately cannot call the action — otherwise any household member could mint an invitation. A script run by an administrator does work.
- The integration neither stores nor logs the link. It does land in the script trace if you capture the response in `response_variable`, and in `home-assistant.log` if debug logging is on.
- The integration cannot revoke an invitation once issued.

## Temporary access by link

Unlike a home invitation (permanent membership), this is **one-off access** to selected doors with a lifetime: whoever accepts the link opens the chosen objects until it expires. Three actions:

- `elektronny_gorod.create_temporary_access` — pick an address, a lifetime (from the `1 / 4 / 12 / 24 h` dropdown or custom seconds) and, optionally, specific locks (`entity_id`); returns a link with text.
- `elektronny_gorod.list_temporary_access` — see issued links (id, status, expiry, objects) and the address objects with their ids. The link itself is not shown in the list.
- `elektronny_gorod.revoke_temporary_access` — revoke a link by id; the integration confirms access is closed.

```yaml
action: elektronny_gorod.create_temporary_access
data:
  device_id: <place device>
  ttl: "3600"                 # 3600 / 14400 / 43200 / 86400 (1/4/12/24 h)
  # entity_id:                # optional; without it — every available object of the address
  #   - lock.YOUR_INTERCOM
response_variable: pass
```

For YAML backwards compatibility, numeric `access_control_ids: [11, 22]` is also accepted (cannot be combined with `entity_id`).

Then `{{ pass.message }}` can be forwarded to the guest and `{{ pass.expires_at }}` shows the expiry.

**What to know.**

- The lifetime is set by the operator: only values from `time-to-life` are allowed (typically 1, 4, 12 and 24 hours). A different lifetime is rejected with the allowed values.
- All three actions are **administrator-only**: they open physical doors. Not callable from automations; a script run by an administrator works.
- The integration neither stores nor logs the link, and it is not in entity state or the list either. It does land in the script trace if you capture the response in `response_variable`, and in `home-assistant.log` if debug logging is on.
- **The operator provisions the "Temporary access" service on the address.** Until then, create returns a clear "service not connected" refusal. Reads and revoke are confirmed by a live request; create itself is taken from the app code and will be confirmed by the first user who has the service.

## Emergency intercom code

Each intercom device exposes an **Emergency code** sensor (`sensor.<intercom>_emergency_code`, backed by `RestoreSensor`) with attributes `panel_type` (panel type, e.g. `BEWARD`, or `null`; also shown as Hardware / `hw_version` on the intercom device card), `code_updated_at` (when the operator last rotated it, or `null`), and `fetched_at` (last check timestamp). In addition, the `elektronny_gorod.get_temporal_code` action (`SupportsResponse.ONLY`) queries the operator on demand:

```yaml
action: elektronny_gorod.get_temporal_code
data:
  entity_id: lock.YOUR_INTERCOM
response_variable: door_code
```

The action response contains `code` (the keypad digits), `type` (`string | null`), and `update_date` (`string | null`), and immediately updates the matching intercom's `Emergency code` sensor cache without making a second request. Useful as a fallback in automations — for example, sending the code in a notification when remote `lock.unlock` fails.

**What to know.**

- **No 5-minute background polling.** The sensor restores its cached value across Home Assistant restarts via `RestoreSensor` and makes zero network requests on startup while the cache is fresh (under 7 days). On first setup or once 7 days elapse, a single staggered request runs per intercom; doors without a code (such as barriers) are negatively cached as `unknown` for 7 days. Transient network failures preserve any previously cached code and retry after 1 hour. You can force an immediate refresh at any time via `homeassistant.update_entity` or `elektronny_gorod.get_temporal_code`.
- **Long-lived, not single-use.** Despite the operator endpoint name (`temporal-codes`), the code remains valid for months and physically unlocks the building entrance. Do not share it with strangers or display it on public dashboards.
- **Permissions.** Because all household members see the emergency code in the operator app, `get_temporal_code` is not administrator-only: it is available to household users who have `POLICY_CONTROL` on the selected lock (granted by default to standard HA users) and to automations. Users without lock control permission (e.g. `read-only`) are rejected with `Unauthorized`.
- **Privacy.** The integration never writes the code into its logs or diagnostics export (`diagnostics.py`). The sensor state itself is stored in Home Assistant (`RestoreSensor` / Recorder); capturing the action response in `response_variable` stores it in HA traces, and enabling `websocket_api: debug` logging records Developer Tools responses in `home-assistant.log`.

## Known limitations

- **Unofficial mobile app API:** the integration relies on the reverse-engineered `myhome.proptech.ru` API used by the Umnyy Dom.ru and My Home apps and is not affiliated with Dom.ru (ER-Telecom) or Novotelecom. Upstream operator changes may temporarily affect individual features.
- **Archive & clip proxy memory estimate (~0.5 GiB RAM):** each buffer is capped individually, but limits add up under concurrent archive playback — up to 4 active HLS remux sessions × 64 MiB + 2 MiB pipe + 128 MiB clip cache + up to 2 × 32 MiB in-flight clip downloads (roughly ~0.5 GiB under these concurrency assumptions). This is an estimate rather than a strict upper bound, because slow clip responses can retain additional memory after cache eviction; keep this in mind on low-RAM hosts such as Raspberry Pi boards with 1–2 GiB RAM.
- **Archive scope and retention:** Media Browser provides motion-event clips only (**14 days** for intercoms, **7 days** for other cameras). Continuous timeline scrubbing, event thumbnails, and private personal indoor cameras are not supported.
- **Two-way audio & browser requirements:** browser microphone uplink requires opening Home Assistant over **HTTPS** (or `localhost`). Guest video+audio via `camera.intercom_call` requires **go2rtc** enabled in the integration options; without go2rtc, camera streams have no audio and `camera.intercom_call` is not created.
- **Home invites & temporary access:** `create_temporary_access` requires the operator's `TEMP_PASS` ("Temporary access") service provisioned on the address. All home-invite and temporary-access actions are intentionally restricted to Home Assistant administrators.
- **FCM push channel:** real-time doorbell notifications rely on private Google FCM client APIs (`firebase-messaging`); if FCM degrades and opens the circuit breaker, a persistent Repair issue is created while cameras, locks, balance, and history continue working. Transient disconnects or rejected push binding retry in the background without immediately raising a Repair issue.
- **go2rtc stream cleanup on removal:** removing an entry does not delete `eg_<camera_id>` entries from a user-managed `go2rtc.yaml`.

## Removal

1. Settings → Devices & Services → "Dom.ru and Elektronny Gorod".
2. On the entry, open the "⋮" menu → "Delete".

What happens on removal:

- entities, devices and their state history are removed along with the entry;
- the integration attempts to unbind the push token at the operator (best-effort when reachable), so intercom calls stop reaching this Home Assistant;
- streams named `eg_<camera id>` **stay in the go2rtc configuration** — the integration does not delete them. If go2rtc is used for this integration only, those entries can be removed from `go2rtc.yaml` by hand.

To remove the integration itself rather than one account: open "Дом.ру и Электронный город" (Dom.ru and Elektronny Gorod) in the Marketplace and remove it, or delete the `custom_components/elektronny_gorod` directory for a manual install. Restart Home Assistant afterwards.

## Release highlights

### What's new in 5.2.0

> ℹ️ Minor release on top of 5.1.0 (requires Home Assistant **2026.12.0+**). No breaking changes for 5.0.0/5.1.0 users and no re-authentication required. Full release notes are in [`docs/releases/5.2.0.md`](../releases/5.2.0.md) (in Russian).

- **Access-key door opening events (`key_activated`):** key openings arrive in real time over FCM (`placeEvent`) and reconcile on the 5-minute history poll without duplicates, resolve key names from the operator app (`key_name`), and render in `custom:eg-event-history-card` ("Opened with key: <Name>"). Available on accounts/plans where the operator sends key events; physical key codes (`accessKeyCode`) and raw `message` never enter HA states, attributes, Recorder, `Store`, WS, logs, or diagnostics.
- **Shared intercom calls on guest accounts & per-entry isolation (thanks to [@wzrayyy](https://github.com/wzrayyy)):** shared-intercom pushes carrying a different `PlaceId` (e.g. on Dom.ru guest accounts) now resolve to your account's place when `AccessControlId` maps uniquely, restoring doorbell events and `/sipdevices` SIP calls; doorbell signals are also isolated per config entry (`doorbell_signal(entry_id)`) so multi-account setups do not cross-talk.

### What's new in 5.1.0

> ℹ️ Minor release on top of 5.0.0 (requires Home Assistant **2026.12.0+**). No breaking changes for 5.0.0 users and no re-authentication required. Full release notes are in [`docs/releases/5.1.0.md`](../releases/5.1.0.md) (in Russian).

- **Dom.ru as "Umnyy Dom.ru" & home invitations:** Dom.ru contracts now present themselves as the Umnyy Dom.ru app (with a one-time automatic FCM re-subscription), and [home invitations](#home-invitation) (`create_home_invite`) work for both operators as well as token-based entries.
- **Emergency intercom code:** cached `sensor.<intercom>_emergency_code` sensor with a 7-day refresh cadence and panel model in Hardware info, plus the on-demand [`get_temporal_code`](#emergency-intercom-code) action.
- **Native UI reconfigure:** the "Reconfigure" entry flow updates credentials (SMS, password, or token) in place without deleting the entry or losing `entity_id`s.
- **Easier temporary access:** native integration lock dropdown selector (address ownership is validated on submit) and `1 h / 4 h / 12 h / 24 h` lifetime presets in `create_temporary_access`.
- **Reliable two-way talk & call card:** guest audio streams independently of video over the HA connection, Android gains `guest_audio_route`, browser microphone survives reconnects and multi-account setups, the audio bridge picks a dynamic OS port, `answer`/`hangup` errors surface clearly, `eg-card diag` logging is built in, and the call camera name is localized.
- **Clean Health check in HA 2026.12 & stability:** no false warnings for the call camera or "Days to block", app profile updated to **9.13.0**, automatic retries on transient GET failures (502/503/504), and translated archive/coordinator error messages.

### What's new in 5.0.0

> ⚠️ **Major release.** It requires Home Assistant **2026.12.0** or newer, and some automations need a fix: the `answer` and `hangup` actions, `lock.unlock` and `lock.lock`, do-not-disturb switches, lock and balance attributes. The full list is in [`docs/releases/5.0.0.md`](../releases/5.0.0.md) (in Russian).

- **New name:** the integration is now called "Dom.ru and Elektronny Gorod". Devices, entities, automations and the `elektronny_gorod.*` actions stay the same.
- **Access for family and guests:** a [home invitation](#home-invitation) and a [temporary link](#temporary-access-by-link) to selected doors for 1–24 hours, right from Home Assistant.
- **Neighbouring entrance cameras:** the same ones as in the app's "Neighbouring entrances" section, as separate devices under the address.
- **The call stops on the panel:** opening the door or "Decline" stops the call on the panel itself, not only in Home Assistant — both before answering and during a conversation.
- **Cameras without waiting:** the last frame shows immediately, the integration loads noticeably faster, and new cameras appear without a reload.
- **Honest errors:** the lock, answering a call and do-not-disturb report failures, and a token revoked by the operator leads to a re-authentication prompt instead of removing the integration.
- **SMS sign-in like the app:** the form names the reason for a refusal — wrong code, rate limit, maintenance, operator refusal, no connection.

To upgrade: first update Home Assistant to 2026.12.0 or newer, then the integration through the Marketplace, and restart. Re-authentication is not required. All changes, breaking changes and what was verified are in [`docs/releases/5.0.0.md`](../releases/5.0.0.md).

### What was in 4.1.0

- **Camera archive in the media browser:** a new "Elektronny Gorod" source under Media — account → address → camera → day → motion events.
- **Playback right in the browser:** a clip opens on click, and seeking works.
- **Depth follows the operator's retention:** 14 days for intercoms, 7 days for other cameras. A request outside that window gives a clear message instead of a generic camera failure.
- **Hidden cameras stay hidden:** cameras switched off via "Visible on dashboard" never appear in the archive, neither in the tree nor on playback.
- **The operator's signed link never leaves the server:** Home Assistant fetches the file itself and serves it over its own short-lived link, so the signed URL reaches neither the browser nor the log.

Details and slice limitations are in [`docs/releases/4.1.0.md`](../releases/4.1.0.md); the 4.0.1 fixes are in [`docs/releases/4.0.1.md`](../releases/4.0.1.md).

### Highlights of the 4.0 line

- **Calls without polling:** incoming calls arrive through FCM and are immediately available to Home Assistant automations.
- **Answer and talk:** SIP answer/hangup, guest video and audio, browser microphone uplink, and `elektronny_gorod.answer` / `hangup` services.
- **Ready-to-use call screen:** `custom:eg-intercom-call-card` combines video, answer controls, microphone, sound and protected door opening across phones, desktops and wall panels.
- **Event history:** `custom:eg-event-history-card` displays answered and missed calls, groups them by date/device and merges multiple places or accounts.
- **Automation events:** new answered/missed calls are exposed as HA `event` entities. Camera-motion history is a separate disabled-by-default entity; enabling it starts polling for that camera.
- **Stable external RTSP:** enabled cameras can be published through go2rtc for an NVR, media player or another local system. Publishing is off by default; hidden cameras require a separate option.
- **No reconfiguration:** existing Home Assistant entries do not need to be recreated.
- **Reliability:** FCM reconnect/watchdog, caller replacement, concurrent call-video access and SIP/go2rtc lifecycle handling were hardened.

The full overview of features introduced in 4.0.0, their limitations, and initial setup is available in [`docs/releases/4.0.0.md`](../releases/4.0.0.md).

---

[← Back to README](../../README.en_EN.md) · [Support on Boosty](https://boosty.to/gentslava) · [YooMoney](https://yoomoney.ru/to/410011558436973)
