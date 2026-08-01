# PLAN — Senso: the five places words matter

Written 1 Aug. **Nothing here is built.** This is a menu to choose from, not a
commitment. Tick the boxes you want and hand it back.

---

## What Senso actually is (verified 1 Aug, not from memory)

A **knowledge base for agents**. Ingest documents (PDF, TXT, CSV, DOC, MD,
HTML, JSON, XML — max 10 files per call), then ask questions in plain English:

```bash
senso search "can cooked paneer be transferred after 2 days?" --output json --quiet
```

It returns an **AI answer plus the source chunks it came from**. The citation
is the point — an answer you can trace beats an answer you have to trust.

There is also a content generator with a brand kit. That is their marketing /
AI-visibility product and is **not** useful to us.

**How you talk to it**

- CLI: `@senso-ai/cli` (v0.11.1 on npm — note the bare `senso` package is
  something else entirely and fails with "could not determine executable")
- Auth: `SENSO_API_KEY` in the environment
- HTTP API exists at `https://apiv2.senso.ai` but the docs are CLI/agent-first
- Free tier: **$100 of credits, no card**
- Six skills are already installed under `.claude/skills/senso-*`

⚠️ `docs.senso.ai` is fully JavaScript-rendered — `llms.txt` returns the page
shell, not the docs. The installed skills are the most reliable reference.

---

## The test we applied

A place in Stockpot is a good fit only if all three are true:

1. Is the knowledge in **documents and words**, not numbers?
2. Does it change **slowly** — weekly, not by the minute?
3. Does a **human read the answer**, and do they need to know **where it came
   from**?

The third is the giveaway. If nobody cares about the source, we are paying for
the one feature that makes Senso different.

**About 80% of this codebase fails test 1 immediately** — stock levels, days of
cover, prices, bids, distances, reputation are all arithmetic. Five places
survive.

---

# The five candidates, ranked

## ① Food safety rules — STRONGEST  ⬜ yes / ⬜ no

**The gap.** The pitch is "restaurants sell each other surplus food." The first
question a serious person asks is *"is that even legal?"* — and there is
currently **no concept of food safety anywhere in the code**. That is not a
missing feature; it is the main objection to the business existing.

**Why it fits.** FSSAI rules on transfers between food businesses, cold chain,
labelling and minimum remaining shelf life are documents, they change slowly,
and a claim about them is worthless without a citation. Three yeses.

**What it looks like on screen:**

> Cafe Bravo passed on the chicken — 2 days of life left, and transfer
> requires 3 days minimum.
> *— FSSAI Schedule 4, clause 2.1.7*

`app/web/dashboard.html` calls the reasoning panel "the beat that makes a judge
stop watching a demo." A **cited** refusal is a stronger beat than an
arithmetic one.

**Where it slots — and the design detail that matters.**

Check **once when a listing is published**, not on every bid:

    app/brain/publish.py, before create_listing
      -> ask Senso once: "may food with N days left be transferred?"
      -> store answer + citation ON the listing
      -> all six agents read it for free, zero network calls
      -> the dashboard renders the citation

Six agents × every listing × every tick would be slow and burn credits. One
call per listing is cheap, fast, and cacheable.

**Touches nothing dangerous** — not the exchange, not pricing, not the charge
path. If Senso is down the listing simply goes out unannotated.

**Cost:** ~2h including tests. Needs a migration (2 columns on `listings`).

---

## ② Judge mode's plain-English input  ⬜ yes / ⬜ no

**The gap.** `app/api/judge.py:62-84` matches items by regex. "I just ran out
of paneer" works. **"We're out of cheese" fails. Hindi fails. "Something for
tomorrow's biryani" fails** — and a stranger gets a 422 listing eight words to
try instead.

That is the weakest moment in the demo, and it happens while a judge is typing
live.

**Why it fits.** Ingest one document of "what we stock and what people call it"
(paneer = cottage cheese = Indian cheese = पनीर). Unknown phrasing resolves
instead of erroring.

**⚠️ THE RISK, AND THE MITIGATION.** This sits on the most demo-critical live
path. Build it strictly as a **fallback**:

    regex first  ->  match? use it, no network call at all
                 ->  no match? THEN ask Senso
                 ->  still nothing? the existing 422

The path that already works must never get slower. A judge waiting on a network
round trip is worse than a judge getting a helpful error.

**Cost:** ~1h. No migration.

---

## ③ Per-kitchen policy  ⬜ yes / ⬜ no

**The gap.** "We are a pure vegetarian kitchen." "Halal only." "Never buy from
Cafe Delta again." Grep confirms there is **no policy concept at all** — a veg
restaurant will currently bid on chicken quite happily. That is a real bug.

**Why it fits.** Real policies are prose, not enum columns. They change rarely.
And the agent's refusal should quote them.

> Cafe Bravo passed — they are a vegetarian kitchen.
> *— cafe-bravo-policy.md*

**Where it slots.** Same publish/bid seam as ①, or widen `AgentContext` in the
perceive block of `app/agents/runner.py:88-131`.

**Cost:** ~1.5h.

---

## ④ Where the prices come from  ⬜ yes / ⬜ no

**The gap.** `seeds/reference-prices.json` says it plainly: *"plausible Indian
wholesale prices, not scraped from anywhere."* If a judge asks where prices
come from, the honest answer today is **"we invented them."**

**Why it fits.** Ingest real published wholesale price reports; a price becomes
a sourced figure instead of a constant.

**This fixes an honesty gap rather than adding a feature.** Quieter than ① and
②, but exactly the kind of thing that unravels under questioning.

⚠️ Senso supplies the **provenance**, never the number used to bid. The price
authority stays `app/brain/pricing.py` — fuzzy retrieval must not move money.

**Cost:** ~1h, plus time finding real price documents.

---

## ⑤ Supplier history in the approval message — BLOCKED  ⬜ later

**The idea.** The iMessage approval currently says only qty / item / price. A
human has 120 seconds to decide. What they actually need:

> Your agent wants 15kg Paneer from Cafe Delta for ₹2,068.
> ⚠️ Cafe Delta has been late 3 of their last 5 deliveries.

The **number** (0.42) means nothing to a human at 11pm. The **story** does.

**Why it is blocked.** `Restaurant.reputation` is never written and never read
— grep confirms it. Every kitchen sits at 0.5 forever. Reputation has to be
BUILT (in Postgres) before its story can be told (in Senso).

Prerequisite: reputation updated from delivery outcomes. ~1h of pure Postgres,
listed as P9-01 in `docs/03-PLAN.md`.

---

# Where Senso must NEVER go in this project

- **Inside `app/exchange/`** — TIER 1 rule 2. The matching engine stays
  deterministic and offline. There is already a test asserting the exchange
  imports no client and makes no HTTP call.
- **Anywhere near the bid price** — fuzzy retrieval must not move money.
- **The charge path** — same reason, and rule 5 demands exactness there.
- **Reputation scores, lat/lng, distances, counts.** These are numbers. They
  belong in Postgres, where you can sort, filter and do maths on them. See the
  note below.

## Why NOT to store reputation and location in Senso

Considered and rejected on 1 Aug. Five reasons:

1. **No maths.** "Sellers within 5km scoring above 0.8, nearest first" is one
   SQL query. Senso returns a paragraph, not a sortable list.
2. **Stale instantly.** Reputation moves after every delivery. Postgres: one
   UPDATE. Senso: re-ingest a document every time.
3. **Fuzzy, and it decides money.** Retrieval that reports 0.8 when the truth
   is 0.4 makes the agent overpay.
4. **Slow and costly.** A network call per agent per listing per tick.
5. **The columns already exist.** `restaurants.reputation`, `.lat`, `.lng`,
   `.radius_m` are all there and all unused. The work is USING them, not
   moving them.

**The right split — numbers vs story:**

| | Where | Example |
|---|---|---|
| Numbers | Postgres | `reputation = 0.42`, `3.2 km away` |
| Story | Senso | *"Late 3 times this month; on 12 Jul the paneer arrived 2 days out of date."* |

---

# Two things worth doing FIRST, without Senso

Both are pure Postgres, both are cheap, and both make the market look
intelligent rather than arithmetic.

- **Build reputation** (P9-01). After each delivery, move the score on the
  outcome — accepted / partial / rejected / paid. ~1h. Answers the question
  every judge asks: *"what stops a bad actor?"* Also unblocks ⑤.
- **Use distance.** `lat`/`lng`/`radius_m` exist and are never read. Perishable
  food 30km away is not a viable trade, and agents will currently bid on it
  happily. ~30min of haversine.

---

# Implementation notes for whoever builds this

- Client goes in `app/clients/senso/` — `base.py` (typed interface),
  `client.py`, `fake.py` — matching prava / linq / inventory. **No `httpx`
  outside `app/clients/`** (TIER 3).
- The fake reports `provider = "fake-senso"`, never `"senso"`, so nothing
  downstream can mistake the two. Same rule as `FakeLinqClient`.
- **Never raise into the market.** Wrap every call: Senso being down must cost
  a citation, never a trade. Same contract as `app/notify/service.py`.
- **Cache aggressively.** These answers change weekly at most. One call per
  listing, stored on the row — not one per decision.
- Record real responses into `tests/fixtures/senso/` and write the tests
  offline against them (TIER 1 rule 4). The suite must not need the network.
- Every retrieved citation belongs in the `agent_decisions` audit row. The
  audit trail is a product feature.

## Done when

- A refusal on screen quotes a rule and names its source
- `make demo` still works with `SENSO_API_KEY` unset
- The full suite passes with no network
