# PLAN — what is left, and the order to build it

Written 31 Jul, after settlement was proven end to end against the live Prava
sandbox. This supersedes the ordering in `docs/03-PLAN.md` for everything that
remains; the task IDs still refer back to that file.

**State at the time of writing:** 26 of 57 tasks done, 193 tests passing.
Working and proven: the deterministic exchange, the resource brain, six live
Square accounts, encrypted POS tokens, delivery codes, and the complete money
path including a real ₹1,120 charge and a Visa-enforced over-cap refusal.

**Missing, and it is the visible half:** nothing decides anything (no agents),
and there is nothing to look at (no dashboard, no judge mode).

---

## The three things that must be true on stage

1. A stranger types a shortage and **six agents visibly bid** for it.
2. A **winner is declared** and the reasoning is readable next to each bid.
3. Money moves **on its own**, out of a budget the owner approved once.

Everything below serves one of those three. Anything that does not is on the
cut list at the bottom.

---

## STEP 1 — Reference prices  (blocks everything else)

**Why first:** `reference_prices` exists but is EMPTY. An agent cannot decide
what to bid because there is nothing to bid against. This is the single
blocking dependency for the agents, and it was flagged on day one.

- **1.1** Seed `seeds/reference-prices.json` — one price per ingredient for
  all 15 in `seeds/recipes.json`, in paise, plausible for an Indian kitchen
  (paneer ~₹320/kg, chicken ~₹220/kg, onion ~₹40/kg …).
- **1.2** `app/brain/pricing.py`: load prices, and a **deterministic** bid
  price function.

  Pricing rule, all arithmetic in Python and no model involved:

      surplus lot, d days from spoiling  ->  discount grows as d falls
          d >= 3   -> 70% of reference
          d == 2   -> 55%
          d <= 1   -> 40%       (it is nearly worthless to the seller)

      shortage       ->  buyer pays a premium over reference, capped at the
                         walk-away price

  A judge WILL ask "how does it decide the price?" — a table beats a shrug.
- **1.3** Tests: every recipe ingredient has a price; discount curve is
  monotonic; a bid never exceeds a SHORTAGE walk-away or falls under a SURPLUS
  reserve.

**Done when:** `bid_price_for(signal, listing)` returns a defensible number for
every ingredient, and no agent code has to invent one.

---

## STEP 2 — The agents  (P5)

**The decision-maker is swappable.** Rules now, OpenAI when the key lands, same
code either way. `docs/01-ARCHITECTURE.md` already says the LLM lives ONLY in
`deliberate` — so that is the only thing that gets replaced.

- **2.1** `app/agents/deliberate.py` — the seam:

      class Deliberator(Protocol):
          async def decide(self, ctx: AgentContext) -> Decision

  `Decision` = `{act: bid|abstain, reasoning: str, confidence: float}`.
  **The price is NEVER decided here.** Step 1 computes it in Python. The
  deliberator only decides *whether* to trade and *why*, which is exactly the
  split `docs/01-ARCHITECTURE.md` demands: "Models are bad at arithmetic and a
  wrong number on stage is fatal."

- **2.2** `RuleDeliberator` — works today, no key, no network:
  - bid if the item is on my shopping list and the price beats my reference
  - abstain if I already hold plenty (`days_of_cover` is healthy)
  - abstain if it spoils before I could use it — *this reasoning line is
    genuinely interesting to watch*
  - give each of the six restaurants a **personality** (a cautious one, an
    aggressive one, a bulk buyer) so the bidding is not six identical numbers.
    Six agents that all bid the same is a boring 20 seconds of demo.

- **2.3** `OpenAIDeliberator` — same interface, structured JSON out, one retry
  then abstain. **Not wired until the key exists.**
  ⚠️ If the demo runs on rules, the write-up and the narration must say so.
  Calling a rules engine "our AI agent" is exactly the kind of thing that
  unravels in Q&A.

- **2.4** `app/workers/agents.py` — six consumer groups, one per restaurant,
  each on its own Redis connection. The bus already supports this and is
  tested; `run_consumers` exists for precisely this.

- **2.5** Every decision writes an `agent_decisions` row: node, input, the
  reasoning text, output. The audit trail is a product feature and Beat 2 of
  the demo reads from it.

**Done when:** a SURPLUS signal is posted and six agents bid unattended, each
with a different, readable reason, and a winner is declared. No human input.

---

## STEP 3 — The screen  (P10)

Nothing visual exists. This is what a judge actually looks at.

- **3.1** SSE feed at `GET /events`. **One consumer reading the Redis stream
  inside the API process, fanning out to an in-memory list of browsers.**
  NOT a consumer group per browser — browsers would steal each other's
  messages and each see roughly half. This was flagged in the day-one review
  and would otherwise fail P10-01's "two browsers show the same event".
- **3.2** Dashboard: market ticker, open auctions, bids landing live, charges
  settling, a running "earned/saved" total.
- **3.3** Agent reasoning panel next to each bid. Readable at 720p on a shared
  screen — the judge is watching a compressed video call, not sitting next to
  you.
- **3.4** **JUDGE MODE.** A link that makes the visitor Judge's Café. They type
  a shortage in plain English; six agents bid live.

  **Payment in judge mode is SOLVED** (R8, 31 Jul): pre-approve one budget for
  Judge's Café with a passkey before recording. Agents then settle against it
  with nobody touching anything. The judge sees money move without needing a
  fingerprint of their own.

**Done when:** a stranger on a fresh browser completes the whole thing with no
instructions, and two browsers show the same event within a second.

---

## STEP 4 — A market with a past  (P11-02)

`docs/04-DEMO.md` rule zero: "a market with a past is a completely different
object to a judge than one that starts when you click a button."

- **4.1** `app/seed.py` (`make seed`): six restaurants, catalogues, ~90 days of
  synthetic order history, current stock with realistic expiry dates, and two
  days of completed trades with charges and ledger entries.
- **4.2** Generate the history **locally**. Square's sandbox catalogues are
  EMPTY and it timestamps orders server-side, so a 90-day backfill cannot come
  from Square. Say so plainly in the write-up — nobody will mind, and it is
  better than being caught.
- **4.3** The seed must be idempotent and re-runnable. `make seed` five
  minutes before recording should give a clean, known-good market.

---

## STEP 5 — Ship  (P11)

- **5.1** Feature freeze.
- **5.2** Leave the market running 3+ hours before recording.
- **5.3** **Failure drill (P11-06):** kill the agent worker mid-auction, restart
  it, confirm the auction still closes. Do this BEFORE recording.
- **5.4** Demo video, per `docs/04-DEMO.md`. Open with money, not architecture.
- **5.5** Write-up. Disclose honestly: what is generated data, whether the
  agents ran on rules or on a model, and that settlement is central rather than
  peer-to-peer.

---

## Cut list — decide by Saturday lunchtime, not at 2am

Cut in this order. Cutting all five buys roughly a day, and that day should go
to STEP 3, because the screen is the only part a judge sees.

1. NANDA adapter (P9-03)
2. Senso context (P9-02)
3. MarketMan adapter — keep the interface, drop the second implementation
4. iMessage / Linq entirely (P8) — also removes the unanswered question of
   whether Linq can even RECEIVE replies, which P8-03 depends on
5. Reputation (P9-01)

**Never cut:** the deterministic exchange ✅, idempotent charging ✅, the
delivery code ✅, judge mode ❌ (still to build).

Three of those four are already done. Judge mode is the last one standing, and
it is in STEP 3.

---

## Known risks carried into this plan

- **The agents are the pitch and they are unbuilt.** STEP 2 is the largest
  single piece of work left.
- **Prava's sandbox is flaky.** `DB_INFRASTRUCTURE_ERROR` is transient and is
  retried; the fake replays recorded responses so nothing blocks on them.
- **Cards saturate with rehearsal.** Five test cards, two already used. Keep
  two untouched for the recording. `scripts/prava-reset-card.sh` clears a card
  if a passkey starts failing.
- **Nothing is in git.** Not a build risk — an everything risk.
