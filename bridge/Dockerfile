# syntax=docker/dockerfile:1
ARG TARGETARCH
ARG GO2RTC_IMAGE=alexxit/go2rtc:latest-slim
FROM ${GO2RTC_IMAGE} AS go2rtc

FROM python:3.14-slim-bookworm AS wheels
WORKDIR /build
COPY pyproject.toml MANIFEST.in LICENSE /core-src/
COPY custom_components/elektronny_gorod/_core/ /core-src/custom_components/elektronny_gorod/_core/
COPY bridge/pyproject.toml ./
COPY bridge/src/ ./src/
RUN python -m pip wheel --no-cache-dir --wheel-dir /wheels /core-src ".[fcm]"

FROM python:3.14-slim-bookworm AS runtime
ARG BUILD_VERSION=0.1.0
LABEL org.opencontainers.image.title="Dom.ru and Elektronny Gorod Bridge" \
      org.opencontainers.image.description="Standalone Dom.ru and Elektronny Gorod RTSP, intercom, Telegram, and HA companion media bridge" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.version="${BUILD_VERSION}" \
      io.hass.version="${BUILD_VERSION}" \
      io.hass.type="app"
RUN apt-get update \
    && apt-get install --no-install-recommends -y ffmpeg \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 1000 bridge \
    && useradd --uid 1000 --gid bridge --no-create-home --home-dir /data bridge \
    && install -d -o bridge -g bridge -m 0700 /data
COPY --from=go2rtc /usr/local/bin/go2rtc /usr/local/bin/go2rtc
COPY --from=wheels /wheels/ /wheels/
RUN python -m pip install --no-cache-dir --no-index --no-deps /wheels/*.whl \
    && python -m pip check \
    && rm -rf /wheels
COPY bridge/packaging/container_entrypoint.py /usr/local/lib/myhome-bridge/container_entrypoint.py
COPY bridge/packaging/licenses/LICENSE /usr/share/doc/myhome-bridge/LICENSE
COPY bridge/packaging/licenses/go2rtc-LICENSE /usr/share/doc/go2rtc/LICENSE
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    BRIDGE_DATA_DIR=/data \
    BRIDGE_RUNTIME_DIR=/tmp/myhome-bridge-runtime \
    BRIDGE_GO2RTC_BINARY=/usr/local/bin/go2rtc \
    BRIDGE_HTTP_BIND=0.0.0.0:8080 \
    BRIDGE_MODE=standalone
USER 1000:1000
WORKDIR /data
VOLUME ["/data"]
EXPOSE 8080/tcp 8554/tcp
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/v1/health', timeout=3).close()"]
ENTRYPOINT ["python", "/usr/local/lib/myhome-bridge/container_entrypoint.py"]
CMD ["myhome-bridge"]

FROM runtime AS runtime-amd64
LABEL io.hass.arch="amd64"

FROM runtime AS runtime-arm64
LABEL io.hass.arch="aarch64"

FROM runtime-${TARGETARCH} AS ha-app
USER 0:0
ENV BRIDGE_HA_APP=1 \
    BRIDGE_MODE=ha_companion
HEALTHCHECK NONE

FROM runtime-${TARGETARCH} AS final
