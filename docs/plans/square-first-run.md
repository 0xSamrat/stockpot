# Plan — make real Square data actually work

> On approval this is copied to `docs/plans/square-first-run.md`.
> (The previous contents — the standing-mandate plan — shipped in `a0932ed`..
> `9e0f9fd` and live in `docs/plans/standing-mandate.md`.)

## Context

You asked: put real menus and orders into all six Square accounts, make
pasting a key pull that data, and stop depending on 90 days of history that
can never exist.

You were right on all three, and one part of it is currently broken in a way
that would embarrass us live.

**Pasting a Square key syncs nothing.** `POST /onboarding/pos` saves the token
and stops. You connect a real till and get an empty kitchen.

**And the usage maths assumes history that a new kitchen does not have:**

```python
start = today - timedelta(days=window_days)   # 14
end   = today - timedelta(days=1)
...
total / Decimal(window_days)                  # ALWAYS divided by 14
```

One real day of Square sales therefore produces a daily-usage figure **14×
too low**. Everything downstream inverts:

- days of cover reads 14× longer → **nothing is ever short**
- everything looks like more than the kitchen can use → **everything is surplus**
- the agent tries to sell the whole fridge and never buys

So a judge who pastes their own Square key today gets an agent behaving
backwards. That is the real bug behind your question.

**Outcome:** paste a key, get your catalog and sales, and get numbers that are
thin but *right* — with the demo kitchens completely unchanged.

---

## The one risky change, and what makes it safe

`usage_rates` divides by a fixed 14 days. It should divide by **the days we
have actually been watching**.

```
span = min(window_days, days from your first order to yesterday)   # never < 1
```

Days inside that span with no sales still count as zero — that part of the
current comment is right, and a kitchen that sells nothing on Mondays really
does use less per day. What is wrong is counting days **before we ever saw
them** as zero. We were not watching; nothing was sold to us.

⚠️ **THE DEMO IS PROVABLY UNCHANGED.** The seeded kitchens hold 90 days of
orders, so `min(14, 90)` is still 14 and every number they produce is
identical. A test pins exactly that, because this is the brain's core figure
and six other places read it
([runner.py:104](app/agents/runner.py#L104), [tick.py:56](app/brain/tick.py#L56),
[judge.py:143](app/api/judge.py#L143), seed, starter).

**One extra rule for a first connection:** the window ends yesterday, because
today is a half-finished day and counting it drags the average down. Keep
that — *unless there is nothing before today at all*, in which case use today.
Otherwise someone pastes a key, rings up sales, and sees zero until tomorrow.

---

## Design

### 1. Pasting a key pulls the data

`POST /onboarding/pos` with `provider=square` calls the existing
`sync_restaurant` ([app/sync/service.py:155](app/sync/service.py#L155)) after
saving the connection. It is already idempotent — items upsert, known orders
are skipped, usage recomputes — so a retry is safe.

Bounded and non-fatal: a slow or failing Square must not lose the connection
you just made. On timeout the token stays saved, and the response says the
sync is still to happen rather than claiming success.

The response reports what actually arrived — items and orders pulled — so the
screen can say "12 dishes and 47 sales" instead of a silent tick.

### 2. Fill all six Square accounts, for real

Both scripts already exist and both loop over all six:

```bash
uv run python scripts/square-push-menu.py       # catalog -> all 6
uv run python scripts/square-ring-up-sales.py   # a real day of sales -> all 6
```

⚠️ **These write to a real Square sandbox.** They are idempotent, but they are
outward-facing, so I run them once and paste what came back.

Account 1 already holds 10 real catalog items and 3 real orders from 31 Jul —
so this is topping up, not starting from nothing.

### 3. Say what is real, louder

`GET /data-sources` currently reports `orders_from_a_real_pos: 0`. After this
it will not be zero, and that is the number worth putting on screen during the
demo. No new endpoint — it already splits real from generated.

---

## Files

| Area | Files |
|---|---|
| Brain | `app/brain/store.py` — `usage_rates` span, and the first-connection rule |
| API | `app/api/onboarding.py` — sync after a Square connect |
| Web | `web/app/onboarding/pos/ConnectPos.tsx` — report what was pulled |
| Scripts | none changed; both are run as they are |
| Tests | `tests/test_brain_store.py`, `tests/test_kitchens.py`, `tests/test_sync.py` |

No new packages. No migration.

---

## Tests

Written first, because this changes the number the whole brain rests on.

- **the demo kitchens produce identical rates** — 90 days of history, span
  still 14. This is the regression that matters.
- one day of history gives that day's rate, **not one fourteenth of it**
- a kitchen whose only sales are today still gets a rate, rather than zero
- a quiet day inside the span still counts as zero — the existing behaviour
  must not be lost while fixing the other case
- connecting Square pulls items and orders, and reports the counts
- a Square that times out keeps the connection and says the sync is pending

## Verification

```bash
make test              # existing green, plus the new ones
make lint
./scripts/check.sh     # still 12/12
```

Then, for real:

1. Run both Square scripts; paste what they report.
2. Sign up fresh, paste a real sandbox token, and show the pulled counts.
3. `GET /data-sources` shows real POS orders greater than zero.
4. Compare a seeded kitchen's usage rates before and after — identical.
5. Watch the new kitchen's agent decide, and check it is not calling
   everything surplus.

I paste the output rather than saying it works (TIER 1 rule 7). Small commits,
one subject each, you as the only author.

## Out of scope

No manual "I have no till" entry screen — that is a separate idea and a
separate plan. No change to how charges or mandates work. Not touching the
90-day generated history: it stays, it stays labelled `generated`, and
`/data-sources` keeps counting it separately.
