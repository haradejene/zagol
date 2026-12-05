# One image for api and worker (ARCHITECTURE section 11).
# Targets: `prod` (default, runtime deps only) and `dev` (adds dev tools for tests/lint in-container).

ARG PYTHON_IMAGE=python:3.12-slim-bookworm
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.12

FROM ${UV_IMAGE} AS uv

# ------------------------------------------------------------------ base: system libraries
FROM ${PYTHON_IMAGE} AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    VIRTUAL_ENV=/app/.venv \
    PATH="/app/.venv/bin:${PATH}"

# tesseract (amh/tir/eng) for the OCR fallback; Pango/HarfBuzz for WeasyPrint;
# fonts-noto-core provides Noto Sans Ethiopic for Ge'ez in packs.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-amh tesseract-ocr-tir tesseract-ocr-eng \
      libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
      fonts-noto-core fontconfig \
 && fc-cache -f \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 10001 zagol \
 && useradd --system --uid 10001 --gid zagol --home-dir /app --shell /usr/sbin/nologin zagol

COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app

# ------------------------------------------------------------------ prod
FROM base AS prod
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project
COPY alembic.ini ./
COPY app ./app
COPY scripts ./scripts
COPY data ./data
COPY models ./models
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev
USER zagol
EXPOSE 8000
# --no-access-log: access logs carry client IPs (hard rule 2). --no-server-header: less fingerprinting.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--no-access-log", "--no-server-header", "--no-proxy-headers"]

# ------------------------------------------------------------------ dev
FROM prod AS dev
USER root
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen
USER zagol
