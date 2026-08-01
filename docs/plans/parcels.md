# PLAN — split big lots into parcels

## Why

Found 31 Jul by running the whole chain for the first time. A kitchen had 30kg
of paneer dying in a day. The brain flagged it, it was listed at 28.2kg, and
**every agent correctly refused**:

> "it has 1 day left and we would need about 15.7 days to get through 28.2kg.
> I would be buying someone else's waste."

Nothing was broken. That is a dead auction caused by economics, not by a bug:

**A surplus is by definition more than the seller can use — so a single buyer
usually cannot absorb it either.** A buyer can only take
`their_daily_usage × days_of_life`. Everything above that is worthless to them
at any price.

## The idea

Make the lot **fungible**. One 28kg listing becomes four 7kg parcels, each
auctioned separately, so four different kitchens can each take a share.

## Why separate listings, not multi-winner auctions

The obvious alternative is one listing with several winners. Rejected:

- `deliveries` is UNIQUE on `listing_id`, and `charges` is keyed on
  `(listing_id, delivery_confirmation_id)`. Multi-winner breaks the idempotency
  design that CLAUDE.md rule 5 calls the thing judges will probe hardest.
- Clearing would need allocation logic, partial fills and pro-rata pricing.
- Each parcel is a separate physical handover anyway — different buyer,
  different delivery code, different inspection.

Separate listings reuse the ENTIRE existing chain untouched: bidding, clearing,
delivery codes, mandates, idempotent charging, the ledger. Nothing in the money
path changes.

---

## STEP 1 — Parcel sizing (pure, testable, no database)

`app/brain/parcels.py`

    capacity = typical_buyer_daily_usage × days_of_life
    parcel   = clamp(capacity, MIN_PARCEL, total)
    count    = ceil(total / parcel), capped at MAX_PARCELS

Rules, and the reason for each:

- **`MIN_PARCEL_QTY`** — never create parcels so small the trade is not worth
  the drive. Below it, list one lot and accept it may not clear.
- **`MAX_PARCELS = 6`** — six kitchens in the cluster. More parcels than
  possible buyers just floods the market and thins every auction.
- **Remainder goes into the last parcel** rather than making a stub. A 30kg lot
  at 7kg capacity is 7/7/7/9, not 7/7/7/7/2.
- **No expiry (`days_of_life is None`) means no split.** Nothing is spoiling,
  so there is no urgency to spread it.

`typical_buyer_daily_usage` is the MEDIAN daily usage of the OTHER restaurants
for that item — a market view, not the seller's own. Falls back to the seller's
usage when the market has no history.

## STEP 2 — Schema

Three columns on `listings`, so parcels of one lot are linkable:

    parcel_group_id   UUID   NULL   shared by every parcel of one signal
    parcel_index      INT    NULL   1-based, for "parcel 2 of 4"
    parcel_count      INT    NULL   how many the lot was split into

Nullable because a listing that was never split has no parcel identity. One
migration, no data change.

## STEP 3 — Publishing

`publish_signals` splits a SURPLUS signal into N listings sharing a
`parcel_group_id`. The reserve is computed **per parcel** from its own
quantity, so the price per kg is identical across parcels.

SHORTAGE signals are NOT split — a buyer needs a specific amount, and four
sellers each delivering a quarter is four deliveries to verify and four
mandates to authorise for one need.

## STEP 4 — Stop one agent winning everything ⚠️

The part that is easy to miss and would look ridiculous on stage.

Each parcel is a separate auction, and an agent evaluates each one against the
SAME stock snapshot. So the greedy kitchen bids on all four, wins all four, and
ends up with exactly the over-supply we were trying to prevent — while the
other five get nothing.

**Fix:** when an agent sizes up a listing, count what it has already committed
to in live bids elsewhere and treat that as stock it already holds. Its
`days_of_cover` then climbs with each parcel it bids on, and its own
`max_days_of_cover` rule stops it before it hoovers up the lot.

No new rule for agents — it just makes their existing rule see the truth.

## STEP 5 — Tests

**Unit** (`tests/test_parcels.py`)
- capacity maths, remainder handling, MIN/MAX clamps
- a lot a single buyer CAN absorb is not split
- no expiry means no split
- parcels always sum to exactly the original quantity — no food invented or lost
- price per kg is equal across parcels

**Integration** (`tests/test_end_to_end.py`)
- the 30kg / 1-day lot that previously drew ZERO bids now clears
- several DIFFERENT kitchens win parcels
- every parcel settles independently, each with its own code and charge

**Adversarial** (`tests/test_adversarial.py`)
- one greedy agent cannot win every parcel
- parcels sum to the original: no quantity created or destroyed
- a delivery code from parcel 1 is useless on parcel 2

## Definition of done

- The 30kg dying-tomorrow lot draws bids from 2+ kitchens and clears.
- Parcel quantities sum exactly to the original surplus.
- No single agent wins every parcel.
- All existing tests still pass — nothing in the money path changed.
