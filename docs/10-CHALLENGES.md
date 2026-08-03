# Devfolio answers — short enough to fit

⚠️ **The fields cap at 5,000 characters.** These are two SEPARATE boxes — paste
each into its own. The long versions overflowed because the whole file went into
one field.

⚠️ **Retype in your own words.** The organisers said twice they will not read
AI-written text. Every claim below is in the git history, so a judge can check
any of it.

---

# 1. "Challenges I ran into"  (2429 characters)

**Square kept returning 403 FORBIDDEN, which looks exactly like a bad token.** I spent an evening rotating credentials. The token was fine — the `account_id` field actually wants Square's *location id*, and a wrong location gives the identical error to a wrong key. Two different mistakes, one message. Found it by curling the API directly instead of trusting my own client.

**My live market screen worked in curl and was blank in every browser.** The server sends *named* server-sent events, and a browser ignores those unless you subscribe to each name by hand. My test was two curl streams, which prints everything regardless of name — so it could never catch it. I found it by finally opening the page like a user would.

**Prava's own support told me a card mandate dies after one charge. They were wrong.** Instead of designing around it, I tested it live: one ₹1,400 approval took ₹1,120, then ₹200, and stayed usable. The catch is a `max_charges` field that silently defaults to 1 — almost certainly why their own team believed it didn't work. One approval now covers many trades.

**My test suite was sending real texts to a real phone.** Dozens, every time it ran. The messaging client is real whenever an API key is set, the test database is the dev database, and that database had a real phone in it. It hid because tests roll back — the records vanished, the messages stayed sent. I wasted an hour hunting a runaway loop in the market that never existed. Tests now physically cannot reach the network.

**A screen read "₹0.00 settled" while money was genuinely moving.** Three delivery events were defined in the code and published by nothing, so the live feed went silent at exactly the moment the product does its one job. The browser was also listening for three event names the server never used. Both halves had to be broken for it to hide that long. The total now comes from the ledger, not from whatever a browser tab happened to see.

**A phone could never be linked to a second kitchen.** The code asked "do I know this number?" *before* reading the message, so a phone belonged forever to whichever kitchen claimed it first. Later attempts weren't refused — just ignored, while the screen waited. I found it in the data, not the logs: a code issued, texted 16 seconds later, still unused, and no failed-attempt record either. Nothing accepted *and* nothing refused only happens if the code was never read.

---

# 2. "How your project fits into this track"  (1988 characters)

> The prize is **Best Implementation of Prava**, so this leads with Prava.

**Prava isn't a checkout button bolted on the end. It's the safety mechanism the whole product rests on.**

Every kitchen's agent can spend money without asking. What stops that being reckless is a Prava mandate: the owner approves a ceiling once with a passkey, and the card network itself refuses anything above it. When our agent tries to settle over the cap, `THRESHOLD_EXCEEDED` comes back — and that isn't our code declining, it's Visa. A hijacked agent, or a bug of ours, physically cannot overspend.

**We used the hard parts, not the happy path.**

- **Partial capture.** Ordered 15kg, only 12kg usable — charged for 12. One ₹1,400 approval settled ₹1,120, then ₹200, and stayed live.
- **Idempotency.** Charges are keyed on the listing and the delivery confirmation, enforced by a database constraint rather than our code remembering. Press charge twice and the second press moves nothing and says so. A timed-out call retries with the *same* Prava key, so it's safe at their end too.
- **Delivery-gated settlement.** The charge only fires after the buyer reads a six-character code to the driver at the door.

**We found something Prava's own support had wrong.** They told us a mandate dies after one charge. We tested it against the live sandbox and proved otherwise — `max_charges` silently defaults to 1. One approval now covers many trades, which is the difference between a demo and something an owner would leave running.

**And we were honest about where Prava stops.** We needed to pay sellers out. Discord said Prava can't. Rather than trust that, we probed every plausible payout route against the live API alongside a nonsense control path — all 404, identically. A real answer instead of a rumour. So we built our own payout rail, with the can't-pay-twice rule enforced by a database column.

Throughout, the app reports **which** client actually ran — real or fixture. A demo that narrates a real payment while quietly faking one is the worst thing we could ship.


---

# 3. "Best Agentic User Experience"  (1747 characters)

**The hard part of an agent isn't making it act. It's making a person comfortable letting it.** So every screen answers the three questions an owner actually has: what did it do, why, and how do I stop it.

**You can see why it said no.** Every decision an agent makes is written down in its own words — refusals included. "Selling would leave us three days short" is a real line from a real agent turning down a real trade. Most demos only show you the yes.

**You control it with one number.** Set a spending limit. Under it, trades happen on their own. Over it you get a text: reply YES or NO, or just tap 👍. The wording changes to match your phone, because telling an Android owner to tap a reaction their phone doesn't have is telling them to do nothing.

**It watches before it acts.** A new agent starts in shadow mode — it decides and records, and spends nothing. You read what it would have done, then hand it the keys when you're ready. Trust earned rather than asked for.

**Nothing is silently greyed out.** Every disabled button says what it's waiting for: "the driver has to type your code in first — that's what proves the food arrived." Setup is one step at a time, with the next thing always named.

**We publish our own rules in plain English**, on a page anyone can read — including a section for what we haven't built yet.

And the unglamorous parts, which are most of it: empty screens say what to do next instead of showing three zeros, errors are written for a cook rather than a developer ("this demo's keys have gone stale" beats "401 X-API-Key required"), and every screen works in light and dark, on a phone.

The test we held ourselves to: could someone who has never seen this finish a delivery without being told how?


---

# 4. "Best Visa Intelligent Commerce Implementation"  (2046 characters)

> Overlaps section 2 by design — same product. This one is aimed at the
> CREDENTIAL (no card number, consent once, network-enforced cap); section 2 is
> aimed at how we used the Prava SDK. If you submit to both, drop the
> partial-capture and idempotency paragraphs from ONE of them.

**We never touch a card number.** Not stored, not logged, not held in memory. The card stays with Visa. What our app holds is a mandate — a credential that says "this agent may spend up to this much, on this trade" — and that is the only thing an agent ever gets near. That is the whole point of Intelligent Commerce, and it is why an owner can let software spend without handing software their card.

**The human consents once, with a fingerprint.** One passkey approval on their own phone sets a ceiling. No card typed into our site, no card on our server, nothing for us to leak.

**The ceiling exists before any bidding starts.** The mandate is created the moment a shortage is posted — not at checkout. So an agent can never bid into a limit that does not exist yet, and there is no window where it is negotiating without a cap already in force.

**The refusal comes from Visa, not from us.** When settlement is attempted above the cap, `THRESHOLD_EXCEEDED` comes back from the network. Our code is not the thing saying no. That matters: a bug of ours, or an agent that has been talked into something stupid, still physically cannot overspend. Every other safety rail in this product is ours and could be wrong. This one isn't.

**One credential, many trades, partial amounts.** Ordered 15kg, only 12kg usable — settle 12. One ₹1,400 approval took ₹1,120, then ₹200 later, and stayed live throughout. We had to prove that last part ourselves: Prava's support told us a mandate dies after one charge, and it doesn't — `max_charges` silently defaults to 1.

**And settlement is idempotent.** Charges are keyed on the listing and the delivery confirmation, enforced by a database constraint. Retry a timed-out call and it goes back with the same Prava key, so it's safe at their end too. Press the button twice and the second press moves nothing and says so.

The app also always reports which client actually ran — real network or recorded fixture. A demo that narrates a real payment while quietly faking one is the worst thing we could ship.


---

# 5. Main prize / OpenAI  (1709 characters)

> The prizes are OpenAI credits, so this is about where the model actually
> sits. Distinct from the other sections: nothing here repeats the payments
> material.

**Every trading decision in this product is made by a model, and no model can move money.** That line is the whole design.

When an auction opens, each kitchen's agent runs a `deliberate` step on gpt-4o-mini with tool-calling. It decides one thing: bid or don't, and at what price. What happens next — clearing the auction, verifying the delivery, charging the card — is ordinary deterministic code with no model call anywhere in it. A model that hallucinates costs us a bad bid. It cannot cost anyone a payment.

**Tool-calling means it checks instead of guessing.** The agent doesn't get handed a paragraph of context and asked to imagine. It calls for what it needs: how much of this do I have, how many days of cover, what does this normally cost, how far away is the seller. So "we'd be three days short" is a number it looked up, not a sentence it produced because it sounded plausible.

**Every decision is written down in the agent's own words — including the refusals.** That audit trail is a product feature, not debug logging. On the live market screen you watch kitchens turn trades down and say why: *"We can't sell 10kg when we only have 7.68kg in stock."* Most agent demos only show you the yes. The refusals are the more interesting half, because they're where you find out whether the thing is actually reasoning or just agreeing.

**And the model is never the last line of defence.** Above the owner's spending limit, a human is asked by text. Above the card's ceiling, Visa itself refuses. So the model is trusted with judgement and nothing else — which is, we think, the honest place to put an LLM in a system that spends real money.

Live in production, deciding real auctions, right now.


---

# 6. Linq / iMessage Agent  (1937 characters)

> No overlap with the payments or OpenAI sections.

**iMessage isn't a notification channel here. It's the control surface.**

Kitchen owners don't sit at a dashboard — they're on a line at 7pm. So when an agent wants to spend more than its owner allowed, it doesn't queue a notification. It texts them: *"Your agent wants to buy 5kg of Paneer for ₹1,321. That's above your ₹1,000 limit, so it needs you."* They press and hold, tap 👍, and the trade goes through. They never open the app.

**We wrote for the medium, not just to it.**

- **Tapbacks where they exist, words where they don't.** iMessage gets "press and hold, tap 👍". RCS and SMS get "reply YES or NO" — because telling an Android owner to tap a reaction their phone can't send is telling them to do nothing. The wording narrows to the transport; what we *accept* stays wide: a tapback, a typed YES, or a 👍 sent as an ordinary message all work.
- **One question at a time.** This one cost us. A bare "YES" has no subject — if two approvals are outstanding, the owner cannot say which they meant, and we can only guess. So an agent now holds one open question per owner and the rest wait. We shipped the wrong version first and a real phone got the same question four times in one second.
- **A replayed tapback approves exactly once.** Linq retries for 25 minutes, so idempotency isn't optional.

**Consent is inbound-first.** We can only ever text a handle that has texted us. A phone is bound to a kitchen by a six-character code the owner reads off their own screen — so we know *which* kitchen, rather than guessing. A wrong code binds nothing, three wrong guesses lock it, and STOP works.

**And messaging can never break a trade.** Every send is wrapped: if Linq is down, rate-limited, or nobody has texted us, the auction still clears and the food still moves. The screen just misses a line.

Delivery codes, "sold", "on its way", and "paid" all arrive the same way — on the one app a restaurant owner already has open.


---

# 7. Most Startup-Ready Product  (2098 characters)

> Judged on readiness, customers, revenue, pitch and network effects — a
> business question, not a technical one. It ends by admitting there are no
> paying customers, because a judge scoring startup-readiness has heard a
> hundred overclaims and the admission is what makes the rest credible.

**The business model isn't a slide. It's in the ledger.**

We take 2.8% of every trade, deducted at settlement and shown on its own line — never buried in a rounded-down figure. Seller payouts are built, with the can't-pay-twice rule enforced by a database constraint. A trade that completes today produces a real fee, a real payable, and a real transfer record. Nothing about the revenue model is waiting to be implemented.

**We have an answer to the cold-start problem, which is the thing that kills marketplaces.**

A two-sided market is worthless on day one because nobody is on it. Ours isn't. A kitchen connects its Square account and immediately sees a number it has never seen before: *"₹18,012 went in the bin over the last 45 days."* That's their own money, worked out from their own sales, with no other kitchen involved. Single-player value in a multiplayer product — and it's also the pitch. You don't sell a restaurant on a marketplace. You show them what they threw away last month.

**The network effect is local, which makes it winnable.**

Food has to be driven, so what matters isn't how many kitchens we have globally — it's how many are within a few kilometres of each other. That means we don't need scale, we need density in one neighbourhood at a time. Every kitchen that joins makes the market better for everyone already in its radius and worse for a competitor trying to start there. It's the city-by-city playbook, but with a smaller unit than a city.

**Readiness: it runs.** Live on a public domain, real Square sales in, real card rails out, 753 tests. A restaurant owner who has never seen it can sign up with their own Square account and get to a first trade unaided — we rebuilt onboarding until that was true.

**And the honest part: we have no paying customers yet.** Forty-eight hours old. What we have is a working product, a fee that already collects itself, and a first conversation that starts with a number the owner didn't know. What we'd need next is one neighbourhood — six to ten kitchens close enough to trade — and the willingness to knock on doors.


---

# 8. Best Prava Adapter for NANDA Town  (2306 characters)

> ⚠️ States plainly that the NANDA packaging is not done. The prize is
> explicitly about future NANDA builders being able to pick it up, so the first
> thing that team checks is their own repo — a claim of "implemented" is found
> missing in seconds, by the people scoring it. Everything below is true and
> checkable, and the failure-handling and simulation layers are stronger than
> most entries to this track will have.

**We haven't packaged a NANDA Town adapter yet — but the payment layer this asks for already exists, and it's the part that's hard.**

Stockpot's Prava integration lives behind a typed `PravaClient` protocol with two implementations: the real HTTP client, and a recorded-fixture fake used by every test. Nothing in the business logic knows which one is running, and the API response always says which one did — a demo that narrates a real payment while quietly faking one is the worst thing we could ship.

**Quote, pay, verify, fail — all four are built.**

- **Quote.** A mandate is created when a shortage is posted, before any bidding. The ceiling exists before an agent can negotiate into it.
- **Pay.** Partial capture against that mandate: ordered 15kg, only 12kg usable, settle 12. One ₹1,400 approval took ₹1,120 then ₹200 and stayed live.
- **Verify.** Settlement is gated on physical delivery — a six-character code read aloud at the door — then reconciled against `get_payment_result`.
- **Fail.** Charges branch on `pending` / `succeeded` / `failed` rather than assuming success, because a call that times out *after* the row is written means the row exists and no money moved. Retries reuse the same Prava idempotency key, so they're safe at their end too. Uniqueness is enforced by a database constraint, not by our code remembering.

**The commerce simulation is already running.** Six autonomous kitchens negotiate continuously — quoting, bidding, refusing on their own reasoning, settling under per-agent budgets, and asking a human by text above a limit. Refusals are recorded in the agent's own words. That's the scenario layer this track asks teams to build "on top", and it's what the adapter was extracted from.

**What we found that a future builder would otherwise lose a day to:** `max_charges` silently defaults to 1, so a mandate appears to die after one charge — Prava's own support believed this. And the sandbox asks for an OTP "sent to your phone" that is never sent; it's a fixed value in the docs.

**What's left is packaging, not plumbing.** The protocol boundary was built so a NANDA Town adapter is a wrapper over an interface that already exists, rather than a rewrite. That's the next step, and we'd rather say so than claim a deliverable that isn't in your repo yet.
