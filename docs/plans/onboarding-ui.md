# Plan — onboarding that actually guides you

> On approval this is copied to `docs/plans/onboarding-ui.md`.
> (The previous contents of this file — the signup-and-gate plan — shipped in
> commits `1d216ba`..`d57ada9` and now live in `docs/plans/signup-and-gate.md`.)

## Context

You signed up, landed on `/onboarding`, and three things were wrong:

1. **Ticks that lie.** "Agent watching" and "Set a spending limit ₹1,000" show
   green ticks. You never did either. They are hardcoded `"done": True` in
   [app/api/onboarding.py:375](app/api/onboarding.py#L375) and
   [:389](app/api/onboarding.py#L389) — they tick because a *default exists*,
   not because anything happened.
2. **My developer notes on your screen.** Steps say `GET /onboarding/waste`
   and `POST /stock/count`. Those are API endpoints, not instructions.
3. **The app never asks.** Only step 1 of 8 has a button. The other seven are
   things you are told to do with no way to do them, no order, and no sense of
   what happens next.

Also fixed already, outside this plan: `/handover` returned *"a valid
X-API-Key header is required"* because the website's `STOCKPOT_API_KEY` was
left over from an older seed. Refreshed and verified `200`. It will go stale
again on every `make seed`, so this plan closes that hole properly.

**Outcome:** one screen that always tells you what to do next, a page for each
thing you actually do, and a tick that only ever means "you did this".

---

## The honesty rule this is built on

> A tick means *you did it*. Anything that is merely true is stated, never
> ticked.

That single rule fixes complaint 1 and reshapes the screen.

---

## Design

### 1. API — a step is a TASK or a FACT

Add `kind: "task" | "fact"` to each step in `GET /onboarding/state`, and
replace every endpoint string in `detail` with plain English.

**Tasks** — you do them, in this order. Tick = done by you.

| # | On screen | Done when |
|---|---|---|
| 1 | Connect your sales | a POS connection exists *(the gate)* |
| 2 | See what you waste | there is usage to compute from |
| 5 | Count what is on your shelf | a stock count exists |
| 7 | Link your phone | an owner contact exists |
| 4 | Let your agent trade for real | `shadow_mode` is False |

Step 4 is the graduation, so it comes last. Its fix is one line — `"done":
not me.shadow_mode` instead of `True`. For the five demo kitchens that is
already False, so they read as done; a new signup reads as not-done, which is
the truth.

**Facts** — true, but not your to-do. Stated, never ticked.

| # | On screen |
|---|---|
| 3 | 5 kitchens trading right now |
| 6 | Spending limit — ₹1,000 *(with a **change** action)* |
| 8 | Card — asked only when a trade is won |

Step numbers stay as they are; they are the canonical ids and tests reference
them. Ordering is the web's job.

### 2. One new endpoint

`POST /onboarding/spending-limit` — step 6 currently has **no way to be set**
at all, which is why it could only ever be a hardcoded tick. Takes
`amount_minor`, validates `>= 0`, writes `auto_threshold_minor`.

No migration: the column already exists
([app/models/core.py:51](app/models/core.py#L51)). Everything else already has
an endpoint — `/onboarding/pos`, `/stock/count`, `/onboarding/link-code`,
`/onboarding/shadow-mode`.

### 3. Web — the hub plus a page per task

**`/onboarding`** — rebuilt as the hub:

```
Set up your kitchen                    [##....]  1 of 5 done

  ✓ 1. Connect your sales
        Square · change

  → 2. See what you waste                  ← the NEXT one, highlighted
        Built from what you actually sold. Takes a second.
        [ Show me ]

    3. Count what is on your shelf
    4. Link your phone
    5. Let your agent trade for real

  ─── Already handled for you ───
  5 kitchens trading right now
  Spending limit  ₹1,000                              change
  Card            asked only when a trade is won
```

Exactly one task is highlighted as next, and it is the first unfinished one.

**Three new pages**, each with the same four parts — *what this is · why it
matters · what happens next · the button*:

- **`/onboarding/stock`** — lists the kitchen's items from `GET /stock`, a
  number box per item, submits to `POST /stock/count`.
- **`/onboarding/phone`** — calls `POST /onboarding/link-code`, shows the code
  and the `sms:` link, polls `/onboarding/state` until the phone lands.
- **`/onboarding/go-live`** — explains shadow mode, then switches it off via
  `POST /onboarding/shadow-mode`. The API already refuses this when no stock
  has been counted, so the page says why before you click.

`/onboarding/pos` and `/onboarding/waste` exist; both gain the same footer.
Every page ends with **Next: <the next thing>** so there is always a way
forward and never a dead end.

### 4. One route handler, not five

Replace `web/app/api/onboarding/pos/route.ts` with
`web/app/api/onboarding/[...path]/route.ts`.

⚠️ **It must whitelist paths.** A catch-all that forwards anything to the API
carrying the service key is an open door with a master key in it. Allowed:
`pos`, `link-code`, `shadow-mode`, `spending-limit`, and `stock/count`.
Anything else is a 404 before it reaches the API.

### 5. Stop the key going stale

Two layers, because this cost real debugging time already:

- `make seed` writes the fresh key into `web/.env.local` as it writes
  `seeds/demo-keys.local.json`. They are generated together, so they should be
  written together.
- `scripts/check.sh` gains an 11th check that the website's key still answers
  `200`. Pre-flight is where this belongs — it is exactly the class of failure
  that looks fine until someone clicks.

---

## Files

| Area | Files |
|---|---|
| API | `app/api/onboarding.py` — `kind`, honest step 4, human `detail`, new `POST /spending-limit` |
| Seed | `app/seed.py` — write `web/.env.local` alongside the demo keys |
| Check | `scripts/check.sh` — verify the website's key |
| Hub | `web/app/onboarding/page.tsx` — rebuilt |
| New pages | `web/app/onboarding/{stock,phone,go-live}/` — page + client island each |
| Existing pages | `web/app/onboarding/{pos,waste}/page.tsx` — shared footer |
| Routing | `web/app/api/onboarding/[...path]/route.ts` replaces `pos/route.ts` |
| Types | `web/lib/api.ts` — `kind` on `OnboardingStep`, stock shape |
| Tests | `tests/test_onboarding.py`, `tests/test_kitchens.py` |

No new Python or npm packages.

---

## Tests

Written first for the two that are not obvious:

- a tick never appears for something the owner did not do — specifically,
  a brand new kitchen reports step 4 and step 6 as **not** done
- the route handler refuses a path outside the whitelist

Plus: the spending limit rejects a negative, and `kind` is present on every
step.

## Verification

```bash
make test              # every existing test still green, plus the new ones
make lint
./scripts/check.sh     # 11 checks now, all passing
```

Then the walk, as a brand new signup:

1. Sign up → `/onboarding` shows **0 of 5 done**, step 1 highlighted.
2. Connect Square → step 1 ticks, step 2 becomes the highlighted one.
3. Waste → stock → phone → go-live, each reachable by button, each saying
   what happens next.
4. At every point, nothing is ticked that you did not do.
5. `/handover` and `/market` still load; `/judge` still works signed out.

I paste the output rather than saying it works (TIER 1 rule 7). Small commits,
one subject each, you as the only author.

## Out of scope

Step 8 (authorise a card) stays deferred — it is asked when a trade is won,
which is Prava's flow and already built. No visual redesign of `/market`,
`/judge` or `/handover`. `/handover` stays the demo console, as recorded in
`docs/05-RISKS.md`.
