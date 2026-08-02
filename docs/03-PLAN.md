# PLAN

Work top to bottom. One branch per task. Tick the box **only** when the
acceptance test passes, and commit the tick with the code.

If a task takes more than 2× its estimate, STOP and re-plan. Do not
patch forward.

**Read this before you start.** The hour markers assume ~38 working
hours inside a 48-hour window. You are one person and you will sleep.
This plan is deliberately over-scoped so you always know what to do
next — it is NOT a promise that all of it ships. **The cut list at the
bottom is not a contingency, it is the expected path.** Decide what you
are cutting by Saturday lunchtime, while you still have a choice, not at
2am when it makes itself.

---

## PHASE 0 — Before the event (Wed 29 – Thu 30 July)

No product code. Access only. **This phase kills more hackathons than
bugs do.**

- [x] **P0-01** Square developer account. Create **6 sandbox test
      accounts** (Judge's Café + 5 others). *Accept:* you can list
      catalog items from all 6 via API Explorer. (60 min)
      *Done 30 Jul:* 6/6 answer 200 on both `/v2/locations` and
      `/v2/catalog/list`. Tokens in `seeds/square-accounts.local.json`
      (gitignored). All accounts are `US / USD` — harmless, we never read money
      out of Square (see R4). ⚠️ **Every catalog is EMPTY (0 items)**, which
      confirms P2-04 cannot backfill 90 days from Square. These are OAuth
      tokens and **expire 2026-08-29**; refresh tokens saved alongside.
- [x] **P0-02** Prava sandbox key. Run one full payment end to end
      **including the passkey** on the machine you will demo from.
      *Accept:* a settled sandbox transaction visible in the dashboard.
      (90 min)
      *Done 30 Jul:* ₹1400 on card ...7797 reached `credentials_generated`
      with a real Visa network token, dynamic CVV and 12/2027 expiry.
      Session `ses_01KYSWNBM2138GDQF2HEDR9Y5Z`. Recorded in
      `tests/fixtures/prava/payment-result-SUCCESS.json`.
      **INR works end to end** — the currency risk (R4) is dead.
      ⚠️ Rehearsal burns cards: rotate them, keep 2 fresh for the recording.
- [x] **P0-03** **Ask Prava on Discord: can my sellers receive payouts,
      or do I settle centrally through one merchant account I control?**
      Write the answer into `docs/05-RISKS.md`. Everything downstream
      depends on it. (do this FIRST, it has latency)
      *Answered 29 Jul by Discord — "Prava isn't P2P" — and then **PROVED
      first-hand on 2 Aug**, because a Discord answer is exactly what R8 caught
      being wrong. `scripts/probe-prava-payouts.py` calls the live sandbox with
      our working key: every outbound-money route (`payouts`, `transfers`,
      `disbursements`, `beneficiaries`, `withdrawals`, `refunds`, `splits`,
      `balance`, …) returns the SAME 404 as a deliberately nonsensical control
      path, in a run where `/v1/mandates` returns 200. `/v1/cards` and
      `/v1/merchants` return 401 — real routes, wrong key kind, and neither is
      a payout. **There is no way to push money out of Prava.** Settlement is
      central; seller payouts ride our own rail. See R1.*
- [ ] **P0-04** Request Linq and Senso API keys. Register for NANDA.
      (30 min)
- [ ] **P0-05** Confirm WebAuthn/passkey works in the browser you will
      demo from. Prava has no fallback — no passkey, no payment.
- [x] **P0-06** Repo skeleton: `docker-compose.yml` (postgres + redis),
      `pyproject.toml`, `Makefile`, empty package layout, CI-less.
      *Accept:* `make up && make dev` serves `/health`.
      *Done:* `{"status":"ok","db":"ok","redis":"ok"}`, HTTP 200; returns 503
      with a dependency down. Postgres on 5434, Redis on 6380 (5432/5433 are
      icebreakr/layover).
- [ ] **P0-07** Read Prava's REST docs properly. **Their SDK templates
      cover Next.js, Express and Vanilla JS — there is no Python
      template.** Budget 2 hours for raw REST. Record real request and
      response shapes into `tests/fixtures/prava/`.
      ⚠️ **Their prose docs contradict each other and support gave us a
      wrong answer on 29 Jul.** Trust `openapi.json` and recorded
      responses only. See the banner at the top of `docs/05-RISKS.md`.
- [ ] **P0-08** **HTTPS + Allowed Domains (NEW, unplanned).** Prava
      requires the frontend/callback origin to be HTTPS and registered in
      Allowed Domains. We serve `http://localhost:8000`. *Accept:* a
      passkey ceremony completes against our own origin — via cloudflared
      or ngrok if plain localhost is refused. **Do this today. It is the
      classic 2am time sink.** (R7)
- [ ] **P0-09** **Prove the mandate reuse assumption (NEW).** Create a
      recurring mandate with `max_charges` set explicitly to 5, then
      charge it twice — the second time on a later day. *Accept:* both
      charges succeed with no fresh passkey, and an over-cap charge
      returns `THRESHOLD_EXCEEDED`. **Everything in Phase 6 and the whole
      autonomy claim rests on this.** If it fails, we mint one one-time
      mandate per trade instead — the code supports both. (R8)

---

## PHASE 1 — Foundations (Fri, hours 0–2)

- [x] **P1-01** Alembic setup + first migration for all tables in
      `docs/01-ARCHITECTURE.md`. *Accept:* `make migrate` clean on empty
      DB; `\dt` shows every table.
      *Done:* 17 tables + `alembic_version`; `downgrade base` → `upgrade head`
      round-trips clean. Six deltas vs the spec'd schema — see
      `docs/plans/p1-foundations.md`, each marked `DELTA n` in the model file.
- [x] **P1-02** Settings via pydantic-settings, `.env.example`
      committed, secrets never in git. *Accept:* app boots with no env
      set except DB/Redis and reports which integrations are disabled.
      *Done:* boots on DB+Redis alone; startup logs
      `integrations_disabled=[langsmith, linq, openai, prava, senso, square]`.
- [x] **P1-03** `structlog` JSON logging + request ID middleware.
      *Accept:* one request produces one correlated log line.
      *Done:* JSON on stdout, `request_id` on every line of a request,
      inbound `X-Request-ID` honoured, uvicorn's loggers in the same format.
- [x] **P1-04** Redis Streams helper: `publish(event)`,
      `consume(group, handler)` with BLOCK and XACK. *Accept:* unit test
      — publish 3 events, kill consumer after 1, restart, receives the
      remaining 2.
      *Done:* 5 tests against the real Redis, not a mock. Also covers
      redelivery after a handler raises, and per-agent group fan-out.

## PHASE 2 — Connector (Fri, hours 2–5)

- [x] **P2-01** `InventorySource` protocol + `FakeInventorySource`.
      *Accept:* fake returns deterministic items/stock/orders.
      *Done:* `app/clients/inventory/fake.py`. Seeded from a hash of the
      inputs, never `random`, so the same question gives the same answer
      after a restart. 9 tests.
- [x] **P2-02** `SquareInventorySource`: Catalog, Inventory, Orders.
      *Accept:* pulls real data from a sandbox test account into
      `items` and `stock_snapshots`.
      *Done:* `app/clients/inventory/square.py`, written against recorded
      live responses in `tests/fixtures/square/`. All six sandbox accounts
      carry our 10 dishes and a real paid order; `make sync` pulls 15 items
      and today's sales into `items` / `orders_raw` / `usage_daily`.
      ⚠️ NOT `stock_snapshots` — Square holds no ingredient stock (see
      P2-05). 10 tests, all offline.
- [x] **P2-03** Square webhook receiver for order completion, signature
      verified, idempotent on `provider_order_id`. *Accept:* replaying
      the same webhook twice creates one `orders_raw` row.
      *Done:* `app/api/webhooks.py`. HMAC-SHA256 over `notification_url +
      raw body`, compared with `compare_digest`. Replay test asserts the
      second POST inserts zero rows. Not yet exercised against real Square
      traffic — that needs a public URL.
- [x] **P2-04** **90-day backfill on connect.** *Accept:* connecting a
      seeded account immediately produces `usage_daily` rows — no cold
      start, value visible in under a minute.
      *Done:* `make seed` generates 90 days and `make sync` rolls it up —
      3,870 `usage_daily` rows. **The history is GENERATED and labelled as
      such**, because Square's `closed_at` is read-only and rejects any
      attempt to set it. `GET /data-sources` counts real vs generated.
- [x] **P2-05** *(added)* **`POST /stock/count`** — an owner declares what is
      in the walk-in, because Square cannot supply ingredient stock at all.
      *Accept:* a second count REPLACES the first rather than adding to it.
      *Done:* `app/api/stock.py`. All lots in one request share a `taken_at`,
      so a nervous double-tap cannot double the fridge. 7 tests.

## PHASE 3 — Resource brain (Fri, hours 5–8)

- [x] **P3-01** Recipe map: 10 dishes → 15 ingredients, seeded YAML.
      *Accept:* "3 paneer butter masala sold" expands to correct grams.
      *Done:* `seeds/recipes.json` (JSON not YAML — `pyyaml` would be a new
      dependency, rule 6). 3 × PANEER_BUTTER_MASALA → 0.450kg paneer. 13 tests.
- [x] **P3-02** Usage rollup job → `usage_daily`. *Accept:* idempotent —
      running twice does not double-count.
      *Done:* `rebuild_usage` recomputes from `orders_raw` and the upsert SETS
      `qty_used` rather than adding. Run 3× over the same orders → same number.
      A rerun after new orders arrive picks them up.
- [x] **P3-03** **TDD this one.** `days_of_cover`, `days_of_life`, and
      the two signal rules. Write tests first, confirm they fail, commit
      them, then implement. *Accept:* table-driven tests cover zero
      usage, zero stock, no expiry date, and both signal boundaries.
      *Done:* 22 tests, committed failing at `f381b46`, green at the next
      commit. Resolves the four cases the spec left undefined — see the
      docstring in `app/brain/signals.py`. Both boundaries exclusive.
- [x] **P3-04** Brain worker tick emits `signals` rows, deduped so the
      same signal doesn't fire every tick. *Accept:* seeded data
      produces exactly the expected SHORTAGE and SURPLUS set.
      *Done:* seeded kitchen yields exactly `{paneer: SURPLUS, chicken:
      SHORTAGE}` and nothing else. Three consecutive ticks emit 1, 0, 0 —
      deduped by the DB on (restaurant, item, kind, day). Needed DELTA 7:
      `items.reorder_lead_time_days`, which the SHORTAGE rule requires and the
      spec'd schema had nowhere to hold.

## PHASE 4 — Exchange (Fri, hours 8–13) ← the core

**No LLM in this phase. At all.**

- [x] **P4-01** Listing lifecycle: create → open → closed → settled.
      Both `SURPLUS` and `SHORTAGE` kinds. *Accept:* state machine
      rejects illegal transitions with a typed error.
      *Done:* `app/exchange/state.py`. `AlreadyInState` is separate from
      `IllegalTransition` so the scheduler can swallow a double-close (its
      ZRANGEBYSCORE/ZREM is not atomic) while a real bug still surfaces.
- [x] **P4-02** Bid placement with validation: window open, not own
      listing, respects reserve/cap, one live bid per restaurant.
      *Accept:* each rule has a failing-path test.
      *Done:* 10 rules, each with a failing-path test, both reserve
      boundaries tested at exactly the reserve. Rejections carry a human
      reason for the dashboard.
- [x] **P4-03** **Clearing — TDD.** Ascending for SURPLUS (highest
      wins), descending for SHORTAGE (lowest wins). Deterministic
      tie-break: earliest bid, then lowest restaurant id. *Accept:*
      identical inputs always produce an identical winner.
      *Done:* tests committed failing at `d97fe9b`, green next commit.
      Determinism proven over **all 24 permutations** of a tie-heavy bid set,
      not just one ordering. Also implements P6-04's partial-accept maths:
      15kg @ ₹1,400, accept 12kg → ₹1,120, rounding always favouring the buyer.
- [x] **P4-04** Scheduler + timer wheel via Redis sorted set. *Accept:*
      a listing with a 30s window closes automatically; killing and
      restarting the scheduler still closes it.
      *Done:* `pop_due` is a Lua script so read-and-remove is atomic — two
      overlapping schedulers cannot both close one auction. Deadlines live in
      Redis with appendonly on, so a killed scheduler loses nothing.
- [x] **P4-05** No-bid path: expire → notify → mark for fallback.
      *Accept:* listing with zero bids reaches `expired`, not stuck.
      *Done:* zero bids and all-ineligible-bids both reach `expired`.
- [x] **P4-06** Drive a full auction end to end with curl only. **No
      agents yet.** *Accept:* recorded terminal session showing
      publish → 3 bids → close → winner.
      *Done:* `scripts/p4-06-auction.sh`, runs green. publish → 3 bids →
      2 refusals (below reserve, own listing) → close → winner at ₹1,300 →
      idempotent re-close. Found two real bugs the unit tests missed.

> Gate: do not start Phase 5 until P4-06 is recorded. Prove the engine
> before adding intelligence on top of it.

## PHASE 5 — Agents (Fri night, hours 13–18)

- [ ] **P5-01** LangGraph skeleton: perceive → deliberate → policy_gate
      → act → record, Postgres checkpointer. *Accept:* graph runs on a
      fake signal, writes an `agent_decisions` row.
- [x] **P5-02** `deliberate` node with a tight prompt. LLM returns
      **structured JSON only** — a decision plus reasoning, never a
      computed price. *Accept:* malformed model output is caught and
      retried once, then the agent abstains rather than acting.
- [ ] **P5-03** Agent worker consumes `market.events` per consumer
      group. *Accept:* 6 agents run concurrently without duplicate bids.
- [x] **P5-04** LangSmith tracing on, run id stored on every decision.
      *Done:* `app/observability/tracing.py`. Populates
      `agent_decisions.langsmith_run_id`, a column that had existed since the
      first migration and was never written to. Tracing is never load-bearing
      — a real bad key returned 403 and the decision proceeded. Off entirely
      without `LANGSMITH_API_KEY`, and then the package is not even imported.
      *Accept:* you can open a trace from a decision row.
- [x] **P5-05** **Full autonomous cycle.** *Accept:* surplus detected →
      listed → 3 agents bid → winner declared, with zero human input.
      *Done on the stand-in deliberator:* 5 agents consider, 5 bid, winner
      declared, no human input. ⚠️ Runs on `RuleDeliberator`, a TEST DOUBLE.
      Not an AI. Swap in `OpenAIDeliberator` before recording, and if the demo
      ever runs on rules the write-up must say so.

## PHASE 6 — Settlement (Sat morning, hours 18–22)

- [x] **P6-01** Prava client + fake. *Accept:* fake replays recorded
      fixtures; contract test asserts both match.
      *Done 30 Jul:* 26 tests. Built entirely against RECORDED live responses.
      Guards three traps that each cost hours:
      `create_mandate` must send a `mandate_setup` block (a plain session is a
      one-off PURCHASE, and its amount is consumed by the purchase);
      `DB_INFRASTRUCTURE_ERROR` is transient and is retried;
      a session must be polled to a terminal state, never judged on one read.
- [x] **P6-02** Mandate on win: cap = winning bid, 48h validity.
      *Accept:* mandate id persisted, visible in Prava dashboard.
      *Done, but DELIBERATELY CHANGED:* the authorisation is opened when a
      SHORTAGE is POSTED, capped at the walk-away price — not after a bid wins.
      That ordering is the only reason the cap is enforced by Visa rather than
      by our code, which is Beat 3 of the demo. Validity is 7 days (Prava's
      maximum), not 48h. See R5 in `docs/05-RISKS.md`.
- [x] **P6-03** **Charge on confirm — idempotent.** Insert the `charges`
      row inside the transaction FIRST; on unique conflict, return the
      existing charge and never call Prava. *Accept:* firing the same
      confirmation 5× concurrently produces exactly one charge.
      *Done:* 5 concurrent calls → exactly 1 charge row and 1 Prava call.
      ⚠️ The spec'd rule was subtly WRONG. "On conflict, return the existing
      one" silently reports success when the previous attempt died mid-flight
      with the row inserted but no money moved. We branch on the row's STATUS:
      succeeded → return; failed → return; **pending → retry with the same
      key**. Both paths are tested.
- [x] **P6-04** Partial accept charges the accepted amount, always
      ≤ cap. *Accept:* 15kg mandate ₹1,400, accept 12kg → charge ₹1,120.
      *Done:* exactly ₹1,120, and **proven against the live sandbox** —
      remaining fell 1400.00 → 280.00. Rounds down, so rounding only ever
      favours the buyer.
- [x] **P6-05** Reject and timeout paths cancel the mandate and apply a
      reputation penalty. *Accept:* no charge row created.
      *Done:* rejection refuses to charge and creates no row; cancelling marks
      the mandate cancelled. **Reputation penalty is NOT built** — that is
      P9-01, still open.

## PHASE 7 — Delivery + inspection (Sat, hours 22–26)

- [x] **P7-01** Code generation: 6 chars, hashed at rest, bound to
      `listing_id`. *Accept:* plaintext code appears in no log or DB
      column.
      *Done:* proven by reading the whole row back as text and asserting the
      code is absent. Stored as an HMAC keyed on `ENCRYPTION_KEY`, not a plain
      hash — a 6-char code behind bare SHA-256 is reversible in minutes.
      Alphabet drops 0/O/1/I/L: a seller reads this aloud in a noisy kitchen.
- [x] **P7-02** "En route" opens a 2-hour window. *Accept:* entry
      outside the window is refused.
      *Done:* refused before the seller sets off AND after the window shuts.
- [x] **P7-03** Verification endpoint: max 3 attempts, then locked and
      escalated. *Accept:* 4th attempt returns locked, not a match.
      *Done:* even the CORRECT code is refused once locked — otherwise the
      limit only slows an attacker rather than stopping them.
- [x] **P7-04** Inspection prompt after code entry: accept / partial /
      reject. *Accept:* each outcome routes to the right P6 path.
      *Done:* quantities enforced server-side, not trusted from the caller.
      Inspection is refused until the code has been entered — otherwise a buyer
      could confirm goods that never arrived. The `deliveries.id` is stable
      across the whole flow, which is what keeps charging idempotent.

## PHASE 8 — Notifications + policy (Sat, hours 26–29)

- [x] **P8-01** Linq client + fake. *Accept:* fake logs, real one sends.
      *Done:* `app/clients/linq/`. Real client verified against the live API
      (line `+12134986654`, reputation HEALTHY). The fake reports itself as
      `fake-linq`, never `linq`, so nothing can mistake the two.
- [x] **P8-02** Owner messages: bid won, code, en route, sold-for,
      approval request. *Accept:* all five render correctly.
- [x] **P8-03** LangGraph `interrupt()` for over-threshold trades,
      resumed by an iMessage reply, 15-min expiry then auto-decline.
      *Accept:* a ₹5,000 trade pauses; a ₹900 trade does not.
      *Done:* `app/approvals/` + `app/api/linq_webhooks.py`. **No LangGraph
      and no `interrupt()`** — the pause is a database row, not a suspended
      graph, so it survives a restart and can be inspected mid-demo. The agent
      abstains with "waiting for the owner", and the next tick sees the answer.
      Resumed by a **👍 tapback** (`reaction.added`) or a YES/NO text, so it
      works for someone who has never used tapbacks.
      Verified live through the real public webhook URL with Linq's real
      signing secret: forged signature → 401, replay → `duplicate`, 👍 →
      `approved via tapback`.
      ⚠️ Timeout is 120s, not 15 min — a 2:30 demo cannot wait a quarter of an
      hour, and an expired approval frees the market rather than blocking it.
      ⚠️ A kitchen with NO phone linked stays fully autonomous. A threshold
      only means something if somebody is there to ask.

## PHASE 9 — Trust + discovery (Sat, hours 29–32)

- [ ] **P9-01** Reputation: delivery rate, quality rate, payment rate.
      Bootstrap new restaurants at neutral with a "new" badge.
      *Accept:* a rejection visibly moves the score.
- [ ] **P9-02** Senso context in `deliberate` — supplier history and
      claim plausibility. *Accept:* a decision cites retrieved context.
- [ ] **P9-03** NANDA adapter. **PARKED 2 Aug — do this LAST, after the demo
      video (P11-04) and the write-up (P11-05).**
      ⚠️ **THIS TASK AS WRITTEN IS WRONG.** Researched 2 Aug: the track is
      "Best Prava Adapter for NANDA Town", and it wants a PULL REQUEST TO
      THEIR REPO — a payments plugin (`quote` / `pay` / `verify_payment` /
      `refund`), a scenario with a test, a README — plus one successful Prava
      sandbox payment and one handled failure. It is NOT "register our agents
      in a registry", so do not build a registry adapter into `app/`.
      Cheap when we get to it: `app/clients/prava/` already solves the hard
      parts, and their required failure case is our `THRESHOLD_EXCEEDED`.
      Full notes: `docs/plans/nanda-track.md`. Needs P0-04 done first.

## PHASE 10 — The demo surface (Sat, hours 32–38)

- [x] **P10-01** Live dashboard over SSE: market ticker, open auctions,
      bids landing, charges settling, running "earned/saved" total.
      *Accept:* two browsers show the same event within a second.
      *Done:* verified — two `curl` streams received IDENTICAL event lists.
      ⚠️ ONE reader in the API process fans out in memory. A consumer group per
      browser would make them steal each other's messages and each see about
      half the market — flagged in the day-one review, avoided in
      `app/api/events.py`.
- [x] **P10-02** **JUDGE MODE.** A link that makes the visitor
      "Judge's Café". They type a shortage in plain English; six agents
      bid live. *Accept:* a stranger on a fresh browser completes it
      with no instructions in under 90 seconds.
      *Done:* `/judge`. "I just ran out of paneer" → 9.8kg understood → 5
      kitchens considered, **4 bid** → auction closed by the scheduler →
      Cafe Charlie won at ₹2,838.08. Plain English is matched by KEYWORD, not
      a model: instant, offline, and impossible to prompt-inject.
- [x] **P10-03** Agent reasoning panel — show the actual decision text
      next to each bid. *Accept:* readable at 720p on a shared screen.
      *Done:* every decision including refusals. The refusals are the
      interesting ones — "selling this would leave us 3.2 days of cover and a
      replacement takes 3 days".
- [x] **P10-04** Onboarding order fixed: connect POS → **show waste
      number** → then ask for the card. *Accept:* first screen after
      connect shows money, not a form.
      *Done:* `/onboarding` checklist and `/onboarding/pos`. Step 1 is the
      only gate; step 2 is the waste number, and no card is asked for at all.
      Connecting with sample sales produces a real figure from real
      arithmetic — `About ₹18,012.95 went in the bin over 45 days` — on the
      screen straight after connect.
- [x] **P10-07** *(added)* **A kitchen per account.** The website held one
      API key and used it for every visitor, so every signed-in person was
      the same kitchen — a new user saw the demo kitchen's stock and money.
      *Accept:* two signups get two different kitchens, the six seeded ones
      stay unowned and untouched, and `/judge` still works signed out.
      *Done:* `restaurants.auth_user_id`, `POST /kitchens` (idempotent),
      a service path in `app/api/auth.py`, and `requireKitchen()` in
      `web/lib/session.ts`. 22 tests in `tests/test_kitchens.py`.
- [x] **P10-05** *(added)* **The handover screen** — `/handover`. Beat 4 was
      built and tested but had no button; this is the button.
      *Accept:* a won trade can be driven end to end from the screen, with the
      wrong party blocked at every step.
      *Done:* `app/web/fulfilment.html`. Both parties side by side, each
      request carrying its own kitchen's API key, so the role checks are
      genuinely exercised. Two "prove it" buttons call an endpoint as the
      WRONG party and display the 403. Driven live: code → en route →
      verified → 80% inspected → ₹3,554.03 of ₹4,442.54 charged → `settled`,
      and a second press charged nothing.
- [x] **P10-06** *(added)* **`GET /data-sources`** — real vs generated,
      counted from the database. Makes "everything not from Square is
      labelled" checkable instead of asserted.

## PHASE 11 — Ship (Sat, hours 38–48)

- [ ] **P11-01** **Feature freeze.** Nothing new after this line.
- [x] **P11-02** Seed 2 days of trade history so the market has a past.
      *Accept:* dashboard shows prior trades on first load.
      *Done:* `make seed` — 6 kitchens, **90 days** of history, 540 orders,
      stock sized against real usage so the market can actually clear.
      Idempotent: re-run it five minutes before recording.
      ⚠️ The history is GENERATED LOCALLY. Square's sandbox catalogues are
      empty and it timestamps orders server-side, so a 90-day backfill cannot
      come from Square. **The write-up must say so.**
- [ ] **P11-03** **Leave the market running.** *Accept:* it has been up
      3+ hours before you record.
- [ ] **P11-04** Demo video. Open with the money earned, not the
      architecture. Show: judge mode → live bidding → mandate cap
      blocking an overspend → delivery code → partial accept → charge.
- [ ] **P11-05** Submission write-up. Name every track explicitly and
      answer its criteria line by line. Disclose exactly what pre-dated
      the hackathon and what the adapter interface does and doesn't do.
- [ ] **P11-06** Failure drill: kill the agent worker mid-auction and
      restart it. *Accept:* the auction still closes correctly. Do this
      before you record, not after.
- [ ] **P11-07** 👈 **THE LAST THING. Come back to NANDA (P9-03).**
      Parked on purpose on 2 Aug: it is a $1,000 track and the video and
      write-up gate the $10k and $39k ones. Once everything above is ticked,
      read `docs/plans/nanda-track.md` — the research is already done, and
      the task as originally written was aiming at the wrong thing.

---

## Cut list — if you fall behind, cut in this order

1. NANDA adapter (P9-03)
2. Senso context (P9-02) — keep reputation, drop retrieval
3. MarketMan adapter — keep the interface, drop the second impl
4. Partial accept (P6-04) — keep accept/reject only
5. Approval interrupt (P8-03) — make everything autonomous

**NEVER cut:** the deterministic exchange, idempotent charging, the
delivery code, or judge mode. Those four are the project.
