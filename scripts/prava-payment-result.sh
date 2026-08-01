#!/usr/bin/env bash
# Read back the outcome of a Prava session after the passkey step.
#
# Records the real response into tests/fixtures/prava/ — CLAUDE.md rule 4. The
# adapter is built against what the API actually returns, never against their
# prose docs, which have been wrong six times so far.
#
# Usage:  ./scripts/prava-payment-result.sh ses_01ABC...
set -euo pipefail

cd "$(dirname "$0")/.."
set -a; . ./.env; set +a

SESSION="${1:?usage: ./scripts/prava-payment-result.sh <session_id>}"
OUT="tests/fixtures/prava/payment-result-${SESSION}.json"

curl -sS --max-time 25 \
  -H "Authorization: Bearer $PRAVA_SECRET_KEY" \
  "$PRAVA_BASE_URL/v1/sessions/${SESSION}/payment-result" \
  | python3 -c '
import json, sys
d = json.load(sys.stdin)
print(json.dumps(d, indent=2))
' | tee "$OUT"

echo
echo "Recorded to $OUT"
echo
echo "status should be one of: completed | pending | awaiting_result | failed"
echo "On success, line_items carry: token, dynamic_cvv, expiry_month, expiry_year"
