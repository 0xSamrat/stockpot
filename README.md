# Stockpot

A live exchange where restaurants' AI agents trade surplus and shortage
ingredients with each other — settling on real card payments, released
only when the food physically arrives.

Built for the Agentic Commerce Hackathon, 31 July – 2 August 2026.

---

## Run it

**Two processes** — the API and the web app are separate, and deploy
separately (Fly and Vercel).

```bash
make demo        # terminal 1 — Postgres, Redis, migrations, seed, the API
make web         # terminal 2 — the Next.js app on :3000
```

Then open:

| | |
|---|---|
| **http://localhost:3000/judge** | **Judge mode.** Type *"I just ran out of paneer"* and watch six kitchens bid. |
| **http://localhost:3000/market** | **The live market.** Auctions, bids and payments as they happen. |
| **http://localhost:3000/handover** | **Where money moves.** Code, doorstep, charge. |

Open the market in a second window *before* you use judge mode — the bids land
on it live.

The web app talks to the API on :8000. If it says it cannot reach the API,
`make demo` is not running — or `CORS_ORIGINS` does not list the web origin.

### Two more you'll want on the day

```bash
make reset    # wipe and re-seed. Nothing restarts. Use between takes:
              # leftover auctions from the last attempt are impossible to
              # narrate over.

make check    # pre-flight. Nine checks, each one something that has already
              # gone wrong once. Run it BEFORE you record, not after.
```

`make check` looks like this when all is well:

```
✓ postgres healthy          ✓ Judge's Cafe exists
✓ redis healthy             ✓ no auctions stuck open
✓ app answering             ✓ encryption key set
✓ 6 kitchens seeded         ✓ judge mode responding
✓ trading history present

9 passed, 0 failed
```

---

## What you should see

Leave `make demo` running for a minute and touch nothing. A kitchen is sitting
on paneer that dies in two days, the brain notices, it goes up for auction split
into parcels, and other kitchens bid — each with a readable reason, including
the ones that say no.

Then type a shortage into judge mode and four kitchens compete to supply you.

---

## The handover — where money actually moves

**http://localhost:3000/handover**

Pick a won trade and drive both sides from one screen:

1. the **buyer** reveals a 6-letter code — only they can ever see it
2. the **seller** sets off, which opens a two-hour window
3. the seller arrives and types the code the buyer reads out
4. the buyer says what actually turned up — all of it, some, or none
5. the card is charged **for what arrived**, not for what was ordered

Two buttons on that page deliberately call an endpoint as the *wrong* party and
show the 403. If a buyer could enter their own code the handover would prove
nothing, and if a seller could inspect they would accept their own delivery in
full every time. Press them — that check is the whole mechanism.

Both parties share one browser because a demo has one browser. Every request
still goes out with the correct kitchen's API key — but the key now lives on
the **Next.js server**, never in the browser. The roles are genuinely
enforced, not simulated. `DEMO_MODE=false` turns the key-sharing off.

The charge response always names which client ran — `prava-live` or
`recorded-fixture-fake`. A demo that quietly fakes a payment while narrating a
real one is the one thing that must never happen here.

---

## The phone — an AI asking permission to spend

Text **+1 213 498 6654** from your iPhone. That phone is now the owner of
Judge's Cafe, and its agent starts talking to you:

> Your agent wants to buy 15kg of Paneer for ₹2,068.00.
> That is above your ₹1,000.00 limit, so it needs you.
> 👍 to approve, 👎 to refuse. Or reply YES or NO.

**Tap 👍 and the bid goes in.** A tapback is a vote — Linq delivers it as a
webhook and the trade proceeds. Below the owner's threshold the agent never
asks; that is the whole point of a threshold.

You also get the delivery code when you win a lot, and a note when the card is
charged for what actually arrived.

```bash
make tunnel        # public HTTPS URL (needed for 👍 to reach you)
make linq-webhook  # point Linq at that URL — re-run whenever the tunnel restarts
make linq-status   # pre-flight: key, line, tunnel, webhook, who has texted
```

**Three things that will bite you:**

- **They must text us first.** Linq sandbox refuses to message anyone who has
  not started the conversation (`403 / 2008`). This is also the consent story.
- **The tunnel URL is inside the webhook signature.** ngrok hands out a new URL
  every restart, so re-run `make linq-webhook` or every 👍 is silently rejected.
  `make linq-status` fails loudly if the registered URL has gone stale.
- **A silent phone never freezes the market.** If nobody answers within two
  minutes the approval expires, the agent records "no answer" and the auction
  closes as normal. With no phone linked at all, kitchens stay fully autonomous.

Everything works without Linq. No key, no tunnel, nobody texting — the market
still runs and the code still shows on `/handover`. The phone is the nicer
path, never the only one.

---

## Real data from Square

```bash
make square    # push the menu, ring up today's sales, connect, sync
```

Then **http://localhost:8000/data-sources** — real vs generated, counted from
the database rather than claimed on a slide.

What is real: the menu (pushed into each Square catalog and read back) and
today's sales (created through the Orders API and paid).

What is not, and why:

- **90 days of history is generated.** Square's `closed_at` is read-only —
  it refuses to be set — so historical sales cannot exist there.
- **Ingredient stock is declared**, via `POST /stock/count`. Square counts what
  a restaurant *sells*, not what it *cooks with*; it has no concept of a recipe.
  Verified against all six sandbox accounts: empty.

Both limits are recorded in `docs/05-RISKS.md` with the exact API error.

---

## Everything else

```bash
make test         # the whole suite
make adversarial  # the attack suite — a failure is a FINDING, not a bug
make lint         # ruff check --fix && ruff format

make up           # just postgres + redis
make migrate      # alembic upgrade head
make dev          # just the api (brain + scheduler run inside it)
make seed         # just the market data
make psql         # a database shell

make square-menu    # just push the menu into the six catalogs
make square-sales   # just ring up today's sales
make sync           # just pull Square into our tables

make tunnel         # public HTTPS URL for Linq webhooks
make linq-webhook   # register that URL with Linq
make linq-status    # is the phone path actually going to work?

make web            # the Next.js app (dev)
make web-build      # production build — run before deploying
```

**The web app lives in `web/`.** Next.js 16, React 19, Tailwind 4, TypeScript.
Deployed to Vercel; the API deploys to Fly. See `docs/07-DEPLOY.md`.

Production splits the api, brain and scheduler into separate processes — see
`docs/01-ARCHITECTURE.md`. They run in one process by default because a demo
where forgetting to start something produces *no error at all* is how a live
run dies. Set `RUN_SCHEDULER_IN_API=false` / `RUN_BRAIN_IN_API=false` to split
them.

---

## The docs

| File | What it's for |
|---|---|
| `CLAUDE.md` | Project rules. Claude Code loads this every session. |
| `docs/00-SPEC.md` | What we're building and why. The north star. |
| `docs/01-ARCHITECTURE.md` | Components, event bus, data model. |
| `docs/02-PROMPT-FOR-CLAUDE-CODE.md` | How to drive the build. |
| `docs/03-PLAN.md` | Phased tasks. Work top to bottom. |
| `docs/04-DEMO.md` | The 2:30 script. Rehearse it. |
| `docs/05-RISKS.md` | **Read the banner.** Answered questions, open risks, and every trap found the hard way. |
| `docs/06-TESTING.md` | How we test, the attack suite, and what is still untested. |
| `docs/07-DEPLOY.md` | Fly + Supabase + Upstash + Vercel, and the traps in each. |
| `docs/plans/` | Written plans for the bigger pieces. |

**Start with `docs/05-RISKS.md`.** It records what is actually true — including
several things a vendor's own documentation got wrong.

---

## Before you record

1. `make check` — all nine green.
2. `make reset` — a clean market, five minutes before you start.
3. Keep **two unused Prava test cards** back. Rehearsing burns them; a passkey
   that suddenly fails is a saturated card, not a broken app.
   `scripts/prava-reset-card.sh` clears one.
