# Plan — P0-06 + Phase 1 (Foundations)

> **STATUS: COMPLETE.** All five tasks done and verified 2026-07-29.
> Evidence at the bottom. Outcomes noted inline where reality differed.

## Context

Stockpot is a 48-hour hackathon build, demoing Aug 2. The repo currently
contains six docs and zero code. Phase 0 in [docs/03-PLAN.md](docs/03-PLAN.md)
is mostly access tasks that need you, not me (Square accounts, Prava sandbox
key, Discord question R1, passkey test). The one Phase 0 task I can do is
**P0-06** (repo skeleton), and it unblocks all of **Phase 1**.

Goal of this block: `make up && make migrate && make dev` serves `/health`
against a real Postgres and Redis, with every table created, config loaded,
structured logging on, and a crash-safe Redis Streams helper under test.
That is the floor everything else stands on.

You said you'd figure the open questions out on the way. This plan does not
try to resolve them — it just avoids baking the known-broken bits into the
first migration, since that migration creates every table in the project.

---

## Step 0 — Make stockpot its own git repo

`git rev-parse --show-toplevel` returns `/home/user1`. Stockpot is untracked
inside a repo rooted at your **home directory** (0 tracked files, but two
commits from the Solidity project).

Consequences if left alone:
- `git checkout -b task/P1-01` branches your entire home directory.
- `git add -A` from here would stage `.gnupg/`, `.config/`, `.claude.json`,
  `.ssh/`, and the four `.applypilot-*.env` files. That is a credential leak
  one keystroke away, and the per-task branching workflow in CLAUDE.md walks
  straight into it.

Action: `git init` inside `/home/user1/Folder/programs/stockpot`, write a
`.gitignore`, make the first commit there. Your home repo is untouched.

---

## Step 1 — P0-06: repo skeleton

Files created:

```
pyproject.toml            uv project, deps below, ruff + pytest config
Makefile                  up / down / migrate / dev / worker / test / seed / lint
docker-compose.yml        postgres:16, redis:7, named volumes, healthchecks
.env.example              committed; .env gitignored
.gitignore
app/__init__.py
app/main.py               FastAPI app, GET /health -> db + redis ping
app/config.py             (Step 3)
app/logging.py            (Step 4)
app/db.py                 async engine + sessionmaker
app/models/__init__.py    (Step 2)
app/bus/__init__.py       (Step 5)
app/exchange/__init__.py  empty — reserved, no LLM ever lands here
app/clients/__init__.py   empty
app/workers/agents.py     stub main() that logs and exits
app/workers/brain.py      stub
app/workers/scheduler.py  stub
tests/conftest.py
tests/fixtures/.gitkeep
tests/fakes/__init__.py
alembic.ini, alembic/env.py, alembic/versions/
```

**Accept:** `make up && make dev`, then `curl localhost:8000/health` returns
`{"status":"ok","db":"ok","redis":"ok"}`.

### Dependencies (CLAUDE.md rule 6 — flagging, not assuming)

Runtime: `fastapi`, `uvicorn[standard]`, `sqlalchemy[asyncio]`, `asyncpg`,
`alembic`, `pydantic`, `pydantic-settings`, `structlog`, `redis`.
Dev: `pytest`, `pytest-asyncio`, `ruff`.

All twelve are either named explicitly in CLAUDE.md TIER 3 or are the required
driver for something named there (`asyncpg` for SQLAlchemy async, `redis` for
Streams). Nothing here is a judgement call. No LangGraph/OpenAI/Square packages
yet — those come with their phases.

---

## Step 2 — P1-01: Alembic + first migration

One migration creating every table in
[docs/01-ARCHITECTURE.md](docs/01-ARCHITECTURE.md#L157-L199). SQLAlchemy 2.x
declarative models in `app/models/`, `timestamptz` everywhere, money as
`BIGINT` named `*_minor`, no floats.

**Accept:** `make migrate` clean on an empty DB; `\dt` lists every table;
`alembic downgrade base` then `upgrade head` round-trips.

### Six deltas from the spec'd schema — reject any you don't want

These are cheap now and expensive at hour 20, because this migration defines
every table. Each is one or two lines.

| # | Change | Why |
|---|---|---|
| 1 | `bids`: partial unique index on `status='live'` instead of hard `UNIQUE(listing_id, restaurant_id)` | As spec'd, a restaurant can never raise its bid without overwriting history. An ascending auction where nobody can raise is not an auction. |
| 2 | `charges`: add `status` (`pending\|succeeded\|failed`) + `prava_idempotency_key`. Keep the existing unique key. | Without status, a Prava timeout leaves a row that every retry reads as "already charged" — silent non-payment, on the exact path CLAUDE.md says judges will probe. |
| 3 | `signals`: add `UNIQUE(restaurant_id, item_id, kind, day)` | P3-04 requires dedup across ticks and there is currently nothing to hang it on. |
| 4 | **New** `reference_prices(item_sku, unit, price_minor, currency, source, as_of)` | No table in the model carries a price. Agents cannot compute a bid and P4-02 cannot validate a reserve. This blocks Phase 4 and all of Phase 5. |
| 5 | **New** `ledger_entries(id, restaurant_id, listing_id, direction, amount_minor, currency, kind, created_at)` | If R1 comes back "central settlement only", the spec's fallback is "record the payable and show it in the ledger" — and there is no ledger. |
| 6 | `currency CHAR(3)` on every money-bearing table + one `CURRENCY` setting | Nothing states a currency. Every doc says ₹; the sandboxes are probably USD. Cheap insurance against a mismatch on stage. |

Deltas 1–3 fix things that are broken as written. 4 is load-bearing for Phase 4.
5 and 6 are hedges — say no and I'll drop them.

---

## Step 3 — P1-02: settings

`app/config.py` with pydantic-settings. Required: `DATABASE_URL`, `REDIS_URL`.
Everything else optional (`SQUARE_*`, `PRAVA_*`, `LINQ_*`, `SENSO_*`,
`OPENAI_*`, `LANGSMITH_*`). On boot, log one line naming which integrations are
enabled and which are disabled.

**Accept:** app boots with only DB and Redis set, and reports the disabled list.

---

## Step 4 — P1-03: structured logging

`structlog` JSON to stdout. Middleware assigns a request ID, binds it via
contextvars so every log line in that request carries it. Uvicorn's own loggers
routed through structlog so the output is one format, not two.

**Accept:** one request produces correlated lines sharing a request ID.

---

## Step 5 — P1-04: Redis Streams helper

`app/bus/` with:
- `publish(event_type, payload) -> message_id` — `XADD` to `market.events`
- `consume(group, consumer, handler)` — `XREADGROUP ... BLOCK 5000`, `XACK`
  only after the handler returns cleanly; failures stay pending for redelivery
- `ensure_group(group)` — idempotent `XGROUP CREATE ... MKSTREAM`
- Typed event payloads from
  [docs/01-ARCHITECTURE.md](docs/01-ARCHITECTURE.md#L77-L83)

Consumers run as independent asyncio tasks with their own connections, because
`BLOCK` holds a connection — six groups sharing one connection in a loop means
up to 30s of latency on a 30s auction.

**Accept (P1-04 as written):** publish 3 events, kill the consumer after 1,
restart, it receives the remaining 2. Written as a real pytest against the
docker Redis, not a mock.

---

## Verification

```bash
make up          # postgres + redis healthy
make migrate     # clean on empty DB
make lint        # ruff clean
make test        # P1-04 redelivery test green
make dev &
curl -s localhost:8000/health | jq
```

Then the evidence CLAUDE.md rule 7 wants: I paste the `/health` response, the
`\dt` output, and the passing test run. Not "implemented" — shown.

Commits: one branch per task ID (`task/P0-06`, `task/P1-01`, …), each ticking
its box in `docs/03-PLAN.md` in the same commit as the code.

## Out of scope for this block

Square, Prava, Linq, Senso, OpenAI, LangGraph — no clients, no packages, no
stubs beyond empty `__init__.py`. Phase 2 starts after `/health` is green.

I am not touching the six open questions from the review. They stay open in
`docs/05-RISKS.md`. Only R1 needs you today, because it has human latency.

---

## OUTCOME — 2026-07-29

All six deltas were applied. Each is marked `DELTA n` in the model source, so
`grep -rn "DELTA" app/models/` lists every divergence from
`docs/01-ARCHITECTURE.md`.

One further schema change beyond the six, called out separately because it was
not in the approved list: **`items` gained `UNIQUE(restaurant_id, sku)`**.
Without it every Square sync in P2-02 duplicates the catalogue. It makes a sku
behave like a sku; say the word and it comes out.

### Deviations from the plan as written

| What | Why |
|---|---|
| Postgres on **5434**, Redis on **6380** | 5432 and 5433 are already taken by your `icebreakr` and `layover` containers. |
| `pythonpath = ["."]` in pytest config | The project is a uv virtual project (`package = false`), so `app` is not installed into site-packages. |
| `E501` ignored under `alembic/versions/` | Alembic generates those files; reformatting them only adds diff noise and risks hand-editing DDL. |
| Redis runs with `--appendonly yes` | P11-06 kills workers mid-auction. Losing `market.events` or the timer wheel on restart would fail that drill. |

### Two real bugs found and fixed during verification

1. **`consume()` could block forever.** `max_messages` counted *acked*
   messages, so a handler that always raised never incremented it and the loop
   blocked indefinitely. Now bounded on *delivered*. This would have surfaced
   as a wedged agent worker in Phase 5, not here.
2. **Every app log line rendered twice, nested.** The structlog chain ended in
   a renderer *and* the stdlib `ProcessorFormatter` rendered again. The chain
   now ends in `wrap_for_formatter`; rendering happens in exactly one place.

### Evidence

```
make up        both healthy
make migrate   17 tables + alembic_version; downgrade base -> upgrade head clean
make lint      All checks passed!
make test      10 passed
GET /health    200 {"status":"ok","db":"ok","redis":"ok",...}
               503 {"status":"degraded","redis":"down"} with redis stopped
```

### What Phase 2 inherits

- A bus that survives a consumer crash, proven against real Redis.
- A schema where the idempotency key actually works under a timeout.
- `reference_prices`, without which no agent could have computed a bid.
- Six open questions, still open. R1 still needs asking.
