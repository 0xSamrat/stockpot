# PLAN — real Square data, and a clickable fulfilment path

Two pieces of work. Written 31 Jul.

## The gap, precisely

The chain runs live from *food spoiling* to *winner declared*. Everything after
that — the code, the handover, the inspection, the charge — is **built and
tested but unreachable from the screen**. 39 tests cover it, and a real ₹1,120
charge went through Prava by hand. There is simply no button.

That is Beat 4 of `docs/04-DEMO.md`, the beat where money moves.

Separately, every number on screen today is seeded. Square is connected and
proven (6 accounts answering) but nothing is pulled from it.

## Order of work, and why

**Fulfilment first, Square second.** If time runs out, a demo with generated
sales data and a working payment is far stronger than a demo with real Square
data that stops at "winner declared". Beat 4 is the money shot.

---

# PART A — the fulfilment path (steps 6-9)

## A1. Auto-issue the code the moment a listing is won

`docs/00-SPEC.md` sends it over iMessage. Linq is not built and may not even
support inbound replies (still unanswered). So: the code appears **instantly**
on the buyer's screen. Same security properties — it is still a secret only the
buyer knows, and the seller still has to be told it in person.

Hook into `close_listing`: when a winner exists, issue the code. Idempotent —
closing twice must not mint a second code.

## A2. Endpoints, with the RIGHT role on each

This is where the adversarial pass matters. Each of these has exactly one
legitimate caller and it is not the same one:

    POST /fulfilment/{listing}/enroute    SELLER only    opens the 2h window
    POST /fulfilment/{listing}/verify     SELLER only    types the buyer's code
    POST /fulfilment/{listing}/inspect    BUYER only     says what turned up
    POST /fulfilment/{listing}/charge     SELLER or system
    GET  /fulfilment/{listing}            either party   current state

Getting these backwards is the whole game:
- if the BUYER could verify the code, it proves nothing — the point is that
  only someone physically present can learn it
- if the SELLER could inspect, they would accept their own delivery in full

Both cases get an explicit test.

## A3. A fulfilment page

One screen showing the trade, from both sides, driven by the API. Deliberately
shows both roles side by side so a demo can be driven from one browser — a real
deployment would show each party only their own half.

## A4. Wire the charge in

`charge_for_delivery` already exists, is idempotent, and is tested against a
recorded real Prava response. It needs a mandate bound to the listing, so:

- open the authorisation when a SHORTAGE is posted (the spec's ordering, and
  the reason Visa enforces the cap rather than our code)
- for the demo, run against `FakePravaClient` unless `PRAVA_SECRET_KEY` is set
  AND a mandate is bound — a live passkey cannot happen mid-demo

**Fallback is explicit, never silent.** The response says which client was used.
A demo that quietly fakes a payment is the one thing that must not happen.

## A5. Tests

- role enforcement: buyer cannot verify, seller cannot inspect (both must 403)
- the full path over HTTP: close → code → enroute → verify → inspect → charge
- charging twice over HTTP produces one charge
- a rejected delivery charges nothing
- the code is never returned to the seller by any endpoint

---

# PART B — real data from Square

## B1. The honest constraint, stated up front

**Square counts what you SELL, not what you COOK WITH** (verified 31 Jul, see
`docs/05-RISKS.md`). And the six sandbox accounts are EMPTY.

So "build it up from Square" means three different things, and only two are
possible:

| Data | From Square? |
|---|---|
| The menu (catalog) | ✅ real — we push it up, then read it back |
| Today's sales | ✅ real — created through the Orders API |
| 90 days of history | ❌ Square sets timestamps server-side. Generated. |
| Raw ingredient stock | ❌ Square does not track ingredients at all |

**Everything not from Square must be labelled in the write-up.** That is
`CLAUDE.md` rule 4 and it is the difference between a credible submission and
a discovered exaggeration.

## B2. `FakeInventorySource` (P2-01)

Deterministic items, stock and orders. Drives tests and lets the whole
connector be exercised with no network.

## B3. `SquareInventorySource` (P2-02)

    list_items    GET  /v2/catalog/list?types=ITEM
    get_orders    POST /v2/orders/search
    get_stock     POST /v2/inventory/counts/batch-retrieve

`get_stock` returns what Square actually has — counts of sellable items. For a
restaurant that is usually empty, and it is NOT ingredient stock. The method
exists so the interface is honest, and its docstring says so.

## B4. Push a menu into the sandbox (P2-02 prerequisite)

The accounts are empty, so there is nothing to pull. A script writes our ten
dishes into each account's catalog via the Catalog API, then the connector
reads them back. The round trip is real.

## B5. Sync into our tables

    catalog  -> items          (upsert on restaurant_id + sku)
    orders   -> orders_raw     (idempotent on provider_order_id)
    then the existing rollup -> usage_daily -> signals

Nothing downstream changes. That is the point of the adapter.

## B6. Where ingredient stock comes from

Square cannot supply it. So:

    POST /stock/count   an owner declares what is in the walk-in

Small, honest, and what a real kitchen does weekly anyway. The alternative —
MarketMan — needs partner credentials that take days to obtain.

## B7. Webhook receiver (P2-03)

`POST /webhooks/square`, signature verified, idempotent on
`provider_order_id`. Replaying the same webhook twice creates ONE row.

## B8. Backfill (P2-04)

Generated locally, clearly flagged in the response and the logs. Square cannot
provide it and pretending otherwise is the kind of claim that unravels in Q&A.

---

## Done when

- A trade can be driven from the screen: won → code → en route → verified →
  inspected → charged, with the right role blocked at each step.
- `make demo` still works end to end.
- Square sync pulls a real catalog and real orders into our tables.
- Every generated number is labelled as generated.
- All existing tests still pass.
