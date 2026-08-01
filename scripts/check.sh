#!/usr/bin/env bash
# Pre-flight. Run it BEFORE recording, not after.
#
# Every line here is something that has actually been wrong at least once.
set -uo pipefail
cd "$(dirname "$0")/.."

PORT="${PORT:-8000}"
pass=0; fail=0
ok()   { printf '  \033[32m✓\033[0m %s\n' "$1"; pass=$((pass+1)); }
bad()  { printf '  \033[31m✗\033[0m %s\n' "$1"; fail=$((fail+1)); }

printf '\n\033[1m  Pre-flight\033[0m\n\n'

docker inspect -f '{{.State.Health.Status}}' stockpot-postgres 2>/dev/null | grep -q healthy \
  && ok "postgres healthy" || bad "postgres is not healthy — run: make up"
docker inspect -f '{{.State.Health.Status}}' stockpot-redis 2>/dev/null | grep -q healthy \
  && ok "redis healthy" || bad "redis is not healthy — run: make up"

H=$(curl -sS -m 5 "localhost:${PORT}/health" 2>/dev/null || echo '{}')
echo "$H" | grep -q '"status": *"ok"' && ok "app answering on :${PORT}" \
  || bad "app is not answering on :${PORT} — run: make demo"

Q() { docker compose exec -T postgres psql -U stockpot -d stockpot -tAc "$1" 2>/dev/null | tr -d ' '; }
# ⚠️ Counts SEEDED kitchens only (auth_user_id IS NULL). Counting every row
# would let real signups paper over a missing demo kitchen: six people sign
# up, the count reads 6, and the market you are about to demo is empty.
[ "$(Q 'SELECT count(*) FROM restaurants WHERE auth_user_id IS NULL')" -ge 6 ] 2>/dev/null \
  && ok "6 kitchens seeded" || bad "market not seeded — run: make reset"
[ "$(Q 'SELECT count(*) FROM usage_daily')" -gt 100 ] 2>/dev/null \
  && ok "trading history present" || bad "no history — run: make reset"
[ "$(Q "SELECT count(*) FROM restaurants WHERE name='Judge''s Cafe'")" = "1" ] 2>/dev/null \
  && ok "Judge's Cafe exists (judge mode needs it BY NAME)" \
  || bad "Judge's Cafe missing — judge mode will 503"

STUCK=$(Q "SELECT count(*) FROM listings WHERE status='open' AND closes_at < now()")
[ "${STUCK:-0}" = "0" ] \
  && ok "no auctions stuck open" \
  || bad "${STUCK} auctions overdue and still open — is the scheduler running?"

grep -q "ENCRYPTION_KEY=." .env 2>/dev/null \
  && ok "encryption key set" || bad "ENCRYPTION_KEY missing — POS tokens cannot be stored"

curl -sS -m 8 "localhost:${PORT}/judge/items" 2>/dev/null | grep -q '"items"' \
  && ok "judge mode responding" || bad "judge mode not responding"

# ⚠️ WHICH BRAIN IS ACTUALLY RUNNING?
#
# Recording a demo in the wrong mode is silent and unrecoverable — you find out
# when you watch it back. Worse, `rules` is a TEST DOUBLE, and narrating it as
# an AI is the kind of claim that unravels in Q&A.
MODE=$(curl -sS -m 8 "localhost:${PORT}/health" 2>/dev/null \
  | python3 -c "import sys,json; print(json.load(sys.stdin).get('agent_mode','?'))" 2>/dev/null)
case "$MODE" in
  tools)  ok "agents: asking checks out loud (AGENT_MODE=tools)" ;;
  single) ok "agents: one model call (AGENT_MODE=single) — no visible tool calls" ;;
  rules)  bad "agents: RULES ONLY — a test double, not an AI. Say so if you record this." ;;
  *)      bad "could not read the agent mode" ;;
esac

printf '\n  %s passed, %s failed\n\n' "$pass" "$fail"
[ "$fail" -eq 0 ] || exit 1
