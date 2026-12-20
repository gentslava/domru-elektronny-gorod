// Логика обработки отказов сервисов `answer`/`hangup` в карточке вызова (A-146).
import type { CallPhase } from "../state-machine.js";

export type PendingCallAction = "answer" | "hangup" | null;

function readMessage(value: unknown): string {
  if (!value || typeof value !== "object") return "";
  const message = (value as Record<string, unknown>)["message"];
  return typeof message === "string" ? message.trim() : "";
}

/** Извлечь читаемую причину отказа `hass.callService` (HA WS error / Error / string), иначе fallback. */
export function extractServiceError(err: unknown, fallback: string): string {
  if (typeof err === "string") return err.trim() || fallback;
  const direct = readMessage(err);
  if (direct) return direct;
  if (err && typeof err === "object") {
    const nested = readMessage((err as Record<string, unknown>)["error"]);
    if (nested) return nested;
  }
  return fallback;
}

/** Фаза экрана с учётом локального прогресса `answer` и его отказа в `connecting`. */
export function displayCallPhase(
  realPhase: CallPhase,
  pending: PendingCallAction,
  answerFailed: boolean,
): CallPhase {
  if (pending === "answer" && (realPhase === "ringing" || realPhase === "error")) {
    return "connecting";
  }
  if (answerFailed && realPhase === "connecting") {
    return "error";
  }
  return realPhase;
}
