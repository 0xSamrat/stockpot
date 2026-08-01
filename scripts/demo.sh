#!/usr/bin/env bash
# ONE COMMAND. `make demo` and the whole thing is running.
#
# Every step here exists because something went wrong without it during a real
# run on 31 Jul:
#
#   - a stale server held port 8000 and the new one died silently
#   - postgres was up but not READY, so migrations raced it
#   - the market was seeded from a previous take, so old auctions were showing
#   - the scheduler was not running, so bids landed and no winner was declared
#   - the brain was not running, so no surplus auction ever appeared
#
# A demo that needs several things started, where forgetting one produces no
# error at all, is the exact shape of an on-stage failure.
set -euo pipefail
cd "$(dirname "$0")/.."

PORT="${PORT:-8000}"
bold() { printf '\033[1m%s\033[0m\n' "$1"; }
ok()   { printf '  \033[32m✓\033[0m %s\n' "$1"; }
warn() { printf '  \033[33m!\033[0m %s\n' "$1"; }

bold ""
bold "  STOCKPOT — starting the demo"
echo

# --- 1. a stale server is the single most confusing failure ---------------
if ss -ltn 2>/dev/null | grep -q ":${PORT}\b"; then
  warn "port ${PORT} is in use — stopping the old server"
  for pid in $(ss -ltnp 2>/dev/null | grep ":${PORT}\b" \
               | grep -oP 'pid=\K[0-9]+' | sort -u); do
    kill "$pid" 2>/dev/null || true
  done
  sleep 2
  if ss -ltn 2>/dev/null | grep -q ":${PORT}\b"; then
    for pid in $(ss -ltnp 2>/dev/null | grep ":${PORT}\b" \
                 | grep -oP 'pid=\K[0-9]+' | sort -u); do
      kill -9 "$pid" 2>/dev/null || true
    done
    sleep 1
  fi
fi
ok "port ${PORT} is free"

# --- 2. database and redis, and WAIT for them ------------------------------
docker compose up -d >/dev/null 2>&1
for _ in $(seq 1 40); do
  pg=$(docker inspect -f '{{.State.Health.Status}}' stockpot-postgres 2>/dev/null || echo none)
  rd=$(docker inspect -f '{{.State.Health.Status}}' stockpot-redis 2>/dev/null || echo none)
  [ "$pg" = healthy ] && [ "$rd" = healthy ] && break
  sleep 1
done
if [ "${pg:-}" != healthy ] || [ "${rd:-}" != healthy ]; then
  echo "  postgres/redis did not come up. Try: docker compose logs" >&2
  exit 1
fi
ok "postgres + redis healthy"

# --- 3. schema -------------------------------------------------------------
uv run alembic upgrade head >/dev/null 2>&1
ok "database schema up to date"

# --- 4. a clean market, every time ----------------------------------------
# Re-seeding matters between takes: a demo showing auctions from the previous
# attempt looks broken and is impossible to narrate.
SEED_OUT=$(uv run python -m app.seed 2>&1)
ok "market seeded — 6 kitchens, 90 days of history"

# --- 5. the app: api + scheduler + brain, all in one process ---------------
echo
bold "  Open these:"
printf '    \033[1;36m%s\033[0m   %s\n' "http://localhost:${PORT}/judge" "type a shortage here"
printf '    \033[1;36m%s\033[0m        %s\n' "http://localhost:${PORT}/" "the live market"
echo
echo "  Try typing:  I just ran out of paneer"
echo
echo "$SEED_OUT" | grep -E "sk_stockpot_" | sed 's/^/  /' || true
echo
bold "  Ctrl-C to stop."
echo

exec uv run uvicorn app.main:app --port "$PORT" --log-level warning
