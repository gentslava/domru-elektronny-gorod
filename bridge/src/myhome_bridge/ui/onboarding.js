(() => {
  const ERROR_LABELS = {
    invalid_login: "Введите корректный номер телефона или договора.",
    missing_phone: "Укажите номер телефона или договора.",
    invalid_password: "Неверный пароль. Проверьте ввод и попробуйте снова.",
    invalid_code: "Неверный код из SMS. Проверьте код и повторите ввод.",
    invalid_contract: "Выбранный договор недоступен. Попробуйте выбрать снова.",
    invalid_step: "Шаг входа изменился. Начните подключение заново.",
    invalid_token: "Некорректный токен доступа (удалите лишние пробелы и управляющие символы).",
    invalid_mode: "Некорректный режим подключения.",
    no_contracts: "По этому номеру не найдено активных договоров.",
    flow_not_found: "Сессия подключения не найдена. Начните вход заново.",
    flow_expired: "Время ожидания шага истекло. Нажмите «Продолжить» для новой попытки.",
    wrong_account_disconnect_first: "Уже подключён другой договор. Сначала отключите текущий договор.",
    account_not_connected: "Договор оператора не подключён.",
    wrong_account: "Вход выполнен в другой договор. Для смены договора сначала отключите текущий.",
    onboarding_busy: "Дождитесь завершения текущего запроса подключения.",
    onboarding_superseded: "Попытка подключения была заменена новой.",
    onboarding_cancelled: "Подключение отменено.",
    limit_exceeded: "Превышен лимит попыток у оператора. Подождите немного и повторите.",
    cannot_connect: "Не удалось связаться с сервером оператора. Проверьте сеть и повторите.",
    waf_blocked: "Запрос временно ограничен защитой оператора (WAF). Повторите позже.",
    unauthorized: "Требуется повторный вход по действующему договору.",
    operator_module_unavailable: "Операторский модуль myhome_core не установлен в образе.",
    durability_sync_error: "Не удалось подтвердить синхронизацию диска после записи состояния.",
  };

  function brandLabel(brandHint) {
    if (brandHint === "ntk") {
      return "Электронный город / Мой Дом";
    }
    if (brandHint === "erth") {
      return "Умный Дом.ру";
    }
    return "Оператор";
  }

  function authStatusLabel(status) {
    if (status === "ok") {
      return "Подключено";
    }
    if (status === "reauth_required") {
      return "Требуется повторный вход";
    }
    if (status === "waf_blocked") {
      return "Временная пауза (WAF)";
    }
    return status || "Неизвестно";
  }

  function localizeError(err) {
    const code = err && err.message ? err.message : "unknown_status";
    if (code === "operator_message" && err.serverMessage) {
      return `Ответ оператора: ${err.serverMessage}`;
    }
    return ERROR_LABELS[code] || `Ошибка подключения (${code}). Попробуйте повторить.`;
  }

  window.MyHomeOnboarding = function createOnboardingController({
    $,
    show,
    showError,
    apiJson,
    onReloadAll,
    confirmAction,
  }) {
    const op = {
      available: false,
      account: { connected: false },
      pending: null,
      mode: "connect",
      busy: false,
      selectedContractKey: "",
    };

    function clearSecrets() {
      $("op-password").value = "";
      $("op-sms").value = "";
      $("op-token").value = "";
    }

    function setBusy(flag) {
      op.busy = flag;
      const panel = $("operator-panel");
      if (panel) {
        panel.setAttribute("aria-busy", flag ? "true" : "false");
      }
      for (const id of [
        "op-start-btn",
        "op-token-btn",
        "op-pass-submit",
        "op-contract-submit",
        "op-sms-submit",
        "op-back-btn",
        "op-cancel-btn",
        "op-reauth-btn",
        "op-disconnect-btn",
      ]) {
        const el = $(id);
        if (el) {
          el.disabled = flag;
        }
      }
    }

    function renderContracts(contracts) {
      const box = $("op-contracts-list");
      box.innerHTML = "";
      if (!contracts.length) {
        op.selectedContractKey = "";
        return;
      }
      if (!contracts.some((c) => c.key === op.selectedContractKey)) {
        op.selectedContractKey = contracts[0].key;
      }
      contracts.forEach((c, idx) => {
        const label = document.createElement("label");
        label.className = "contract-option";
        const radio = document.createElement("input");
        radio.type = "radio";
        radio.name = "op-contract-choice";
        radio.value = c.key;
        radio.checked = c.key === op.selectedContractKey;
        radio.id = `op-contract-${idx}`;
        radio.addEventListener("change", () => {
          op.selectedContractKey = c.key;
        });
        const text = document.createElement("span");
        const acc = c.account_id ? ` · Договор ${c.account_id}` : "";
        text.textContent = `${brandLabel(c.brand_hint)} — ${c.address || "Без адреса"}${acc}`;
        label.append(radio, text);
        box.append(label);
      });
    }

    function currentStepName() {
      return op.pending ? op.pending.step : "start";
    }

    function focusCurrentStep() {
      const connected = Boolean(op.account && op.account.connected);
      if (!op.available || (connected && !op.pending)) {
        return;
      }
      const step = currentStepName();
      if (step === "contract") {
        const checked = document.querySelector('input[name="op-contract-choice"]:checked');
        const el = checked || $("op-contract-0");
        if (el) {
          el.focus();
        }
        return;
      }
      const targetId = { start: "op-phone", password: "op-password", sms: "op-sms" }[step];
      const el = targetId ? $(targetId) : null;
      if (el) {
        el.focus();
      }
    }

    function renderStep(focusStep) {
      show($("operator-unavailable"), !op.available);
      show($("operator-body"), op.available);
      if (!op.available) {
        return;
      }
      const connected = Boolean(op.account && op.account.connected);
      const pending = op.pending;
      const step = currentStepName();

      show($("op-connected-box"), connected && !pending);
      show($("op-wizard-box"), !connected || Boolean(pending));

      if (connected && !pending) {
        const badge = $("op-status-badge");
        badge.textContent = authStatusLabel(op.account.auth_status);
        badge.className = `status-pill ${op.account.auth_status === "ok" ? "ok" : "warn"}`;
        const accPart = op.account.account_id ? ` · договор ${op.account.account_id}` : "";
        const namePart = op.account.name || "Абонент";
        $("op-account-summary").textContent = `${brandLabel(op.account.brand_hint)} · ${namePart}${accPart}`;
        show($("op-reauth-banner"), op.account.auth_status !== "ok");
        $("op-reauth-btn").textContent = op.account.auth_status === "reauth_required"
          ? "Войти повторно сейчас"
          : "Повторный вход";
      } else {
        const inReauth = op.mode === "reauth" || (pending && pending.mode === "reauth");
        show($("op-reauth-mode-note"), inReauth);
        const stepContainers = {
          start: ["op-step-start"],
          password: ["op-password-form", "op-step-password"],
          contract: ["op-contract-form", "op-step-contract"],
          sms: ["op-sms-form", "op-step-sms"],
        };
        for (const [name, ids] of Object.entries(stepContainers)) {
          const active = step === name;
          for (const id of ids) {
            show($(id), active);
          }
        }
        show($("op-flow-actions"), step !== "start");
        show($("op-token-details"), !inReauth && step === "start");
        const phoneVal = ($("op-phone").value || "").trim();
        $("op-flow-summary").textContent = inReauth
          ? `Повторный вход${phoneVal ? ` (${phoneVal})` : ""}`
          : `Подключение${phoneVal ? `: ${phoneVal}` : ""}`;
        if (step === "contract") {
          renderContracts((pending && pending.contracts) || []);
        }
        if (focusStep) {
          focusCurrentStep();
        }
      }
    }

    async function handleStepResult(res, { wasReauth }) {
      clearSecrets();
      if (res.step === "done") {
        op.pending = null;
        op.mode = "connect";
        op.account = res.account || op.account;
        const notice = wasReauth
          ? "Повторный вход выполнен. Список камер обновлён — можно открыть просмотр или RTSP."
          : "Договор подключён. Доступные камеры загружены ниже.";
        $("op-notice").textContent = notice;
        show($("op-notice"), true);
        await onReloadAll();
        return;
      }
      op.pending = res;
      renderStep(true);
    }

    function handleStepError(err) {
      const code = err && err.message ? err.message : "";
      if (code === "flow_expired" || code === "flow_not_found") {
        op.pending = null;
        clearSecrets();
        renderStep(true);
      }
      showError("op-error", localizeError(err));
    }

    async function startFlow(mode, extraBody) {
      showError("op-error", "");
      show($("op-notice"), false);
      setBusy(true);
      let hadError = false;
      try {
        op.mode = mode;
        const res = await apiJson("./api/v1/onboarding/start", {
          method: "POST",
          body: JSON.stringify(Object.assign({ mode }, extraBody)),
        });
        await handleStepResult(res, { wasReauth: mode === "reauth" });
      } catch (err) {
        hadError = true;
        handleStepError(err);
      } finally {
        setBusy(false);
        if (hadError) {
          focusCurrentStep();
        }
      }
    }

    async function cancelToStart(keepError) {
      if (!keepError) {
        showError("op-error", "");
      }
      const flowId = op.pending ? op.pending.flow_id : null;
      op.pending = null;
      clearSecrets();
      if (flowId) {
        await apiJson("./api/v1/onboarding/cancel", {
          method: "POST",
          body: JSON.stringify({ flow_id: flowId }),
        }).catch(() => {});
      }
      if (!op.account || !op.account.connected) {
        op.mode = "connect";
      }
      renderStep(true);
    }

    function bindPendingStepForm(formId, endpoint, extraBodyFn) {
      $(formId).addEventListener("submit", async (e) => {
        e.preventDefault();
        if (op.busy || !op.pending) {
          return;
        }
        showError("op-error", "");
        setBusy(true);
        const wasReauth = op.pending.mode === "reauth";
        let hadError = false;
        try {
          const payload = Object.assign({ flow_id: op.pending.flow_id }, extraBodyFn());
          const res = await apiJson(endpoint, { method: "POST", body: JSON.stringify(payload) });
          await handleStepResult(res, { wasReauth });
        } catch (err) {
          hadError = true;
          handleStepError(err);
        } finally {
          setBusy(false);
          if (hadError) {
            focusCurrentStep();
          }
        }
      });
    }

    function bindEvents() {
      $("op-start-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        if (op.busy) {
          return;
        }
        await startFlow(op.mode, { phone: $("op-phone").value.trim() });
      });

      $("op-token-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        if (op.busy) {
          return;
        }
        await startFlow(op.mode, { access_token: $("op-token").value });
      });

      bindPendingStepForm("op-password-form", "./api/v1/onboarding/password", () => ({
        password: $("op-password").value,
      }));
      bindPendingStepForm("op-contract-form", "./api/v1/onboarding/contract", () => ({
        contract_key: op.selectedContractKey,
      }));
      bindPendingStepForm("op-sms-form", "./api/v1/onboarding/sms", () => ({
        code: $("op-sms").value.trim(),
      }));

      $("op-back-btn").addEventListener("click", () => cancelToStart(false));
      $("op-cancel-btn").addEventListener("click", () => {
        op.mode = "connect";
        cancelToStart(false);
      });

      $("op-reauth-btn").addEventListener("click", () => {
        showError("op-error", "");
        show($("op-notice"), false);
        op.mode = "reauth";
        op.pending = { flow_id: null, mode: "reauth", step: "start", contracts: [] };
        renderStep(true);
      });

      $("op-disconnect-btn").addEventListener("click", async () => {
        if (op.busy) {
          return;
        }
        if (confirmAction) {
          const ok = await confirmAction(
            "Отключить договор?",
            "Текущие потоки и публикации NVR будут остановлены.",
            "Отключить",
          );
          if (!ok) {
            return;
          }
        }
        showError("op-error", "");
        show($("op-notice"), false);
        setBusy(true);
        try {
          await apiJson("./api/v1/account", { method: "DELETE" });
          op.account = { connected: false };
          op.pending = null;
          op.mode = "connect";
          clearSecrets();
          $("op-notice").textContent = "Договор отключён, потоки и публикации остановлены.";
          show($("op-notice"), true);
          await onReloadAll();
        } catch (err) {
          showError("op-error", localizeError(err));
        } finally {
          setBusy(false);
        }
      });
    }

    function applyStatus(data) {
      op.available = Boolean(data && data.available);
      op.account = (data && data.account) || { connected: false };
      op.pending = (data && data.pending) || null;
      if (op.pending && op.pending.mode) {
        op.mode = op.pending.mode;
      } else if (!op.account.connected && op.mode === "reauth") {
        op.mode = "connect";
      }
      renderStep(false);
    }

    function reset() {
      op.pending = null;
      op.mode = "connect";
      clearSecrets();
      showError("op-error", "");
      show($("op-notice"), false);
    }

    bindEvents();
    return {
      applyStatus,
      reset,
      isConnected: () => Boolean(op.account && op.account.connected),
      isAvailable: () => op.available,
    };
  };
})();
