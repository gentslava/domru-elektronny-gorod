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
  "input_boolean",
  "input_text",
  "elektronny_gorod",
]);

// Плейсхолдеры в стиле README — без реальных адресов/договоров.
const PLACEHOLDER = /YOUR_[A-Z_]+/;

// Поведение и исполнимость YAML-рецептов проверяются настоящим Home Assistant
// в `tests/test_website_recipes.py`. Здесь остаются только контракты каталога
// сайта: синхронизация артефактов, приватность и соответствие заготовок полям.
describe("библиотека автоматизаций", () => {
  it("не пуста и без дубликатов id", () => {
    expect(AUTOMATIONS.length).toBeGreaterThan(0);
    const ids = AUTOMATIONS.map((a) => a.id);
    expect(new Set(ids).size).toBe(ids.length);
  });

  // Тот же рецепт — «Пример 3» руководства (docs/guides/ru.md): правка в одном
  // месте без другого оставила бы на сайте и в руководстве разный код.
  it("YAML Яндекс Станции совпадает с «Примером 3» руководства (docs/guides/ru.md)", () => {
    const guide = readFileSync(fileURLToPath(new URL("../../docs/guides/ru.md", import.meta.url)), "utf8");
    const station = AUTOMATIONS.find((r) => r.id === "yandex-station")!;
    const blocks = [...guide.matchAll(/```yaml\n([\s\S]*?)\n```/g)].map((match) => match[1]);
    expect(blocks).toContain(station.yaml);
  });

  for (const recipe of AUTOMATIONS) {
    describe(recipe.id, () => {
      it("использует разрешённые домены сервисов", () => {
        if (recipe.kind === "dashboard") {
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
        if (recipe.kind === "dashboard") return;
        for (const ph of recipe.entities.filter((e) => !ENTITY_HINTS[e]?.list)) {
          expect(recipe.yaml, `${recipe.id}: ${ph} пунктом списка, а поле не список`).not.toMatch(
            new RegExp(`^ *- ${ph.replace(/\./g, "\\.")}$`, "m"),
          );
        }
      });
    });
  }
});
