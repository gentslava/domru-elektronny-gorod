import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { AUTOMATIONS } from "../src/data/automations";
import { ENTITY_HINTS } from "../src/data/entity-hints";

// Сервисы, которые реально существуют: core-домены HA + сервисы интеграции.
const ALLOWED_SERVICE_DOMAINS = new Set([
  "notify",
  "lock",
  "light",
  "media_player",
  "yandex_station",
  "script",
  "switch",
  "logbook",
  "camera",
  "timer",
  "input_text",
  "elektronny_gorod",
]);

// Плейсхолдеры в стиле README — без реальных адресов/договоров.
const PLACEHOLDER = /YOUR_[A-Z_]+/;

describe("библиотека автоматизаций", () => {
  it("не пуста и без дубликатов id", () => {
    expect(AUTOMATIONS.length).toBeGreaterThanOrEqual(8);
    const ids = AUTOMATIONS.map((a) => a.id);
    expect(new Set(ids).size).toBe(ids.length);
  });

  // «Без звонков с домофона» и «Без уведомлений от УК» доступны, только пока
  // включён общий «Не беспокоить» (switch.py: available). Включение
  // недоступного переключателя ничего не делает — сценарий молча не работает.
  it("зависимый «не беспокоить» включается только после общего", () => {
    const DEPENDENT = /_dnd_(intercom_calls|management_company_calls)$/;
    let checked = 0;
    for (const recipe of AUTOMATIONS) {
      for (const block of recipe.yaml.split(/\n\s*- alias:/)) {
        const calls = [
          ...block.matchAll(/action:\s*switch\.(turn_on|turn_off)\s*\n\s*target:\s*\n\s*entity_id:\s*(\S+)/g),
        ].map(([, verb, entity]) => ({ verb, entity: entity ?? "" }));
        calls.forEach((call, i) => {
          if (call.verb !== "turn_on" || !DEPENDENT.test(call.entity)) return;
          checked += 1;
          const rootOn = calls
            .slice(0, i)
            .some((c) => c.verb === "turn_on" && c.entity.endsWith("_dnd_root"));
          expect(rootOn, `${recipe.id}: ${call.entity} без включённого dnd_root`).toBe(true);
        });
      }
    }
    // Иначе проверка прошла бы вхолостую, сломайся разбор YAML.
    expect(checked).toBeGreaterThan(0);
  });

  // «Алиса, открой» работает, пока идёт звонок, и две минуты после его конца.
  // Конец — по фазе sensor.*_call_state: при ответе оператор шлёт `ended`
  // сразу, а разговор продолжается (call_controller.py, A-90), поэтому время
  // события звонка окно не задаёт. Дверей несколько, а список дверей — один,
  // в триггере объявления: остальное сценарий находит сам — по интеграции
  // и устройству двери. Опоры сверяются с кодом интеграции.
  describe("«Алиса, открой»", () => {
    const yaml = AUTOMATIONS.find((r) => r.id === "yandex-station")?.yaml ?? "";
    const integration = (file: string) =>
      readFileSync(fileURLToPath(new URL(`../../custom_components/elektronny_gorod/${file}`, import.meta.url)), "utf8");
    const constants = integration("const.py");
    const phase = (name: string) => constants.match(new RegExp(`^CALL_STATE_${name}: Final = "(\\w+)"`, "m"))?.[1];
    const inCall = ["RINGING", "CONNECTING", "ACTIVE"].map(phase).sort();
    const words = (list: string) => [...list.matchAll(/\w+/g)].map((m) => m[0]).sort();
    const open = yaml.slice(yaml.indexOf("script:\n"), yaml.indexOf("\nautomation:"));
    const domain = (JSON.parse(integration("manifest.json")) as { domain: string }).domain;
    /** Фазы в шаблоне «идёт ли звонок» у датчиков интеграции. */
    const calling = (text: string) =>
      text.match(
        new RegExp(
          `integration_entities\\('${domain}'\\) \\| select\\('match', 'sensor\\\\\\.'\\)\\s*\\| expand \\| selectattr\\('state', 'in', \\[([^\\]]*)\\]\\)\\s*\\| list \\| count (==|>) 0`,
        ),
      );

    it("во время звонка: фазы вызова из интеграции", () => {
      const during = calling(open);
      expect(during, "условие не смотрит на фазу вызова интеграции").not.toBeNull();
      expect(words(during?.[1] ?? "")).toEqual(inCall);
      expect(during?.[2]).toBe(">");
      expect(open).toMatch(/and \(calling or is_state/);
      expect(yaml).not.toMatch(/now\(\)\.timestamp\(\) - 120/);
    });

    it("после звонка: таймер на две минуты, запускается, когда ни одна дверь не в фазе вызова", () => {
      const timer = yaml.match(/^timer:\n(?:\s*#.*\n)*\s*(\w+):\n\s*duration: "00:02:00"\n/m);
      expect(timer, "нет таймера на две минуты").not.toBeNull();
      expect(open).toContain(`is_state('timer.${timer?.[1]}', 'active')`);

      const end = yaml.slice(yaml.indexOf("# 4)"));
      expect(end).toMatch(/- trigger: template\n\s*value_template: >-\n/);
      const idle = calling(end);
      expect(idle, "нет автоматизации «конец звонка» по фазам").not.toBeNull();
      expect(words(idle?.[1] ?? "")).toEqual(inCall);
      expect(idle?.[2]).toBe("==");
      expect(end).toMatch(new RegExp(`actions:\\n\\s*- action: timer\\.start\\n\\s*target:\\n\\s*entity_id: timer\\.${timer?.[1]}$`));
    });

    // Дверь «Алиса, открой» — та, что звонила последней. Её замок запоминает
    // звонок: автоматизация 1 пишет его в хелпер, «Алиса, открой» читает.
    // Вывести дверь из времени нельзя: время события звонка сдвигает
    // запоздавший `ended` прошлого звонка другой двери (CR-133-02), а время
    // датчика фазы — перезагрузка любой записи интеграции, после которой
    // датчики создаются заново в idle (HA133-02, QA-133-04). Хелпер меняет
    // только новый звонок; окно для команды по-прежнему задают фазы и таймер.
    it("открывает дверь, что звонила последней: её замок запоминает звонок", () => {
      const helper = yaml.match(/^input_text:\n(?:\s*#.*\n)*\s*(\w+):\n\s*name: .*\n/m)?.[1];
      expect(helper, "нет хелпера для замка звонившей двери").toBeDefined();
      const ring = yaml.slice(yaml.indexOf("# 1)"), yaml.indexOf("# 2)"));
      // Пишет его только звонок, до объявления, — замком со своего устройства.
      expect(yaml.split(`entity_id: input_text.${helper}`)).toHaveLength(2);
      const write = ring.match(
        new RegExp(`- action: input_text\\.set_value\\n\\s*target:\\n\\s*entity_id: input_text\\.${helper}\\n\\s*data:\\n\\s*value: "\\{\\{ door_lock \\}\\}"`),
      );
      expect(write, "звонок не запоминает замок").not.toBeNull();
      const beforeWrite = ring.slice(0, ring.indexOf(write?.[0] ?? ""));
      expect(beforeWrite).toContain("trigger.to_state.attributes.call_invalidated");
      expect(beforeWrite).toContain("deadline is none or deadline > as_timestamp(now())");
      expect(ring.indexOf(write?.[0] ?? "")).toBeLessThan(ring.indexOf("- action: media_player.play_media"));
      expect(ring).toContain("device_entities(device_id(trigger.entity_id))\n               | select('match', 'lock\\.')");

      // «Алиса, открой» берёт замок из хелпера и открывает только замок интеграции.
      expect(open).toContain(`door_lock: "{{ states('input_text.${helper}') }}"`);
      expect(open).toContain(`{{ door_lock in integration_entities('${domain}')\n             and door_lock.startswith('lock.')`);
      for (const derived of ["last_changed", "device_entities", "select('match', 'event\\.')"]) {
        expect(open, `дверь выводится заново: ${derived}`).not.toContain(derived);
      }
      expect(open).toMatch(/- action: lock\.unlock\n\s*target:\n\s*entity_id: "\{\{ door_lock \}\}"/);
      // Ни одного вписанного замка или датчика: только список событий звонка.
      expect(yaml).not.toMatch(/(?:lock|sensor)\.YOUR_/);

      // Событие звонка и замок двери — одно устройство (device.py).
      const sameDevice = /intercom_device_info\(\s*self\._place_id,\s*self\._access_control_id,\s*self\._entrance_id,/;
      const event = integration("event.py");
      expect(event.slice(event.indexOf("_attr_event_types = [EVENT_RING"))).toMatch(sameDevice);
      expect(integration("lock.py")).toMatch(sameDevice);
    });

    // Колонок может быть несколько: объявление, мелодию и её остановку
    // получают все вписанные, а ответ на команду — колонка, от которой
    // пришло событие сценария Алисы (Yandex.Station: event_data.entity_id).
    it("объявляют все колонки, отвечает колонка сценария", () => {
      expect(yaml).not.toMatch(/entity_id: media_player\./);
      expect(yaml).toMatch(/stations:\n\s*- media_player\.YOUR_STATION\n/);
      expect(yaml).toMatch(/- action: media_player\.media_stop\n\s*continue_on_error: true\n\s*target:\n\s*entity_id: "{{ stations }}"/);
      expect(yaml).toContain('action: script.doorbell_open_and_confirm\n        data:\n          speaker: "{{ trigger.event.data.entity_id }}"');
      const answers = [
        ...open.matchAll(
          /entity_id: "\{\{ speaker \}\}"\n\s*data:\n\s*media_content_type: text\n\s*media_content_id: "([^"]+)"/g,
        ),
      ].map((m) => m[1]);
      expect(answers).toEqual(["Открываю", "Сейчас никто не звонит в домофон"]);
      // Мелодия — из «Мультимедиа»: адрес для колонки Yandex.Station берёт у HA.
      expect(yaml).toContain('media_content_id: "media-source://media_source/local/doorbell_ring.mp3"');
      expect(yaml).not.toMatch(/:8123|YOUR_HA_IP/);
    });

    it("оставляет шесть ожиданий с названиями для редактора Home Assistant", () => {
      const ring = yaml.slice(yaml.indexOf("# 1)"), yaml.indexOf("# 2)"));
      expect(ring.match(/wait_template:/g)).toHaveLength(6);
      expect(ring.match(/^( *)- alias: "[^"\n]+"\n\1  wait_template:/gm)).toHaveLength(6);
      expect(open).toContain("is_state_attr(speaker, 'alice_state', 'NONE')");
      expect(ring.slice(ring.indexOf("command: play"))).not.toContain("wait_template:");
    });

    it("ставит на паузу до объявления и после возврата громкости возобновляет только игравшие колонки", () => {
      const ring = yaml.slice(yaml.indexOf("# 1)"), yaml.indexOf("# 2)"));
      const steps = [
        "input_text.set_value",
        "mode: queued",
        "triggers: *doorbell_triggers",
        "conditions: *doorbell_conditions",
        "- *find_door",
        "not is_state(door_lock, 'unlocked')",
        "states(trigger.entity_id) == trigger.to_state.state",
        "playing: \"{{ stations | select('is_state', 'playing') | list }}\"",
        "selectattr('attributes.volume_level', 'lt', 0.4)",
        "dict(zip(quiet, quiet | map('state_attr', 'volume_level')))",
        "media_player.media_pause",
        "entity_id: \"{{ playing }}\"",
        "playing | reject('is_state', 'paused')",
        "timeout: 3",
        "quiet | reject('in', unpaused)",
        'entity_id: "{{ raised }}"',
        "volume_level: 0.4",
        "media_content_type: text",
        "wait_template: &ring_finished",
        "is_state(door_lock, 'unlocked')",
        "not wait.completed",
        "media_content_type: music",
        "wait_template: *ring_finished",
        "media_player.media_stop",
        "stations | select('is_state', 'playing') | list | count == 0",
        "is_state('script.doorbell_open_and_confirm', 'off')",
        "reject('is_state_attr', 'alice_state', 'IDLE')",
        'for_each: "{{ raised }}"',
        'volume_level: "{{ volumes[repeat.item] }}"',
        "value_template: \"{{ wait.completed }}\"",
        "for_each: \"{{ playing }}\"",
        "yandex_station.send_command",
        "entity_id: \"{{ repeat.item }}\"",
        "command: play",
      ];
      let index = -1;
      for (const step of steps) {
        const next = ring.indexOf(step, index + 1);
        expect(next, step).toBeGreaterThan(index);
        index = next;
      }
      expect(ring).not.toMatch(/media_player\.media_play\b|media_seek|playMusic/);
      // Позднее «открой» и отбой вне звонка не должны остановить музыку.
      expect(yaml.slice(yaml.indexOf("# 2)"))).not.toContain("media_player.media_stop");
    });

    // Окно не должно пережить перезапуск HA: восстановленное «можно» без
    // звонка открыло бы дверь голосом. Template binary_sensor с delay_off
    // восстанавливает `on` и запускает новый delay_off (ревью #130, HA
    // 2026.12.0); таймер без `restore` после старта — idle, а сенсор фазы
    // интеграции не восстанавливается и стартует в idle. Хелпер с замком
    // восстанавливается, но окна не задаёт: без фазы и таймера он не открывает.
    it("не переживает перезапуск Home Assistant", () => {
      expect(yaml).not.toMatch(/restore:\s*true/);
      expect(yaml).not.toMatch(/^template:/m);
      expect(yaml).not.toMatch(/delay_off/);

      const sensor = integration("sensor.py");
      const cls = sensor.match(/class ElektronnyGorodCallStateSensor\(([^)]*)\)/)?.[1];
      expect(cls).toBe("SensorEntity");
      expect(sensor).toMatch(/self\._attr_native_value = CALL_STATE_IDLE\n/);
    });
  });

  // Тот же рецепт — «Пример 3» README: правка в одном месте без другого
  // оставила бы на сайте и в README разный код.
  it("YAML Яндекс Станции совпадает с «Примером 3» README", () => {
    const readme = readFileSync(fileURLToPath(new URL("../../README.md", import.meta.url)), "utf8");
    const section = readme.slice(readme.indexOf("### Пример 3. Яндекс Станция"));
    const block = section.match(/```yaml\n([\s\S]*?)\n```/)?.[1];
    expect(block).toBe(AUTOMATIONS.find((r) => r.id === "yandex-station")?.yaml);
  });

  // HA133-03: у input_text без `max` предел 100 символов, а ID объекта бывает
  // до 255 (имя устройства с адресом). Длинный замок новой двери поле не
  // примет и оставит замок прошлой — «Алиса, открой» открыла бы не ту дверь.
  it("хелпер замка вмещает любой ID: max: 255 в рецепте и обоих README", () => {
    const readme = (name: string): string =>
      readFileSync(fileURLToPath(new URL(`../../${name}`, import.meta.url)), "utf8");
    const copies = {
      recipe: AUTOMATIONS.find((r) => r.id === "yandex-station")?.yaml ?? "",
      "README.md": readme("README.md"),
      "README.en_EN.md": readme("README.en_EN.md"),
    };
    for (const [where, text] of Object.entries(copies)) {
      const helpers = [...text.matchAll(/^input_text:\n((?:[ \t]+.*\n|\n)*?)(?=\S|$)/gm)];
      expect(helpers, `${where}: нет input_text`).toHaveLength(1);
      const body = helpers[0]?.[1] ?? "";
      expect(body, where).toMatch(/^  doorbell_last_lock:\n(?:    .*\n)*    max: 255\n/m);
    }
  });

  it("игнорирует восстановление событий и нажатой кнопки", () => {
    for (const recipe of AUTOMATIONS.filter((r) => r.category === "ring")) {
      expect(recipe.yaml, recipe.id).toMatch(/not_from:\s*(?:\[unavailable, unknown\]|- unavailable\s+- unknown)/);
      expect(recipe.yaml, recipe.id).toContain("trigger.from_state is not none");
      expect(recipe.yaml, recipe.id).toContain("trigger.to_state is not none");
    }
    const button = AUTOMATIONS.find((r) => r.id === "bedside-button")!;
    expect(button.yaml).toMatch(/from: "off"\s+to: "on"/);
  });

  it("пуш работает без камеры и проверяет замок из кнопки", () => {
    const push = AUTOMATIONS.find((r) => r.id === "push-with-camera")!;
    expect(push.yaml).toContain("first | default('')");
    expect(push.yaml).toContain("if door_camera else ''");
    expect(push.yaml).toContain("trigger.event.data.action is string");
    expect(push.yaml).toContain("startswith('OPEN_DOOR_lock.')");
    expect(push.yaml).toContain("action[10:] in integration_entities('elektronny_gorod')");
  });

  it("приглушает только активные устройства с громкостью выше 20 %", () => {
    const mute = AUTOMATIONS.find((r) => r.id === "mute-media")!;
    expect(mute.yaml).toContain("selectattr('state', 'eq', 'playing')");
    expect(mute.yaml).toContain("selectattr('attributes.volume_level', 'gt', 0.2)");
    expect(mute.yaml).toContain('target: {entity_id: "{{ loud }}"}');
  });

  it("различает восстановление баланса и появление числа дней до блокировки", () => {
    const balance = AUTOMATIONS.find((r) => r.id === "low-balance")!;
    const days = AUTOMATIONS.find((r) => r.id === "days-to-block")!;
    expect(balance.entities).toContain("sensor.YOUR_PLACE_account_balance");
    expect(balance.yaml).toContain("is_number(trigger.from_state.state)");
    expect(days.yaml).toContain("trigger.from_state.state != 'unavailable'");
  });

  for (const recipe of AUTOMATIONS) {
    describe(recipe.id, () => {
      it("использует только существующие сервисы", () => {
        if (recipe.kind === "dashboard") {
          // Рецепт вкладки Lovelace: сервисов нет, должны быть карточки.
          expect(recipe.yaml).toContain("cards:");
          return;
        }
        const actions = [...recipe.yaml.matchAll(/action:\s*"?([a-z_]+)\.([a-z_]+)"?/g)];
        expect(actions.length).toBeGreaterThan(0);
        for (const [, domain] of actions) {
          if (domain === "OPEN_DOOR") continue;
          expect(
            ALLOWED_SERVICE_DOMAINS.has(domain ?? ""),
            `неизвестный домен сервиса «${domain}» в ${recipe.id}`,
          ).toBe(true);
        }
      });

      it("ссылается на сущности через плейсхолдеры, без PII", () => {
        for (const entity of recipe.entities) {
          expect(entity).toMatch(/^[a-z_]+\.[A-Za-z0-9_]+$/);
        }
        // Ни одного «реального» номера договора/квартиры в YAML.
        expect(recipe.yaml).not.toMatch(/apartment:\s*\d+/);
        expect(
          PLACEHOLDER.test(recipe.yaml),
          `в ${recipe.id} нет плейсхолдеров YOUR_*`,
        ).toBe(true);
      });

      it("«Замените на свои» — ровно заготовки сущностей из кода", () => {
        // По этому списку строятся поля подстановки: лишняя заготовка дала бы
        // поле, которое ничего не меняет, пропущенная — код без поля.
        expect(new Set(recipe.entities).size).toBe(recipe.entities.length);
        for (const entity of recipe.entities) {
          expect(recipe.yaml, `${entity} нет в коде ${recipe.id}`).toMatch(
            new RegExp(`(?<![\\w.])${entity.replace(/\./g, "\\.")}(?!\\w)`),
          );
        }
        const inCode = new Set(recipe.yaml.match(/(?<![\w.])[a-z_]+\.[a-z0-9_]*(?:YOUR|FAMILY)_\w*/g) ?? []);
        for (const entity of inCode) {
          expect(recipe.entities, `${entity} из кода ${recipe.id} не в списке`).toContain(entity);
        }
        // Заготовка не-сущности (адрес, имя) осталась бы без поля: человек
        // не понял бы, что с ней делать.
        const rest = [...recipe.entities]
          .sort((a, b) => b.length - a.length)
          .reduce((text, entity) => text.split(entity).join(""), recipe.yaml);
        expect(rest, `заготовка без поля в ${recipe.id}`).not.toMatch(/(?:YOUR|FAMILY)_/);
      });

      // Поле-список подставляет по пункту на ID с тем же началом строки —
      // это верно, только если заготовка стоит пунктом списка YAML.
      it("заготовка-список — только пунктом списка YAML", () => {
        for (const ph of recipe.entities.filter((e) => ENTITY_HINTS[e]?.list)) {
          const lines = recipe.yaml.split("\n").filter((line) => line.includes(ph));
          expect(lines.length, ph).toBeGreaterThan(0);
          for (const line of lines) expect(line, `${recipe.id}: ${ph}`).toMatch(new RegExp(`^ *- ${ph.replace(/\./g, "\\.")}$`));
        }
        // И наоборот: заготовка пунктом списка — поле-список, иначе второй ID
        // вписать некуда (колонки Станции, колонки и телевизоры «Тише медиа»).
        // На вкладке дашборда пункт списка — замок своей карточки, не список.
        if (recipe.kind === "dashboard") return;
        for (const ph of recipe.entities.filter((e) => !ENTITY_HINTS[e]?.list)) {
          expect(recipe.yaml, `${recipe.id}: ${ph} пунктом списка, а поле не список`).not.toMatch(
            new RegExp(`^ *- ${ph.replace(/\./g, "\\.")}$`, "m"),
          );
        }
      });

      it("объяснение и YAML согласованы", () => {
        expect(recipe.story.length).toBeGreaterThan(20);
        expect(recipe.yaml).toContain(
          recipe.kind === "dashboard" ? "cards:" : "alias:",
        );
        const first = recipe.entities[0];
        expect(first).toBeDefined();
        if (first) expect(recipe.yaml).toContain(first);
      });
    });
  }
});
