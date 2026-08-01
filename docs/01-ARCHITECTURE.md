# ARCHITECTURE

## Component map

```
Square ──webhook──▶ [connector] ──▶ Postgres (stock, orders)
                                        │
                                        ▼
                                  [resource brain]
                          recipe expansion · usage rollup
                          days_of_cover · days_of_life
                                        │
                             SHORTAGE / SURPLUS signal
                                        │
                                        ▼
   Senso ──context──▶       [agent runtime]        ◀── LangSmith traces
                        LangGraph, one graph per restaurant
                                        │
                          publish · bid · accept/reject
                                        │
                                        ▼
  Redis Streams ◀──────────────▶   [EXCHANGE]   ──▶ Postgres
  market.events                  deterministic         listings, bids
  (consumer group per agent)      NO LLM HERE
                                        │
                                 winner declared
                                        │
              ┌─────────────────────────┼─────────────────────────┐
              ▼                         ▼                         ▼
       [settlement]                [notifier]               [scheduler]
    Prava mandate → charge      Linq iMessage          auction close,
    idempotent, audited                                delivery timeout
              │
              ▼
      [dashboard] — SSE live feed, judge mode
```

## Process layout

Four processes. Keep it to four.

| Process | Command | Responsibility |
|---|---|---|
| `api` | `uvicorn app.main:app` | HTTP, webhooks in, SSE out, dashboard |
| `worker-agents` | `python -m app.workers.agents` | LangGraph runtime, consumes `market.events` |
| `worker-brain` | `python -m app.workers.brain` | Usage rollup + signal emission, runs on a tick |
| `scheduler` | `python -m app.workers.scheduler` | Auction close + delivery timeouts |

**IMPORTANT:** agent LLM calls must NOT run inside FastAPI request
handlers. They will block the event loop and your dashboard will freeze
mid-demo. Agents live in `worker-agents` only.

## Message bus — Streams, not pub/sub

**Do not use Redis pub/sub.** It is fire-and-forget: no persistence, no
replay, no acknowledgement. An agent restarting during a publish never
sees the listing — a silently lost bid, and on stage, a mysteriously
empty auction.

Use **Redis Streams with consumer groups**:

- One stream: `market.events`
- One consumer group per restaurant agent: `agent:{restaurant_id}`
- `XADD` to publish, `XREADGROUP ... BLOCK 5000` to consume, `XACK` on
  completion
- Redelivery of unacked messages handles agent crashes for free

**Use BLOCK, never a polling loop.** Upstash's free tier is 500K
commands/month (~16K/day) with 256MB and 10GB bandwidth; six agents
polling every second will burn it before lunch. For the hackathon,
plain Redis in docker-compose is simpler and unlimited — use Upstash
only if you deploy.

### Event types on `market.events`

```
listing.published    {listing_id, type, item, qty, expires_at, ...}
bid.placed           {listing_id, bid_id, restaurant_id, price_minor}
listing.closed       {listing_id, winner_bid_id | null}
delivery.enroute     {listing_id, window_closes_at}
delivery.confirmed   {listing_id, accepted_qty, outcome}
settlement.charged   {listing_id, amount_minor}
```

## Auction expiry — timer wheel

Do not add Celery beat. Use a Redis sorted set:

```
ZADD auction:close  <close_unix_ts>  <listing_id>
ZADD delivery:timeout <deadline_ts>  <listing_id>
```

The `scheduler` process runs a 1-second tick:
`ZRANGEBYSCORE key -inf now` → close each → `ZREM`.

Simple, restart-safe, no extra dependency.

## Adapter interface — this is what makes the pitch honest

```python
# app/clients/inventory/base.py
class InventorySource(Protocol):
    async def list_items(self, account_id: str) -> list[Item]: ...
    async def get_stock(self, account_id: str) -> list[StockLevel]: ...
    async def get_orders(self, account_id: str, since: datetime) -> list[Order]: ...
```

Implementations:
- `SquareInventorySource` — fully working
- `MarketManInventorySource` — built against their published schema,
  key pending
- `FakeInventorySource` — drives tests and the seeded demo

Say exactly this in the submission: one adapter interface, Square live,
MarketMan written against documented schema, others named. Claiming
integrations you don't have is how you lose credibility in Q&A.
Describing your architecture accurately is how you gain it.

## LangGraph shape (one graph per restaurant)

```
                    ┌──────────────┐
   signal / event──▶│   perceive   │  load stock, signals, market state
                    └──────┬───────┘
                           ▼
                    ┌──────────────┐
                    │  deliberate  │  LLM: is this fair? substitute ok?
                    └──────┬───────┘  reads Senso context
                           ▼
                    ┌──────────────┐
                    │ policy_gate  │  under threshold? → act
                    └──────┬───────┘  over? → interrupt()
                     ┌─────┴─────┐
                     ▼           ▼
              ┌──────────┐  ┌──────────────┐
              │   act    │  │ await_human  │  iMessage, 15min expiry
              └────┬─────┘  └──────┬───────┘
                   │◀──────────────┘
                   ▼
            ┌──────────────┐
            │    record    │  write agent_decisions row + LangSmith
            └──────────────┘
```

- Use LangGraph `interrupt()` for `await_human` — it is built for
  exactly this pause-and-resume-from-iMessage pattern.
- Checkpoint to Postgres so an agent can resume mid-decision after a
  crash.
- LLM is used ONLY in `deliberate`. All arithmetic in Python. Models are
  bad at arithmetic and a wrong number on stage is fatal.

## Data model

```sql
restaurants(id, name, lat, lng, radius_m, auto_threshold_minor,
            reputation, created_at)

pos_connections(id, restaurant_id, provider, account_id,
                access_token_enc, last_synced_at)

items(id, restaurant_id, sku, name, unit, shelf_life_days)

recipes(id, restaurant_id, dish_sku, item_id, qty_per_unit)

stock_snapshots(id, restaurant_id, item_id, qty, expires_on, taken_at)

orders_raw(id, restaurant_id, provider_order_id, payload_jsonb,
           occurred_at)   -- UNIQUE(restaurant_id, provider_order_id)

usage_daily(restaurant_id, item_id, day, qty_used)  -- PK all three

signals(id, restaurant_id, item_id, kind, qty, days_of_cover,
        days_of_life, created_at, consumed_at)

listings(id, restaurant_id, kind, item_id, qty, unit,
         reserve_minor, closes_at, status, winner_bid_id, created_at)

bids(id, listing_id, restaurant_id, price_minor, qty,
     created_at, status)  -- UNIQUE(listing_id, restaurant_id) latest

delivery_codes(listing_id PK, code_hash, window_opens_at,
               window_closes_at, attempts, used_at)

deliveries(id, listing_id, enroute_at, confirmed_at, accepted_qty,
           outcome)  -- outcome: accepted|partial|rejected|timeout

mandates(id, listing_id, prava_mandate_id, cap_minor, expires_at,
         status)

charges(id, listing_id, delivery_confirmation_id, amount_minor,
        prava_token_id, status, created_at,
        UNIQUE(listing_id, delivery_confirmation_id))  -- idempotency

agent_decisions(id, restaurant_id, listing_id, node, input_jsonb,
                reasoning, output_jsonb, langsmith_run_id, created_at)
```

**The `UNIQUE(listing_id, delivery_confirmation_id)` on `charges` is your
idempotency key.** Insert the charge row first inside the transaction;
if it conflicts, the charge already happened — return the existing one.
Never call Prava before that row exists.

## Security notes worth 30 seconds in the demo

- Delivery codes stored hashed, never plaintext.
- POS access tokens encrypted at rest.
- Every agent decision is append-only and attributable.
- The mandate cap is enforced at the card network, not by our code —
  meaning even a compromised agent cannot overspend.
