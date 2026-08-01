# Plan — public /judge, real signups, and a setup gate

> On approval this is copied to `docs/plans/signup-and-gate.md`, per the
> global rule that plans are project artifacts.

## Context

`/judge` must be open to anyone — a stranger walks up and types. Everything
else should need a login **and** the first setup step done.

The blocker: **today every account is the same kitchen.** The website holds
one key, `STOCKPOT_API_KEY`, and uses it for every visitor
([web/lib/api.ts:43](web/lib/api.ts#L43)). Nothing in the database links a
Supabase account to a restaurant. So "sign up as a new user" currently means
"look at the demo kitchen's stock and money".

Decided: the 5 AI kitchens stay exactly as they are. A real signup creates a
**real kitchen of its own**, so a judge can walk the proper path themselves.

Outcome: a stranger can use `/judge`. A new person can sign up, land on a
setup checklist, connect a till, and only then reach the rest of the app —
with their own kitchen, not somebody else's.

---

## The one risk worth stating

It is the last night and **the demo video is still not recorded.** This change
moves `/market` from public to behind a login. If it goes wrong, it goes wrong
on a screen the demo uses.

What keeps that safe: the 5 demo kitchens are never touched (their new column
stays `NULL`), judge mode is untouched, and `./scripts/check.sh` must still
report 10/10 before I stop. If the gate misbehaves, reverting is one line in
`proxy.ts`.

**Suggestion, not part of the plan:** record the video first. This is a real
feature, not a five-minute fix.

---

## Design

### 1. Link an account to a kitchen

`restaurants.auth_user_id UUID NULL UNIQUE` — one Alembic migration.

`NULL` means "a seeded kitchen with no owner", which is all six of today's
rows. That is what keeps the demo untouched.

### 2. How the server proves who you are

The browser never holds a kitchen's API key — that property is why the app
moved to Next.js and it stays.

```
browser ──session cookie──▶ Next.js server ──X-Service-Key + X-Auth-User──▶ FastAPI
```

- Next.js already verifies the session with `supabase.auth.getUser()`
  ([proxy.ts:66](web/proxy.ts#L66)) — that call checks with Supabase rather
  than trusting the cookie.
- It then calls FastAPI with a shared secret `STOCKPOT_SERVICE_KEY` plus the
  Supabase user id.
- `current_restaurant` ([app/api/auth.py:28](app/api/auth.py#L28)) gains a
  second path: a valid service key + user id resolves to the kitchen whose
  `auth_user_id` matches. **The existing `X-API-Key` path is unchanged**, so
  the demo kitchens, `make check` and curl all keep working.

Why not verify the Supabase JWT inside FastAPI: it needs a JWT library, which
is a new dependency the night before the demo (TIER 1 rule 6). Next.js has
already done the verifying.

### 3. Creating the kitchen

`POST /kitchens` — new small router, service-key only, **idempotent**. Called
once after signup.

- Already has a kitchen for this user → return it.
- Otherwise create `Restaurant(auth_user_id=…, shadow_mode=True)` and issue a
  key with the existing `issue_api_key`
  ([app/security/apikeys.py:76](app/security/apikeys.py#L76)).

`shadow_mode=True` deliberately: a brand new kitchen watches before it spends.
That is what onboarding step 4 already means
([app/models/core.py:58](app/models/core.py#L58)).

### 4. The gate, in two layers

- **`proxy.ts` — coarse.** Public: `/`, `/login`, `/auth`, `/judge`,
  `/api/judge`. Everything else needs a session. `/market` moves behind the
  login here.
- **`requireKitchen()` — precise.** New helper in `web/lib/session.ts`:
  resolves user → kitchen → `GET /onboarding/state`, and redirects to
  `/onboarding` unless the gating step is done. Called at the top of each
  protected page.

Not in the proxy, because the proxy runs on **every** request and this needs a
network call. Reusing `/onboarding/state`
([app/api/onboarding.py:202](app/api/onboarding.py#L202)), which already
marks step 1 as the only `gate: True` and already returns `blocked`.

### 5. The two new screens

- **`/onboarding`** — the checklist, straight from `GET /onboarding/state`.
  Where a new signup lands and where the gate sends people back to.
- **`/onboarding/pos`** — connect the till, the gating step. Two ways in:
  1. paste a Square access token (the real path), or
  2. **start with sample data**.

Option 2 is not padding. A brand new kitchen has no sales history, so its
waste number is blank and its agent has nothing to trade on — without it the
signup path dead-ends in an empty screen, which is the opposite of a good
demo. Needs one new `POST /onboarding/pos` wrapping the existing
`save_connection` ([app/clients/pos_store.py:26](app/clients/pos_store.py#L26)).

---

## Files

| Area | Files |
|---|---|
| Database | `app/models/core.py`, one new `alembic/versions/*.py` |
| Auth | `app/api/auth.py` (second path), `app/config.py` (`service_key`) |
| API | `app/api/kitchens.py` (new), `app/api/onboarding.py` (add `POST /pos`), `app/main.py` (mount) |
| Web | `web/proxy.ts`, `web/lib/session.ts` (new), `web/lib/api.ts` (service headers) |
| Pages | `web/app/onboarding/page.tsx`, `web/app/onboarding/pos/page.tsx` (both new); `market/page.tsx` and `handover/page.tsx` call `requireKitchen()` |
| Env | `.env.example`, `.env.dev`, `.env.prod`, `fly.toml` — add `STOCKPOT_SERVICE_KEY` |
| Tests | `tests/test_kitchens.py` (new), additions to the auth and onboarding tests |

No new Python or npm packages.

---

## Verification

Tests first where the logic is not obvious (TIER 2), specifically: the claim
endpoint being idempotent, and a service key **not** being able to reach a
kitchen it does not own.

```bash
make test              # every existing test still green, plus the new ones
make lint
./scripts/check.sh     # must still be 10/10 — the demo is unchanged
```

Then the manual walk you asked for, from a brand new user:

1. Signed out → `/judge` opens, type a shortage, kitchens bid.
2. Signed out → `/market` sends you to `/login`.
3. Sign up with a new email → lands on `/onboarding`, checklist shown,
   step 1 not done.
4. Try `/market` → sent back to `/onboarding`.
5. Complete step 1 (sample data) → `/market` opens.
6. Check in psql that the new kitchen has its own row with `auth_user_id` set,
   and that the 5 demo kitchens still have `NULL`.
7. Sign up a **second** email → gets a different kitchen, not the first one's.

I paste the output rather than saying it works (TIER 1 rule 7).

Small commits as I go, one subject each, you as the only author.

## Out of scope

Onboarding steps 3, 5, 6, 8 as screens. Square OAuth (token paste only).
Senso. Forwarding agent reasoning to the phone.
