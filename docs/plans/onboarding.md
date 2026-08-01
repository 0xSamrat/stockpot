# PLAN — Onboarding a new kitchen

Written 1 Aug. **Almost none of this is built.** Verified the same day:

- no waste/savings calculation anywhere
- no signup or account creation — API keys are issued by `make seed` only
- no shadow mode
- Linq contact binding exists but hardcodes every new phone to Judge's Cafe

Everything from "The eight steps" to "Failure states" is **agreed**. A set of
further suggestions sits in the appendix, **not yet accepted** — decide on
those separately.

---

## The two problems this has to solve

**1. Trust.** We ask a restaurant owner to connect their sales data *and* let
software spend their money. The second one is genuinely new — almost nobody has
authorised a machine to buy things before. Anxiety is the default state.

**2. Cold start.** One restaurant alone cannot trade. A new user's honest first
impression is "there is nobody here."

Every decision below serves one of those two. If a step serves neither, cut it.

---

## The routing rule: web or messages?

Never build the same thing twice. Route by what the moment physically needs.

| The moment needs… | Channel | Because |
|---|---|---|
| OAuth, passkey, card | **Web** | Security ceremonies need a browser. Prava **cannot** happen in iMessage. |
| Looking at numbers | **Web** | Screens are for looking |
| Entering 15 stock items | **Web** | Typing fifteen things over text is cruel |
| A decision in 10 seconds | **Messages** | They are standing in a kitchen, not at a laptop |
| "The driver is here" | **Messages** | It happens away from a desk |
| Coming back after a week | **Messages** | Nobody opens a dashboard daily |

**Web is where you set up. Messages are where you run your business.**

---

# The eight steps

⚠️ **Only step 1 is a gate.** Everything else is progressive — the user can
stop at any point and still have something. That is the whole design.

## Step 1 — Connect Square. The only thing asked upfront.

Landing page says **"See what your kitchen throws away"**, not "Sign up."
One button. ~30 seconds of OAuth.

*Built?* Partly. `scripts/square-connect.py` connects by script using tokens
from a local file. A real web OAuth flow does not exist.

## Step 2 — The number. Immediately, with no form in between.

> In 90 days you used **340kg of paneer**.
> About **47kg** never got cooked — roughly **₹18,800** in the bin.

This is the whole hook: **their own data reflected back**, not a demo. It is
what Wealthfront does with its plan graph and what Rocket Money does after a
bank link.

*Built?* No. Needs a waste estimator over `usage_daily`.

## Step 3 — Prove there is a market.

> **4 kitchens within 3km** were short of paneer this week.

Kills the cold-start doubt before they think to have it.

*Built?* The data exists (`signals`, `listings`); the view does not.

## Step 4 — Shadow mode. **The most important step.**

Do not ask for trust. **Earn it in public.**

> Your agent is watching. It will not buy or sell anything yet.

It runs and records what it *would* have done. Next morning:

> Yesterday your agent would have sold 12kg of paneer for **₹2,068**
> instead of binning it. Ready to let it act?

This is enterprise "shadow mode" — *watch the automation work on real cases
before handing it the keys* — and Digit's few-day learning period before its
first real withdrawal.

**It is nearly free to build.** Agents already produce complete decisions with
reasoning and write them to `agent_decisions`. Shadow mode = record the
decision, skip `place_bid`. A flag, not a feature.

*Built?* No. Needs `restaurants.shadow_mode` and one branch in the runner.

## Step 5 — Stock, pre-filled rather than blank.

**Never show 15 empty boxes.**

> You use about 6kg paneer a day and reorder every 3 days, so you are probably
> holding around **18kg**. Fix anything that is wrong.

A confirmation, not a form.

*Built?* `POST /stock/count` exists and works. The pre-filled screen does not.

## Step 6 — The limit, BEFORE the card.

> Your agent can spend up to **₹1,000** on its own.
> Above that, it asks you first.

Ramp and Brex treat guardrails as the product, not a settings page. Visa's and
Mastercard's agent rails make the limit a **property of the credential**, set
when it is issued.

Setting a limit is an act of control. Do it before asking for money and the
card feels far safer.

*Built?* `restaurants.auto_threshold_minor` exists and is enforced by
`app/approvals/`. Only the screen is missing.

## Step 7 — Link the phone. Two taps.

Button or QR → Messages opens with the text **pre-filled** → they press send.

The send doubles as verification: it proves the number is real and belongs to
them. Klaviyo treats this as equivalent to double opt-in.

**Our Linq sandbox forces inbound-first anyway** — a constraint that happens to
be best practice.

*Built?* The webhook binds contacts, but to the wrong restaurant. See detail A.

## Step 8 — The card, only when a trade is waiting.

> Your agent found 12kg of paneer for ₹1,840.
> Authorise up to ₹5,000 to let it buy.

Contextual, never upfront. This is exactly OpenAI's Instant Checkout shape —
a one-time delegated payment with a maximum and an expiry — and exactly what a
Prava mandate already is (`cap_minor`, `expires_at`).

*Built?* `open_authorisation` / `bind_mandate` work. The moment does not exist.

---

# The three implementation details

## A. The pre-filled text must carry a linking code

**The bug today:** `app/api/linq_webhooks.py` binds every new phone to
`DEFAULT_RESTAURANT = "Judge's Cafe"`. Fine for one demo, wrong for user #2.

**The fix.** Issue a short code per restaurant, show it on the web page, and
pre-fill the message:

    sms:+12134986654&body=Stockpot%3A%20link%20my%20kitchen%20A7K2

The webhook parses `A7K2`, binds that handle to that restaurant, burns the
code.

### ⚠️ SECURITY — this code is a bearer token

It attaches a phone to a business. Whoever holds it receives that kitchen's
**delivery codes and spending approvals**. Treat it accordingly:

- **Single use.** Burned the moment it binds. A code that works twice lets a
  second phone attach to the same kitchen.
- **~15 minutes.** Long enough to walk to the counter and text, short enough
  that a code left on a screen overnight is worthless.
- **Unguessable.** Generated from a CSPRNG, never sequential and never derived
  from the restaurant id. Short codes are brute-forceable, so also rate-limit
  attempts per handle.
- **Unknown code → refuse.** Reply "I do not recognise that code" and bind
  nothing. **Never fall back to a default restaurant** — guessing wrong sends
  one kitchen's delivery codes to another kitchen's phone.

Keep the demo shortcut behind a setting (`LINQ_DEFAULT_RESTAURANT`), **off by
default**, so the convenient behaviour cannot escape into production.

## B. The first message cannot contain a link

Linq rejects links on the first outbound message in a chat (`POST /v3/chats`,
error 1005). So:

- **first reply:** plain text, no URL
- **second message:** may carry the dashboard link

Design for it, or the very first impression is an error.

## C. Ask something in the first reply

Linq's own best practices want 3+ replies early and a roughly 1:2
inbound:outbound ratio. Carriers read engagement as a trust score, and
low-reputation traffic gets filtered **silently** — 30%+ with no error code.

So the first reply asks rather than announces:

> Got it — you are Cafe Alpha. I watch what you sell and spot what is about to
> be wasted. Nothing is bought or sold without your say-so.
> What should I call you?

And make the **first real decision small and winnable** — "your paneer has 2
days left, shall I list it? 👍" — not a ₹2,000 approval.

---

# Failure states people forget

| Failure | What we do |
|---|---|
| **Quiet week, nothing to trade** | Say so. A silent agent reads as a broken agent. Even "nothing worth trading this week" is a message. |
| **First user has nobody to trade with** | Be honest — "you are early, your agent is watching" — rather than fabricating a busy market. |
| **Square connect fails** | Offer `POST /stock/count` as the manual path, not a dead end. |

---

# Scope — what is worth building, and when

## Demo-sized (today, if there is time after the video)

Two small things, both more valuable than any remaining feature:

1. **`restaurants.shadow_mode`** — agent decides, does not bid. One column, one
   branch, one test. Unlocks the strongest trust story in the product.
2. **The linking code** (detail A) — fixes a real bug where every phone binds
   to Judge's Cafe.

## Post-hackathon

Steps 1, 2, 3, 5, 6, 8 as web screens. All of it needs a real account system,
which does not exist — **that is the prerequisite decision**, not a detail.

---

# Open questions for the owner

1. **Accounts.** There is no signup at all today. Email + password? Square
   OAuth as the identity? This blocks every web screen above.
2. **One Linq number or many?** One number with linking codes works and is
   cheap. Per-restaurant numbers are cleaner but cost more and need
   provisioning through a Linq rep.

## Done when

- A new kitchen sees its own waste number **before** being asked for anything
- The agent runs a full day in shadow mode and reports what it would have done
- A phone links to the **right** kitchen

---
---

# APPENDIX — suggestions NOT yet accepted

Parked on 1 Aug for the owner to decide separately. Nothing here is agreed and
nothing here should be built until it is.

### A1. Show how the waste number was calculated

Step 2's figure is the most persuasive number in the product and it is an
**estimate** — Square supplies sales, never spoilage. The suggestion was to
show the working and let the owner correct it:

> Assuming **12% spoilage** on fresh items. Know your real figure? [ 12 ]%

*Argument for:* it is honest, it is adjustable, and letting someone correct one
number is a cheap way to make them believe the others. Consistent with
`GET /data-sources`, which never presents a derived number as a measured one.

*Open sub-question:* where does 12% come from? It needs a source before it goes
on a screen.

### A2. Shadow mode starts on estimated stock

Step 4 needs stock, but stock is step 5. Suggestion: begin with stock inferred
from `avg_daily_usage × reorder_lead_time_days`, then frame step 5 as an
upgrade — *"your agent is guessing your stock; confirm it and it gets sharper."*

### A3. What user #1 actually sees at step 3

For the first kitchens the market is empty. Suggestion: show potential, clearly
labelled as such, and never fabricate activity.

### A4. State what the agent will never do

At step 6, alongside the limit:

> Your agent will never spend above your limit, never buy from outside your
> area, and never pay before food physically arrives.

All three are already true. Saying so costs nothing.

### A5. Three more failure states

| Failure | Suggested handling |
|---|---|
| **The agent texts at 3am** | Quiet hours. Hold non-urgent messages until morning; only a live handover may break it. |
| **They want to stop** | `PAUSE` halts trading, `RESUME` restarts. Distinct from `STOP`, which is opt-out and already handled. People trust things they can leave. |
| **Phone lost or number changed** | A re-link path that issues a fresh code and retires the old handle. Otherwise a lost phone silently ends their approvals. |
| **They abandon halfway** | Keep the account and the waste number. Do not nag more than once. |

### A6. Day two, and a weekly digest

Onboarding is not first-run only — the second session decides retention.
A weekly digest **even when nothing happened** is cheap retention and doubles
as proof the thing is still alive.
