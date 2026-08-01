# PLAN — Next.js + Tailwind web app

Written 1 Aug. **Nothing built yet.** Decisions needed before any code.

---

## The thing to decide first: where does the API live?

**Vercel hosts the front end. It cannot host this back end.**

Stockpot's API is FastAPI with long-lived Postgres connections, a Redis
Streams consumer, an in-process scheduler and a Server-Sent Events stream that
stays open for the whole session. Vercel's serverless functions are
short-lived and stateless; none of that survives there.

So a Vercel deployment means **two hosts**:

    web/     Next.js        -> Vercel
    app/     FastAPI + DB   -> Railway / Render / Fly.io / a VPS

That is a real decision, not a detail. Until the API has a public HTTPS home,
a Vercel front end has nothing to talk to.

**Interim option that works today:** point the Next.js app at the ngrok tunnel.
Fine for development, useless for a deployed site — the URL changes on every
restart.

⚠️ **The API also has no CORS.** A browser on `*.vercel.app` calling an API on
another origin is blocked by default. `CORSMiddleware` has to be added and
locked to the deployed origin, not `*` — the API carries kitchen API keys.

---

## Auth: Supabase, and a security upgrade for free

Today `GET /demo/keys` hands **every kitchen's API key to the browser**. It is
gated behind `DEMO_MODE` and honestly documented, but it is still the weakest
thing in the app.

Next.js fixes it structurally:

    browser  --(Supabase session cookie)-->  Next.js server
    Next.js server  --(kitchen API key)-->   FastAPI

The API key never reaches the browser. It lives in a Route Handler or Server
Action, keyed by the logged-in user. That is a genuine improvement, not a port.

**Supabase does:** Google sign-in, sessions, "which human is this".
**Stockpot does:** which kitchen that human owns, and all authorisation.

A new `owner_accounts` table maps a Supabase user id to a `restaurant_id`.
Supabase never becomes the authority on money or trades.

---

## Structure

    web/
      app/
        (marketing)/page.tsx          landing — "see what your kitchen throws away"
        (auth)/login/page.tsx         Supabase Google sign-in
        onboarding/
          connect/page.tsx            step 1 — Square OAuth
          waste/page.tsx              step 2 — THE hook
          market/page.tsx             step 3 — kitchens near you
          watching/page.tsx           step 4 — shadow mode
          stock/page.tsx              step 5 — pre-filled, not blank
          limit/page.tsx              step 6 — before the card
          phone/page.tsx              step 7 — QR + prefilled SMS
        market/page.tsx               the live dashboard (SSE)
        judge/page.tsx                judge mode
        handover/[listingId]/page.tsx the handover
        api/                          route handlers that hold the API key
      lib/
        api.ts        typed FastAPI client, server-side only
        supabase.ts   browser + server clients
      components/ui/  Tailwind components

**App Router**, TypeScript, Tailwind v4. Server Components fetch through
`lib/api.ts`; only the SSE stream and form interactions are client-side.

---

## Order of work

Each step ends green and deployable.

1. **Scaffold** — `create-next-app` into `web/`, Tailwind, Prettier. Nothing else.
2. **CORS + config** — `CORSMiddleware` on FastAPI locked to the web origin;
   `NEXT_PUBLIC_API_URL`. Prove one fetch works cross-origin.
3. **The API client** — `lib/api.ts` with types matching the real responses.
   Generated from `/openapi.json` rather than hand-written.
4. **Supabase auth** — Google sign-in, session, `owner_accounts` mapping, and
   a Route Handler that proxies with the kitchen's key.
5. **Onboarding 1-8** — the plan in `docs/plans/onboarding.md`, now with real
   screens. Steps 2, 4 and 7 already have working endpoints.
6. **The market dashboard** — SSE. The one genuinely fiddly port: it needs
   `EventSource` against a cross-origin URL, so CORS must allow credentials.
7. **Judge mode** — a straight port.
8. **Handover** — a straight port, including the two "prove it" 403 buttons.
9. **DELETE `app/web/` and the `web_router` HTML routes.** Last, not first.

---

## ⚠️ On deleting the HTML

You asked me to delete it. I will — but **last, once Next.js has parity**, not
now.

Right now those three files are the only working demo surface, they are
proven, and the demo is tomorrow. Deleting them before the replacement exists
means that if the Next.js work stalls, there is nothing to show. The HTML has
no cost while it sits there: it is not imported by the API, it does not affect
tests, and it does not block the Next.js build.

If you want it gone immediately anyway, say so and I will remove it in the
next commit.

---

## What this does NOT change

- `app/` — the FastAPI API, the exchange, the brain, agents, settlement. Not
  one line. The web app is a client.
- The 404 tests. They test the API, which is unchanged.
- `make demo` — still runs the API. A new `make web` runs Next.js beside it.

---

## Risks, plainly

| Risk | Mitigation |
|---|---|
| **The demo is tomorrow.** A full port is hours, and buys nothing the HTML does not already do. | Do the port AFTER the demo. If it must start now, keep the HTML until parity. |
| No backend host chosen | Decide before deploying. Railway is the least work for FastAPI + Postgres + Redis. |
| Two deploys, two failure modes | Health check on both; the web app must degrade to a readable error, not a blank page. |
| SSE cross-origin | Test early — step 6, not step 9. It is the only part that can surprise us. |
| Supabase adds a login before the value | Keep the landing page and the waste number **public**, gated only when a card or a trade is involved. Auth must not become a wall in front of the hook. |

---

## Open questions

1. **Where does the API get hosted?** Blocks any real deployment.
2. **Before or after the demo?** My recommendation is after.
3. **Do you want a `web/` package manager preference** — npm, pnpm or bun?
   npm is installed (v11.6.2, node v25).

## Done when

- `web/` builds and deploys to Vercel
- Google sign-in works and the browser never sees a kitchen API key
- Onboarding steps 1-8 are real screens
- The market, judge and handover screens match today's behaviour
- `app/web/` is deleted and nothing references it
