import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, symlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

import { it } from "vitest";

const frontend = fileURLToPath(new URL("../", import.meta.url));

// Happy DOM загружается из зависимостей теста. Сам ресурс HA находится
// вне node_modules, поэтому забытый импорт Lit сорвёт его загрузку.
const probe = `
  import assert from "node:assert/strict";
  import { GlobalWindow } from "happy-dom";
  const win = new GlobalWindow();
  for (const key of [
    "window", "document", "Document", "customElements", "HTMLElement", "Element",
    "Node", "NodeFilter", "DocumentFragment", "ShadowRoot", "HTMLTemplateElement",
    "CSSStyleSheet", "Event", "CustomEvent", "MutationObserver", "navigator",
    "getComputedStyle", "requestAnimationFrame", "cancelAnimationFrame",
  ]) {
    Object.defineProperty(globalThis, key, { value: win[key], configurable: true });
  }
  await import(process.argv[1]);

  async function mount(tag, config) {
    const card = document.createElement(tag);
    card.setConfig(config);
    card.hass = {
      states: { "sensor.call_state": { state: "idle", attributes: {} } },
      callWS: async () => ({ entity_id: "event.history", page: 0, last: true, events: [] }),
    };
    document.body.append(card);
    await card.updateComplete;
    return card.shadowRoot;
  }

  const call = await mount("eg-intercom-call-card", {
    camera: "camera.call", call_state: "sensor.call_state", idle_text: "idle-marker",
  });
  assert.ok(call.querySelector('[role="status"]')?.textContent.includes("idle-marker"));

  const history = await mount("eg-event-history-card", {
    entity: "event.history", title: "history-marker",
  });
  assert.equal(history.querySelector("h2")?.textContent, "history-marker");
`;

it("loads the standalone Lovelace resource and renders both cards", () => {
  const root = mkdtempSync(join(tmpdir(), "eg-frontend-build-"));
  try {
    // build.mjs выводит файл относительно рабочего каталога.
    const cwd = join(root, "frontend");
    mkdirSync(cwd);
    for (const entry of ["src", "node_modules", "tsconfig.json"]) {
      symlinkSync(join(frontend, entry), join(cwd, entry));
    }
    execFileSync(process.execPath, [join(frontend, "build.mjs")], { cwd });
    const bundle = join(root, "custom_components/elektronny_gorod/www/eg-intercom-call-card.js");
    execFileSync(process.execPath, ["--input-type=module", "-e", probe, pathToFileURL(bundle).href], {
      cwd: frontend,
    });
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
