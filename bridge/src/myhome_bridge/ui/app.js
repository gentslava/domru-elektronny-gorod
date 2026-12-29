(() => {
  const state = {
    csrfToken: null,
    viaIngress: false,
    fixtureMode: false,
    operatorAvailable: false,
    selectedPlaceId: "",
    activeCameraId: null,
    activePreviewId: null,
    activeHasAudio: false,
    previewSeq: 0,
    fallbackAttempted: false,
    objectUrl: null,
    audioPollTimer: null,
    ws: null,
    mediaSource: null,
    sourceBuffer: null,
    queue: [],
    startedMse: false,
  };
  let onboardingCtrl = null;

  const SOURCE_LABELS = {
    intercom: "Домофон",
    place: "Камера двора",
    public: "Публичная",
    neighbor: "Соседи",
  };

  const $ = (id) => document.getElementById(id);

  function show(el, visible) {
    el.classList.toggle("hidden", !visible);
  }

  function showError(id, msg) {
    const el = $(id);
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
    const resp = await fetch(relPath, Object.assign({}, options, { headers, credentials: "same-origin" }));
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const err = new Error(data.error || `HTTP ${resp.status}`);
      err.status = resp.status;
      err.serverMessage = data.message || null;
      throw err;
    }
    return data;
  }

  function supportedMseCodecs(hasAudio) {
    const candidates = hasAudio
      ? [
          'video/mp4; codecs="avc1.640029, mp4a.40.2"',
          'video/mp4; codecs="avc1.42E01E, mp4a.40.2"',
          'video/mp4; codecs="avc1.4D401F, mp4a.40.2"',
        ]
      : [
          'video/mp4; codecs="avc1.640029"',
          'video/mp4; codecs="avc1.42E01E"',
          'video/mp4; codecs="avc1.4D401F"',
        ];
    const ok = [];
    const msApi = typeof MediaSource !== "undefined" ? MediaSource : null;
    if (msApi && typeof msApi.isTypeSupported === "function") {
      for (const mime of candidates) {
        if (msApi.isTypeSupported(mime)) {
          ok.push(mime.replace('video/mp4; codecs="', "").replace('"', ""));
        }
      }
    }
    return [...new Set(ok.join(",").split(",").map((s) => s.trim()).filter(Boolean))].join(",");
  }

  function canPlayNativeHls(video) {
    if (!video || typeof video.canPlayType !== "function") {
      return false;
    }
    return Boolean(
      video.canPlayType("application/vnd.apple.mpegurl")
      || video.canPlayType("application/x-mpegURL"),
    );
  }

  function choosePreviewTransport(hasAudio, info, video) {
    const codecs = supportedMseCodecs(hasAudio);
    if (codecs) {
      return { transport: "ws_mse", codecs };
    }
    if (info && info.hls_path && canPlayNativeHls(video)) {
      return { transport: "hls", codecs: "" };
    }
    return { transport: "mp4", codecs: "" };
  }

  function releasePreview(cameraId, previewId) {
    if (!cameraId) {
      return Promise.resolve();
    }
    const qs = previewId ? `?preview_id=${encodeURIComponent(previewId)}` : "";
    return apiJson(`./api/v1/cameras/${encodeURIComponent(cameraId)}/preview${qs}`, { method: "DELETE" }).catch(() => {});
  }

  function syncUnmuteButton() {
    const video = $("live-video");
    const unmuteBtn = $("unmute-btn");
    const unmuted = !video.muted;
    unmuteBtn.textContent = unmuted ? "Выключить звук" : "Включить звук";
    unmuteBtn.setAttribute("aria-pressed", unmuted ? "true" : "false");
    if (state.activeHasAudio === true) {
      $("preview-badge").textContent = unmuted ? "Звук: MP3 → AAC (включён)" : "Звук: MP3 → AAC (выключен)";
    }
  }

  async function teardownPreview(sendRelease = true) {
    const prevId = state.activeCameraId;
    const prevPreviewId = state.activePreviewId;
    state.activeCameraId = null;
    state.activePreviewId = null;
    state.activeHasAudio = null;
    state.fallbackAttempted = false;
    if (state.audioPollTimer) {
      clearTimeout(state.audioPollTimer);
      state.audioPollTimer = null;
    }
    if (state.ws) { try { state.ws.close(); } catch (_err) {} state.ws = null; }
    if (state.objectUrl) { try { URL.revokeObjectURL(state.objectUrl); } catch (_err) {} state.objectUrl = null; }
    state.queue = [];
    state.sourceBuffer = null;
    state.startedMse = false;
    const video = $("live-video");
    video.pause();
    video.muted = true;
    video.removeAttribute("src");
    video.load();
    state.mediaSource = null;
    syncUnmuteButton();
    show($("unmute-btn"), false);
    $("preview-telemetry").textContent = "";
    $("preview-badge").textContent = "";
    show($("preview-panel"), false);
    if (sendRelease && prevId) {
      await releasePreview(prevId, prevPreviewId);
    }
  }

  async function closePreview(sendRelease = true) {
    state.previewSeq += 1;
    await teardownPreview(sendRelease);
  }

  function appendNextChunk() {
    const sb = state.sourceBuffer;
    const video = $("live-video");
    if (!sb || sb.updating) {
      return;
    }
    if (video.buffered.length > 0) {
      const start = video.buffered.start(0);
      const end = video.buffered.end(video.buffered.length - 1);
      if (video.currentTime < start) {
        video.currentTime = start;
      } else if (end - video.currentTime > 4.0) {
        video.currentTime = Math.max(start, end - 0.5);
      }
      if (video.paused) {
        video.play().catch(() => {});
      }
    }
    if (state.queue.length === 0) {
      return;
    }
    const next = state.queue.shift();
    try {
      sb.appendBuffer(next);
    } catch (_err) {
      state.queue = [];
    }
  }

  function startMp4Fallback(mp4Path) {
    const video = $("live-video");
    video.muted = true;
    syncUnmuteButton();
    video.src = mp4Path;
    video.play().catch(() => {});
    $("preview-telemetry").textContent = "Транспорт: HTTP fMP4 fallback";
  }

  function startHlsPlayback(hlsPath) {
    const video = $("live-video");
    video.muted = true;
    syncUnmuteButton();
    video.src = hlsPath;
    video.play().catch(() => {});
    $("preview-telemetry").textContent = "Транспорт: HLS native";
  }

  function triggerPreviewFallback(info, video, seq) {
    if (seq !== state.previewSeq || state.fallbackAttempted) {
      return;
    }
    state.fallbackAttempted = true;
    if (state.ws) {
      try {
        state.ws.close();
      } catch (_err) {}
      state.ws = null;
    }
    if (info.hls_path && canPlayNativeHls(video)) {
      startHlsPlayback(info.hls_path);
    } else {
      startMp4Fallback(info.mp4_path);
    }
  }

  function applyPreviewAudioUi(hasAudio) {
    state.activeHasAudio = hasAudio;
    const unmuteBtn = $("unmute-btn");
    const video = $("live-video");
    if (hasAudio === true) {
      syncUnmuteButton();
      show(unmuteBtn, true);
    } else if (hasAudio === false) {
      video.muted = true;
      syncUnmuteButton();
      $("preview-badge").textContent = "Источник не передаёт звук (только видео)";
      show(unmuteBtn, false);
    } else {
      video.muted = true;
      syncUnmuteButton();
      $("preview-badge").textContent = "Определяем наличие звука в потоке…";
      show(unmuteBtn, false);
    }
  }

  function scheduleAudioProbeRefresh(cameraId, seq) {
    if (state.audioPollTimer) {
      clearTimeout(state.audioPollTimer);
    }
    state.audioPollTimer = setTimeout(async () => {
      state.audioPollTimer = null;
      if (seq !== state.previewSeq || state.activeCameraId !== cameraId) {
        return;
      }
      const data = await fetchCamerasPayload().catch(() => null);
      if (!data || seq !== state.previewSeq || state.activeCameraId !== cameraId) {
        return;
      }
      renderPlaces(data.places || []);
      renderSyncBanner(data.sync);
      renderCameras(data.cameras || [], data.sync);
      const updated = (data.cameras || []).find((x) => x.camera_id === cameraId);
      if (updated && updated.has_audio !== null && state.activeHasAudio === null) {
        applyPreviewAudioUi(Boolean(updated.has_audio));
      }
    }, 800);
  }

  async function openPreview(camera) {
    const seq = ++state.previewSeq;
    showError("cameras-error", "");
    await teardownPreview(true);
    if (seq !== state.previewSeq) {
      return;
    }
    $("preview-title").textContent = `Предпросмотр: ${camera.name}`;
    $("preview-badge").textContent = "Подключаем видеопоток…";
    show($("preview-panel"), true);
    $("preview-panel").scrollIntoView({ behavior: "instant", block: "nearest" });
    let info;
    try {
      info = await apiJson(`./api/v1/cameras/${encodeURIComponent(camera.camera_id)}/preview`, { method: "POST" });
    } catch (err) {
      if (seq === state.previewSeq) {
        await teardownPreview(false);
        showError("cameras-error", err.message);
      }
      return;
    }
    if (seq !== state.previewSeq) {
      if (info && info.preview_id) {
        await releasePreview(camera.camera_id, info.preview_id);
      }
      return;
    }
    state.activeCameraId = camera.camera_id;
    state.activePreviewId = info.preview_id || null;
    state.fallbackAttempted = false;
    $("preview-title").textContent = `Предпросмотр: ${camera.name}`;
    const video = $("live-video");
    video.muted = true;
    const initialAudio = camera.has_audio !== null && camera.has_audio !== undefined
      ? Boolean(camera.has_audio)
      : (info.has_audio !== null && info.has_audio !== undefined ? Boolean(info.has_audio) : null);
    applyPreviewAudioUi(initialAudio);
    show($("preview-panel"), true);
    $("preview-panel").scrollIntoView({ behavior: "instant", block: "nearest" });

    const picked = choosePreviewTransport(camera.has_audio !== false, info, video);
    if (picked.transport === "hls") {
      startHlsPlayback(info.hls_path);
      if (initialAudio === null) {
        scheduleAudioProbeRefresh(camera.camera_id, seq);
      }
      return;
    }
    if (picked.transport === "mp4" || typeof MediaSource === "undefined") {
      startMp4Fallback(info.mp4_path);
      if (initialAudio === null) {
        scheduleAudioProbeRefresh(camera.camera_id, seq);
      }
      return;
    }

    const ms = new MediaSource();
    state.mediaSource = ms;
    state.queue = [];
    state.sourceBuffer = null;
    state.startedMse = false;
    const objUrl = URL.createObjectURL(ms);
    state.objectUrl = objUrl;
    video.src = objUrl;

    ms.addEventListener("sourceopen", () => {
      if (seq !== state.previewSeq || state.mediaSource !== ms) {
        return;
      }
      const wsUrl = new URL(info.ws_path, window.location.href);
      wsUrl.protocol = wsUrl.protocol === "https:" ? "wss:" : "ws:";
      const ws = new WebSocket(wsUrl.toString());
      ws.binaryType = "arraybuffer";
      state.ws = ws;
      ws.addEventListener("open", () => {
        if (seq !== state.previewSeq || state.ws !== ws) {
          return;
        }
        ws.send(JSON.stringify({ type: "mse", value: picked.codecs }));
      });
      ws.addEventListener("message", (event) => {
        if (seq !== state.previewSeq || state.ws !== ws) {
          return;
        }
        if (typeof event.data === "string") {
          const msg = JSON.parse(event.data);
          if (msg.type === "mse" && msg.value && ms.readyState === "open" && !state.sourceBuffer) {
            const sb = ms.addSourceBuffer(msg.value);
            sb.mode = "segments";
            sb.addEventListener("updateend", appendNextChunk);
            state.sourceBuffer = sb;
            state.startedMse = true;
            const negotiatedAudio = msg.value.includes("mp4a");
            applyPreviewAudioUi(negotiatedAudio);
            if (state.activeHasAudio !== null) {
              scheduleAudioProbeRefresh(camera.camera_id, seq);
            }
            $("preview-telemetry").textContent = `Транспорт: WS MSE (${msg.value})`;
            video.play().catch(() => {});
          } else if (msg.type === "error" && !state.startedMse) {
            triggerPreviewFallback(info, video, seq);
          }
          return;
        }
        state.queue.push(event.data);
        appendNextChunk();
      });
      ws.addEventListener("error", () => {
        if (seq === state.previewSeq && state.ws === ws && !state.startedMse) {
          triggerPreviewFallback(info, video, seq);
        }
      });
    }, { once: true });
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
    if (cam.status === "error") {
      return "Ошибка потока";
    }
    return "Недоступно";
  }

  function cameraAudioLabel(hasAudio) {
    if (hasAudio === true) {
      return "Звук: AAC";
    }
    if (hasAudio === false) {
      return "Только видео";
    }
    return "Звук: автоопределение";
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
      if (!placeNames) {
        show(placeEl, false);
      }

      const rtspEl = document.createElement("code");
      rtspEl.className = "small";
      rtspEl.textContent = cam.rtsp_url ? cam.rtsp_url : (cam.published ? "Опубликовано (укажите Адрес NVR/LAN)" : "RTSP выключен");

      const row = document.createElement("div");
      row.className = "row-gap";

      const previewBtn = document.createElement("button");
      previewBtn.type = "button";
      previewBtn.textContent = "Смотреть";
      previewBtn.addEventListener("click", () => openPreview(cam));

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

      row.append(previewBtn, pubBtn);
      if (cam.published) {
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
          const qs = host
            ? `?include_credentials=1&rtsp_host=${encodeURIComponent(host)}`
            : "?include_credentials=1";
          const credsData = await apiJson(`./api/v1/cameras${qs}`);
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
        row.append(copyBtn);
        card.append(title, meta, placeEl, rtspEl, row, secretWrap);
      } else {
        card.append(title, meta, placeEl, rtspEl, row);
      }
      container.append(card);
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
  }

  async function loadAccountAndCameras() {
    if (onboardingCtrl) {
      const accData = await apiJson("./api/v1/account").catch(() => ({ available: false, account: { connected: false } }));
      onboardingCtrl.applyStatus(accData);
    }
    await loadCameras();
  }

  async function bootstrapUi() {
    if (!onboardingCtrl && typeof window.MyHomeOnboarding === "function") {
      onboardingCtrl = window.MyHomeOnboarding({
        $,
        show,
        showError,
        apiJson,
        onReloadAll: async () => {
          await closePreview(true);
          if (onboardingCtrl && !onboardingCtrl.isConnected()) {
            state.selectedPlaceId = "";
            $("frigate-yaml").textContent = "";
            show($("frigate-yaml"), false);
          }
          await loadAccountAndCameras();
        },
      });
    }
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
        body: JSON.stringify({
          username: $("login-user").value,
          password: $("login-pass").value,
        }),
      });
      $("login-pass").value = "";
      await bootstrapUi();
    } catch (err) {
      showError("login-error", err.message);
    }
  });

  $("logout-btn").addEventListener("click", async () => {
    await closePreview(true);
    await apiJson("./api/v1/auth/logout", { method: "POST" });
    state.selectedPlaceId = "";
    $("cameras-list").innerHTML = "";
    $("frigate-yaml").textContent = "";
    show($("frigate-yaml"), false);
    $("setup-secret").value = "";
    $("setup-pass").value = "";
    $("login-pass").value = "";
    await bootstrapUi();
  });

  $("refresh-list-btn").addEventListener("click", () => loadAccountAndCameras());
  $("place-select").addEventListener("change", (e) => {
    state.selectedPlaceId = e.target.value || "";
    loadCameras();
  });
  $("sync-retry-btn").addEventListener("click", async () => {
    await apiJson("./api/v1/catalog/sync", { method: "POST" }).catch(() => {});
    await loadAccountAndCameras();
  });
  $("live-video").addEventListener("volumechange", syncUnmuteButton);
  $("close-preview-btn").addEventListener("click", () => closePreview(true));
  $("unmute-btn").addEventListener("click", () => {
    const video = $("live-video");
    video.muted = !video.muted;
    syncUnmuteButton();
    if (!video.muted && video.paused) {
      video.play().catch(() => {
        video.muted = true;
        syncUnmuteButton();
      });
    }
  });

  $("load-frigate-btn").addEventListener("click", async () => {
    showError("frigate-error", "");
    const host = ($("rtsp-host-input").value || "").trim();
    const qs = host ? `?include_credentials=1&rtsp_host=${encodeURIComponent(host)}` : "?include_credentials=1";
    try {
      const data = await apiJson(`./api/v1/nvr/frigate-config${qs}`);
      const pre = $("frigate-yaml");
      pre.textContent = data.yaml || "";
      show(pre, true);
    } catch (err) {
      showError("frigate-error", err.message);
    }
  });

  $("rotate-rtsp-btn").addEventListener("click", async () => {
    await apiJson("./api/v1/rtsp/rotate", { method: "POST" });
    await loadCameras();
  });

  window.addEventListener("beforeunload", () => {
    if (state.ws) {
      state.ws.close();
    }
  });

  window.__myhomePreview = {
    supportedMseCodecs,
    canPlayNativeHls,
    choosePreviewTransport,
    getState: () => ({
      activeCameraId: state.activeCameraId,
      activePreviewId: state.activePreviewId,
      startedMse: Boolean(state.startedMse),
      wsReadyState: state.ws ? state.ws.readyState : null,
      muted: Boolean($("live-video").muted),
      telemetry: ($("preview-telemetry") || {}).textContent || "",
    }),
  };

  bootstrapUi().catch((err) => {
    $("status-line").textContent = `Ошибка загрузки: ${err.message}`;
  });
})();
