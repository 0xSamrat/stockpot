#!/usr/bin/env bash
# P4-06 — drive a full auction end to end with curl only. NO AGENTS.
#
# The Phase 4 gate: prove the engine before adding intelligence on top of it.
#
#   publish -> 3 bids -> close -> winner
#
# Usage:  make up && make migrate && make dev     (in another shell)
#         ./scripts/p4-06-auction.sh
set -euo pipefail

API="${API:-http://localhost:8000}"
PSQL="docker compose exec -T postgres psql -U stockpot -d stockpot -tAc"

bold() { printf '\n\033[1m%s\033[0m\n' "$1"; }

bold "0. Seed four restaurants and one item"
# Direct SQL: the connector (Phase 2) is what will do this for real.
# The inserts are wrapped in a CTE so the top-level statement is a SELECT --
# otherwise psql prints its "INSERT 0 1" command tag alongside the id.
new_restaurant() {
  $PSQL "WITH ins AS (INSERT INTO restaurants (name) VALUES ('$1') RETURNING id)
         SELECT id FROM ins;"
}

SELLER=$(new_restaurant 'Seller Kitchen')
B1=$(new_restaurant 'Cafe Alpha')
B2=$(new_restaurant 'Cafe Bravo')
B3=$(new_restaurant 'Cafe Charlie')
ITEM=$($PSQL "WITH ins AS (
                INSERT INTO items (restaurant_id, sku, name, unit, shelf_life_days)
                VALUES ('$SELLER', 'paneer', 'Paneer', 'kg', 5) RETURNING id)
              SELECT id FROM ins;")
echo "seller=$SELLER item=$ITEM"

bold "1. Publish a SURPLUS listing — 15kg of paneer, reserve Rs1,000"
LISTING=$(curl -sS -X POST "$API/exchange/listings" \
  -H 'content-type: application/json' \
  -d "{\"restaurant_id\":\"$SELLER\",\"kind\":\"SURPLUS\",\"item_id\":\"$ITEM\",
       \"qty\":\"15\",\"unit\":\"kg\",\"reserve_minor\":100000,
       \"closes_in_seconds\":300}" | tee /dev/stderr | jq -r .listing_id)

bold "2. Three buyers bid — ascending, so the highest should win"
for pair in "$B1:110000" "$B2:130000" "$B3:120000"; do
  RID="${pair%%:*}"; PRICE="${pair##*:}"
  curl -sS -X POST "$API/exchange/listings/$LISTING/bids" \
    -H 'content-type: application/json' \
    -d "{\"restaurant_id\":\"$RID\",\"price_minor\":$PRICE,\"qty\":\"15\"}" \
    | jq -c '{bid_id, restaurant_id, price_minor, status}'
done

bold "3. A bid below the reserve must be refused (expect HTTP 422)"
curl -sS -o /tmp/stockpot-reject.json -w 'HTTP %{http_code}\n' \
  -X POST "$API/exchange/listings/$LISTING/bids" \
  -H 'content-type: application/json' \
  -d "{\"restaurant_id\":\"$B1\",\"price_minor\":50000,\"qty\":\"15\"}" || true
jq -c .detail /tmp/stockpot-reject.json

bold "4. The seller cannot bid on their own listing (expect HTTP 422)"
curl -sS -o /tmp/stockpot-own.json -w 'HTTP %{http_code}\n' \
  -X POST "$API/exchange/listings/$LISTING/bids" \
  -H 'content-type: application/json' \
  -d "{\"restaurant_id\":\"$SELLER\",\"price_minor\":900000,\"qty\":\"15\"}" || true
jq -c .detail /tmp/stockpot-own.json

bold "5. Close the auction"
curl -sS -X POST "$API/exchange/listings/$LISTING/close" | jq .

bold "6. Final bid ladder — one won, the rest lost"
curl -sS "$API/exchange/listings/$LISTING/bids" \
  | jq -c '.[] | {restaurant_id, price_minor, status}'

bold "7. The listing itself"
curl -sS "$API/exchange/listings/$LISTING" | jq -c '{status, winner_bid_id}'

bold "8. Closing again is harmless (idempotent)"
curl -sS -X POST "$API/exchange/listings/$LISTING/close" | jq -c '{status, reason}'

bold "DONE — publish -> 3 bids -> close -> winner, no agents involved"
