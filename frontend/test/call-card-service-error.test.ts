// @vitest-environment happy-dom
// A-146: обработка отказа сервисов `answer` / `hangup` в карточке вызова.
// Проверяет отсутствие unhandled rejection, выход из состояния соединения,
// изоляцию действий по (sensorEntityId, call_id), локализованный текст по
// translation_key (RU/EN + fallback) и сохранение фазы восстановления при скрытии баннера.
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { extractServiceError } from "../src/eg-intercom-call-card.js";
import { t } from "../src/i18n.js";

const CALL_CAM = "camera.test_intercom_call";
const SENSOR = "sensor.test_call_state";
const SENSOR_B = "sensor.test_call_state_b";

type CallServiceFn = (domain: string, service: string, data?: Record<string, unknown>) => Promise<unknown>;
type Card = HTMLElement & { setConfig(c: unknown): void; hass: unknown; updateComplete: Promise<boolean> };

interface SensorSpec {
  phase: string;
  callId?: string;
  name?: string;
}

function makeHassMulti(
  sensors: Record<string, SensorSpec>,
  callService: CallServiceFn,
  language = "ru",
): Record<string, unknown> {
  const states: Record<string, unknown> = {
    [CALL_CAM]: {
      entity_id: CALL_CAM,
      state: "idle",
      attributes: { supported_features: 0, video_unavailable: false },
    },
  };
  for (const [entityId, spec] of Object.entries(sensors)) {
    states[entityId] = {
      entity_id: entityId,
      state: spec.phase,
      attributes: {
        intercom_name: spec.name ?? "Подъезд 1",
        call_id: spec.callId ?? "c1",
      },
    };
  }
  return { states, locale: { language }, callService };
}

function makeHass(
  phase: string,
  callService: CallServiceFn,
  language = "ru",
  callId = "c1",
): Record<string, unknown> {
  return makeHassMulti({ [SENSOR]: { phase, callId } }, callService, language);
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

async function flushFake(c?: Card): Promise<void> {
  for (let i = 0; i < 8; i++) await Promise.resolve();
  if (c) await c.updateComplete;
  for (let i = 0; i < 4; i++) await Promise.resolve();
}

let card: Card | undefined;
let unhandled: unknown[] = [];
const onUnhandled = (reason: unknown): void => {
  unhandled.push(reason);
};

async function mount(
  phase: string,
  callService: CallServiceFn,
  opts: { language?: string; layout?: "full" | "compact"; callId?: string } = {},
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
  card.hass = makeHass(phase, callService, opts.language ?? "ru", opts.callId ?? "c1");
  document.body.append(card);
  await flush();
  return card;
}

async function mountDual(
  sensors: Record<string, SensorSpec>,
  callService: CallServiceFn,
  language = "ru",
  flusher: (c: Card) => Promise<void> = () => flush(),
): Promise<Card> {
  card = document.createElement("eg-intercom-call-card") as Card;
  card.setConfig({
    camera: CALL_CAM,
    doorbells: [
      { call_state: SENSOR, name: "Подъезд A" },
      { call_state: SENSOR_B, name: "Подъезд B" },
    ],
    mic: false,
    mic_autostart: false,
    diagnostics: false,
  });
  card.hass = makeHassMulti(sensors, callService, language);
  document.body.append(card);
  await flusher(card);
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
  vi.useRealTimers();
  process.off("unhandledRejection", onUnhandled);
  card?.remove();
  card = undefined;
});

describe("extractServiceError", () => {
  it("предпочитает локализованный текст по translation_domain + translation_key (RU и EN)", () => {
    const wsErr = {
      code: "service_validation_error",
      message: "Validation error: no_active_call",
      translation_domain: "elektronny_gorod",
      translation_key: "no_active_call",
    };
    expect(extractServiceError(wsErr, "fb", t("ru").serviceError.reasons)).toBe(
      t("ru").serviceError.reasons.no_active_call,
    );
    expect(extractServiceError(wsErr, "fb", t("en").serviceError.reasons)).toBe(
      t("en").serviceError.reasons.no_active_call,
    );

    const nestedErr = {
      error: {
        translation_domain: "elektronny_gorod",
        translation_key: "answer_failed",
        message: "English fallback from WS",
      },
    };
    expect(extractServiceError(nestedErr, "fb", t("ru").serviceError.reasons)).toBe(
      t("ru").serviceError.reasons.answer_failed,
    );

    // Чужой домен или неизвестный ключ откатываются к err.message.
    expect(
      extractServiceError(
        { translation_domain: "other", translation_key: "no_active_call", message: "Other domain" },
        "fb",
        t("ru").serviceError.reasons,
      ),
    ).toBe("Other domain");
    expect(
      extractServiceError(
        { translation_domain: "elektronny_gorod", translation_key: "toString", message: "Proto guard" },
        "fb",
        t("ru").serviceError.reasons,
      ),
    ).toBe("Proto guard");
  });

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
  it("answer: во время запроса показывает соединение, при отказе сбрасывает состояние и локализует причину", async () => {
    const req = deferred();
    const callService = vi.fn<CallServiceFn>(() => req.promise);
    const c = await mount("ringing", callService, { language: "ru" });
    const s = t("ru");

    btn(c, s.action.accept)!.click();
    await flush();

    // Пока запрос в полёте — локальное состояние соединения (спиннер + кнопка отмены).
    expect(callService).toHaveBeenCalledTimes(1);
    expect(callService).toHaveBeenCalledWith("elektronny_gorod", "answer");
    expect(c.shadowRoot!.querySelector(".spinner-btn")).not.toBeNull();
    expect(c.shadowRoot!.querySelector(".badge")?.textContent).toContain(s.status.connecting);

    // HA WS отдаёт английский message вместе с translation_domain/translation_key.
    req.reject({
      code: "service_validation_error",
      message: "Validation error: call_ended_during_answer",
      translation_domain: "elektronny_gorod",
      translation_key: "call_ended_during_answer",
    });
    await flush();

    expect(unhandled).toEqual([]);
    // Вышли из состояния соединения: спиннер пропал, кнопки ringing снова доступны.
    expect(c.shadowRoot!.querySelector(".spinner-btn")).toBeNull();
    expect(btn(c, s.action.accept)).not.toBeNull();
    expect(c.shadowRoot!.querySelector(".badge")?.textContent).toContain(s.status.ringing);
    // Показан русский перевод причины, а не сырой английский message.
    const banner = errorBanner(c);
    expect(banner).not.toBeNull();
    expect(banner?.getAttribute("role")).toBe("alert");
    expect(banner?.textContent).toContain(s.serviceError.reasons.call_ended_during_answer);
  });

  it("answer в connecting: закрытие баннера убирает текст, но не возвращает спиннер и оставляет Retry", async () => {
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

    // Закрытие баннера крестиком НЕ сбрасывает _answerFailed — пользователь остаётся с Retry/Hangup.
    btn(c, s.serviceError.dismiss)!.click();
    await flush();

    expect(errorBanner(c)).toBeNull();
    expect(c.shadowRoot!.querySelector(".spinner-btn")).toBeNull();
    expect(btn(c, s.action.retry)).not.toBeNull();
    expect(btn(c, s.action.hangup)).not.toBeNull();
  });

  it("hangup: при отказе снимает блокировку кнопки и показывает причину без unhandled rejection", async () => {
    const req = deferred();
    const callService = vi.fn<CallServiceFn>(() => req.promise);
    const c = await mount("active", callService);
    const s = t("ru");

    btn(c, s.action.hangup)!.click();
    await flush();

    expect(callService).toHaveBeenCalledTimes(1);
    expect(callService).toHaveBeenCalledWith("elektronny_gorod", "hangup");
    expect(btn(c, s.action.hangup)?.disabled).toBe(true);

    req.reject({
      code: "service_validation_error",
      message: "No active call",
      translation_domain: "elektronny_gorod",
      translation_key: "no_active_call",
    });
    await flush();

    expect(unhandled).toEqual([]);
    expect(btn(c, s.action.hangup)?.disabled).toBe(false);
    expect(errorBanner(c)?.textContent).toContain(s.serviceError.reasons.no_active_call);
  });

  it("быстрое Decline → Answer при hangup в полёте не отправляет параллельный answer; Cancel при answer работает", async () => {
    const hangupReq = deferred();
    const callService = vi.fn<CallServiceFn>(() => hangupReq.promise);
    const c = await mount("ringing", callService);
    const s = t("ru");

    // 1. Decline запускает hangup и блокирует и Decline, и Answer.
    btn(c, s.action.reject)!.click();
    await flush();

    expect(btn(c, s.action.reject)?.disabled).toBe(true);
    expect(btn(c, s.action.accept)?.disabled).toBe(true);
    btn(c, s.action.accept)!.click();
    await flush();
    expect(callService).toHaveBeenCalledTimes(1);
    expect(callService).toHaveBeenCalledWith("elektronny_gorod", "hangup");

    hangupReq.resolve(undefined);
    await flush();
    expect(btn(c, s.action.accept)?.disabled).toBe(false);

    // 2. Во время answer в полёте кнопка Cancel остаётся активной и отменяет звонок.
    const answerReq = deferred();
    const cancelReq = deferred();
    callService.mockImplementationOnce(() => answerReq.promise).mockImplementationOnce(() => cancelReq.promise);

    btn(c, s.action.accept)!.click();
    await flush();
    expect(c.shadowRoot!.querySelector(".spinner-btn")).not.toBeNull();
    const cancelBtn = btn(c, s.action.cancel)!;
    expect(cancelBtn.disabled).toBe(false);

    cancelBtn.click();
    await flush();
    expect(callService).toHaveBeenNthCalledWith(2, "elektronny_gorod", "answer");
    expect(callService).toHaveBeenNthCalledWith(3, "elektronny_gorod", "hangup");

    // Поздний отказ старого answer после Cancel не должен затирать состояние.
    answerReq.reject({ message: "Stale answer error" });
    cancelReq.resolve(undefined);
    await flush();
    expect(errorBanner(c)).toBeNull();

    // 3. В фазе error кнопка Retry тоже блокируется во время hangup в полёте.
    const errHangupReq = deferred();
    callService.mockImplementationOnce(() => errHangupReq.promise);
    c.hass = makeHass("error", callService);
    await flush();

    btn(c, s.action.hangup)!.click();
    await flush();
    expect(btn(c, s.action.hangup)?.disabled).toBe(true);
    expect(btn(c, s.action.retry)?.disabled).toBe(true);
    btn(c, s.action.retry)!.click();
    await flush();
    expect(callService).toHaveBeenCalledTimes(4);

    errHangupReq.resolve(undefined);
    await flush();
    expect(btn(c, s.action.retry)?.disabled).toBe(false);
    expect(unhandled).toEqual([]);
  });

  it("ошибка очищается следующим действием и переходом в active", async () => {
    let fail = true;
    const callService = vi.fn<CallServiceFn>(async () => {
      if (fail) throw { message: "Временная ошибка" };
    });
    const c = await mount("ringing", callService);
    const s = t("ru");

    // 1. Ошибка очищается при запуске следующего действия.
    btn(c, s.action.accept)!.click();
    await flush();
    expect(errorBanner(c)?.textContent).toContain("Временная ошибка");

    fail = false;
    btn(c, s.action.accept)!.click();
    await flush();
    expect(errorBanner(c)).toBeNull();

    // 2. Ошибка от hangup/reject очищается при переходе вызова в active.
    fail = true;
    btn(c, s.action.reject)!.click();
    await flush();
    expect(errorBanner(c)?.textContent).toContain("Временная ошибка");

    c.hass = makeHass("active", callService);
    await flush();
    expect(errorBanner(c)).toBeNull();
    expect(unhandled).toEqual([]);
  });

  it("смена вызова A → B (hangup A pending → ended A → ringing B): B не наследует disabled, поздний отказ A и таймер ended A", async () => {
    vi.useFakeTimers();
    const reqA = deferred();
    const callService = vi.fn<CallServiceFn>(() => reqA.promise);
    const c = await mountDual(
      { [SENSOR]: { phase: "ringing", callId: "cA" }, [SENSOR_B]: { phase: "idle", callId: "" } },
      callService,
      "ru",
      flushFake,
    );
    const s = t("ru");

    btn(c, s.action.reject)!.click();
    await flushFake(c);
    expect(btn(c, s.action.reject)?.disabled).toBe(true);

    // A завершился (запустил 2500 мс таймер удержания «Вызов завершён»), затем A→idle и позвонил B.
    c.hass = makeHassMulti(
      { [SENSOR]: { phase: "ended", callId: "cA" }, [SENSOR_B]: { phase: "idle", callId: "" } },
      callService,
    );
    await flushFake(c);
    c.hass = makeHassMulti(
      { [SENSOR]: { phase: "idle", callId: "" }, [SENSOR_B]: { phase: "ringing", callId: "cB" } },
      callService,
    );
    await flushFake(c);

    // На домофоне B кнопки активны, старых ошибок нет; поздний отказ hangup A игнорируется.
    expect(btn(c, s.action.reject)?.disabled).toBe(false);
    expect(btn(c, s.action.accept)?.disabled).toBe(false);
    reqA.reject({ message: "Late error from A" });
    await flushFake(c);
    expect(errorBanner(c)).toBeNull();

    // B отвечает, переходит в connecting и получает отказ answer_failed.
    const reqBConnecting = deferred();
    callService.mockImplementationOnce(() => reqBConnecting.promise);
    btn(c, s.action.accept)!.click();
    c.hass = makeHassMulti(
      { [SENSOR]: { phase: "idle", callId: "" }, [SENSOR_B]: { phase: "connecting", callId: "cB" } },
      callService,
    );
    await flushFake(c);
    reqBConnecting.reject({
      code: "home_assistant_error",
      message: "Voice link failed",
      translation_domain: "elektronny_gorod",
      translation_key: "answer_failed",
    });
    await flushFake(c);

    // Проходит >2500 мс (срок старого ended-таймера A): ошибка и Retry на B не стираются!
    await vi.advanceTimersByTimeAsync(2600);
    await flushFake(c);
    expect(errorBanner(c)?.textContent).toContain(s.serviceError.reasons.answer_failed);
    expect(btn(c, s.action.retry)).not.toBeNull();
    expect(c.shadowRoot!.querySelector(".spinner-btn")).toBeNull();

    // Повторяем сценарий для B в фазе error (A снова прошёл ringing → ended, затем A idle & B ringing → error).
    c.hass = makeHassMulti(
      { [SENSOR]: { phase: "ringing", callId: "cA2" }, [SENSOR_B]: { phase: "idle", callId: "" } },
      callService,
    );
    await flushFake(c);
    c.hass = makeHassMulti(
      { [SENSOR]: { phase: "ended", callId: "cA2" }, [SENSOR_B]: { phase: "idle", callId: "" } },
      callService,
    );
    await flushFake(c);
    c.hass = makeHassMulti(
      { [SENSOR]: { phase: "idle", callId: "" }, [SENSOR_B]: { phase: "ringing", callId: "cB2" } },
      callService,
    );
    await flushFake(c);

    const reqBError = deferred();
    callService.mockImplementationOnce(() => reqBError.promise);
    btn(c, s.action.accept)!.click();
    c.hass = makeHassMulti(
      { [SENSOR]: { phase: "idle", callId: "" }, [SENSOR_B]: { phase: "error", callId: "cB2" } },
      callService,
    );
    await flushFake(c);
    reqBError.reject({
      code: "home_assistant_error",
      message: "Voice link failed",
      translation_domain: "elektronny_gorod",
      translation_key: "answer_failed",
    });
    await flushFake(c);

    await vi.advanceTimersByTimeAsync(2600);
    await flushFake(c);
    expect(errorBanner(c)?.textContent).toContain(s.serviceError.reasons.answer_failed);
    expect(btn(c, s.action.retry)).not.toBeNull();
    expect(unhandled).toEqual([]);
  });

  it("смена вызова на той же панели (ringing c1 → ringing c2): снимает спиннер/баннер c1 и игнорирует поздний отказ", async () => {
    const req1 = deferred();
    const callService = vi.fn<CallServiceFn>(() => req1.promise);
    const c = await mount("ringing", callService, { callId: "c1" });
    const s = t("ru");

    // 1. answer на c1 в полёте → пришёл новый звонок c2 на ту же панель.
    btn(c, s.action.accept)!.click();
    await flush();
    expect(c.shadowRoot!.querySelector(".spinner-btn")).not.toBeNull();

    c.hass = makeHass("ringing", callService, "ru", "c2");
    await flush();
    expect(c.shadowRoot!.querySelector(".spinner-btn")).toBeNull();
    expect(btn(c, s.action.accept)).not.toBeNull();

    // Поздний отказ c1 не появляется на c2.
    req1.reject({ message: "Old c1 error" });
    await flush();
    expect(errorBanner(c)).toBeNull();

    // 2. Ошибка на c2 очищается при приходе c3 на той же панели.
    callService.mockImplementationOnce(async () => {
      throw { message: "Error on c2" };
    });
    btn(c, s.action.accept)!.click();
    await flush();
    expect(errorBanner(c)?.textContent).toContain("Error on c2");

    c.hass = makeHass("ringing", callService, "ru", "c3");
    await flush();
    expect(errorBanner(c)).toBeNull();
    expect(unhandled).toEqual([]);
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

  it("compact layout: отказ answer и hangup сбрасывают состояние и показывают баннер ошибки", async () => {
    const answerReq = deferred();
    const callService = vi.fn<CallServiceFn>(() => answerReq.promise);
    const c = await mount("ringing", callService, { layout: "compact", language: "en" });
    const s = t("en");

    // 1. Отказ answer в compact.
    btn(c, s.action.accept)!.click();
    await flush();
    expect(c.shadowRoot!.querySelector(".cx-status")?.textContent).toContain(s.compact.connecting);

    answerReq.reject({
      translation_domain: "elektronny_gorod",
      translation_key: "no_active_call",
      message: "Validation error",
    });
    await flush();

    expect(c.shadowRoot!.querySelector(".cx-status")?.textContent).toContain(s.compact.call);
    expect(btn(c, s.action.accept)).not.toBeNull();
    expect(errorBanner(c)?.textContent).toContain(s.serviceError.reasons.no_active_call);

    // 2. Отказ hangup в compact: блокирует обе кнопки во время запроса и восстанавливает после отказа.
    const hangupReq = deferred();
    callService.mockImplementationOnce(() => hangupReq.promise);
    btn(c, s.action.hangup)!.click();
    await flush();
    expect(btn(c, s.action.hangup)?.disabled).toBe(true);
    expect(btn(c, s.action.accept)?.disabled).toBe(true);

    hangupReq.reject({ message: "Hangup failed in compact" });
    await flush();
    expect(btn(c, s.action.hangup)?.disabled).toBe(false);
    expect(btn(c, s.action.accept)?.disabled).toBe(false);
    expect(errorBanner(c)?.textContent).toContain("Hangup failed in compact");
    expect(unhandled).toEqual([]);
  });
});
