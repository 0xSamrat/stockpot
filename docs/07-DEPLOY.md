# Deploying Stockpot

Three services, three providers. They are separate on purpose — and the
separation is the thing most likely to bite you, so read the gotchas.

    web/    Next.js       ->  Vercel
    app/    FastAPI       ->  Fly.io       (Mumbai, `bom`)
    Postgres              ->  Supabase
    Redis                 ->  Upstash

---

## ⚠️ Supabase gives you Postgres. It does NOT give you Redis.

Stockpot needs Redis for two things that are not optional:

- **the event bus** — Redis Streams, which the SSE dashboard reads from
- **the timer wheel** — a sorted set the scheduler pops to close auctions

Without Redis, auctions never close. Use **Upstash** (free tier is ample) and
set `REDIS_URL` to its `rediss://` URL.

## ⚠️ Supabase's pooled connection breaks asyncpg

Supabase offers two connection strings:

| | Port | Use |
|---|---|---|
| Direct | 5432 | migrations, and the simplest choice |
| Pooled (pgbouncer, transaction mode) | 6543 | many short-lived connections |

The pooled one hands a **different backend to every transaction**. asyncpg
prepares statements by name and caches them per connection, so the second
query lands on a backend that has never heard of the statement:

    InvalidSQLStatementNameError / DuplicatePreparedStatementError

It fails **intermittently, under load, in production, and never on a laptop**.

`app/db.py` detects a pooled URL (`pooler.` in the host, or port 6543) and
turns prepared statements off automatically. You do not have to do anything —
but if you see that error, this is why.

**Run migrations against the DIRECT url (5432), not the pooled one.**

---

## First deploy

### 1. Supabase

Create a project, then from Settings → Database take both connection strings.
Convert to the async driver:

    postgresql://...        ->  postgresql+asyncpg://...

### 2. Upstash Redis

Create a database, copy the `rediss://` URL.

### 3. Migrate

Against the DIRECT url:

```bash
DATABASE_URL='postgresql+asyncpg://...@db.PROJECT.supabase.co:5432/postgres' \
  uv run alembic upgrade head
```

### 4. Fly

```bash
fly launch --no-deploy          # reads fly.toml, does not overwrite it
fly secrets set \
  DATABASE_URL='postgresql+asyncpg://...' \
  REDIS_URL='rediss://...' \
  ENCRYPTION_KEY='...' \
  PRAVA_SECRET_KEY='...' PRAVA_BASE_URL='https://sandbox.api.prava.space' \
  SQUARE_ACCESS_TOKEN='...' \
  LINQ_API_KEY='...' LINQ_PHONE_NUMBER='+1...' \
  CORS_ORIGINS='https://YOUR-APP.vercel.app'
fly deploy
```

⚠️ **`ENCRYPTION_KEY` must be the same value forever.** It is the pepper for
API-key hashes, delivery-code hashes and linking codes, and it encrypts POS
tokens. Change it and every existing key stops verifying and every stored
Square token becomes undecryptable. Generate once:

```bash
uv run python -m app.security.crypto
```

### 5. Vercel

Root directory `web/`. Environment:

    NEXT_PUBLIC_API_URL = https://stockpot-api.fly.dev
    STOCKPOT_API_KEY    = <one kitchen's key>   # SERVER ONLY, never NEXT_PUBLIC_

Then set `CORS_ORIGINS` on Fly to the Vercel domain and redeploy the API. The
web app cannot call the API until you do — the browser blocks it.

### 6. Point Linq at Fly, not ngrok

```bash
LINQ_WEBHOOK_URL=https://stockpot-api.fly.dev \
  uv run python scripts/linq-register-webhook.py \
  --url https://stockpot-api.fly.dev --replace
```

Take the `signing_secret` it prints and `fly secrets set LINQ_WEBHOOK_SECRET=...`.

The signature covers the URL, so a stale registration rejects every genuine
webhook. Re-register whenever the public URL changes.

### 7. Seed

```bash
DATABASE_URL='...direct url...' uv run python -m app.seed
```

---

## Things that will bite you

| Symptom | Cause |
|---|---|
| Web app shows "cannot reach the API" | `CORS_ORIGINS` does not list the Vercel domain |
| Auctions never close | No `REDIS_URL`, or the machine was stopped |
| `DuplicatePreparedStatementError` | Pooled Supabase URL — handled automatically, but do not fight it |
| Every API key suddenly invalid | `ENCRYPTION_KEY` changed |
| 👍 does nothing | Webhook registered against an old URL |
| Market goes quiet overnight | `min_machines_running = 0`. Never set it to zero. |

## Why one worker

`fly.toml` runs a single machine and the Dockerfile a single uvicorn worker.
Two things in this app are in-process memory:

- the **SSE broadcaster**, one Redis reader fanning out to every browser
- the **webhook replay guard**, a dict keyed on Linq's `event_id`

With two workers, half the browsers miss half the market and a replayed 👍
could be handled twice. Scaling out means moving both into Redis first. This
is correctness, not laziness.

## ⚠️ Free tiers, and how fast this burns them

Three loops poll even when nothing is happening. At the default rates:

| Loop | Rate | Redis commands/month |
|---|---|---|
| scheduler timer wheel | 1/s | 2,592,000 |
| SSE stream reader (idle) | 1/5s | 518,400 |
| brain tick | 1/10s | 777,600 |
| **total** | | **3,888,000** |

Upstash free is **500,000/month** — so the defaults are **7.8x over**, about
**four days** of continuous running.

A demo is not the problem: two hours costs roughly 11,000 commands. Leaving
the app switched on is.

**For always-on inside the free tier**, set these on Fly:

```bash
fly secrets set SCHEDULER_TICK_SECONDS=10 BRAIN_TICK_SECONDS=60 SSE_BLOCK_MS=30000
```

That lands near 475,000/month. The only cost is latency — an auction can close
up to `SCHEDULER_TICK_SECONDS` late. Put the scheduler back to 1 before a live
demo.

**Supabase free** is not command-metered, but note two things: the project
**pauses after 7 days of inactivity** (wake it before demo day), and the
scheduler queries Postgres on every tick too, so the same setting reduces
database load.

**Fly is not free.** The old free allowance is gone. `shared-cpu-1x` with
512MB running 24/7 is a few dollars a month, and `min_machines_running = 1`
means it never sleeps — which it must not, because the scheduler lives in that
process.

## Costs

Fly `shared-cpu-1x` 512MB, Supabase free, Upstash free, Vercel hobby — a demo
runs at roughly the price of the Fly machine alone.
