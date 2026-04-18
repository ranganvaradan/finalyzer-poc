# ---- builder ----------------------------------------------------------------
FROM python:3.11-slim AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install build deps for psycopg2 (postgres driver) + generic build tools.
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
COPY backend ./backend

# Install into an isolated venv we can copy to the runtime image.
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install ".[postgres]"

# ---- runtime ----------------------------------------------------------------
FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    LLM_MODE=mock \
    DATABASE_URL=sqlite:////data/finalyzer.sqlite \
    OUTPUT_DIR=/app/out \
    LLM_LOG_DIR=/app/runs/llm_responses \
    DATA_DIR=/app/data \
    PROJECT_ROOT=/app

# Runtime system libs for psycopg2.
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY backend ./backend
COPY data ./data
COPY pyproject.toml ./

# Writable dirs for SQLite + generated output.
RUN mkdir -p /data /app/out /app/runs \
    && useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /data /app

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -fsS http://localhost:8000/health || exit 1

# Seed the DB on startup then launch the API. Seeding is idempotent.
CMD ["sh", "-c", "finalyzer-lite seed && uvicorn finalyzer.api:app --host 0.0.0.0 --port 8000"]
