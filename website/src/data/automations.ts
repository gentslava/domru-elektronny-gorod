// Библиотека автоматизаций. Только реальные сущности и сервисы проекта:
// плейсхолдеры YOUR_INTERCOM / YOUR_PHONE — в стиле README.
// Категории: "ring" — сценарии на событии звонка, "standalone" — самостоятельные.
// Каждая запись проверяется тестом (test/automations.test.ts).

export type Difficulty = "easy" | "medium";
export type RecipeCategory = "ring" | "standalone";

export interface AutomationRecipe {
  id: string;
  category: RecipeCategory;
  /** dashboard — рецепт вкладки Lovelace, а не автоматизации. */
  kind?: "automation" | "dashboard";
  /** Короткое название сценария. */
  tab?: string;
  title: string;
  /**
   * Заголовок отдельной страницы сценария (H1 и начало title) — так, как
   * сценарий ищут: «домофон», «звонок», устройство. Уникален.
   */
  seo: string;
  /** Человеческое объяснение — зачем это в жизни. */
  story: string;
  /** Цепочка «триггер → действия» для визуальной подачи. */
  chain: string[];
  difficulty: Difficulty;
  entities: string[];
  /** Дополнительные компоненты, без которых сценарий не заработает. */
  requires: string[];
  yaml: string;
}

export const AUTOMATIONS: AutomationRecipe[] = [
  /* ---------- Сценарии на событии звонка (event: ring / ended) ---------- */
  {
    id: "push-with-camera",
    category: "ring",
    tab: "Пуш с кадром и кнопкой",
    title: "Уведомление с кадром и кнопкой «Открыть»",
    seo: "Пуш о звонке в домофон с кадром и кнопкой «Открыть»",
    story:
      "В уведомлении видно, кто пришёл и к какой двери. Нажмите «Открыть дверь» — откроется именно она, заходить в приложение не нужно.",
    chain: ["event: ring любой двери", "кадр её камеры", "push с кнопкой", "lock.unlock её замка"],
    difficulty: "medium",
    entities: ["event.YOUR_INTERCOM_doorbell_call", "notify.mobile_app_YOUR_PHONE"],
    requires: ["Приложение Home Assistant Companion"],
    yaml: `automation:
  - alias: "Домофон: пуш с камерой и открытием"
    mode: parallel
    triggers:
      - trigger: state
        # события звонка всех ваших дверей, по одному на дверь
        entity_id:
          - event.YOUR_INTERCOM_doorbell_call
        not_from: [unavailable, unknown]
    conditions:
      - "{{ trigger.from_state is not none and trigger.to_state is not none and trigger.to_state.attributes.event_type | default('') == 'ring' }}"
    actions:
      # Камера и замок звонившей двери лежат на одном устройстве с её
      # событием звонка: берём их оттуда, а не вписываем
      - variables:
          door_camera: >-
            {{ device_entities(device_id(trigger.entity_id))
               | select('match', 'camera\\.') | first | default('') }}
          door_lock: >-
            {{ device_entities(device_id(trigger.entity_id))
               | select('match', 'lock\\.') | first }}
      - action: notify.mobile_app_YOUR_PHONE
        data:
          title: "🔔 Звонок в домофон"
          message: "{{ trigger.to_state.attributes.gate_name }}"
          data:
            image: "{{ '/api/camera_proxy/' ~ door_camera if door_camera else '' }}"
            tag: "doorbell"
            actions:
              # в имени кнопки — замок этой двери
              - action: "OPEN_DOOR_{{ door_lock }}"
                title: "🔓 Открыть дверь"

  - alias: "Домофон: открыть дверь по кнопке пуша"
    mode: parallel
    triggers:
      - trigger: event
        event_type: mobile_app_notification_action
    conditions:
      # нажата «Открыть дверь», и в ней замок этой интеграции
      - >-
          {{ trigger.event.data.action is defined and trigger.event.data.action is string
             and trigger.event.data.action.startswith('OPEN_DOOR_lock.') }}
      - "{{ trigger.event.data.action[10:] in integration_entities('elektronny_gorod') }}"
    actions:
      - action: lock.unlock
        target:
          entity_id: "{{ trigger.event.data.action[10:] }}"`,
  },
  {
    id: "push-on-ring",
    category: "ring",
    tab: "Просто пуш",
    title: "Простое уведомление",
    seo: "Уведомление о звонке в домофон на телефон",
    story:
      "Когда кто-то звонит, на телефон приходит название подъезда и номер квартиры. Работает и вне дома.",
    chain: ["event: ring", "notify → телефон"],
    difficulty: "easy",
    entities: ["event.YOUR_INTERCOM_doorbell_call", "notify.mobile_app_YOUR_PHONE"],
    requires: ["Приложение Home Assistant Companion"],
    yaml: `automation:
  - alias: "Домофон: уведомление о звонке"
    mode: parallel
    triggers:
      - trigger: state
        # события звонка всех ваших дверей, по одному на дверь
        entity_id:
          - event.YOUR_INTERCOM_doorbell_call
        not_from: [unavailable, unknown]
    conditions:
      - "{{ trigger.from_state is not none and trigger.to_state is not none and trigger.to_state.attributes.event_type | default('') == 'ring' }}"
    actions:
      - action: notify.mobile_app_YOUR_PHONE
        data:
          title: "🔔 Звонок в домофон"
          message: "{{ trigger.to_state.attributes.gate_name }}{% if trigger.to_state.attributes.apartment %} · кв. {{ trigger.to_state.attributes.apartment }}{% endif %}"`,
  },
  {
    id: "missed-call",
    category: "ring",
    tab: "Пропущенный вызов",
    title: "Уведомление о пропущенном звонке",
    seo: "Уведомление о пропущенном звонке в домофон",
    story:
      "Если никто не ответил, придёт отдельное уведомление. Так вы узнаете, что кто-то приходил.",
    chain: ["event: ended", "reason: timeout", "notify → телефон"],
    difficulty: "easy",
    entities: ["event.YOUR_INTERCOM_doorbell_call", "notify.mobile_app_YOUR_PHONE"],
    requires: ["Приложение Home Assistant Companion"],
    yaml: `automation:
  - alias: "Домофон: пропущенный звонок"
    mode: queued
    triggers:
      - trigger: state
        # события звонка всех ваших дверей, по одному на дверь
        entity_id:
          - event.YOUR_INTERCOM_doorbell_call
        not_from: [unavailable, unknown]
    conditions:
      - "{{ trigger.from_state is not none and trigger.to_state is not none and trigger.to_state.attributes.event_type | default('') == 'ended' }}"
      - "{{ trigger.to_state.attributes.reason | default('') == 'timeout' }}"
    actions:
      - action: notify.mobile_app_YOUR_PHONE
        data:
          title: "📵 Пропущенный звонок в домофон"
          message: "{{ trigger.to_state.attributes.gate_name }} — никто не ответил"`,
  },
  {
    id: "wait-courier",
    category: "ring",
    tab: "Жду курьера",
    title: "Режим «Жду курьера»: автооткрытие",
    seo: "Автооткрытие домофона в режиме «Жду курьера»",
    story:
      "Включите тумблер «Жду курьера» — при следующем звонке дверь откроется сама, а режим выключится. На телефон придёт уведомление со снимком. Если за час никто не позвонил, переключатель сбросится сам.",
    chain: ["тумблер «Жду курьера»", "event: ring любой двери", "lock.unlock её замка", "push + сброс режима"],
    difficulty: "medium",
    entities: ["event.YOUR_INTERCOM_doorbell_call", "notify.mobile_app_YOUR_PHONE"],
    requires: ["Приложение Home Assistant Companion"],
    yaml: `input_boolean:
  wait_courier:
    name: "Жду курьера"
    icon: mdi:package-variant-closed
    # при перезапуске HA режим сбрасывается, иначе часовой таймаут потерялся бы
    initial: false

automation:
  - alias: "Домофон: жду курьера (автооткрытие)"
    mode: queued
    max: 5
    triggers:
      - id: ring
        trigger: state
        # события звонка всех ваших дверей, по одному на дверь
        entity_id:
          - event.YOUR_INTERCOM_doorbell_call
        not_from: [unavailable, unknown]
      - id: timeout
        trigger: state
        entity_id: input_boolean.wait_courier
        to: "on"
        for: "01:00:00"
    conditions:
      - condition: state
        entity_id: input_boolean.wait_courier
        state: "on"
    actions:
      - choose:
          - conditions:
              - condition: trigger
                id: ring
              - condition: state
                entity_id: input_boolean.wait_courier
                state: "on"
              - "{{ trigger.from_state is not none and trigger.to_state is not none and trigger.to_state.attributes.event_type | default('') == 'ring' }}"
            sequence:
              # если автоматизации перезагружали и таймер потерялся, просроченный режим сбрасываем без открытия
              - if:
                  - "{{ (now() - states.input_boolean.wait_courier.last_changed).total_seconds() >= 3600 }}"
                then:
                  - action: input_boolean.turn_off
                    target:
                      entity_id: input_boolean.wait_courier
                  - stop: "Режим «Жду курьера» истёк"
              # замок и камера звонившей двери лежат на том же устройстве
              - variables:
                  door_lock: >-
                    {{ device_entities(device_id(trigger.entity_id))
                       | select('match', 'lock\\\\.') | first | default('') }}
                  door_camera: >-
                    {{ device_entities(device_id(trigger.entity_id))
                       | select('match', 'camera\\\\.') | first | default('') }}
              - condition: template
                value_template: "{{ door_lock | length > 0 }}"
              - action: lock.unlock
                continue_on_error: true
                target:
                  entity_id: "{{ door_lock }}"
              - if:
                  - "{{ is_state(door_lock, 'unlocked') }}"
                then:
                  - action: input_boolean.turn_off
                    target:
                      entity_id: input_boolean.wait_courier
                  - action: notify.mobile_app_YOUR_PHONE
                    data:
                      title: "📦 Курьер зашёл в подъезд"
                      message: "Дверь открыта автоматически: {{ trigger.to_state.attributes.gate_name | default('домофон') }}"
                      data:
                        image: "{{ '/api/camera_proxy/' ~ door_camera if door_camera else '' }}"
                        tag: "doorbell_courier"
                else:
                  - action: notify.mobile_app_YOUR_PHONE
                    data:
                      title: "⚠️ Не удалось открыть домофон"
                      message: "Проверьте и откройте вручную: {{ trigger.to_state.attributes.gate_name | default('домофон') }}"
                      data:
                        image: "{{ '/api/camera_proxy/' ~ door_camera if door_camera else '' }}"
                        tag: "doorbell_courier"
          - conditions:
              - condition: trigger
                id: timeout
            sequence:
              - action: input_boolean.turn_off
                target:
                  entity_id: input_boolean.wait_courier`,
  },
  {
    id: "hallway-light",
    category: "ring",
    tab: "Свет в прихожей",
    title: "Свет в прихожей вечером",
    seo: "Свет в прихожей при звонке в домофон",
    story:
      "Если гость звонит после заката, в прихожей включается свет. Выключатель искать не нужно.",
    chain: ["event: ring", "после заката", "light.turn_on"],
    difficulty: "easy",
    entities: ["event.YOUR_INTERCOM_doorbell_call", "light.YOUR_HALLWAY"],
    requires: [],
    yaml: `automation:
  - alias: "Домофон: свет в прихожей вечером"
    triggers:
      - trigger: state
        # события звонка всех ваших дверей, по одному на дверь
        entity_id:
          - event.YOUR_INTERCOM_doorbell_call
        not_from: [unavailable, unknown]
    conditions:
      - "{{ trigger.from_state is not none and trigger.to_state is not none and trigger.to_state.attributes.event_type | default('') == 'ring' }}"
      - condition: sun
        after: sunset
        before: sunrise
    actions:
      - action: light.turn_on
        target:
          entity_id: light.YOUR_HALLWAY`,
  },
  {
    id: "mute-media",
    category: "ring",
    tab: "Тише медиа",
    title: "Приглушить музыку и телевизор",
    seo: "Тише музыка и телевизор при звонке в домофон",
    story:
      "Если музыка или телевизор играют громче 20 %, при звонке громкость снизится до 20 %. Более тихие устройства сохранят свою громкость.",
    chain: ["event: ring", "volume → 20%"],
    difficulty: "easy",
    entities: ["event.YOUR_INTERCOM_doorbell_call", "media_player.YOUR_SPEAKER"],
    requires: [],
    yaml: `automation:
  - alias: "Домофон: приглушить медиа при звонке"
    triggers:
      - trigger: state
        # события звонка всех ваших дверей, по одному на дверь
        entity_id:
          - event.YOUR_INTERCOM_doorbell_call
        not_from: [unavailable, unknown]
    conditions:
      - "{{ trigger.from_state is not none and trigger.to_state is not none and trigger.to_state.attributes.event_type | default('') == 'ring' }}"
    actions:
      - variables:
          players:
            - media_player.YOUR_SPEAKER
          loud: >-
            {{ expand(players) | selectattr('state', 'eq', 'playing')
               | selectattr('attributes.volume_level', 'number')
               | selectattr('attributes.volume_level', 'gt', 0.2)
               | map(attribute='entity_id') | list }}
      - if: "{{ loud | count > 0 }}"
        then:
          - action: media_player.volume_set
            target: {entity_id: "{{ loud }}"}
            data: {volume_level: 0.2}`,
  },
  {
    id: "yandex-station",
    category: "ring",
    tab: "Яндекс Станция",
    title: "Звонок на Яндекс Станции",
    seo: "Звонок домофона на Яндекс Станции и «Алиса, открой»",
    story:
      "Станция поставит музыку на паузу, назовёт дверь и включит мелодию. «Алиса, открой» откроет звонившую дверь во время вызова и ещё две минуты после него. Если ответили в приложении оператора, отсчёт идёт от ответа. «Алиса, сброс» завершит вызов в Home Assistant. Каждая колонка вернёт прежнюю громкость, а музыка продолжится только там, где играла. Песня может начаться сначала.",
    chain: [
      "event: ring любой двери",
      "Алиса: «Звонок в домофон»",
      "мелодия до открытия",
      "«Алиса, открой» → замок звонившей двери",
    ],
    difficulty: "medium",
    entities: ["event.YOUR_INTERCOM_doorbell_call", "media_player.YOUR_STATION"],
    requires: [
      "Интеграция Yandex.Station (из Marketplace), колонка в локальном режиме",
      "Мелодия вызова: mp3 с именем doorbell_ring.mp3 в «Мультимедиа» → «My media» → «Управление» → «Добавить медиа»",
      "В «Доме с Алисой» задайте сценарию «Домофон открыть» фразу «открой», а сценарию «Домофон отбой» — «сброс». В обоих выберите колонку и команду «ничего не делай».",
      "События «Вызов домофона» всех ваших дверей и включённый датчик «Состояние вызова» на каждой двери. Замок сценарий найдёт сам.",
    ],
    yaml: `timer:
  # Две минуты после конца звонка. После перезапуска Home Assistant таймер
  # не восстанавливается: без звонка голосом дверь не открыть
  doorbell_voice_open:
    duration: "00:02:00"

input_text:
  # Замок двери, что звонила последней и была объявлена на колонке: его
  # открывает «Алиса, открой». Само поле дверь не открывает: нужен идущий
  # звонок или таймер выше
  doorbell_last_lock:
    name: "Домофон: замок звонившей двери"
    # ID бывает длиннее 100 символов — предела поля по умолчанию; такой
    # поле не примет и оставит замок прошлой двери
    max: 255
    initial: ""

script:
  # Пока замок открывается и Алиса начинает ответ, музыку не возвращаем.
  doorbell_open_and_confirm:
    alias: "Домофон: открыть и подтвердить"
    sequence:
      - variables:
          # Замок двери, что звонила последней и уже объявлена на колонке.
          # По времени событий звонка или датчиков фазы дверь не узнать: его
          # сдвигают запоздавший конец прошлого звонка другой двери и
          # перезагрузка интеграции
          door_lock: "{{ states('input_text.doorbell_last_lock') }}"
          # Идёт ли звонок: фаза вызова у какой-нибудь двери интеграции
          calling: >-
            {{ integration_entities('elektronny_gorod') | select('match', 'sensor\\.')
               | expand | selectattr('state', 'in', ['ringing', 'connecting', 'active'])
               | list | count > 0 }}
      # Открываем только замок этой интеграции: поле можно поправить и вручную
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
          - alias: "Дождаться начала ответа Алисы"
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
  # 1) Звонок с любой из ваших дверей: объявление и мелодия, пока вызов не
  # закончится. Список событий звонка ниже — единственное место, где
  # перечислены двери: всё остальное сценарий находит сам
  - alias: "Домофон: сбросить прошлую дверь при новом звонке"
    mode: restart
    triggers: &doorbell_triggers
      - trigger: state
        # события звонка всех ваших дверей, по одному на дверь
        entity_id:
          - event.YOUR_INTERCOM_doorbell_call
        # восстановление состояния после перезагрузки — не новый звонок
        not_from:
          - unavailable
          - unknown
    conditions: &doorbell_conditions
      # Новый вызов не должен менять дверь во время разговора.
      - >-
          {{ integration_entities('elektronny_gorod') | select('match', 'sensor\\.')
             | expand | selectattr('state', 'in', ['connecting', 'active']) | list | count == 0 }}
      - "{{ trigger.from_state is not none and trigger.to_state is not none and trigger.to_state.attributes.event_type | default('') == 'ring' }}"
      - >-
          {% set deadline = as_timestamp(trigger.to_state.attributes.call_invalidated | default(none), none) %}
          {{ deadline is none or deadline > as_timestamp(now()) }}
    actions:
      # Пока новый вызов не объявлен на колонке, нельзя открыть ни его, ни прошлую дверь
      - action: input_text.set_value
        target:
          entity_id: input_text.doorbell_last_lock
        data:
          value: ""
      - action: timer.cancel
        target:
          entity_id: timer.doorbell_voice_open

  # Объявления идут по очереди; замок записывается только после подтверждения
  # начала речи на всех указанных колонках.
  - alias: "Домофон: Алиса объявляет звонок"
    mode: queued
    triggers: *doorbell_triggers
    conditions: *doorbell_conditions
    actions:
      # Замок звонившей двери — на том же устройстве, что и её событие звонка
      - variables:
          door_lock: >-
            {{ device_entities(device_id(trigger.entity_id))
               | select('match', 'lock\\.') | first | default('') }}
          call_sensors: >-
            {{ device_entities(device_id(trigger.entity_id)) | select('match', 'sensor\\.') | list }}
      # Если в очереди уже стоит более новый звонок или у двери нет замка, уступаем
      - condition: template
        value_template: >-
          {{ door_lock.startswith('lock.')
             and state_attr(this.entity_id, 'current') | int(1) == 1 }}
      - alias: "Убедиться, что вызов ещё идёт"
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
          - alias: "Дождаться паузы перед повышением громкости"
            wait_template: "{{ playing | reject('is_state', 'paused') | list | count == 0 }}"
            timeout: 3
      # Если пауза не подтвердилась, не усиливаем фоновую музыку.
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
          - alias: "Дождаться начала речи на колонках"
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
          - alias: "Дать Алисе время на объявление, если вызов ещё идёт"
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
              - alias: "Дождаться открытия двери, ответа или отбоя"
                wait_template: *ring_finished
                timeout: 75
              - action: media_player.media_stop
                continue_on_error: true
                target:
                  entity_id: "{{ stations }}"
              - alias: "Дождаться остановки мелодии"
                wait_template: "{{ stations | select('is_state', 'playing') | list | count == 0 }}"
                timeout: 3
      - alias: "Дождаться окончания ответа Алисы"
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
      # При тайм-ауте пропускаем play. Громкость уже восстановлена.
      - condition: template
        value_template: "{{ wait.completed }}"
      # Обычная кнопка Play может снова включить MP3 звонка.
      - repeat:
          for_each: "{{ playing }}"
          sequence:
            - action: yandex_station.send_command
              continue_on_error: true
              target: {entity_id: "{{ repeat.item }}"}
              data: {command: play}

  # 2) «Алиса, открой»: открывает дверь, которая звонила последней, пока идёт
  # звонок и ещё две минуты после его конца.
  # Ответ в приложении оператора Home Assistant видит как конец звонка:
  # тогда две минуты считаются от ответа
  - alias: "Домофон: Алиса, открой"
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

  # 3) «Алиса, сброс»: выключить мелодию и снять вызов в Home Assistant
  - alias: "Домофон: Алиса, сброс"
    triggers:
      - trigger: event
        event_type: yandex_scenario
        event_data:
          scenario_name: Домофон отбой
    actions:
      - action: elektronny_gorod.hangup
        continue_on_error: true

  # 4) Звонок закончился: ещё две минуты на «Алиса, открой». Двери не
  # перечисляем: срабатывает, когда ни у одной двери интеграции фаза вызова
  # больше не звонок, соединение или разговор
  - alias: "Домофон: конец звонка"
    triggers:
      - trigger: template
        value_template: >-
          {{ integration_entities('elektronny_gorod') | select('match', 'sensor\\.')
             | expand | selectattr('state', 'in', ['ringing', 'connecting', 'active'])
             | list | count == 0 }}
    actions:
      - action: timer.start
        target:
          entity_id: timer.doorbell_voice_open`,
  },
  {
    id: "family-notify",
    category: "ring",
    tab: "Вся семья",
    title: "Уведомление всей семье",
    seo: "Звонок в домофон — уведомление всей семье",
    story:
      "Уведомление приходит на телефоны всех членов семьи. Ответить может тот, кто свободен.",
    chain: ["event: ring", "notify × вся семья"],
    difficulty: "easy",
    entities: [
      "event.YOUR_INTERCOM_doorbell_call",
      "notify.mobile_app_YOUR_PHONE",
      "notify.mobile_app_FAMILY_PHONE",
    ],
    requires: ["Приложение Home Assistant Companion у каждого"],
    yaml: `automation:
  - alias: "Домофон: уведомить всю семью"
    mode: parallel
    triggers:
      - trigger: state
        # события звонка всех ваших дверей, по одному на дверь
        entity_id:
          - event.YOUR_INTERCOM_doorbell_call
        not_from: [unavailable, unknown]
    conditions:
      - "{{ trigger.from_state is not none and trigger.to_state is not none and trigger.to_state.attributes.event_type | default('') == 'ring' }}"
    actions:
      - parallel:
          - action: notify.mobile_app_YOUR_PHONE
            data:
              title: "🔔 Звонок в домофон"
              message: "{{ trigger.to_state.attributes.gate_name }}"
          - action: notify.mobile_app_FAMILY_PHONE
            data:
              title: "🔔 Звонок в домофон"
              message: "{{ trigger.to_state.attributes.gate_name }}"`,
  },
  {
    id: "logbook-entry",
    category: "ring",
    tab: "Журнал",
    title: "Записывать звонки в журнал",
    seo: "Журнал звонков в домофон",
    story:
      "Каждый звонок сохраняется в журнале Home Assistant. Можно посмотреть, когда приходил курьер, пока вас не было.",
    chain: ["event: ring", "logbook.log"],
    difficulty: "easy",
    entities: ["event.YOUR_INTERCOM_doorbell_call"],
    requires: [],
    yaml: `automation:
  - alias: "Домофон: запись в журнал"
    mode: queued
    triggers:
      - trigger: state
        # события звонка всех ваших дверей, по одному на дверь
        entity_id:
          - event.YOUR_INTERCOM_doorbell_call
        not_from: [unavailable, unknown]
    conditions:
      - "{{ trigger.from_state is not none and trigger.to_state is not none and trigger.to_state.attributes.event_type | default('') == 'ring' }}"
    actions:
      - action: logbook.log
        data:
          name: "Домофон"
          message: >-
            Звонок: {{ trigger.to_state.attributes.gate_name }}{% if trigger.to_state.attributes.apartment %}, кв. {{ trigger.to_state.attributes.apartment }}{% endif %}`,
  },
  {
    id: "tablet-call-screen",
    category: "ring",
    tab: "Настенный планшет",
    title: "Экран звонка на планшете",
    seo: "Экран звонка домофона на планшете в прихожей",
    story:
      "При звонке планшет в прихожей сам откроет экран с видео и кнопками ответа и открытия двери.",
    chain: ["event: ring", "экран /doorbell-call/call"],
    difficulty: "medium",
    entities: ["event.YOUR_INTERCOM_doorbell_call", "notify.mobile_app_YOUR_TABLET"],
    requires: [
      "Home Assistant Companion для Android на планшете",
      "Дашборд /doorbell-call/call из инструкции по экрану вызова",
    ],
    yaml: `# Настройте экран вызова с карточкой eg-intercom-call-card или парой
# шаблонов doorbell_call_notify и doorbell_screen_controller.
automation:
  - alias: "Домофон: экран вызова на планшете"
    triggers:
      - trigger: state
        # события звонка всех ваших дверей, по одному на дверь
        entity_id:
          - event.YOUR_INTERCOM_doorbell_call
        not_from: [unavailable, unknown]
    conditions:
      - "{{ trigger.from_state is not none and trigger.to_state is not none and trigger.to_state.attributes.event_type | default('') == 'ring' }}"
    actions:
      - action: notify.mobile_app_YOUR_TABLET
        data:
          message: "command_webview"
          data:
            command: "/doorbell-call/call"`,
  },

  /* ---------- Самостоятельные сценарии ---------- */
  {
    id: "camera-panel",
    category: "standalone",
    kind: "dashboard",
    title: "Все камеры на одном экране",
    seo: "Камеры домофона и двора на одном экране",
    story:
      "Калитки, подъезд, двор и лифты — на одной вкладке панели. Дверь калитки или подъезда можно открыть прямо с её превью.",
    chain: ["камеры интеграции", "вкладка «Камеры»", "замок прямо на превью"],
    difficulty: "easy",
    entities: [
      "camera.YOUR_GATE_CAMERA",
      "lock.YOUR_GATE",
      "camera.YOUR_INTERCOM",
      "lock.YOUR_INTERCOM",
      "camera.YOUR_YARD_CAMERA",
      "camera.YOUR_ELEVATOR_CAMERA",
    ],
    requires: [],
    yaml: `# Это вкладка дашборда, а не автоматизация: Настройки → Панели →
# карандаш → «Добавить вкладку» → ⋮ → «Редактировать в YAML».
title: Камеры
path: cameras
icon: mdi:cctv
cards:
  - type: picture-glance
    title: Внешняя калитка
    camera_image: camera.YOUR_GATE_CAMERA
    camera_view: auto
    entities:
      - lock.YOUR_GATE
  - type: picture-glance
    title: Подъезд
    camera_image: camera.YOUR_INTERCOM
    camera_view: auto
    entities:
      - lock.YOUR_INTERCOM
  - type: picture-entity
    entity: camera.YOUR_YARD_CAMERA
    name: Двор
    camera_view: auto
  - type: picture-entity
    entity: camera.YOUR_ELEVATOR_CAMERA
    name: Лифт
    camera_view: auto`,
  },
  {
    id: "locks-panel",
    category: "standalone",
    kind: "dashboard",
    title: "Все двери на одном экране",
    seo: "Все двери домофона на одном экране",
    story:
      "Калитки и дверь подъезда — на одной панели. Каждую дверь можно открыть нажатием, после открытия карточка несколько секунд показывает, что дверь открыта.",
    chain: ["замки интеграции", "tile-карточки", "открытие одним нажатием"],
    difficulty: "easy",
    entities: ["lock.YOUR_GATE", "lock.YOUR_INNER_GATE", "lock.YOUR_INTERCOM"],
    requires: [],
    yaml: `# Вкладка или секция дашборда: Настройки → Панели → «Добавить вкладку»
# → ⋮ → «Редактировать в YAML».
title: Безопасность
path: security
icon: mdi:shield-home
cards:
  - type: tile
    entity: lock.YOUR_GATE
    name: Внешняя калитка
    features:
      - type: lock-commands
  - type: tile
    entity: lock.YOUR_INNER_GATE
    name: Внутренняя калитка
    features:
      - type: lock-commands
  - type: tile
    entity: lock.YOUR_INTERCOM
    name: Подъезд
    features:
      - type: lock-commands`,
  },
  {
    id: "face-known",
    category: "standalone",
    title: "Узнавать своих у подъезда",
    seo: "Распознавание лиц у подъезда через Frigate",
    story:
      "Frigate и Double Take получают видео через RTSP, узнают знакомое лицо и присылают уведомление с именем. Можно добавить свет или экран звонка. С автоматическим открытием двери будьте осторожны: камеру можно обмануть фотографией.",
    chain: ["RTSP → Frigate", "лицо: свои", "notify → телефон"],
    difficulty: "medium",
    entities: ["notify.mobile_app_YOUR_PHONE"],
    requires: [
      "Включённая публикация внешнего RTSP (настройки интеграции)",
      "Frigate + Double Take (или другой распознаватель) и MQTT",
    ],
    yaml: `automation:
  - alias: "Подъезд: знакомое лицо у двери"
    mode: queued
    triggers:
      - trigger: mqtt
        # любое знакомое лицо: Double Take шлёт его в топик со своим именем
        topic: double-take/matches/+
    conditions:
      # незнакомые лица приходят в double-take/matches/unknown без match
      - "{{ trigger.payload_json.match is defined }}"
    actions:
      - action: notify.mobile_app_YOUR_PHONE
        data:
          title: "👋 У подъезда — свои"
          message: "Камера подъезда узнала: {{ trigger.payload_json.match.name }}"`,
  },
  {
    id: "night-dnd",
    category: "standalone",
    title: "Тишина ночью",
    seo: "«Не беспокоить» для домофона по расписанию",
    story:
      "С 23:00 до 7:00 включены «Не беспокоить» и «Без звонков с домофона»: звонки не приходят ни в приложение, ни в Home Assistant. Утром режим выключится сам.",
    chain: ["23:00", "«Не беспокоить» → «Без звонков с домофона»", "07:00 → выключить"],
    difficulty: "easy",
    entities: [
      "switch.YOUR_PLACE_dnd_root",
      "switch.YOUR_PLACE_dnd_intercom_calls",
    ],
    requires: [
      "Переключатели адреса «Не беспокоить» и «Без звонков с домофона»: второй доступен, только пока включён первый",
    ],
    yaml: `automation:
  - alias: "Домофон: тихие часы включить"
    triggers:
      - trigger: time
        at: "23:00:00"
    actions:
      # «Без звонков с домофона» доступен только при включённом «Не беспокоить»
      - action: switch.turn_on
        target:
          entity_id: switch.YOUR_PLACE_dnd_root
      - action: switch.turn_on
        target:
          entity_id: switch.YOUR_PLACE_dnd_intercom_calls

  - alias: "Домофон: тихие часы выключить"
    triggers:
      - trigger: time
        at: "07:00:00"
    actions:
      - action: switch.turn_off
        continue_on_error: true
        target:
          entity_id: switch.YOUR_PLACE_dnd_intercom_calls
      - action: switch.turn_off
        target:
          entity_id: switch.YOUR_PLACE_dnd_root`,
  },
  {
    id: "bedside-button",
    category: "standalone",
    title: "Кнопка у кровати открывает дверь",
    seo: "Открыть домофон кнопкой у кровати",
    story:
      "Нажмите кнопку умного дома, чтобы открыть подъезд. Удобно, если курьер пришёл рано утром, а телефон далеко.",
    chain: ["кнопка: нажата", "lock.unlock"],
    difficulty: "easy",
    entities: ["binary_sensor.YOUR_BUTTON", "lock.YOUR_INTERCOM"],
    requires: ["Любая кнопка или выключатель, добавленные в Home Assistant"],
    yaml: `automation:
  - alias: "Домофон: открыть дверь кнопкой"
    triggers:
      - trigger: state
        entity_id: binary_sensor.YOUR_BUTTON
        from: "off"
        to: "on"
    actions:
      - action: lock.unlock
        target:
          entity_id: lock.YOUR_INTERCOM`,
  },
  {
    id: "low-balance",
    category: "standalone",
    title: "Мало денег на счёте",
    seo: "Напоминание о низком балансе договора",
    story:
      "Когда баланс станет ниже 100 ₽, придёт напоминание пополнить счёт. Домофон и камеры не отключатся неожиданно.",
    chain: ["balance < 100 ₽", "notify → телефон"],
    difficulty: "easy",
    entities: ["sensor.YOUR_PLACE_account_balance", "notify.mobile_app_YOUR_PHONE"],
    requires: [],
    yaml: `automation:
  - alias: "Уведомление о низком балансе"
    triggers:
      - trigger: numeric_state
        entity_id: sensor.YOUR_PLACE_account_balance
        below: 100
    conditions:
      - "{{ trigger.from_state is not none and is_number(trigger.from_state.state) }}"
    actions:
      - action: notify.mobile_app_YOUR_PHONE
        data:
          title: "💳 Электронный город"
          message: "Баланс ниже 100 ₽ — пора пополнить счёт."`,
  },
  {
    id: "days-to-block",
    category: "standalone",
    title: "За три дня до отключения",
    seo: "Напоминание за три дня до отключения договора",
    story:
      "Когда до отключения договора останется меньше трёх дней, придёт напоминание пополнить счёт.",
    chain: ["days_to_block < 3", "notify → телефон"],
    difficulty: "easy",
    entities: ["sensor.YOUR_PLACE_days_to_block", "notify.mobile_app_YOUR_PHONE"],
    requires: [],
    yaml: `automation:
  - alias: "Электронный город: скоро блокировка"
    triggers:
      - trigger: numeric_state
        entity_id: sensor.YOUR_PLACE_days_to_block
        below: 3
    conditions:
      - "{{ trigger.from_state is not none and trigger.from_state.state != 'unavailable' }}"
    actions:
      - action: notify.mobile_app_YOUR_PHONE
        data:
          title: "⚠️ Договор скоро заблокируют"
          message: "Осталось {{ states('sensor.YOUR_PLACE_days_to_block') }} дн. — пополните счёт."`,
  },
  {
    id: "evening-snapshot",
    category: "standalone",
    title: "Снимок двора каждый вечер",
    seo: "Снимок двора с камеры каждый вечер",
    story:
      "Каждый вечер в 21:00 снимок дворовой камеры сохраняется в медиатеку Home Assistant. Позже можно посмотреть, что менялось у дома.",
    chain: ["21:00", "camera.snapshot → /media"],
    difficulty: "easy",
    entities: ["camera.YOUR_YARD_CAMERA"],
    requires: ["Папка /media, доступная Home Assistant для записи"],
    yaml: `automation:
  - alias: "Двор: вечерний снимок в медиатеку"
    triggers:
      - trigger: time
        at: "21:00:00"
    actions:
      - action: camera.snapshot
        target:
          entity_id: camera.YOUR_YARD_CAMERA
        data:
          filename: "/media/yard/{{ now().strftime('%Y-%m-%d') }}.jpg"`,
  },
];

export const DIFFICULTY_LABELS: Record<Difficulty, string> = {
  easy: "просто",
  medium: "сложнее",
};
