(() => {
  window.MyHomePlayer = function createPlayerController({ $, show, showError, apiJson, onRefreshCameras }) {
    const p = {
      activeCameraId: null,
      activePreviewId: null,
      activeHasAudio: null,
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
      return apiJson(`./api/v1/cameras/${encodeURIComponent(cameraId)}/preview${qs}`, {
        method: "DELETE",
      }).catch(() => {});
    }

    function syncUnmuteButton() {
      const video = $("live-video");
      const unmuteBtn = $("unmute-btn");
      const unmuted = !video.muted;
      unmuteBtn.textContent = unmuted ? "Выключить звук" : "Включить звук";
      unmuteBtn.setAttribute("aria-pressed", unmuted ? "true" : "false");
      if (p.activeHasAudio === true) {
        $("preview-badge").textContent = unmuted
          ? "Звук: MP3 → AAC (включён)"
          : "Звук: MP3 → AAC (выключен)";
      }
    }

    function resetMediaObjects() {
      if (p.audioPollTimer) {
        clearTimeout(p.audioPollTimer);
        p.audioPollTimer = null;
      }
      if (p.ws) { try { p.ws.close(); } catch (_err) {} p.ws = null; }
      if (p.objectUrl) { try { URL.revokeObjectURL(p.objectUrl); } catch (_err) {} p.objectUrl = null; }
      p.queue = [];
      p.sourceBuffer = null;
      p.startedMse = false;
      p.mediaSource = null;
    }

    async function teardownPreview(sendRelease = true) {
      const prevId = p.activeCameraId;
      const prevPreviewId = p.activePreviewId;
      p.activeCameraId = null;
      p.activePreviewId = null;
      p.activeHasAudio = null;
      p.fallbackAttempted = false;
      resetMediaObjects();
      const video = $("live-video");
      video.pause();
      video.muted = true;
      video.removeAttribute("src");
      video.load();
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
      p.previewSeq += 1;
      await teardownPreview(sendRelease);
    }

    function appendNextChunk() {
      const sb = p.sourceBuffer;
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
      if (p.queue.length === 0) {
        return;
      }
      try {
        sb.appendBuffer(p.queue.shift());
      } catch (_err) {
        p.queue = [];
      }
    }

    function startLinearPlayback(path, label) {
      const video = $("live-video");
      video.muted = true;
      syncUnmuteButton();
      video.src = path;
      video.play().catch(() => {});
      $("preview-telemetry").textContent = label;
    }

    function triggerFallback(info, video, seq) {
      if (seq !== p.previewSeq || p.fallbackAttempted) {
        return;
      }
      p.fallbackAttempted = true;
      if (p.ws) { try { p.ws.close(); } catch (_err) {} p.ws = null; }
      if (info.hls_path && canPlayNativeHls(video)) {
        startLinearPlayback(info.hls_path, "Транспорт: HLS native");
      } else {
        startLinearPlayback(info.mp4_path, "Транспорт: HTTP fMP4 fallback");
      }
    }

    function applyAudioUi(hasAudio) {
      p.activeHasAudio = hasAudio;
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

    function scheduleAudioProbe(cameraId, seq) {
      if (p.audioPollTimer) {
        clearTimeout(p.audioPollTimer);
      }
      p.audioPollTimer = setTimeout(async () => {
        p.audioPollTimer = null;
        if (seq !== p.previewSeq || p.activeCameraId !== cameraId) {
          return;
        }
        const data = await onRefreshCameras().catch(() => null);
        if (!data || seq !== p.previewSeq || p.activeCameraId !== cameraId) {
          return;
        }
        const updated = (data.cameras || []).find((x) => x.camera_id === cameraId);
        if (updated && updated.has_audio !== null && p.activeHasAudio === null) {
          applyAudioUi(Boolean(updated.has_audio));
        }
      }, 800);
    }

    function startMseStream(camera, info, video, codecs, seq) {
      const ms = new MediaSource();
      p.mediaSource = ms;
      p.queue = [];
      p.sourceBuffer = null;
      p.startedMse = false;
      p.objectUrl = URL.createObjectURL(ms);
      video.src = p.objectUrl;
      ms.addEventListener("sourceopen", () => {
        if (seq !== p.previewSeq || p.mediaSource !== ms) {
          return;
        }
        const wsUrl = new URL(info.ws_path, window.location.href);
        wsUrl.protocol = wsUrl.protocol === "https:" ? "wss:" : "ws:";
        const ws = new WebSocket(wsUrl.toString());
        ws.binaryType = "arraybuffer";
        p.ws = ws;
        ws.addEventListener("open", () => {
          if (seq === p.previewSeq && p.ws === ws) {
            ws.send(JSON.stringify({ type: "mse", value: codecs }));
          }
        });
        ws.addEventListener("message", (event) => {
          if (seq !== p.previewSeq || p.ws !== ws) {
            return;
          }
          if (typeof event.data === "string") {
            let msg;
            try {
              msg = JSON.parse(event.data);
            } catch (_err) {
              if (!p.startedMse) {
                triggerFallback(info, video, seq);
              }
              return;
            }
            if (msg.type === "mse" && msg.value && ms.readyState === "open" && !p.sourceBuffer) {
              let sb;
              try {
                sb = ms.addSourceBuffer(msg.value);
              } catch (_err) {
                triggerFallback(info, video, seq);
                return;
              }
              sb.mode = "segments";
              sb.addEventListener("updateend", appendNextChunk);
              p.sourceBuffer = sb;
              p.startedMse = true;
              applyAudioUi(msg.value.includes("mp4a"));
              if (p.activeHasAudio === null) {
                scheduleAudioProbe(camera.camera_id, seq);
              }
              $("preview-telemetry").textContent = `Транспорт: WS MSE (${msg.value})`;
              video.play().catch(() => {});
            } else if (msg.type === "error" && !p.startedMse) {
              triggerFallback(info, video, seq);
            }
            return;
          }
          p.queue.push(event.data);
          appendNextChunk();
        });
        ws.addEventListener("error", () => {
          if (seq === p.previewSeq && p.ws === ws && !p.startedMse) {
            triggerFallback(info, video, seq);
          }
        });
        ws.addEventListener("close", () => {
          if (seq === p.previewSeq && p.ws === ws && !p.startedMse) {
            triggerFallback(info, video, seq);
          }
        });
      }, { once: true });
    }

    async function openPreview(camera) {
      const seq = ++p.previewSeq;
      showError("cameras-error", "");
      await teardownPreview(true);
      if (seq !== p.previewSeq) {
        return;
      }
      $("preview-title").textContent = `Предпросмотр: ${camera.name}`;
      $("preview-badge").textContent = "Подключаем видеопоток…";
      show($("preview-panel"), true);
      $("preview-panel").scrollIntoView({ behavior: "instant", block: "nearest" });
      let info;
      try {
        info = await apiJson(`./api/v1/cameras/${encodeURIComponent(camera.camera_id)}/preview`, {
          method: "POST",
        });
      } catch (err) {
        if (seq === p.previewSeq) {
          await teardownPreview(false);
          showError("cameras-error", err.message);
        }
        return;
      }
      if (seq !== p.previewSeq) {
        if (info && info.preview_id) {
          await releasePreview(camera.camera_id, info.preview_id);
        }
        return;
      }
      p.activeCameraId = camera.camera_id;
      p.activePreviewId = info.preview_id || null;
      p.fallbackAttempted = false;
      const video = $("live-video");
      video.muted = true;
      const initialAudio = camera.has_audio !== null && camera.has_audio !== undefined
        ? Boolean(camera.has_audio)
        : (info.has_audio !== null && info.has_audio !== undefined ? Boolean(info.has_audio) : null);
      applyAudioUi(initialAudio);
      const picked = choosePreviewTransport(camera.has_audio !== false, info, video);
      if (picked.transport === "hls") {
        startLinearPlayback(info.hls_path, "Транспорт: HLS native");
      } else if (picked.transport === "mp4" || typeof MediaSource === "undefined") {
        startLinearPlayback(info.mp4_path, "Транспорт: HTTP fMP4 fallback");
      } else {
        startMseStream(camera, info, video, picked.codecs, seq);
        return;
      }
      if (initialAudio === null) {
        scheduleAudioProbe(camera.camera_id, seq);
      }
    }

    function bindEvents() {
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
      window.addEventListener("beforeunload", () => {
        if (p.ws) {
          p.ws.close();
        }
      });
    }

    bindEvents();
    window.__myhomePreview = {
      supportedMseCodecs,
      canPlayNativeHls,
      choosePreviewTransport,
      getState: () => ({
        activeCameraId: p.activeCameraId,
        activePreviewId: p.activePreviewId,
        startedMse: Boolean(p.startedMse),
        wsReadyState: p.ws ? p.ws.readyState : null,
        muted: Boolean($("live-video").muted),
        telemetry: ($("preview-telemetry") || {}).textContent || "",
      }),
    };
    return { openPreview, closePreview };
  };
})();
