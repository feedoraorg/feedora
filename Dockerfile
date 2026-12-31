# syntax=docker/dockerfile:1

FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

# Built once, on the build machine: its output is the same for every platform.
FROM --platform=$BUILDPLATFORM node:22-trixie-slim AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY frontend/ ./
# The build reads the version from it (vite.config.ts), or from
# FEEDORA_VERSION when CI passes an edge image's (X.Y.Z-edge.N).
COPY backend/pyproject.toml /backend/
ARG FEEDORA_VERSION=
RUN npm run build

FROM python:3.13-slim-trixie AS backend
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
# The dependencies first, so a code change reuses their layer.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=backend/pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=backend/uv.lock,target=uv.lock \
    uv sync --locked --no-dev --no-install-project
COPY backend/ ./
# Inside the package, where the app looks for it, so the wheel carries it.
COPY --from=frontend /frontend/dist feedora/static
# An edge image's version, which the server reports in place of
# pyproject.toml's (feedora/core/version.py).
ARG FEEDORA_VERSION=
RUN if [ -n "$FEEDORA_VERSION" ]; then printf '%s\n' "$FEEDORA_VERSION" > feedora/build-version; fi
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

FROM python:3.13-slim-trixie
LABEL org.opencontainers.image.source="https://github.com/feedoraorg/feedora" \
      org.opencontainers.image.description="A personal, self-hosted news reader" \
      org.opencontainers.image.licenses="AGPL-3.0-only"
# A fixed ID, so a bind-mounted /data can be given to it: chown 1000:1000. No
# setuid or setgid file is left, so no process in the container can gain
# privileges, whatever the compose file drops.
RUN useradd --uid 1000 --user-group --no-create-home --shell /usr/sbin/nologin feedora \
    && mkdir /data \
    && chown feedora:feedora /data \
    && find / -xdev -type f -perm /6000 -exec chmod ug-s {} +
COPY --from=backend /app/.venv /app/.venv
# The bytecode is compiled at build time and the root filesystem is read-only.
# SQLite's temporary files, as large as the database when it is compacted, go to
# the data's disk: /tmp is in memory in a read-only container.
ENV PATH=/app/.venv/bin:$PATH \
    SQLITE_TMPDIR=/data \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
USER feedora
EXPOSE 7755
# The start period leaves time for migrations; checks run every 2 s during it.
# The module, not the feedora command, which loads the whole app.
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --start-interval=2s \
    CMD ["python", "-m", "feedora.healthcheck"]
CMD ["feedora", "serve"]
