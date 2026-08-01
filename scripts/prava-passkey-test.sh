#!/usr/bin/env bash
# P0-05 — prove a passkey works on the machine you will demo from.
#
# Creates a real Prava sandbox session and prints the URL to open. The page is
# hosted on Prava's own domain, so this needs NO tunnel and NO Allowed Domains
# entry. That is only required later, when we embed the flow in our own app
# (P0-08).
#
# Sessions expire after 15 minutes. Re-run this for a fresh one.
#
# Usage:  ./scripts/prava-passkey-test.sh
set -euo pipefail

cd "$(dirname "$0")/.."
set -a; . ./.env; set +a

: "${PRAVA_SECRET_KEY:?PRAVA_SECRET_KEY missing from .env}"
: "${PRAVA_BASE_URL:?PRAVA_BASE_URL missing from .env}"

AMOUNT="${1:-1400.00}"
CURRENCY="${CURRENCY:-INR}"

read -r -d '' BODY <<JSON || true
{
  "user_id": "stockpot-passkey-test",
  "user_email": "${PRAVA_TEST_EMAIL:-owner@stockpot.local}",
  "total_amount": "${AMOUNT}",
  "currency": "${CURRENCY}",
  "description": "Stockpot passkey check",
  "purchase_context": [{
    "merchant_details": {
      "name": "Stockpot",
      "url": "https://stockpot.example.com",
      "country_code_iso2": "IN",
      "category_code": "5499"
    },
    "product_details": [{
      "description": "Paneer 15kg (surplus trade)",
      "unit_price": "${AMOUNT}",
      "quantity": 1
    }],
    "effective_until_minutes": 15
  }]
}
JSON

RESP=$(curl -sS --max-time 25 -X POST "$PRAVA_BASE_URL/v1/sessions" \
  -H "Authorization: Bearer $PRAVA_SECRET_KEY" \
  -H 'Content-Type: application/json' \
  -d "$BODY")

SESSION=$(printf '%s' "$RESP" | python3 -c 'import json,sys; print(json.load(sys.stdin)["session_id"])')
URL=$(printf '%s' "$RESP" | python3 -c 'import json,sys; print(json.load(sys.stdin)["iframe_url"])')
EXPIRES=$(printf '%s' "$RESP" | python3 -c 'import json,sys; print(json.load(sys.stdin)["expires_at"])')

cat <<EOF

  Session : $SESSION
  Expires : $EXPIRES  (15 minutes — re-run this script if it lapses)

  OPEN THIS in the browser you will demo from:

    $URL

  Then:
    1. Enter a sandbox test card from tests/fixtures/prava/test-cards.json
         4622943123137789   CVV 757   exp 12/27

    2. When it asks for a 6-digit OTP "sent to your phone/email":

         TYPE  456789

       NOTHING IS EVER SENT. Sandbox uses a fixed code. Do not sit waiting
       for a text message.

    3. Approve with your fingerprint / Face ID / security key
    4. Come back here and run:

         ./scripts/prava-payment-result.sh $SESSION

  If step 2 never prompts you, the passkey does not work on this machine and
  Prava has no fallback. That is the single thing most likely to sink the demo,
  so find out now.

EOF
