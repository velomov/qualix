# qualix-web image: qualix (CLI + plugins) and qualix-web. Build from the repository root:
#
#   docker build -f qualix-web/Dockerfile -t qualix-web .
#   docker build -f qualix-web/Dockerfile --build-arg BASE_IMAGE=registry/your-toolchain:tag \
#                --build-arg QUALIX_UID=$(id -u) --build-arg QUALIX_GID=$(id -g) -t qualix-web .
#
# The tasks run inside this container, so the tools they call (compilers, cmake, cppcheck,
# pytest...) must be in BASE_IMAGE. BASE_IMAGE needs Python >= 3.9 with venv (Debian/Ubuntu:
# python3-venv) or the official python images.

ARG BASE_IMAGE=python:3.12-slim-bookworm

# -- frontend -------------------------------------------------------------------------------------
FROM node:26-bookworm-slim AS frontend
WORKDIR /src/qualix-web/frontend
COPY qualix-web/frontend/package.json qualix-web/frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY qualix-web/frontend/ ./
RUN npm run build

# -- runtime --------------------------------------------------------------------------------------
FROM ${BASE_IMAGE}
ARG QUALIX_UID=1000
ARG QUALIX_GID=1000
ARG QUALIX_EXTRAS="confluence,postgresql,mariadb"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PATH=/opt/qualix/bin:$PATH

USER root
RUN set -eux; \
    if command -v apt-get >/dev/null; then \
        apt-get update; \
        apt-get install -y --no-install-recommends tini git ca-certificates; \
        python3 -m venv --help >/dev/null 2>&1 || apt-get install -y --no-install-recommends python3-venv; \
        rm -rf /var/lib/apt/lists/*; \
    elif command -v apk >/dev/null; then \
        apk add --no-cache tini git ca-certificates; \
    fi; \
    command -v tini >/dev/null || command -v /sbin/tini >/dev/null

COPY qualix-core /src/qualix-core
COPY qualix-plugins /src/qualix-plugins
COPY qualix-cli /src/qualix-cli
COPY qualix-web /src/qualix-web
COPY --from=frontend /src/qualix-web/src/qualix_web/static /src/qualix-web/src/qualix_web/static
# All local packages in one pip call, so they satisfy each other's requirements
RUN set -eux; \
    python3 -m venv /opt/qualix; \
    /opt/qualix/bin/pip install "/src/qualix-core" /src/qualix-plugins/* \
        "/src/qualix-cli[${QUALIX_EXTRAS}]" /src/qualix-web; \
    rm -rf /src/qualix-core /src/qualix-plugins /src/qualix-cli /src/qualix-web; \
    qualix --version; qualix-web --version

# A non-root user owning the workspace (match the host owner of the mounted volume)
RUN set -eux; \
    if command -v groupadd >/dev/null; then \
        getent group "${QUALIX_GID}" >/dev/null || groupadd -g "${QUALIX_GID}" qualix; \
        getent passwd "${QUALIX_UID}" >/dev/null || \
            useradd -m -u "${QUALIX_UID}" -g "${QUALIX_GID}" -s /bin/sh qualix; \
    else \
        addgroup -g "${QUALIX_GID}" qualix 2>/dev/null || true; \
        adduser -D -u "${QUALIX_UID}" -G qualix qualix 2>/dev/null || true; \
    fi; \
    mkdir -p /work; chown "${QUALIX_UID}:${QUALIX_GID}" /work

USER ${QUALIX_UID}:${QUALIX_GID}
WORKDIR /work
VOLUME ["/work"]

ENV QUALIX_WEB_HOST=0.0.0.0 \
    QUALIX_WEB_PORT=8080 \
    QUALIX_WEB_CONFIG=/work/qualix.yaml \
    QUALIX_WEB_AUTH=local

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python3", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('QUALIX_WEB_PORT', '8080'), timeout=4)"]

LABEL org.opencontainers.image.title="qualix-web" \
      org.opencontainers.image.description="Qualix with its web interface: run quality tasks, follow them live, edit the configuration" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.source="https://github.com/tito97sp/qualix"

ENTRYPOINT ["tini", "--", "qualix-web"]
CMD ["serve"]
