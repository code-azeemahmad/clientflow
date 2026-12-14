# syntax=docker/dockerfile:1
# ClientFlow API image (FastAPI + Celery share this image; the command differs per service).
# Base images are pinned by multi-arch digest (amd64 + arm64); bump tag and digest together.

ARG PYTHON_IMAGE=python:3.14-slim@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af

FROM ${UV_IMAGE} AS uv

# ---- builder: resolve the locked environment -------------------------------------------
FROM ${PYTHON_IMAGE} AS builder

COPY --from=uv /uv /usr/local/bin/uv

# UV_NO_BUILD: wheels only, so no third-party build scripts run during the image build.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_DEV=1 \
    UV_NO_BUILD=1 \
    UV_PYTHON_DOWNLOADS=0

WORKDIR /app

# Dependencies first (cached until pyproject.toml / uv.lock change).
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-install-project

COPY pyproject.toml uv.lock .python-version ./
COPY app/ ./app/

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen

# Migrations ship in the image: production runs them from a one-off container (owner DSN).
COPY alembic.ini ./
COPY alembic/ ./alembic/

# ---- dev: local compose only (compose.dev.yml `target: dev`) ---------------------------
# Adds dev dependencies and uv; source is bind-mounted over /app/app and reloaded on change.
FROM builder AS dev

ENV UV_NO_DEV=0 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen

RUN groupadd --system --gid 10001 clientflow \
    && useradd --system --uid 10001 --gid clientflow --no-create-home --shell /usr/sbin/nologin clientflow

USER clientflow

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload", "--reload-dir", "app", "--no-access-log"]

# ---- runtime: no uv, no build tools, non-root ------------------------------------------
FROM ${PYTHON_IMAGE} AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

RUN groupadd --system --gid 10001 clientflow \
    && useradd --system --uid 10001 --gid clientflow --no-create-home --shell /usr/sbin/nologin clientflow

WORKDIR /app

# Owned by root and read-only for the app user: the process cannot modify its own code.
COPY --from=builder /app /app

USER clientflow

EXPOSE 8000

# Healthchecks are defined per service in compose: workers/beat share this image.
# Access lines come from RequestContextMiddleware (JSON, request id, no query string).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header", "--no-access-log"]
