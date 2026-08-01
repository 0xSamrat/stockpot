# PLAN — Linq: the human in the loop

Written 31 Jul. Demo 2 Aug.

## The constraint that decides the design

**One phone number.** `+12134986654`, one line, sandbox.

So Linq is not "six kitchens texting each other". Two independent reasons:

1. There is one number, and inbound-first means a kitchen can only be reached
   if it has texted us — six kitchens cannot.
2. Linq rate-limits a number PAIR to 30 messages per 60 seconds, and the docs
   say it is "designed to prevent automated feedback loops where two numbers
   (i.e. bots) rapidly exchange messages". That is exactly our architecture.
   Agent-to-agent over Linq is a design Linq actively defends against.

Linq is therefore **one human, watching an autonomous market from a phone.**
That human is Judge's Cafe — the identity `/judge` already hands the visitor.

## What the docs actually allow (verified 31 Jul, see docs/05-RISKS.md)

- ✅ Send text, receive text, receive 👍 as `reaction.added` — all real
- ✅ Standard Webhooks signing (`webhook-id.webhook-timestamp.body`, HMAC-SHA256)
- ❌ Interactive iMessage cards — need a shipped App Store extension. Not doing.
- ❌ Linq Payments — Prava is the rail and it works. Two rails confuse the story.
- ⚠️ Sandbox: inbound-first, ~100 msg/day, 7-day line, first message cannot
  contain a link.

---

# ① APPROVAL — the agent asks before it spends

`docs/03-PLAN.md` P8-03, still unticked. `Restaurant.auto_threshold_minor`
already exists and its comment already says "Above it, iMessage approval".

**The flow**

    agent decides to bid ₹2,068 on paneer
    2,068 > threshold          -> do NOT bid yet
    create approval (pending)  -> iMessage the owner
    owner taps 👍              -> reaction.added webhook
    approval -> approved       -> the bid is placed
    owner taps 👎 / says NO    -> rejected, agent records why

**Why this is the best thing we can build with Linq.** It is a machine asking a
human for permission to spend real money, answered with one thumb. Linq's own
brief said "a 👍 tapback is a vote". For a judge it is their own phone buzzing
mid-demo.

**Fallbacks, because a demo cannot hang on a webhook:**

- text `YES` / `NO` works identically (Android, SMS, or a judge who does not
  know tapbacks exist)
- every approval has an EXPIRY. If the phone never answers, the approval
  expires and the agent records "no answer" — the auction still closes, the
  market still moves. **A silent phone must never freeze the market.**
- `LINQ_API_KEY` unset -> `FakeLinqClient`, and the decision auto-approves with
  the reason recorded. The demo runs on a plane.

# ② THE DELIVERY CODE — to the phone, where the buyer is

`docs/00-SPEC.md` always said iMessage. `issue_code` even says so in its
docstring. Until now it appeared only on screen.

The buyer is standing at a door holding a phone. That is where the code belongs.

Hooks into `close_listing`, right after `issue_code`. The screen at `/handover`
keeps working exactly as it does — Linq is the nicer path, never the only one.

⚠️ The plaintext code exists for one instant. It goes to Linq and is never
stored or logged. `issue_code` already guarantees this; do not weaken it.

# ③ ALERTS — so the phone stays alive

- won: "Your paneer sold. 12kg to Cafe Echo, ₹2,068."
- en route: "Driver leaving now."
- charged: "Charged ₹1,654 — you paid for what arrived, not what was ordered."

Cheap, and it stops the phone going dead after one message.

---

## Files

    app/clients/linq/base.py      types + Protocol (rule: typed interface)
    app/clients/linq/client.py    HttpLinqClient
    app/clients/linq/fake.py      FakeLinqClient — in app/, the app uses it
    app/notify/service.py         the three moments, one place
    app/approvals/service.py      ask / approve / reject / expire
    app/api/linq_webhooks.py      POST /webhooks/linq
    alembic/versions/…            owner_contacts + approvals
    scripts/linq-register-webhook.py
    tests/…                       fixtures recorded from real calls

No `httpx` outside `app/clients/` — CLAUDE.md TIER 3.

## Data

**`owner_contacts`** — which phone speaks for which restaurant.
`(restaurant_id, handle)`, plus `chat_id` and `verified_at`. Bound when a
handle texts us: inbound-first means we learn the handle before we ever send.

**`approvals`** — `listing_id`, `restaurant_id`, `kind`, `amount_minor`,
`status`, `asked_at`, `answered_at`, `answer_source`, `linq_message_id`.
Unique on `(listing_id, restaurant_id)` so a retried tick cannot ask twice.

## The rules this must not break

- **TIER 1 rule 2** — no LLM and no network in `app/exchange/`. Approval lives
  in `app/approvals/`, the notify calls live in the agent runner and the API,
  never in the matching engine.
- **TIER 1 rule 4** — every Linq shape written against the recorded fixture or
  a real response. No invented JSON.
- **TIER 1 rule 5** — idempotent. Linq's `message.idempotency_key` keyed on the
  event, so a retried tick cannot double-text. Webhooks dedupe on `event_id`.
- **The audit trail is a product feature** — every approval writes an
  `agent_decisions` row, including "expired, nobody answered".

## Test plan

Automated, no network: signature verify, replay dedupe, 👍 approves, 👎
rejects, YES/NO text, expiry releases the market, fake client when no key.

Needs the phone (a human): text the number to bind, receive a real code,
tap a real 👍. Listed at the end for the owner to run.

## Done when

- an over-threshold bid waits for a thumb, and proceeds when it gets one
- a silent phone expires the approval and the market carries on
- the buyer's code arrives on the phone
- `make demo` still works with no Linq key at all
