# Stockpot

**AI agents that trade surplus food between restaurants. Money moves only when food does.**

A restaurant's agent notices the paneer will spoil before it can be used, auctions it to
kitchens nearby, and settles on a real card — but the card is only charged once the food is
physically handed over, and only for the amount that actually turned up.

Built for the **Agentic Commerce Hackathon**, 31 July – 2 August 2026.

| | |
|---|---|
| 🎥 **Demo video** | [youtube.com/watch?v=Yn1AWKZG674](https://www.youtube.com/watch?v=Yn1AWKZG674) |
| 🌐 **Live** | [getstockpot.shop](https://getstockpot.shop) · API [stockpot-api.fly.dev](https://stockpot-api.fly.dev/health) |
| 🧪 **Try it with no account** | [**/judge**](https://getstockpot.shop/judge) — type *"I just ran out of paneer"* |
| 📜 **Every rule in plain English** | [/rules](https://getstockpot.shop/rules), including what is **not** built |

<!-- Drop a screenshot or GIF of the live market here — judges spend ~4 minutes
     on a project, and a GIF autoplays on GitHub where a video link does not.
     Save to docs/media/market.png and uncomment:
![Six kitchens bidding, each with its reason](docs/media/market.png)
-->

---

## The problem

Restaurants bin a large share of what they buy. India's household food waste alone is about
**69 million tonnes a year** — that is the UN's own figure, and it counts households only.
Nobody has reliable numbers for restaurants at all, which is part of why nothing gets fixed.

The maddening part is local: the café two streets away is paying full price, today, for
exactly the ingredient another kitchen is about to throw out. Nobody connects them, because
no human has time to.

---

## What actually happens

```mermaid
flowchart LR
    A[Square till] -->|real sales| B[What you use per day]
    B --> C{Agent decides}
    C -->|spoils before I use it| D[Auction it]
    C -->|I run out before delivery| E[Buy it]
    D & E --> F[Kitchens nearby bid<br/>each explains why]
    F --> G[Auction closes<br/>deterministic, no LLM]
    G --> H[Owner approves by text<br/>if over their limit]
    H --> I[Delivery code<br/>read out in person]
    I --> J[Charge for what ARRIVED<br/>cap enforced by Visa]
    J --> K[Seller earns<br/>minus 2.8%<br/>cash-out paid by hand]
```

One end-to-end journey, as a judge would walk it:

1. **Connect a Square till.** Sales are pulled immediately, then re-read every 30 minutes.
2. **The agent works out your daily usage** from what you actually sold, through a recipe map.
3. **It spots a problem** — food that will spoil, or stock that runs out before a delivery
   arrives — and opens an auction.
4. **Kitchens nearby decide for themselves.** Each can question its own books before
   answering — how fast it would get through the lot, whether the price is fair, whether
   selling would leave it short — and each explains its answer, *including the refusals*.
5. **Over your spending limit?** Your phone buzzes. 👍 approves it. Nothing happens until you
   answer, and if you never do, the auction closes normally.
6. **The buyer reads a 6-letter code to the driver.** Three wrong tries and it locks.
7. **The buyer says what turned up.** 12kg of a 15kg order? The card is charged for 12.
8. **The seller's earnings appear straight away**, minus a 2.8% platform fee, and can be
   cashed out. Prava cannot pay a third party — we probed every plausible route and they all
   404 — so **a person at Stockpot makes the bank transfer** and records the reference.

---

## What is real, and what is not

Judges should not have to guess. There is an endpoint for this: **`GET /data-sources`** counts
real versus generated rows straight from the database, rather than claiming it on a slide.

**Real:**

- **Square** — the menu is pushed into each sandbox catalog and read back; today's sales are
  created through the Orders API and paid. Connecting a token pulls your real catalog and
  orders.
- **Prava / Visa** — real sandbox mandates on real Visa credentials. Visa itself refuses an
  over-cap charge: HTTP 200, `errorCode: DECLINED`, *"Total amount 1600.00 exceeds threshold
  1400.00"* — recorded in
  [`tests/fixtures/prava/mandate-charge-REAL.json`](tests/fixtures/prava/mandate-charge-REAL.json).
  In normal use our own code refuses first, deliberately, rather than spend a network call
  proving what Visa would say anyway.
- **Linq** — real iMessage/SMS. A 👍 tapback arrives as a signed webhook and approves a trade.
- **OpenAI** — agent decisions are real model calls (`gpt-4o-mini`). The deployment runs
  `AGENT_MODE=tools`, so the agent asks its checks out loud. The code default is `single`
  (one call), and with no key at all it falls back to the rules engine — which every audit
  row records.

**Not real, and why:**

- **90 days of trading history is generated**, and labelled `generated` in the database.
  Square's `closed_at` is read-only — it refuses to be set — so historical sales *cannot*
  exist there. You can only ever add today, one day at a time.
- **Ingredient stock is declared by a human**, via `POST /stock/count`. Square counts what a
  restaurant *sells*, not what it *cooks with*; it has no concept of a recipe. Verified empty
  against all six sandbox accounts.

Both limits are recorded in [`docs/05-RISKS.md`](docs/05-RISKS.md) with the exact API error.

---

## Not built yet

Things people reasonably assume are here, and are not. Also on
[/rules](https://getstockpot.shop/rules), because a judge should find this without digging.

- **Nobody moves the food but a person.** No courier, no tracking, no route. Someone drives.
- **One country, one currency.**
- **No reputation score yet.**
- **We do not check your bank details.**
- **A cash-out is sent by a human.** Prava cannot pay a third party, so the transfer is made
  by hand and the reference recorded. The ledger is real; the rail is a person.

---

## The parts that were actually hard

Not API glue. These are the bits worth reading:

| The problem | Where |
|---|---|
| **A charge must never fire twice.** The row is written `pending` *before* any network call, keyed on `stockpot:{listing_id}:{delivery_id}`. On conflict it branches on the existing status — a Prava timeout that left a `pending` row must retry, not report success. | [`app/settlement/service.py`](app/settlement/service.py) |
| **A ceiling the network enforces.** The owner approves it with one passkey — at setup, or on the trade before the charge fires. Proven against a live mandate: ₹1,600 against a ₹1,400 cap came back *"Total amount 1600.00 exceeds threshold 1400.00"*. We also refuse over-cap locally first, so the audit row exists without spending a network call. | [`app/settlement/service.py`](app/settlement/service.py) |
| **The model must never do arithmetic.** Agents choose *which* question to ask; Python supplies every number. Three tools, none of which accept a single parameter from the model. | [`app/agents/tools.py`](app/agents/tools.py) |
| **The exchange is deterministic.** No LLM call ever runs inside it. Agents decide; the exchange clears. | [`app/exchange/`](app/exchange/) |
| **Roles are the whole mechanism.** If a buyer could verify their own code, the handover proves nothing. If a seller could inspect, they would accept their own delivery in full. Both enforced, both tested. | [`app/api/fulfilment.py`](app/api/fulfilment.py) |
| **Usage must be averaged over the days you actually have.** A flat 14-day divisor made a kitchen with one day of real sales look like it used a fourteenth of what it really did — so its stock read as 14× more days of cover, nothing was ever short, and everything looked like surplus. | [`app/brain/store.py`](app/brain/store.py) |

---

## Sponsor integrations

| API | What it actually does here | Code |
|---|---|---|
| **OpenAI** | Every `deliberate` decision. Tool-calling: the agent asks `check_timing`, `check_price`, `check_supply` before answering. Falls back to rules if the model is unavailable, and says so in the audit row. | [`app/agents/`](app/agents/) |
| **Prava (Visa Intelligent Commerce)** | Mandates, network-enforced caps, partial capture, idempotent charges. One passkey covers many trades — proven live: ₹1,120 then ₹200 against one ₹1,400 approval. | [`app/settlement/`](app/settlement/), [`app/clients/prava/`](app/clients/prava/) |
| **Square** | Catalog and Orders. Menu pushed and read back; sales pulled on connect and every 30 minutes after. | [`app/clients/inventory/square.py`](app/clients/inventory/square.py) |
| **Linq** | Over-limit trades pause for a real message. A 👍 tapback is a vote, delivered as a signed webhook and deduped on `event_id`. | [`app/api/linq_webhooks.py`](app/api/linq_webhooks.py) |

---

## Run it yourself

**Needs:** Docker, [uv](https://docs.astral.sh/uv/), Node 20.9+ (Next.js 16's floor).

```bash
git clone https://github.com/0xSamrat/stockpot.git && cd stockpot
cp .env.dev.example .env
uv run python -m app.security.crypto   # paste the key into ENCRYPTION_KEY= in .env

make demo          # terminal 1 — db, migrations, seed, API on :8000
make web-install   # terminal 2, first time only
make web           # terminal 2 — Next.js on :3000
```

Then open **http://localhost:3000/judge** and type *"I just ran out of paneer"*.

Six kitchens are seeded with 90 days of trading history, so nothing dead-ends on an empty
state. It runs with **no vendor keys at all** — no OpenAI key falls back to the rules engine,
no Prava key uses a recorded fixture, no Linq key means the market simply stays autonomous.
Every one of those says which path it took.

```bash
make check   # pre-flight: 12 checks, each one something that has already gone wrong
make test    # the whole suite
make reset   # wipe and re-seed without restarting anything
```

---

## Evidence it works

```
$ uv run pytest -q
753 passed in 95.69s

$ ./scripts/check.sh
12 passed, 0 failed
```

Judge mode, live, right now — no account, no clone:

```
$ curl -X POST https://getstockpot.shop/api/judge \
    -H 'Content-Type: application/json' -d '{"text":"I just ran out of paneer"}'

  Paneer 8.9kg — 6 considered, 3 bid
    pass  Judge's Cafe   "Selling would leave us short before the replacement arrives"
    BID   Cafe Alpha     "We've got plenty of paneer left after the sale…"
    BID   Cafe Delta     "We have enough paneer to sell without running short…"
```

The refusals are the point. Cafe Echo is not in that list at all — it is 128 km away, outside
every delivery radius, so the market never asked it.

Every pre-flight check exists because that exact thing broke once during a real run — a stale
tunnel, an expired API key, the agent silently running in the wrong mode.

**Distance is a rule, not a claim.** Cafe Echo is seeded **128 km** from the others. It is
never asked to bid, and you can watch it not be asked.

---

## Architecture

```
app/exchange/    the auction. Deterministic. NO LLM call ever lands here.
app/agents/      the deciding. OpenAI tool-calling, with a rules fallback.
app/brain/       usage, spoilage, what to buy or sell.
app/settlement/  mandates, idempotent charges, seller payouts.
app/delivery/    the code, the window, partial acceptance.
app/workers/     brain tick, auction scheduler, POS sync.
web/             Next.js 16, React 19, Tailwind 4.
```

Python 3.11+, FastAPI, SQLAlchemy 2 async, Postgres, Redis. Deploys to Fly (API) and
Vercel (web).

---

## Docs

| File | What it's for |
|---|---|
| [`docs/00-SPEC.md`](docs/00-SPEC.md) | What we're building and why |
| [`docs/01-ARCHITECTURE.md`](docs/01-ARCHITECTURE.md) | Components, event bus, data model |
| [`docs/05-RISKS.md`](docs/05-RISKS.md) | **Start here.** Every trap found the hard way — including several a vendor's own docs got wrong |
| [`docs/06-TESTING.md`](docs/06-TESTING.md) | How we test, and what is still untested |
| [`docs/07-DEPLOY.md`](docs/07-DEPLOY.md) | Fly + Supabase + Upstash + Vercel |
| [`docs/plans/`](docs/plans/) | Written plans for each major piece |

`docs/05-RISKS.md` is the one worth reading. It records what turned out to be true, including
where a vendor's support told us something their own API contradicted.

---

## What's next

Food nobody buys should not hit the bin either. The next step is cascading unsold lots down
the recovery hierarchy — charities, animal shelters, biogas — which FSSAI already regulates
in India.
