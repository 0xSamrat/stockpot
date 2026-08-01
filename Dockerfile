# The API, for Fly.
#
# Multi-stage so the runtime image carries no build tools. `uv` installs from
# the lockfile, so a deploy gets the exact versions the tests ran against.

FROM python:3.13-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# Dependencies first, in their own layer: application code changes on every
# deploy, dependencies almost never do.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-dev

COPY . .
RUN uv sync --frozen --no-dev


FROM python:3.13-slim AS runtime

# Not root. A container that is rooted by a bug should not also be root.
RUN useradd --create-home --uid 10001 stockpot

WORKDIR /app
COPY --from=builder --chown=stockpot:stockpot /app /app

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

USER stockpot
EXPOSE 8000

# ⚠️ ONE WORKER, ON PURPOSE.
#
# This process holds in-memory state that a second worker would silently
# break: the SSE broadcaster fans one Redis reader out to every connected
# browser, and the webhook replay guard is an in-process dict. With two
# workers, half the browsers would miss half the market and a replayed 👍
# could be processed twice.
#
# Scaling out means moving both to Redis first. Until then, one worker is
# correctness, not laziness.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
