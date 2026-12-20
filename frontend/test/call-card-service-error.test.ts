// @vitest-environment happy-dom
// A-146: обработка отказа сервисов `answer` / `hangup` в карточке вызова.
// Проверяет отсутствие unhandled rejection, выход из состояния соединения,
// показ причины отказа (RU/EN + fallback) и очистку ошибки.
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { extractServiceError } from "../src/eg-intercom-call-card.js";
import { t } from "../src/i18n.js";

const CALL_CAM = "camera.test_intercom_call";
const SENSOR = "sensor.test_call_state";

type CallServiceFn = (domain: string, service: string, data?: Record<string, unknown>) => Promise<unknown>;
type Card = HTMLElement & { setConfig(c: unknown): void; hass: unknown };

function makeHass(
  phase: string,
  callService: CallServiceFn,
  language = "ru",
): Record<string, unknown> {
  return {
    states: {
      [CALL_CAM]: {
        entity_id: CALL_CAM,
        state: "idle",
        attributes: { supported_features: 0, video_unavailable: false },
      },
      [SENSOR]: {
        entity_id: SENSOR,
        state: phase,
        attributes: { intercom_name: "Подъезд 1", call_id: "c1" },
      },
    },
    locale: { language },
    callService,
  };
}

function deferred<T = unknown>(): {
  promise: Promise<T>;
  resolve: (value: T) => void;
  reject: (reason?: unknown) => void;
} {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

async function flush(): Promise<void> {
  for (let i = 0; i < 6; i++) await new Promise((r) => setTimeout(r, 0));
}

let card: Card | undefined;
let unhandled: unknown[] = [];
const onUnhandled = (reason: unknown): void => {
  unhandled.push(reason);
};

async function mount(
  phase: string,
  callService: CallServiceFn,
  opts: { language?: string; layout?: "full" | "compact" } = {},
): Promise<Card> {
  card = document.createElement("eg-intercom-call-card") as Card;
  card.setConfig({
    camera: CALL_CAM,
    call_state: SENSOR,
    mic: false,
    mic_autostart: false,
    diagnostics: false,
    layout: opts.layout ?? "full",
  });
  card.hass = makeHass(phase, callService, opts.language ?? "ru");
  document.body.append(card);
  await flush();
  return card;
}

function btn(c: Card, ariaLabel: string): HTMLButtonElement | null {
  return c.shadowRoot!.querySelector<HTMLButtonElement>(`button[aria-label="${ariaLabel}"]`);
}

function errorBanner(c: Card): HTMLElement | null {
  return c.shadowRoot!.querySelector<HTMLElement>(".service-error");
}

beforeAll(async () => {
  await import("../src/eg-intercom-call-card.js");
});

beforeEach(() => {
  unhandled = [];
  process.on("unhandledRejection", onUnhandled);
});

afterEach(() => {
  process.off("unhandledRejection", onUnhandled);
  card?.remove();
  card = undefined;
});

describe("extractServiceError", () => {
  it("извлекает сообщение из HA WS error, Error, вложенного error и строки", () => {
    expect(extractServiceError({ code: "home_assistant_error", message: "  Нет связи  " }, "fb")).toBe("Нет связи");
    expect(extractServiceError({ error: { message: "Nested reason" } }, "fb")).toBe("Nested reason");
    expect(extractServiceError(new Error("Boom"), "fb")).toBe("Boom");
    expect(extractServiceError("Direct text", "fb")).toBe("Direct text");
  });

  it("возвращает fallback для пустых или нечитаемых значений", () => {
    expect(extractServiceError(new Error(""), "fallback")).toBe("fallback");
    expect(extractServiceError({ message: "   " }, "fallback")).toBe("fallback");
    expect(extractServiceError({}, "fallback")).toBe("fallback");
    expect(extractServiceError(null, "fallback")).toBe("fallback");
    expect(extractServiceError(undefined, "fallback")).toBe("fallback");
    expect(extractServiceError(500, "fallback")).toBe("fallback");
  });
});

describe("eg-intercom-call-card: ошибки сервисов answer / hangup (A-146)", () => {
  it("answer: во время запроса показывает соединение, при отказе сбрасывает состояние и показывает причину", async () => {
    const req = deferred();
    const callService = vi.fn<CallServiceFn>(() => req.promise);
    const c = await mount("ringing", callService);
    const s = t("ru");

    btn(c, s.action.accept)!.click();
    await flush();

    // Пока запрос в полёте — локальное состояние соединения (спиннер + кнопка отмены).
    expect(callService).toHaveBeenCalledTimes(1);
    expect(callService).toHaveBeenCalledWith("elektronny_gorod", "answer");
    expect(c.shadowRoot!.querySelector(".spinner-btn")).not.toBeNull();
    expect(c.shadowRoot!.querySelector(".badge")?.textContent).toContain(s.status.connecting);

    // Сервис отклоняет вызов (ServiceValidationError / HomeAssistantError).
    req.reject({
      code: "service_validation_error",
      message: "Вызов завершился раньше, чем его успели принять.",
    });
    await flush();

    expect(unhandled).toEqual([]);
    // Вышли из состояния соединения: спиннер пропал, кнопки ringing снова доступны.
    expect(c.shadowRoot!.querySelector(".spinner-btn")).toBeNull();
    expect(btn(c, s.action.accept)).not.toBeNull();
    expect(c.shadowRoot!.querySelector(".badge")?.textContent).toContain(s.status.ringing);
    // Причина показана в баннере ошибки.
    const banner = errorBanner(c);
    expect(banner).not.toBeNull();
    expect(banner?.getAttribute("role")).toBe("alert");
    expect(banner?.textContent).toContain("Вызов завершился раньше, чем его успели принять.");
  });

  it("answer: если сенсор уже в connecting и сервис отказал — карточка не залипает в соединении", async () => {
    const req = deferred();
    const callService = vi.fn<CallServiceFn>(() => req.promise);
    const c = await mount("ringing", callService);
    const s = t("ru");

    btn(c, s.action.accept)!.click();
    c.hass = makeHass("connecting", callService);
    await flush();
    expect(c.shadowRoot!.querySelector(".spinner-btn")).not.toBeNull();

    req.reject({ code: "home_assistant_error", message: "Голосовая связь не поднялась." });
    await flush();

    expect(unhandled).toEqual([]);
    expect(c.shadowRoot!.querySelector(".spinner-btn")).toBeNull();
    expect(btn(c, s.action.retry)).not.toBeNull();
    expect(btn(c, s.action.hangup)).not.toBeNull();
    expect(errorBanner(c)?.textContent).toContain("Голосовая связь не поднялась.");
  });

  it("hangup: при отказе снимает блокировку кнопки и показывает причину без unhandled rejection", async () => {
    const req = deferred();
    const callService = vi.fn<CallServiceFn>(() => req.promise);
    const c = await mount("active", callService);
    const s = t("ru");

    const hangupBtn = btn(c, s.action.hangup)!;
    hangupBtn.click();
    await flush();

    expect(callService).toHaveBeenCalledTimes(1);
    expect(callService).toHaveBeenCalledWith("elektronny_gorod", "hangup");
    expect(btn(c, s.action.hangup)?.disabled).toBe(true);

    req.reject({ code: "service_validation_error", message: "Сейчас нет активного вызова." });
    await flush();

    expect(unhandled).toEqual([]);
    expect(btn(c, s.action.hangup)?.disabled).toBe(false);
    expect(errorBanner(c)?.textContent).toContain("Сейчас нет активного вызова.");
  });

  it("показывает локализованный fallback (ru / en), если ошибка без текста", async () => {
    const cRu = await mount("ringing", async () => {
      throw {};
    }, { language: "ru" });
    btn(cRu, t("ru").action.accept)!.click();
    await flush();
    expect(errorBanner(cRu)?.textContent).toContain(t("ru").serviceError.answerFailed);

    cRu.remove();
    const cEn = await mount("active", async () => {
      throw new Error("");
    }, { language: "en" });
    btn(cEn, t("en").action.hangup)!.click();
    await flush();
    expect(errorBanner(cEn)?.textContent).toContain(t("en").serviceError.hangupFailed);
    expect(unhandled).toEqual([]);
  });

  it("ошибка очищается кнопкой закрытия, следующим действием и новым вызовом", async () => {
    let fail = true;
    const callService = vi.fn<CallServiceFn>(async () => {
      if (fail) throw { message: "Временная ошибка" };
    });
    const c = await mount("ringing", callService);
    const s = t("ru");

    // 1. Закрытие крестиком баннера.
    btn(c, s.action.accept)!.click();
    await flush();
    expect(errorBanner(c)?.textContent).toContain("Временная ошибка");

    btn(c, s.serviceError.dismiss)!.click();
    await flush();
    expect(errorBanner(c)).toBeNull();

    // 2. Повторное действие очищает старую ошибку.
    btn(c, s.action.accept)!.click();
    await flush();
    expect(errorBanner(c)?.textContent).toContain("Временная ошибка");

    fail = false;
    btn(c, s.action.accept)!.click();
    await flush();
    expect(errorBanner(c)).toBeNull();

    // 3. Переход в active очищает ошибку от hangup / answer.
    fail = true;
    btn(c, s.action.reject)!.click();
    await flush();
    expect(errorBanner(c)?.textContent).toContain("Временная ошибка");

    c.hass = makeHass("active", callService);
    await flush();
    expect(errorBanner(c)).toBeNull();
    expect(unhandled).toEqual([]);
  });

  it("compact layout: отказ answer/hangup сбрасывает состояние и показывает баннер ошибки", async () => {
    const req = deferred();
    const callService = vi.fn<CallServiceFn>(() => req.promise);
    const c = await mount("ringing", callService, { layout: "compact", language: "en" });
    const s = t("en");

    btn(c, s.action.accept)!.click();
    await flush();
    expect(c.shadowRoot!.querySelector(".cx-status")?.textContent).toContain(s.compact.connecting);

    req.reject({ message: "No active call" });
    await flush();

    expect(unhandled).toEqual([]);
    expect(c.shadowRoot!.querySelector(".cx-status")?.textContent).toContain(s.compact.call);
    expect(btn(c, s.action.accept)).not.toBeNull();
    expect(errorBanner(c)?.textContent).toContain("No active call");
  });
});
