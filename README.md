# Stockpot

**AI agents that trade surplus food between restaurants. Money moves only when food does.**

A restaurant's agent notices the paneer will spoil before it can be used, auctions it to
kitchens nearby, and settles on a real card — but the card is only charged once the food is
physically handed over, and only for the amount that actually turned up.

Built for the **Agentic Commerce Hackathon**, 31 July – 2 August 2026.

| | |
|---|---|
| 🎥 **Demo video** | [youtube.com/watch?v=Yn1AWKZG674](https://www.youtube.com/watch?v=Yn1AWKZG674) |
| 🌐 **Live** | [stockpot.vercel.app](https://stockpot.vercel.app) · API [stockpot-api.fly.dev](https://stockpot-api.fly.dev/health) |
| 🧪 **Try it with no account** | [**/judge**](https://stockpot.vercel.app/judge) — type *"I just ran out of paneer"* |
| 📜 **Every rule in plain English** | [/rules](https://stockpot.vercel.app/rules), including what is **not** built |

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
    J --> K[Seller paid out<br/>minus 2.8%]
```

One end-to-end journey, as a judge would walk it:

1. **Connect a Square till.** Sales are pulled immediately, then re-read every 30 minutes.
2. **The agent works out your daily usage** from what you actually sold, through a recipe map.
3. **It spots a problem** — food that will spoil, or stock that runs out before a delivery
   arrives — and opens an auction.
4. **Kitchens nearby decide for themselves.** Each one asks its own books three questions
   before answering, and each explains its answer — *including the refusals*.
5. **Over your spending limit?** Your phone buzzes. 👍 approves it. Nothing happens until you
   answer, and if you never do, the auction closes normally.
6. **The buyer reads a 6-letter code to the driver.** Three wrong tries and it locks.
7. **The buyer says what turned up.** 12kg of a 15kg order? The card is charged for 12.
8. **The seller is paid out**, minus a 2.8% platform fee.

---

## What is real, and what is not

Judges should not have to guess. There is an endpoint for this: **`GET /data-sources`** counts
real versus generated rows straight from the database, rather than claiming it on a slide.

**Real:**

- **Square** — the menu is pushed into each sandbox catalog and read back; today's sales are
  created through the Orders API and paid. Connecting a token pulls your real catalog and
  orders.
- **Prava / Visa** — real sandbox mandates on real Visa credentials. The cap is enforced by
  the network, not by our code: an over-cap charge returns `THRESHOLD_EXCEEDED`.
- **Linq** — real iMessage/SMS. A 👍 tapback arrives as a signed webhook and approves a trade.
- **OpenAI** — every agent decision is a real model call (`gpt-4o-mini`, tool-calling).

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
[/rules](https://stockpot.vercel.app/rules), because a judge should find this without digging.

- **Nobody moves the food but a person.** No courier, no tracking, no route. Someone drives.
- **One country, one currency.**
- **No reputation score yet.**
- **We do not check your bank details.**

---

## The parts that were actually hard

Not API glue. These are the bits worth reading:

| The problem | Where |
|---|---|
| **A charge must never fire twice.** The row is written `pending` *before* any network call, keyed on `stockpot:{listing_id}:{delivery_id}`. On conflict it branches on the existing status — a Prava timeout that left a `pending` row must retry, not report success. | [`app/settlement/service.py`](app/settlement/service.py) |
| **The cap must be enforced by the network, not by us.** The owner approves a ceiling with a passkey — during setup, or the first time a trade needs paying. An over-cap charge is refused by Visa, not by our code: `THRESHOLD_EXCEEDED`. Proven against a live mandate. | [`app/settlement/service.py`](app/settlement/service.py) |
| **The model must never do arithmetic.** Agents choose *which* question to ask; Python supplies every number. Three tools, none of which accept a single parameter from the model. | [`app/agents/tools.py`](app/agents/tools.py) |
| **The exchange is deterministic.** No LLM call ever runs inside it. Agents decide; the exchange clears. | [`app/exchange/`](app/exchange/) |
| **Roles are the whole mechanism.** If a buyer could verify their own code, the handover proves nothing. If a seller could inspect, they would accept their own delivery in full. Both enforced, both tested. | [`app/api/fulfilment.py`](app/api/fulfilment.py) |
| **Usage must be averaged over the days you actually have.** A flat 14-day divisor made a kitchen with one day of real sales look 14× emptier than it was — so nothing was ever short and everything looked like surplus. | [`app/brain/store.py`](app/brain/store.py) |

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

**Needs:** Docker, [uv](https://docs.astral.sh/uv/), Node 20+.

```bash
git clone https://github.com/0xSamrat/stockpot.git && cd stockpot
cp .env.dev.example .env  # local Postgres + Redis; no vendor keys required
make demo                 # terminal 1 — db, migrations, seed, API on :8000
make web                  # terminal 2 — Next.js on :3000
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

```
$ curl -X POST https://stockpot-api.fly.dev/judge/shortage \
    -H 'Content-Type: application/json' -d '{"text":"I just ran out of paneer"}'

  considered = 6    bids = 3
```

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
