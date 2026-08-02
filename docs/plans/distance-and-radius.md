# How far is too far

Written 2 Aug, after finding that nothing in Stockpot checks distance at all.

---

## What is broken

A kitchen 2,000km away can bid and win an auction, and the two-hour delivery
window is the only thing standing in its way — by accident, not by design.

Three findings, each checked against the running system:

1. Every kitchen's `lat` and `lng` are **empty**. Nobody has a location.
2. `radius_m` is set to 5km for everyone and **no code reads it**. Dead column.
3. The bid checker has nine rules. **None is about distance.**

Meanwhile `docs/00-SPEC.md` promises "radius-limited" delivery. That promise
has been false since it was written.

## The good news

`lat`, `lng` and `radius_m` already exist on `restaurants`. Two are nullable,
one has a default. **No migration is needed for the core of this.**

---

## The three decisions, settled

**Two radii, not one.** Each kitchen sets how far it will *drive to deliver*
and how far it will *accept a delivery from*. A trade needs both sides happy:

    distance <= seller.deliver_radius  AND  distance <= buyer.accept_radius

One shared number would quietly force every kitchen into the same size van.

**Unknown location is allowed, and shown.** Every kitchen has no location
today, so refusing would break the market on the first deploy. A kitchen
without one is treated as "distance unknown, allowed" and labelled as such on
screen — visible rather than silent. Setup asks for it.

**Perishable food travels less far.** The effective limit shrinks with shelf
life: food that dies tomorrow should not spend two hours in a warm van. Built
as a cap on top of the two radii, never a widening of them.

---

## Layers. Each one ships on its own.

### Layer 0 — where a location comes from

- **"Use my location"** button. Browser geolocation: no library, no key, no
  network call of ours. Needs HTTPS, which the tunnel already provides.
- **Type it in** as a fallback, for anyone who refuses the popup.
- ~~Address lookup~~ — needs a paid geocoding service and a new key. No.

Lives on a new optional setup page, beside the payout details.

### Layer 1 — the maths

`app/brain/distance.py`. One haversine function, ~10 lines, `math` only — no
new dependency. Accurate to well under a percent, which is far beyond what
"is this within 5km" needs.

Plus `DEFAULT_DELIVER_RADIUS_M` / `DEFAULT_ACCEPT_RADIUS_M` in config, so the
numbers live in one place.

Tests: known city pairs, the same point twice (zero), the antipodes, and a
null island guard.

### Layer 2 — do not even ask a kitchen that is too far

`run_market_round` in `app/agents/runner.py` — the **same function** that
already skips kitchens which do not cook with the ingredient. A few lines.

Touches no money and no auction logic. Pays for itself: every skipped kitchen
is a model call not bought, exactly like the ingredient filter.

### Layer 3 — refuse the bid

Layer 2 is politeness. This is the rule.

A tenth rejection, `TOO_FAR`, in `app/exchange/bidding.py`, with the
failing-path test every other rule has. Without it anyone holding an API key
can bid from another continent, and "radius-limited" is still a lie.

⚠️ `validate_bid` is pure and takes views, not database rows. Distance must be
computed by the caller and passed in, or the exchange starts doing IO — and
TIER 1 rule 2 says the exchange stays deterministic.

### Layer 4 — show it

- Distance on every bid, on the market screen and on handover.
- "Location not set" where it is not known.
- One deliberately far-away kitchen in the seed, so the rule can be *seen*
  working: *"Cafe Faraway is 40km out — it never even sees this auction."*
- The map, below.

### Layer 5 — the map

⚠️ **NOT a street map.** An inline SVG the app draws itself from coordinates.
No library, no tile server, nothing fetched — same rule as the fonts and the
icons. A demo that dies because a map host is slow is a demo that dies for no
reason.

- Kitchens as dots, positioned by their own coordinates.
- Two rings around the kitchen being viewed: deliver-to, accept-from.
- Out-of-range kitchens greyed, marked "too far".
- During an auction, a line lights up from each bidder as its bid lands.

Reads better on camera than street names would, and it is the clearest
possible answer to "what stops someone far away trading?".

---

## Order, and when to stop

1. Layer 1 — maths + tests.
2. Layer 2 — stop asking far kitchens.
3. Layer 3 — refuse the bid. **The first point at which the claim is true.**
4. Layer 0 — the setup screen.
5. Layer 4 — distances on screen, far-away kitchen in the seed.
6. Layer 5 — the map.

Stopping after 3 is honest and complete. Everything after is presentation.

## The rule about the rules page

`web/app/rules/page.tsx` currently lists "nothing checks how far apart two
kitchens are" under **Not built yet**. Move it up into the real rules the same
commit Layer 3 lands — not before, not after.
