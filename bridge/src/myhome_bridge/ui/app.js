(() => {
  const state = {
    csrfToken: null,
    viaIngress: false,
    fixtureMode: false,
    operatorAvailable: false,
    selectedPlaceId: "",
  };
  let onboardingCtrl = null;
  let playerCtrl = null;
  let controlsCtrl = null;

  const SOURCE_LABELS = {
    intercom: "Домофон",
    place: "Камера двора",
    public: "Публичная",
    neighbor: "Соседи",
  };
  const $ = (id) => document.getElementById(id);

  function show(el, visible) {
    if (el) {
      el.classList.toggle("hidden", !visible);
    }
  }

  function showError(id, msg) {
    const el = $(id);
    if (!el) {
      return;
    }
    el.textContent = msg || "";
    show(el, Boolean(msg));
  }

  function defaultRtspHost() {
    const host = window.location.hostname || "";
    if (!host || host === "localhost" || host === "127.0.0.1" || host === "::1") {
      return "";
    }
    return host;
  }

  async function apiJson(relPath, options = {}) {
    const headers = Object.assign({}, options.headers || {});
    if (options.body && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    const method = (options.method || "GET").toUpperCase();
    if (method !== "GET" && state.csrfToken) {
      headers["X-Bridge-CSRF"] = state.csrfToken;
    }
    const resp = await fetch(
      relPath,
      Object.assign({}, options, { headers, credentials: "same-origin" }),
    );
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const err = new Error(data.error || `HTTP ${resp.status}`);
      err.status = resp.status;
      err.serverMessage = data.message || null;
      throw err;
    }
    return data;
  }

  function setActiveTab(name) {
    for (const btn of document.querySelectorAll("[data-tab-btn]")) {
      const active = btn.getAttribute("data-tab-btn") === name;
      btn.setAttribute("aria-selected", active ? "true" : "false");
      btn.classList.toggle("active", active);
    }
    show($("tab-media"), name === "media");
    show($("tab-automation"), name === "automation");
    show($("tab-integrations"), name === "integrations");
    if (name === "automation" && controlsCtrl) {
      controlsCtrl.loadAutomation();
    }
    if (name === "integrations" && controlsCtrl) {
      controlsCtrl.loadSnippets(($("rtsp-host-input").value || "").trim());
    }
  }

  function renderPlaces(places) {
    const wrap = $("place-filter-wrap");
    const select = $("place-select");
    if (!places || !places.length) {
      state.selectedPlaceId = "";
      select.innerHTML = "";
      show(wrap, false);
      return;
    }
    const prev = state.selectedPlaceId;
    select.innerHTML = "";
    const allOpt = document.createElement("option");
    allOpt.value = "";
    allOpt.textContent = "Все адреса";
    select.append(allOpt);
    for (const pl of places) {
      const opt = document.createElement("option");
      opt.value = pl.place_id;
      opt.textContent = pl.address || `Адрес ${pl.place_id}`;
      select.append(opt);
    }
    state.selectedPlaceId = places.some((pl) => pl.place_id === prev) ? prev : "";
    select.value = state.selectedPlaceId;
    show(wrap, true);
  }

  function renderSyncBanner(sync) {
    const banner = $("sync-banner");
    const text = $("sync-banner-text");
    const retry = $("sync-retry-btn");
    if (!sync || (!sync.in_progress && !sync.last_error && !sync.partial_failure)) {
      show(banner, false);
      return;
    }
    banner.className = `notice ${sync.last_error ? "warn" : ""}`;
    if (sync.in_progress) {
      text.textContent = "Обновляем список адресов и камер от оператора…";
      show(retry, false);
    } else if (sync.last_error === "reauth_required") {
      text.textContent = "Синхронизация камер приостановлена: выполните повторный вход выше.";
      show(retry, false);
    } else if (sync.last_error) {
      text.textContent = `Ошибка обновления каталога (${sync.last_error}). Попробуйте повторить.`;
      show(retry, true);
    } else {
      text.textContent = "Часть адресов временно не ответила — показаны доступные кэшированные камеры.";
      show(retry, true);
    }
    show(banner, true);
  }

  function cameraStatusLabel(cam) {
    if (cam.status === "ready") {
      return cam.published ? "RTSP активен" : "Поток готов";
    }
    if (cam.status === "idle") {
      return "Ожидает запроса";
    }
    return cam.status === "error" ? "Ошибка потока" : "Недоступно";
  }

  function cameraAudioLabel(hasAudio) {
    if (hasAudio === true) {
      return "Звук: AAC";
    }
    return hasAudio === false ? "Только видео" : "Звук: автоопределение";
  }

  function emptyCamerasText(sync) {
    if (sync && sync.in_progress) {
      return "Загрузка списка камер…";
    }
    if (state.fixtureMode) {
      return "Камеры фикстуры не найдены.";
    }
    if (!state.operatorAvailable) {
      return "Операторский модуль недоступен в текущей сборке.";
    }
    if (onboardingCtrl && !onboardingCtrl.isConnected()) {
      return "Подключите договор оператора выше, чтобы увидеть доступные камеры.";
    }
    return "По выбранному адресу доступных камер не найдено.";
  }

  function createCopySecretWrap(cam) {
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "secondary copy-rtsp-btn";
    copyBtn.textContent = "Скопировать RTSP";
    const secretWrap = document.createElement("div");
    secretWrap.className = "row-gap hidden";
    const secretNote = document.createElement("span");
    secretNote.className = "muted small";
    const hideBtn = document.createElement("button");
    hideBtn.type = "button";
    hideBtn.className = "secondary";
    hideBtn.textContent = "Скрыть";
    hideBtn.addEventListener("click", () => {
      secretNote.textContent = "";
      const box = secretWrap.querySelector("input");
      if (box) {
        box.remove();
      }
      show(secretWrap, false);
    });
    copyBtn.addEventListener("click", async () => {
      const host = ($("rtsp-host-input").value || "").trim();
      const qs = host ? `?include_credentials=1&rtsp_host=${encodeURIComponent(host)}` : "?include_credentials=1";
      let credsData;
      try {
        credsData = await apiJson(`./api/v1/cameras${qs}`);
      } catch (err) {
        secretNote.textContent = `Ошибка: ${err.message}`;
        show(secretWrap, true);
        return;
      }
      const match = (credsData.cameras || []).find((x) => x.camera_id === cam.camera_id);
      if (!match || !match.rtsp_url) {
        secretNote.textContent = "Укажите адрес NVR/LAN для RTSP";
        show(secretWrap, true);
        return;
      }
      let copied = false;
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(match.rtsp_url);
          copied = true;
        }
      } catch (_err) {
        copied = false;
      }
      const existing = secretWrap.querySelector("input");
      if (existing) {
        existing.remove();
      }
      const box = document.createElement("input");
      box.type = "text";
      box.readOnly = true;
      box.className = "rtsp-secret-box";
      box.value = match.rtsp_url;
      secretNote.textContent = copied ? "Скопировано:" : "URL для копирования:";
      secretWrap.prepend(box, secretNote);
      show(secretWrap, true);
    });
    secretWrap.append(hideBtn);
    return { copyBtn, secretWrap };
  }

  function createCameraCard(cam) {
    const card = document.createElement("div");
    card.className = "camera-card";
    const title = document.createElement("strong");
    title.textContent = cam.name;
    const sourceText = cam.source ? (SOURCE_LABELS[cam.source] || cam.source) : "";
    const placeNames = (cam.places || []).map((p) => p.address).filter(Boolean).join(", ");
    const metaParts = [cameraAudioLabel(cam.has_audio), cameraStatusLabel(cam)];
    if (sourceText) {
      metaParts.unshift(sourceText);
    }
    const meta = document.createElement("p");
    meta.className = "muted small";
    meta.textContent = metaParts.join(" · ");
    const placeEl = document.createElement("p");
    placeEl.className = "muted small";
    placeEl.textContent = placeNames ? `Адрес: ${placeNames}` : "";
    show(placeEl, Boolean(placeNames));
    const rtspEl = document.createElement("code");
    rtspEl.className = "small";
    rtspEl.textContent = cam.rtsp_url
      ? cam.rtsp_url
      : (cam.published ? "Опубликовано (укажите Адрес NVR/LAN)" : "RTSP выключен");
    const row = document.createElement("div");
    row.className = "row-gap";
    const previewBtn = document.createElement("button");
    previewBtn.type = "button";
    previewBtn.textContent = "Смотреть";
    previewBtn.addEventListener("click", () => playerCtrl && playerCtrl.openPreview(cam));
    const snapBtn = document.createElement("button");
    snapBtn.type = "button";
    snapBtn.className = "secondary";
    snapBtn.textContent = "Снимок";
    snapBtn.addEventListener("click", () => {
      if (controlsCtrl) {
        controlsCtrl.openSnapshot(`./api/v1/cameras/${encodeURIComponent(cam.camera_id)}/snapshot?fresh=1`, cam.name);
      }
    });
    const pubBtn = document.createElement("button");
    pubBtn.type = "button";
    pubBtn.className = "secondary";
    pubBtn.textContent = cam.published ? "Отключить RTSP" : "Публиковать RTSP";
    pubBtn.addEventListener("click", async () => {
      showError("cameras-error", "");
      try {
        const method = cam.published ? "DELETE" : "POST";
        await apiJson(`./api/v1/cameras/${encodeURIComponent(cam.camera_id)}/publish`, { method });
        await loadCameras();
      } catch (err) {
        showError("cameras-error", err.message);
      }
    });
    row.append(previewBtn, snapBtn, pubBtn);
    if (cam.published) {
      const { copyBtn, secretWrap } = createCopySecretWrap(cam);
      row.append(copyBtn);
      card.append(title, meta, placeEl, rtspEl, row, secretWrap);
    } else {
      card.append(title, meta, placeEl, rtspEl, row);
    }
    return card;
  }

  function renderCameras(cameras, sync) {
    const container = $("cameras-list");
    container.innerHTML = "";
    if (!cameras.length) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = emptyCamerasText(sync);
      container.append(empty);
      return;
    }
    for (const cam of cameras) {
      container.append(createCameraCard(cam));
    }
  }

  async function fetchCamerasPayload() {
    const host = ($("rtsp-host-input").value || "").trim();
    const params = new URLSearchParams();
    if (host) {
      params.set("rtsp_host", host);
    }
    if (state.selectedPlaceId) {
      params.set("place_id", state.selectedPlaceId);
    }
    const qs = params.toString() ? `?${params.toString()}` : "";
    return apiJson(`./api/v1/cameras${qs}`);
  }

  async function loadCameras() {
    const data = await fetchCamerasPayload();
    renderPlaces(data.places || []);
    renderSyncBanner(data.sync);
    renderCameras(data.cameras || [], data.sync);
    return data;
  }

  async function loadAccountAndCameras() {
    if (onboardingCtrl) {
      const accData = await apiJson("./api/v1/account").catch(() => ({
        available: false,
        account: { connected: false },
      }));
      onboardingCtrl.applyStatus(accData);
    }
    const data = await loadCameras();
    if (controlsCtrl && onboardingCtrl && onboardingCtrl.isConnected()) {
      await controlsCtrl.loadControls(data.places || []);
    }
  }

  function initControllers() {
    if (!controlsCtrl && typeof window.MyHomeControls === "function") {
      controlsCtrl = window.MyHomeControls({ $, show, showError, apiJson });
    }
    if (!playerCtrl && typeof window.MyHomePlayer === "function") {
      playerCtrl = window.MyHomePlayer({
        $,
        show,
        showError,
        apiJson,
        onRefreshCameras: loadCameras,
      });
    }
    if (!onboardingCtrl && typeof window.MyHomeOnboarding === "function") {
      onboardingCtrl = window.MyHomeOnboarding({
        $,
        show,
        showError,
        apiJson,
        confirmAction: controlsCtrl ? controlsCtrl.confirmAction : null,
        onReloadAll: async () => {
          if (playerCtrl) {
            await playerCtrl.closePreview(true);
          }
          if (onboardingCtrl && !onboardingCtrl.isConnected()) {
            state.selectedPlaceId = "";
            $("frigate-yaml").textContent = "";
            show($("frigate-yaml"), false);
            $("locks-list").innerHTML = "";
            $("dnd-list").innerHTML = "";
            show($("balance-badge"), false);
          }
          await loadAccountAndCameras();
        },
      });
    }
  }

  async function bootstrapUi() {
    initControllers();
    const sess = await apiJson("./api/v1/auth/session");
    state.csrfToken = sess.csrf_token || null;
    state.viaIngress = Boolean(sess.via_ingress);
    state.fixtureMode = Boolean(sess.fixture_mode);
    state.operatorAvailable = Boolean(sess.operator_available);
    if (!$("rtsp-host-input").value) {
      $("rtsp-host-input").value = sess.rtsp_public_host || defaultRtspHost();
    }
    $("rtsp-note").textContent = sess.rtsp_public_port
      ? `Внешний порт RTSP: ${sess.rtsp_public_port}`
      : "Внешний порт RTSP выключен (только внутренний режим / предпросмотр)";
    $("status-line").textContent = sess.authenticated
      ? `Вход выполнен (${sess.username}${sess.via_ingress ? ", Ingress" : ""})`
      : sess.setup_required
      ? "Требуется первичная настройка"
      : "Требуется вход";
    show($("setup-panel"), !sess.authenticated && sess.setup_required);
    show($("login-panel"), !sess.authenticated && !sess.setup_required);
    show($("dashboard-panel"), sess.authenticated);
    show($("logout-btn"), sess.authenticated && !sess.via_ingress);
    if (sess.authenticated) {
      await loadAccountAndCameras();
    } else if (onboardingCtrl) {
      onboardingCtrl.reset();
    }
  }

  function bindEvents() {
    for (const btn of document.querySelectorAll("[data-tab-btn]")) {
      btn.addEventListener("click", () => setActiveTab(btn.getAttribute("data-tab-btn") || "media"));
    }
    $("setup-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      showError("setup-error", "");
      try {
        await apiJson("./api/v1/setup", {
          method: "POST",
          body: JSON.stringify({
            bootstrap_secret: $("setup-secret").value,
            username: $("setup-user").value,
            password: $("setup-pass").value,
          }),
        });
        $("setup-secret").value = "";
        $("setup-pass").value = "";
        await bootstrapUi();
      } catch (err) {
        showError("setup-error", err.message);
      }
    });
    $("login-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      showError("login-error", "");
      try {
        await apiJson("./api/v1/auth/login", {
          method: "POST",
          body: JSON.stringify({ username: $("login-user").value, password: $("login-pass").value }),
        });
        $("login-pass").value = "";
        await bootstrapUi();
      } catch (err) {
        showError("login-error", err.message);
      }
    });
    $("logout-btn").addEventListener("click", async () => {
      try {
        if (playerCtrl) {
          await playerCtrl.closePreview(true);
        }
        await apiJson("./api/v1/auth/logout", { method: "POST" });
      } catch (err) {
        $("status-line").textContent = `Ошибка выхода: ${err.message}`;
        return;
      }
      state.selectedPlaceId = "";
      $("cameras-list").innerHTML = "";
      $("locks-list").innerHTML = "";
      $("dnd-list").innerHTML = "";
      $("tokens-list").innerHTML = "";
      $("webhooks-list").innerHTML = "";
      $("frigate-yaml").textContent = "";
      show($("frigate-yaml"), false);
      $("snippet-output").textContent = "";
      show($("snippet-output"), false);
      $("webhook-notice").textContent = "";
      show($("webhook-notice"), false);
      $("token-once-value").value = "";
      show($("token-once-wrap"), false);
      show($("balance-badge"), false);
      $("tg-token").value = "";
      $("setup-secret").value = "";
      $("setup-pass").value = "";
      $("login-pass").value = "";
      await bootstrapUi();
    });
    $("refresh-list-btn").addEventListener("click", async () => {
      await apiJson("./api/v1/catalog/sync", { method: "POST" }).catch(() => {});
      await loadAccountAndCameras();
    });
    $("rtsp-host-input").addEventListener("change", async () => {
      const val = ($("rtsp-host-input").value || "").trim();
      await apiJson("./api/v1/settings/rtsp-host", {
        method: "PUT",
        body: JSON.stringify({ rtsp_public_host: val || null }),
      }).catch(() => {});
      await loadCameras();
    });
    $("place-select").addEventListener("change", (e) => {
      state.selectedPlaceId = e.target.value || "";
      loadCameras();
    });
    $("sync-retry-btn").addEventListener("click", async () => {
      await apiJson("./api/v1/catalog/sync", { method: "POST" }).catch(() => {});
      await loadAccountAndCameras();
    });
    $("load-frigate-btn").addEventListener("click", async () => {
      showError("frigate-error", "");
      const host = ($("rtsp-host-input").value || "").trim();
      const qs = host ? `?include_credentials=1&rtsp_host=${encodeURIComponent(host)}` : "?include_credentials=1";
      try {
        const data = await apiJson(`./api/v1/nvr/frigate-config${qs}`);
        $("frigate-yaml").textContent = data.yaml || "";
        show($("frigate-yaml"), true);
      } catch (err) {
        showError("frigate-error", err.message);
      }
    });
    $("rotate-rtsp-btn").addEventListener("click", async () => {
      if (controlsCtrl) {
        const ok = await controlsCtrl.confirmAction(
          "Сменить RTSP-пароль?",
          "Существующие подключения NVR / Frigate перестанут работать до обновления пароля.",
          "Сменить пароль",
        );
        if (!ok) {
          return;
        }
      }
      try {
        await apiJson("./api/v1/rtsp/rotate", { method: "POST" });
        await loadCameras();
      } catch (err) {
        showError("frigate-error", err.message);
      }
    });
  }

  bindEvents();
  bootstrapUi().catch((err) => {
    $("status-line").textContent = `Ошибка загрузки: ${err.message}`;
  });
})();
