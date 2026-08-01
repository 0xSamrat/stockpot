#!/usr/bin/env bash
# Clear accumulated passkey state for a sandbox customer.
#
# WHY THIS EXISTS: repeated sandbox testing enrols multiple passkeys against
# the same test card on the same device, and Visa eventually refuses with
#
#     PASSKEY_REG_FAILED  "Request failed with status code 400"
#     (Visa's own page says "We couldn't create a passkey at this time")
#
# Confirmed by Prava support, 30 Jul 2026: deleting the enrolled card retires
# the network token and clears the enrolment state. Switching to a different
# test card works too.
#
# Cost us roughly an hour before we knew. Run this the moment a passkey starts
# failing rather than debugging your own code.
#
# Usage:
#   ./scripts/prava-reset-card.sh <customer_id>            # list their cards
#   ./scripts/prava-reset-card.sh <customer_id> <card_id>  # delete one
#
# customer_id is the `user_id` you passed at session creation.
set -euo pipefail

cd "$(dirname "$0")/.."
set -a; . ./.env; set +a

: "${PRAVA_SECRET_KEY:?PRAVA_SECRET_KEY missing from .env}"
: "${PRAVA_BASE_URL:?PRAVA_BASE_URL missing from .env}"

CUSTOMER="${1:?usage: ./scripts/prava-reset-card.sh <customer_id> [card_id]}"
CARD="${2:-}"

if [ -z "$CARD" ]; then
  echo "Cards for customer '$CUSTOMER':"
  curl -sS --max-time 25 \
    -H "Authorization: Bearer $PRAVA_SECRET_KEY" \
    "$PRAVA_BASE_URL/v1/cards?customer_id=${CUSTOMER}" \
    | python3 -m json.tool
  echo
  echo "To delete:  ./scripts/prava-reset-card.sh $CUSTOMER <card_id>"
  exit 0
fi

echo "Deleting card $CARD for customer $CUSTOMER ..."
curl -sS --max-time 25 -X POST "$PRAVA_BASE_URL/v1/deleteCard" \
  -H "Authorization: Bearer $PRAVA_SECRET_KEY" \
  -H 'Content-Type: application/json' \
  -d "{\"customer_id\":\"${CUSTOMER}\",\"card_id\":\"${CARD}\",\"reason\":\"CUSTOMER_CONFIRMED\"}" \
  | python3 -m json.tool
echo
echo "Done. Retry with ./scripts/prava-passkey-test.sh"
