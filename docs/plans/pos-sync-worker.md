# Plan — keep the till in step, every 30 minutes

> On approval this is copied to `docs/plans/pos-sync-worker.md`.
> (The previous contents — the Square first-run plan — shipped in `8b970d9`..
> `898be71` and live in `docs/plans/square-first-run.md`.)

## Context

Pasting a Square key now pulls the data **once**. After that nothing ever
refreshes it: no cron, no timer, nothing. A kitchen sells all through lunch
and the agent keeps reasoning on breakfast numbers.

That matters because **the agent trades while nobody is watching.** Stale
stock is not a cosmetic problem — it is the agent offering to sell paneer that
was cooked two hours ago.

You suggested refreshing when someone opens a screen instead. Good instinct,
and I checked the thing that would have made it necessary: **a Square sync
touches zero Redis**, so it costs nothing on the meter that was actually
biting us. Which leaves only the downsides of on-open — an agent running blind
between visits, a slow round trip on every page load, and five syncs firing
when five people open the dashboard at once.

So: a timer for correctness, plus your idea kept where it belongs — a visible
"last updated" and a **Refresh now** button for a human who wants it now.

**Outcome:** a connected till stays current on its own, and nobody has to know
that to use the app.

---

## Design

### 1. One more worker, shaped like the two that exist

`app/workers/possync.py`, mirroring `app/workers/brain.py` exactly: a loop
that does the work, sleeps, and repeats. No cron, no Celery — consistent with
everything already here.

```
pos_sync_seconds: float = 1800.0      # 30 minutes
run_pos_sync_in_api: bool = True      # same shape as run_brain_in_api
```

Wired in `app/main.py` beside the scheduler and brain.

⚠️ **Its own interval, deliberately.** Hanging this off the brain's 10-second
tick would hammer Square's API for no benefit. Stock does not change 360 times
an hour.

### 2. Almost all the work already exists

`sync_all` ([app/sync/service.py:262](app/sync/service.py#L262)) already
sweeps every POS connection **and already isolates failures per kitchen** —
"a demo where a single expired token blanks the whole market is worse than a
demo missing one kitchen". The worker is a loop around it.

`sync_restaurant` already stamps `last_synced_at`
([service.py:200](app/sync/service.py#L200)), so the screen has a real
timestamp to show without anything new being stored.

### 3. Real tills only

The sweep passes `restaurant_ids` for connections whose provider is not
`fake`.

A sample kitchen has no till to read. Its starter history was a one-time gift
at signup, and re-running a generator on a timer would make invented sales
quietly accumulate as though the kitchen were trading — the opposite of the
labelling rule everything else follows.

⚠️ **Known limitation, stated rather than hidden:** a sample kitchen's data
therefore ages. Its 45 days end at signup, so after a fortnight its recent
window is mostly empty days and its usage rate drifts down. Fine for a demo,
wrong for anything long-lived. Noted in `docs/05-RISKS.md`; the fix is real
sales, not more invented ones.

### 4. Your idea, kept as the manual escape hatch

- `POST /onboarding/sync` — refresh this kitchen now, reusing
  `sync_restaurant`. Bounded and non-fatal, exactly like connect.
- The connect screen shows **"Last updated 12 minutes ago"** from
  `last_synced_at`, with a **Refresh now** button.

Not on page load: a sync is a network round trip to Square, and no screen
should wait on a third party to render.

---

## Files

| Area | Files |
|---|---|
| Worker | `app/workers/possync.py` (new), `app/main.py` (wire it) |
| Config | `app/config.py` — `pos_sync_seconds`, `run_pos_sync_in_api` |
| API | `app/api/onboarding.py` — `POST /onboarding/sync`, expose `last_synced_at` |
| Web | `web/app/onboarding/pos/` — last-updated line and Refresh now |
| Env | `.env.example`, `.env.dev`, `.env.prod` — the interval |
| Docs | `docs/05-RISKS.md` — the sample-data ageing note |
| Tests | `tests/test_sync.py` |

No new packages. No migration. Reuses `sync_all` and `sync_restaurant`.

---

## Tests

- the sweep **skips fake connections** and touches only real tills
- one kitchen's broken token does not stop the others — already true in
  `sync_all`, pinned here because the worker is what makes it matter
- the worker stops cleanly when asked, and a failed sweep does not kill the
  loop (a dead sync worker must not take the app down with it)
- the manual endpoint refuses a kitchen with no connection, clearly

⚠️ Tests must not reach the real Square. `PRAVA_*`-style env pinning bit us
once already; here the fake source and explicit `restaurant_ids` keep a sweep
from wandering into whatever real connections sit in the database.

## Verification

```bash
make test
make lint
./scripts/check.sh       # still 12/12
```

Then live:

1. Start the app and show `possync.started` in the log with its interval.
2. Ring up a fresh sale in Square (`make square-sales`).
3. Wait for one tick, and show the order count rising with nobody touching
   anything.
4. Press **Refresh now** and watch "last updated" reset.
5. Confirm the six demo kitchens are untouched — they have no POS connection,
   so the sweep skips them entirely.

I paste the output rather than saying it works (TIER 1 rule 7). Small commits,
one subject each, you as the only author.

## Out of scope

No webhook-driven sync — Square can push order updates, and that is the right
long-term answer, but it needs a public endpoint and signature checking and is
a separate piece of work. No change to the brain or scheduler intervals.
