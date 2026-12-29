# syntax=docker/dockerfile:1
ARG TARGETARCH
FROM alexxit/go2rtc:1.9.15@sha256:e098de5c2f8040dc3d4784ed2d5cfdac3b0979f9349afe587ef6a670a14b9f4d AS go2rtc

FROM python:3.14.7-slim-bookworm@sha256:82bc3c539b8813ada9d68c63b40158fa002f7f33de9bf3312a3dfdc0620dff56 AS wheels
WORKDIR /build
COPY bridge/packaging/requirements-build.lock bridge/packaging/requirements-runtime.lock ./
RUN python -m pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements-build.lock \
    && python -c 'from pathlib import Path; w,s,t=[],[],None; [((t:=s if l.strip().lower().startswith("http-ece==") else w) if l.strip() and not l.strip().startswith(("#","--hash=")) else None, (w if t is None else t).append(l)) for l in Path("requirements-runtime.lock").read_text(encoding="utf-8").splitlines()]; assert any(x.lower().startswith("http-ece==") for x in s); Path("/tmp/rw.lock").write_text("\n".join(w)+"\n"); Path("/tmp/rs.lock").write_text("\n".join(s)+"\n")' \
    && python -m pip download --no-cache-dir --require-hashes --only-binary=:all: --no-deps -r /tmp/rw.lock -d /wheels \
    && python -m pip wheel --no-cache-dir --require-hashes --no-deps --no-build-isolation --no-binary=http-ece -r /tmp/rs.lock -w /wheels \
    && rm -f /tmp/rw.lock /tmp/rs.lock \
    && test -z "$(find /wheels -maxdepth 1 -type f ! -name '*.whl')"
COPY pyproject.toml MANIFEST.in LICENSE /core-src/
COPY custom_components/elektronny_gorod/_core/ /core-src/custom_components/elektronny_gorod/_core/
RUN python -m pip wheel --no-cache-dir --no-build-isolation --no-deps --wheel-dir /wheels /core-src
COPY bridge/pyproject.toml ./
COPY bridge/src/ ./src/
RUN python -m pip wheel --no-cache-dir --no-build-isolation --no-deps --wheel-dir /wheels .

FROM python:3.14.7-slim-bookworm@sha256:82bc3c539b8813ada9d68c63b40158fa002f7f33de9bf3312a3dfdc0620dff56 AS runtime
ARG BUILD_VERSION=0.1.0
ARG FFMPEG_DEB_VERSION=7:5.1.9-0+deb12u1
LABEL org.opencontainers.image.title="Dom.ru and Elektronny Gorod Bridge" \
      org.opencontainers.image.description="Standalone Dom.ru and Elektronny Gorod RTSP, intercom, Telegram, and HA companion media bridge" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.version="${BUILD_VERSION}" \
      io.hass.version="${BUILD_VERSION}" \
      io.hass.type="app"
RUN apt-get update \
    && apt-get install --no-install-recommends -y "ffmpeg=${FFMPEG_DEB_VERSION}" \
    && apt-mark hold ffmpeg \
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
