(() => {
  const EVENT_OPTIONS = [
    ["doorbell.ring", "Вызов домофона"],
    ["doorbell.ended", "Окончание вызова"],
    ["door.opened", "Открытие двери"],
    ["account.blocked", "Блокировка договора"],
    ["balance.low", "Низкий баланс"],
  ];

  window.MyHomeControls = function createControlsController({ $, show, showError, apiJson }) {
    let snapshotUrl = null;
    let snippetCache = { frigate_yaml: "", generic_rtsp: [], scrypted: "" };
    let activeSnippetTab = "frigate";
    let confirmResolve = null;

    function confirmAction(title, message, confirmText = "Подтвердить") {
      const dlg = $("confirm-dialog");
      if (!dlg || typeof dlg.showModal !== "function") {
        return Promise.resolve(true);
      }
      $("confirm-title").textContent = title;
      $("confirm-message").textContent = message;
      $("confirm-ok-btn").textContent = confirmText;
      return new Promise((resolve) => {
        confirmResolve = resolve;
        dlg.showModal();
      });
    }

    function closeConfirm(result) {
      const dlg = $("confirm-dialog");
      if (dlg && dlg.open) {
        dlg.close();
      }
      if (confirmResolve) {
        const fn = confirmResolve;
        confirmResolve = null;
        fn(result);
      }
    }

    function closeSnapshot() {
      if (snapshotUrl) {
        URL.revokeObjectURL(snapshotUrl);
        snapshotUrl = null;
      }
      const img = $("snapshot-img");
      if (img) {
        img.removeAttribute("src");
      }
      show($("snapshot-dialog-wrap"), false);
    }

    async function openSnapshot(relPath, title) {
      showError("controls-error", "");
      try {
        const resp = await fetch(relPath, { credentials: "same-origin" });
        if (!resp.ok) {
          const data = await resp.json().catch(() => ({}));
          throw new Error(data.error || `HTTP ${resp.status}`);
        }
        const blob = await resp.blob();
        closeSnapshot();
        snapshotUrl = URL.createObjectURL(blob);
        $("snapshot-title").textContent = title;
        $("snapshot-img").src = snapshotUrl;
        show($("snapshot-dialog-wrap"), true);
      } catch (err) {
        showError("controls-error", `Снимок недоступен: ${err.message}`);
      }
    }

    function formatBalanceText(row) {
      const amount = row.amount_sum === null || row.amount_sum === undefined
        ? "недоступно"
        : `${Number(row.amount_sum).toFixed(2)} ₽`;
      if (row.blocked) {
        return `${amount} · Заблокирован`;
      }
      if (row.days_to_block !== null && row.days_to_block !== undefined) {
        return `${amount} · до блок.: ${row.days_to_block} дн.`;
      }
      return amount;
    }

    function renderBalances(rows) {
      const badge = $("balance-badge");
      if (!rows || !rows.length) {
        show(badge, false);
        return;
      }
      const first = rows[0];
      const warn = rows.some((r) => r.blocked || (r.days_to_block !== null && r.days_to_block <= 3));
      badge.className = `status-pill ${warn ? "warn" : "ok"}`;
      badge.textContent = rows.length === 1
        ? `Баланс: ${formatBalanceText(first)}`
        : `Балансы: ${rows.length} адр. (${formatBalanceText(first)})`;
      show(badge, true);
    }

    function createLockCard(lock) {
      const card = document.createElement("div");
      card.className = "lock-card";
      const title = document.createElement("strong");
      title.textContent = lock.name;
      const meta = document.createElement("p");
      meta.className = "muted small";
      meta.textContent = lock.place_address || `Адрес ${lock.place_id}`;
      const row = document.createElement("div");
      row.className = "row-gap";
      const openBtn = document.createElement("button");
      openBtn.type = "button";
      openBtn.textContent = "Открыть дверь";
      openBtn.disabled = !lock.openable;
      const note = document.createElement("p");
      note.className = "muted small hidden";
      openBtn.addEventListener("click", async () => {
        showError("controls-error", "");
        openBtn.disabled = true;
        try {
          await apiJson(`./api/v1/locks/${encodeURIComponent(lock.lock_id)}/open`, { method: "POST" });
          note.textContent = "Команда открытия отправлена.";
          show(note, true);
        } catch (err) {
          showError("controls-error", `Не удалось открыть: ${err.message}`);
        } finally {
          openBtn.disabled = !lock.openable;
        }
      });
      const snapBtn = document.createElement("button");
      snapBtn.type = "button";
      snapBtn.className = "secondary";
      snapBtn.textContent = "Снимок";
      snapBtn.addEventListener("click", () => {
        openSnapshot(`./api/v1/locks/${encodeURIComponent(lock.lock_id)}/snapshot?fresh=1`, lock.name);
      });
      const codeBtn = document.createElement("button");
      codeBtn.type = "button";
      codeBtn.className = "secondary";
      codeBtn.textContent = "Аварийный код";
      codeBtn.addEventListener("click", async () => {
        showError("controls-error", "");
        try {
          const res = await apiJson(`./api/v1/locks/${encodeURIComponent(lock.lock_id)}/emergency-code`);
          note.textContent = res.unavailable || !res.code
            ? "Аварийный код недоступен для этого домофона."
            : `Код: ${res.code}${res.type ? ` (${res.type})` : ""}`;
          show(note, true);
        } catch (err) {
          showError("controls-error", `Код недоступен: ${err.message}`);
        }
      });
      row.append(openBtn, snapBtn, codeBtn);
      card.append(title, meta, row, note);
      return card;
    }

    function renderLocks(locks) {
      const box = $("locks-list");
      box.innerHTML = "";
      if (!locks || !locks.length) {
        const empty = document.createElement("p");
        empty.className = "muted";
        empty.textContent = "Домофоны не найдены.";
        box.append(empty);
        return;
      }
      for (const lock of locks) {
        box.append(createLockCard(lock));
      }
    }

    function renderDnd(places, dndMap) {
      const box = $("dnd-list");
      box.innerHTML = "";
      if (!places || !places.length) {
        return;
      }
      for (const place of places) {
        const items = dndMap[place.place_id] || [];
        if (!items.length) {
          continue;
        }
        const wrap = document.createElement("div");
        wrap.className = "dnd-place";
        const heading = document.createElement("strong");
        heading.className = "small";
        heading.textContent = `Не беспокоить: ${place.address || place.place_id}`;
        const row = document.createElement("div");
        row.className = "row-gap";
        for (const item of items) {
          const key = item.type || item.id || item.code;
          const boolField = ["status", "enabled", "active", "value", "allowCalls"].find(
            (f) => typeof item[f] === "boolean",
          );
          if (!key || !boolField) {
            continue;
          }
          const label = document.createElement("label");
          label.className = "inline-label small";
          const cb = document.createElement("input");
          cb.type = "checkbox";
          cb.checked = Boolean(item[boolField]);
          cb.addEventListener("change", async () => {
            showError("controls-error", "");
            try {
              await apiJson(`./api/v1/places/${encodeURIComponent(place.place_id)}/dnd`, {
                method: "POST",
                body: JSON.stringify({ [String(key)]: cb.checked }),
              });
            } catch (err) {
              cb.checked = !cb.checked;
              showError("controls-error", `DND ошибка: ${err.message}`);
            }
          });
          label.append(cb, document.createTextNode(item.name || String(key)));
          row.append(label);
        }
        wrap.append(heading, row);
        box.append(wrap);
      }
    }

    function renderFcm(data) {
      $("fcm-enabled").checked = Boolean(data.enabled);
      $("fcm-status").textContent = data.available
        ? `Статус: ${data.state}${data.brand ? ` · ${data.brand}` : ""}${data.last_error ? ` (${data.last_error})` : ""}`
        : "Пакет firebase-messaging недоступен в этой сборке.";
      $("fcm-enabled").disabled = !data.available;
    }

    function renderTelegram(data) {
      $("tg-enabled").checked = Boolean(data.enabled);
      $("tg-notify-doorbell").checked = Boolean(data.notify_doorbell);
      $("tg-notify-balance").checked = Boolean(data.notify_balance);
      $("tg-allow-code").checked = Boolean(data.allow_emergency_code);
      $("tg-chats").value = (data.allowed_chat_ids || []).join(", ");
      const tokNote = data.has_token ? "Токен сохранён" : "Токен не задан";
      $("tg-status").textContent = `${tokNote} · ${data.running ? "работает" : "остановлен"}`
        + (data.last_error ? ` (${data.last_error})` : "");
    }

    function renderTokens(tokens) {
      const box = $("tokens-list");
      box.innerHTML = "";
      if (!tokens.length) {
        box.textContent = "Токенов пока нет.";
        return;
      }
      for (const tok of tokens) {
        const row = document.createElement("div");
        row.className = "row-between list-row";
        const span = document.createElement("span");
        span.className = "small";
        span.textContent = `${tok.name} (${tok.scope})`;
        const del = document.createElement("button");
        del.type = "button";
        del.className = "secondary danger-btn";
        del.textContent = "Отозвать";
        del.addEventListener("click", async () => {
          await apiJson(`./api/v1/tokens/${encodeURIComponent(tok.token_id)}`, { method: "DELETE" });
          await loadAutomation();
        });
        row.append(span, del);
        box.append(row);
      }
    }

    function renderWebhooks(hooks) {
      const box = $("webhooks-list");
      box.innerHTML = "";
      if (!hooks.length) {
        box.textContent = "Вебхуков пока нет.";
        return;
      }
      for (const wh of hooks) {
        const row = document.createElement("div");
        row.className = "row-between list-row";
        const span = document.createElement("span");
        span.className = "small";
        span.textContent = `${wh.name} · ${wh.url} [${(wh.events || []).join(", ")}]`;
        const actions = document.createElement("div");
        actions.className = "row-gap";
        const testBtn = document.createElement("button");
        testBtn.type = "button";
        testBtn.className = "secondary";
        testBtn.textContent = "Тест";
        testBtn.addEventListener("click", async () => {
          const res = await apiJson(`./api/v1/webhooks/${encodeURIComponent(wh.webhook_id)}/test`, {
            method: "POST",
          });
          $("webhook-notice").textContent = res.ok
            ? `Тест доставлен (HTTP ${res.status_code || 200})`
            : `Ошибка доставки (HTTP ${res.status_code || "net"})`;
          show($("webhook-notice"), true);
        });
        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "secondary danger-btn";
        delBtn.textContent = "Удалить";
        delBtn.addEventListener("click", async () => {
          await apiJson(`./api/v1/webhooks/${encodeURIComponent(wh.webhook_id)}`, { method: "DELETE" });
          await loadAutomation();
        });
        actions.append(testBtn, delBtn);
        row.append(span, actions);
        box.append(row);
      }
    }

    function renderActiveSnippet() {
      const pre = $("snippet-output");
      if (activeSnippetTab === "frigate") {
        pre.textContent = snippetCache.frigate_yaml || "";
      } else if (activeSnippetTab === "scrypted") {
        pre.textContent = snippetCache.scrypted || "";
      } else {
        pre.textContent = JSON.stringify(snippetCache.generic_rtsp || [], null, 2);
      }
      show(pre, Boolean(pre.textContent));
    }

    async function loadControls(places) {
      const [locksRes, balRes] = await Promise.all([
        apiJson("./api/v1/locks").catch(() => ({ locks: [] })),
        apiJson("./api/v1/balances").catch(() => ({ balances: [] })),
      ]);
      renderLocks(locksRes.locks || []);
      renderBalances(balRes.balances || []);
      const dndMap = {};
      await Promise.all((places || []).map(async (pl) => {
        const res = await apiJson(`./api/v1/places/${encodeURIComponent(pl.place_id)}/dnd`).catch(() => ({ items: [] }));
        dndMap[pl.place_id] = res.items || res.do_not_disturb || [];
      }));
      renderDnd(places || [], dndMap);
    }

    async function loadAutomation() {
      const [fcm, tg, toks, hooks] = await Promise.all([
        apiJson("./api/v1/fcm").catch(() => null),
        apiJson("./api/v1/telegram").catch(() => null),
        apiJson("./api/v1/tokens").catch(() => ({ tokens: [] })),
        apiJson("./api/v1/webhooks").catch(() => ({ webhooks: [] })),
      ]);
      if (fcm) {
        renderFcm(fcm);
      }
      if (tg) {
        renderTelegram(tg);
      }
      renderTokens(toks.tokens || []);
      renderWebhooks(hooks.webhooks || []);
    }

    async function loadSnippets(rtspHost) {
      showError("frigate-error", "");
      const qs = rtspHost ? `?rtsp_host=${encodeURIComponent(rtspHost)}` : "";
      try {
        snippetCache = await apiJson(`./api/v1/integrations/snippets${qs}`);
        renderActiveSnippet();
      } catch (err) {
        showError("frigate-error", err.message);
      }
    }

    function bindEvents() {
      $("confirm-ok-btn").addEventListener("click", () => closeConfirm(true));
      $("confirm-cancel-btn").addEventListener("click", () => closeConfirm(false));
      $("confirm-dialog").addEventListener("cancel", () => closeConfirm(false));
      $("snapshot-close-btn").addEventListener("click", closeSnapshot);

      $("fcm-save-btn").addEventListener("click", async () => {
        try {
          const res = await apiJson("./api/v1/fcm", {
            method: "POST",
            body: JSON.stringify({ enabled: $("fcm-enabled").checked }),
          });
          renderFcm(res);
        } catch (err) {
          $("fcm-status").textContent = `Ошибка FCM: ${err.message}`;
        }
      });
      $("fcm-reset-btn").addEventListener("click", async () => {
        try {
          const res = await apiJson("./api/v1/fcm", {
            method: "POST",
            body: JSON.stringify({ reset_credentials: true }),
          });
          renderFcm(res);
        } catch (err) {
          $("fcm-status").textContent = `Ошибка FCM: ${err.message}`;
        }
      });

      $("tg-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        showError("tg-error", "");
        const chats = ($("tg-chats").value || "").split(",").map((s) => s.trim()).filter(Boolean).map(Number);
        const body = {
          enabled: $("tg-enabled").checked,
          allowed_chat_ids: chats,
          notify_doorbell: $("tg-notify-doorbell").checked,
          notify_balance: $("tg-notify-balance").checked,
          allow_emergency_code: $("tg-allow-code").checked,
        };
        const tok = ($("tg-token").value || "").trim();
        if (tok) {
          body.bot_token = tok;
        }
        try {
          const res = await apiJson("./api/v1/telegram", { method: "POST", body: JSON.stringify(body) });
          $("tg-token").value = "";
          renderTelegram(res);
        } catch (err) {
          showError("tg-error", err.message);
        }
      });
      $("tg-test-btn").addEventListener("click", async () => {
        showError("tg-error", "");
        try {
          const res = await apiJson("./api/v1/telegram/test", { method: "POST", body: "{}" });
          $("tg-status").textContent = res.ok ? "Тестовое сообщение отправлено." : (res.error || "Ошибка");
        } catch (err) {
          showError("tg-error", err.message);
        }
      });

      $("token-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
          const res = await apiJson("./api/v1/tokens", {
            method: "POST",
            body: JSON.stringify({ name: $("token-name").value.trim(), scope: $("token-scope").value }),
          });
          $("token-name").value = "";
          $("token-once-value").value = res.token || "";
          show($("token-once-wrap"), Boolean(res.token));
          await loadAutomation();
        } catch (err) {
          $("tokens-list").textContent = `Ошибка токена: ${err.message}`;
        }
      });

      const evWrap = $("webhook-events");
      for (const [val, labelText] of EVENT_OPTIONS) {
        const lbl = document.createElement("label");
        lbl.className = "inline-label small";
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.value = val;
        cb.checked = val === "doorbell.ring";
        lbl.append(cb, document.createTextNode(labelText));
        evWrap.append(lbl);
      }

      $("webhook-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const events = [...evWrap.querySelectorAll("input:checked")].map((x) => x.value);
        const body = { name: $("webhook-name").value.trim(), url: $("webhook-url").value.trim(), events };
        const sec = ($("webhook-secret").value || "").trim();
        if (sec) {
          body.secret = sec;
        }
        try {
          const res = await apiJson("./api/v1/webhooks", { method: "POST", body: JSON.stringify(body) });
          $("webhook-name").value = "";
          $("webhook-url").value = "";
          $("webhook-secret").value = "";
          $("webhook-notice").textContent = res.secret
            ? `Секрет HMAC (сохраните): ${res.secret}`
            : "Вебхук создан.";
          show($("webhook-notice"), true);
          await loadAutomation();
        } catch (err) {
          $("webhook-notice").textContent = `Ошибка вебхука: ${err.message}`;
          show($("webhook-notice"), true);
        }
      });

      for (const btn of document.querySelectorAll("[data-snippet-tab]")) {
        btn.addEventListener("click", () => {
          activeSnippetTab = btn.getAttribute("data-snippet-tab") || "frigate";
          renderActiveSnippet();
        });
      }
    }

    bindEvents();
    return { confirmAction, openSnapshot, loadControls, loadAutomation, loadSnippets };
  };
})();
