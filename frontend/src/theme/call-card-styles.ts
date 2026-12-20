// Вспомогательные стили карточки вызова: баннер ошибки действия, idle-заглушка и компактная строка.
import { css, type CSSResult } from "lit";

export const callCardExtraStyles: CSSResult = css`
  /* ---- баннер ошибки действия (answer/hangup) ---- */
  .service-error {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: calc(10px * var(--eg-scale, 1));
    padding: calc(10px * var(--eg-scale, 1)) calc(12px * var(--eg-scale, 1));
    border-radius: var(--eg-r-md);
    background: var(--eg-error-bg);
    color: var(--eg-error);
    font-size: calc(13px * var(--eg-scale, 1));
    font-weight: 500;
    line-height: 1.35;
    text-align: left;
  }
  .se-text {
    flex: 1;
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .se-close {
    flex: none;
    width: calc(28px * var(--eg-scale, 1));
    height: calc(28px * var(--eg-scale, 1));
    border: none;
    border-radius: var(--eg-r-full);
    background: transparent;
    color: var(--eg-error);
    display: flex;
    align-items: center;
    justify-content: center;
    cursor: pointer;
    padding: 0;
  }
  .se-close eg-icon {
    --eg-icon-size: calc(16px * var(--eg-scale, 1));
  }
  /* ---- idle-заглушка (узел aSs3Z) ---- */
  ha-card.idle {
    height: 100%;
    box-sizing: border-box;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 18px;
  }
  .idle-box {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: calc(18px * var(--eg-scale, 1));
    text-align: center;
  }
  .idle-ico {
    width: calc(76px * var(--eg-scale, 1));
    height: calc(76px * var(--eg-scale, 1));
    border-radius: var(--eg-r-full);
    background: var(--eg-elevated);
    display: flex;
    align-items: center;
    justify-content: center;
  }
  .idle-ico eg-icon {
    --eg-icon-size: calc(36px * var(--eg-scale, 1));
    color: var(--eg-text-3);
  }
  .idle-title {
    font-size: calc(22px * var(--eg-scale, 1));
    font-weight: 700;
    color: var(--eg-text);
  }
  .idle-sub {
    font-size: calc(15px * var(--eg-scale, 1));
    color: var(--eg-text-2);
    max-width: 40ch;
  }
  .idle-chips {
    display: flex;
    flex-wrap: wrap;
    gap: calc(10px * var(--eg-scale, 1));
    justify-content: center;
    padding-top: calc(6px * var(--eg-scale, 1));
  }
  .chip {
    display: inline-flex;
    align-items: center;
    gap: calc(7px * var(--eg-scale, 1));
    padding: calc(9px * var(--eg-scale, 1)) calc(16px * var(--eg-scale, 1));
    border-radius: var(--eg-r-full);
    background: var(--eg-elevated);
    color: var(--eg-text-2);
    font-size: calc(14px * var(--eg-scale, 1));
    font-weight: 500;
  }
  .chip eg-icon {
    --eg-icon-size: calc(16px * var(--eg-scale, 1));
    color: var(--eg-text-2);
  }
  ha-card.idle .service-error {
    width: 100%;
    box-sizing: border-box;
    max-width: 44ch;
  }
  /* ---- компактная строка (layout: compact) — узел aSs3Z ---- */
  ha-card.compact {
    height: auto;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 12px;
    padding: 12px;
    box-sizing: border-box;
  }
  ha-card.compact .service-error {
    flex-basis: 100%;
  }
  .cx-thumb {
    position: relative;
    width: 80px;
    height: 60px;
    flex: none;
    border-radius: 10px;
    overflow: hidden;
    background: #20262b;
  }
  .cx-thumb eg-call-video {
    position: absolute;
    inset: 0;
  }
  .cx-live {
    position: absolute;
    top: 6px;
    left: 6px;
    padding: 2px 6px;
    border-radius: var(--eg-r-full);
    background: rgba(211, 47, 47, 0.88);
    color: #fff;
    font-size: 8px;
    font-weight: 700;
    letter-spacing: 0.04em;
  }
  .cx-info {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 5px;
  }
  .cx-name {
    font-size: 15px;
    font-weight: 700;
    color: var(--eg-text);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .cx-status {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 12px;
    font-weight: 500;
    color: var(--badge, var(--eg-text-2));
  }
  .cx-dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: var(--badge, var(--eg-text-2));
    flex: none;
  }
  .cx-btns {
    display: flex;
    gap: 8px;
    flex: none;
  }
  .q-btn {
    width: 44px;
    height: 44px;
    border-radius: 50%;
    border: none;
    cursor: pointer;
    display: flex;
    align-items: center;
    justify-content: center;
    background: var(--eg-elevated);
    color: var(--eg-text);
  }
  .q-btn eg-icon {
    --eg-icon-size: 20px;
  }
  .q-btn.q-open {
    background: var(--eg-primary);
    color: var(--eg-on-fill);
  }
  .q-btn.q-accept {
    background: var(--eg-success);
    color: var(--eg-on-fill);
  }
  .q-btn.q-reject {
    background: var(--eg-error);
    color: var(--eg-on-fill);
  }
  .q-btn[disabled] {
    cursor: not-allowed;
    opacity: 0.5;
  }
`;
