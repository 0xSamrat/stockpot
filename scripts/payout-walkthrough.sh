#!/usr/bin/env bash
#
# Drive a seller's money from "sold something" to "in their bank", with curl
# only, against the running API.
#
#   ./scripts/payout-walkthrough.sh
#
# Proves the things worth proving:
#   * a sale becomes money owed, minus the 2.8% fee
#   * cashing out raises ONE payout, and pressing it twice sends nothing more
#   * a kitchen CANNOT mark its own payout paid
#   * an operator can, and the seller then sees the bank reference
#   * a failed transfer puts the money back rather than losing it
#
# Same spirit as scripts/p4-06-auction.sh: if it does not run green, the
# feature is not done.

set -euo pipefail

API="${API:-http://localhost:8000}"
SERVICE_KEY="${STOCKPOT_SERVICE_KEY:-$(grep -E '^SERVICE_KEY=' .env | cut -d= -f2-)}"
USER_ID="${USER_ID:-$(uuidgen)}"

bold() { printf '\n\033[1m%s\033[0m\n' "$*"; }
ok()   { printf '  \033[32m✓\033[0m %s\n' "$*"; }
bad()  { printf '  \033[31m✗\033[0m %s\n' "$*"; exit 1; }

svc=(-H "X-Service-Key: ${SERVICE_KEY}" -H "X-Auth-User: ${USER_ID}")
op=(-H "X-Service-Key: ${SERVICE_KEY}")
json=(-H "Content-Type: application/json")

jqr() { python3 -c "import json,sys;d=json.load(sys.stdin);print(d$1)"; }

RESTAURANT=""

# ⚠️ CLEAN UP EVEN WHEN A STEP FAILS. The first run of this script died at
# step 10 on a real bug and left its kitchen behind — which then broke two
# unit tests that count rows in `payout_accounts`. A debugging script that
# poisons the test database is worse than no script.
cleanup() {
  [ -n "$RESTAURANT" ] || return 0
  docker exec -i stockpot-postgres psql -U stockpot -d stockpot -q <<SQL
DELETE FROM ledger_entries  WHERE restaurant_id = '$RESTAURANT';
DELETE FROM payouts         WHERE restaurant_id = '$RESTAURANT';
DELETE FROM payout_accounts WHERE restaurant_id = '$RESTAURANT';
DELETE FROM restaurants     WHERE id = '$RESTAURANT';
SQL
}
trap cleanup EXIT

bold "0. a kitchen for this run"
curl -sf "${svc[@]}" "${json[@]}" -X POST "$API/kitchens" \
  -d '{"name":"Payout Walkthrough Cafe"}' > /tmp/sp-kitchen.json
RESTAURANT=$(jqr "['restaurant_id']" < /tmp/sp-kitchen.json)
ok "kitchen $RESTAURANT"

bold "1. nothing earned yet"
curl -sf "${svc[@]}" "$API/payouts/balance" > /tmp/sp-bal.json
OWED=$(jqr "['owed_minor']" < /tmp/sp-bal.json)
[ "$OWED" = "0" ] && ok "owed ₹0" || bad "expected 0, got $OWED"

bold "2. a sale lands on the ledger"
# The charge path writes these three rows. Doing it directly keeps this script
# about payouts rather than re-running a whole auction.
docker exec -i stockpot-postgres psql -U stockpot -d stockpot -q <<SQL
INSERT INTO ledger_entries (restaurant_id, direction, amount_minor, currency, kind, memo)
VALUES ('$RESTAURANT', 'credit', 100000, 'INR', 'sale_payable', 'sold 10kg paneer'),
       ('$RESTAURANT', 'debit',    2800, 'INR', 'fee',          'Stockpot fee, 2.8% of this sale');
SQL
curl -sf "${svc[@]}" "$API/payouts/balance" > /tmp/sp-bal.json
OWED=$(jqr "['owed_minor']" < /tmp/sp-bal.json)
EARNED=$(jqr "['earned_minor']" < /tmp/sp-bal.json)
FEES=$(jqr "['fees_minor']" < /tmp/sp-bal.json)
[ "$EARNED" = "100000" ] || bad "earned should be 100000, got $EARNED"
[ "$FEES" = "2800" ]     || bad "fee should be 2800, got $FEES"
[ "$OWED" = "97200" ]    || bad "owed should be 97200, got $OWED"
ok "earned ₹1000.00, fee ₹28.00, owed ₹972.00"

bold "3. cashing out is refused with nowhere to send it"
CODE=$(curl -s -o /tmp/sp-err.json -w '%{http_code}' "${svc[@]}" -X POST "$API/payouts/cash-out")
[ "$CODE" = "409" ] && ok "409: $(jqr "['detail']" < /tmp/sp-err.json)" || bad "expected 409, got $CODE"

bold "4. tell it where the money goes"
curl -sf "${svc[@]}" "${json[@]}" -X PUT "$API/payouts/account" \
  -d '{"method":"bank","account_name":"Payout Walkthrough Cafe","account":"50100412345678","ifsc":"HDFC0001234"}' \
  > /tmp/sp-acct.json
MASKED=$(jqr "['masked']" < /tmp/sp-acct.json)
[ "$MASKED" = "••••5678" ] || bad "expected masked account, got $MASKED"
grep -q "50100412345678" /tmp/sp-acct.json && bad "THE ACCOUNT NUMBER CAME BACK IN THE RESPONSE"
ok "saved as $MASKED, and the full number is not in the response"

bold "5. cash out"
curl -sf "${svc[@]}" -X POST "$API/payouts/cash-out" > /tmp/sp-out.json
PAYOUT=$(jqr "['payout']['id']" < /tmp/sp-out.json)
AMOUNT=$(jqr "['payout']['amount_minor']" < /tmp/sp-out.json)
STATUS=$(jqr "['payout']['status']" < /tmp/sp-out.json)
AUTOMATIC=$(jqr "['payout']['automatic']" < /tmp/sp-out.json)
[ "$AMOUNT" = "97200" ]   || bad "expected 97200, got $AMOUNT"
[ "$STATUS" = "pending" ] || bad "expected pending, got $STATUS"
[ "$AUTOMATIC" = "False" ] || bad "the manual rail must not claim to be automatic"
ok "payout $PAYOUT for ₹972.00, pending, and honest that a person sends it"

bold "6. pressing it again sends nothing more"
curl -sf "${svc[@]}" -X POST "$API/payouts/cash-out" > /tmp/sp-out2.json
RAISED=$(jqr "['raised']" < /tmp/sp-out2.json)
[ "$RAISED" = "False" ] || bad "a second press raised another payout"
COUNT=$(curl -sf "${svc[@]}" "$API/payouts" | python3 -c 'import json,sys;print(len(json.load(sys.stdin)))')
[ "$COUNT" = "1" ] || bad "expected 1 payout, found $COUNT"
ok "$(jqr "['detail']" < /tmp/sp-out2.json)"

bold "7. the kitchen CANNOT mark its own payout paid"
CODE=$(curl -s -o /tmp/sp-403.json -w '%{http_code}' "${json[@]}" \
  -H "X-Auth-User: ${USER_ID}" \
  -X POST "$API/admin/payouts/$PAYOUT/mark-paid" -d '{"reference":"I PAID MYSELF"}')
[ "$CODE" = "403" ] && ok "403: $(jqr "['detail']" < /tmp/sp-403.json)" || bad "expected 403, got $CODE"

bold "8. the operator's worklist"
curl -sf "${op[@]}" "$API/admin/payouts/due" > /tmp/sp-due.json
grep -q "50100412345678" /tmp/sp-due.json && bad "THE WORKLIST LEAKED THE ACCOUNT NUMBER"
ok "$(python3 -c "
import json
d=[x for x in json.load(open('/tmp/sp-due.json')) if x['payout_id']=='$PAYOUT']
print(f\"{d[0]['restaurant']} — {d[0]['amount_minor']/100:.2f} to {d[0]['destination_masked']}\")
")"

bold "9. a transfer that fails gives the money back"
curl -sf "${op[@]}" "${json[@]}" -X POST "$API/admin/payouts/$PAYOUT/mark-failed" \
  -d '{"reason":"account closed"}' > /dev/null
OWED=$(curl -sf "${svc[@]}" "$API/payouts/balance" | jqr "['owed_minor']")
[ "$OWED" = "97200" ] || bad "the money vanished — owed is $OWED, should be 97200"
ok "owed is back to ₹972.00, nothing lost"

bold "10. raise it again and actually pay it"
curl -sf "${svc[@]}" -X POST "$API/payouts/cash-out" > /tmp/sp-out3.json
PAYOUT2=$(jqr "['payout']['id']" < /tmp/sp-out3.json)
curl -sf "${op[@]}" "${json[@]}" -X POST "$API/admin/payouts/$PAYOUT2/mark-paid" \
  -d '{"reference":"SBIN0428817"}' > /tmp/sp-paid.json
REF=$(jqr "['reference']" < /tmp/sp-paid.json)
[ "$REF" = "SBIN0428817" ] || bad "reference not recorded"
ok "paid, reference $REF"

bold "11. pressing paid twice keeps the FIRST reference"
curl -sf "${op[@]}" "${json[@]}" -X POST "$API/admin/payouts/$PAYOUT2/mark-paid" \
  -d '{"reference":"SECOND-ATTEMPT"}' > /tmp/sp-paid2.json
REF2=$(jqr "['reference']" < /tmp/sp-paid2.json)
[ "$REF2" = "SBIN0428817" ] || bad "the reference changed to $REF2 — that is not what the bank shows"
ok "still $REF2"

bold "12. what the seller sees at the end"
curl -sf "${svc[@]}" "$API/payouts/balance" > /tmp/sp-final.json
python3 -c "
import json
b=json.load(open('/tmp/sp-final.json'))
print(f\"  owed    {b['owed_minor']/100:>10,.2f}\")
print(f\"  pending {b['pending_minor']/100:>10,.2f}\")
print(f\"  paid    {b['paid_minor']/100:>10,.2f}\")
print(f\"  fees    {b['fees_minor']/100:>10,.2f}  ({b['fee_percent']})\")
print(f\"  {b['headline']}\")
"
OWED=$(jqr "['owed_minor']" < /tmp/sp-final.json)
PAID=$(jqr "['paid_minor']" < /tmp/sp-final.json)
[ "$OWED" = "0" ] || bad "still owed $OWED"
[ "$PAID" = "97200" ] || bad "paid should be 97200, got $PAID"

bold "cleaning up"
cleanup
RESTAURANT=""   # so the EXIT trap does not run it a second time
ok "removed the walkthrough kitchen"

printf '\n\033[32mAll 12 steps green.\033[0m\n'
