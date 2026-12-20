// Логика обработки отказов сервисов `answer`/`hangup` в карточке вызова (A-146).
import type { CallPhase } from "../state-machine.js";

export type PendingCallAction = "answer" | "hangup" | null;

const INTEGRATION_DOMAIN = "elektronny_gorod";

function readMessage(value: unknown): string {
  if (!value || typeof value !== "object") return "";
  const message = (value as Record<string, unknown>)["message"];
  return typeof message === "string" ? message.trim() : "";
}

function readTranslationKey(value: unknown): string {
  if (!value || typeof value !== "object") return "";
  const record = value as Record<string, unknown>;
  if (record["translation_domain"] !== INTEGRATION_DOMAIN) return "";
  const key = record["translation_key"];
  return typeof key === "string" ? key.trim() : "";
}

function lookupReason(
  key: string,
  reasons?: Partial<Record<string, string>>,
): string {
  if (!key || !reasons) return "";
  if (!Object.prototype.hasOwnProperty.call(reasons, key)) return "";
  return reasons[key] ?? "";
}

/** Идентификатор активного вызова для изоляции состояния действий между звонками. */
export function callIdentity(sensorEntityId: string | undefined, callId: unknown): string {
  if (!sensorEntityId) return "";
  const id = typeof callId === "string" || typeof callId === "number" ? String(callId) : "";
  return `${sensorEntityId}|${id}`;
}

/** Извлечь читаемую причину отказа `hass.callService` (перевод по translation_key → message → fallback). */
export function extractServiceError(
  err: unknown,
  fallback: string,
  reasons?: Partial<Record<string, string>>,
): string {
  if (typeof err === "string") return err.trim() || fallback;
  const nested = err && typeof err === "object" ? (err as Record<string, unknown>)["error"] : undefined;
  const localized = lookupReason(readTranslationKey(err) || readTranslationKey(nested), reasons);
  return localized || readMessage(err) || readMessage(nested) || fallback;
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
