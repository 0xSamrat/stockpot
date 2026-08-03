# "Challenges I ran into" — Devfolio field

> Devfolio asks: *tell us about any specific bug or hurdle you ran into while
> building this project. how did you get over it?*

⚠️ **Retype in your own words before pasting** — the organisers said twice they
will not read AI-written text. Every one of these is in the git history, so a
judge can check any of them.

Six is more than the field needs. Pick the three or four you can talk about if
someone asks, and drop the rest.

---

## The text

**Square kept returning 403 FORBIDDEN, and it looked exactly like a bad token.**
I burned an evening rotating credentials before curling the API directly. The
token was fine — the `account_id` field actually wants Square's *location id*,
and a wrong location gives you the identical 403 as a wrong key. Two different
mistakes, one error message.

**My live market screen worked perfectly in curl and was blank in every
browser.** The server sends *named* server-sent events, and a browser's
`EventSource` silently ignores those unless you subscribe to each name by hand.
My test was two parallel curl streams, which could never catch it — curl prints
every event regardless of name. I found it by finally opening the page the way a
user would.

**Prava's own support told me a card mandate dies after one charge. They were
wrong.** Instead of designing around it, I proved it live: one ₹1,400 approval
took ₹1,120, then ₹200, and stayed usable throughout. The catch is a
`max_charges` field that silently defaults to 1 — almost certainly why their own
support believed it did not work. One fingerprint now covers many trades.

**My test suite was sending real text messages to a real phone.** Dozens of
them, in a burst every time the suite ran. Three things lined up: the messaging
client is real whenever an API key is set, the test database is the development
database, and that database had a real owner's phone in it. It hid because
tests roll back — the records vanished, the messages stayed sent. I found it
after hunting for a runaway loop in the market that was never there. Tests now
physically cannot reach the network.

**A screen read "₹0.00 settled" for ever while money was genuinely moving.**
Three delivery events were defined in the code, exported, and published by
nothing — so the live feed went silent at exactly the moment the product does
the thing it exists to do. The browser was also listening for three event names
the server had never used. Both halves had to be broken for it to hide this
long. The total now comes from the ledger, not from whatever a browser tab
happened to witness.

**A phone could never be linked to a second kitchen.** The code checked "do I
recognise this number?" *before* it read the message, so a handle belonged
permanently to whichever kitchen claimed it first. Every later attempt was
ignored — not refused with a reason, which you would at least see. Just
ignored, while the screen waited for ever. I found it in the data rather than
the logs: a fresh code issued, texted 16 seconds later, still unused, and no
failed-attempt record either. Nothing accepted *and* nothing refused only
happens if the code was never looked at.

---

## Spares, if the field wants more

**"Can Prava pay my sellers?"** Discord said no. Rather than trust that, I
probed every plausible payout route against the live API alongside a nonsense
control path — all 404, identically. So the answer was really no, and I built a
payout rail of my own with the can't-pay-twice rule enforced by a database
column rather than by code.

**A new merchant's account is useless on day one.** Square cannot backdate
orders and holds no ingredient stock at all. History is generated locally and
*labelled* generated — there is an endpoint that counts real rows against
generated ones — and the agent suggests fridge quantities sized from that
merchant's own sales, accepted with one click and never saved automatically.

**The approval text went out before the record was saved.** The row was written,
the message sent, and the commit left to the caller — so any later failure in
that batch rolled the row back while the text was already on someone's phone.
The next pass saw no record and asked again. Forty-four identical messages
against a table with zero rows in it. The record is committed before the message
is sent now, because a text cannot be un-sent.

---

# "How your project fits into this track" — Agentic Commerce Hackathon

> The prize is **Best Implementation of Prava**. So this answer leads with what
> we do with Prava, not with general agent talk. Every claim below is something
> a judge can check on the live site or in the git history.

⚠️ Same rule: retype it in your own words.

## The text

**Prava is not a checkout button bolted on the end. It is the safety
mechanism the whole product rests on.**

Every kitchen's agent can spend money without asking. What stops that being
reckless is a Prava mandate: the owner approves a ceiling once, with a passkey,
and the card network itself refuses anything above it. When our agent tries to
settle over the cap it gets `THRESHOLD_EXCEEDED` — and that is not our code
declining. It is Visa. A hijacked agent, or a bug of ours, physically cannot
overspend. That is the honest answer to "why would I let software touch my
card".

**We used the parts of Prava that are hard, not just the happy path.**

- *Partial capture.* Ordered 15kg, only 12kg was usable — the charge is for 12.
  One ₹1,400 approval settled ₹1,120, then ₹200 later, and stayed live
  throughout.
- *Idempotency.* Every charge is keyed on the listing and the delivery
  confirmation, with the uniqueness enforced by a database constraint rather
  than by our code remembering. Press charge twice and the second press moves
  nothing and says so. A timed-out call is retried with the *same* Prava
  idempotency key, so the retry is safe at their end too.
- *Delivery-gated settlement.* The charge only fires after the buyer reads a
  six-character code to the driver at the door. Money moves only when food does.

**We found something in Prava their own support had wrong.**

Support told us a mandate dies after a single charge. Rather than design around
it, we tested it against the live sandbox and proved otherwise — the catch is a
`max_charges` field that silently defaults to 1. That is almost certainly why
their own team believed it did not work. One fingerprint now covers many trades,
which is the difference between a demo and something an owner would actually
leave running.

We also hit the sandbox trap where the flow asks for an OTP "sent to your phone"
that is never sent; it is a fixed value in the docs. The test card and that OTP
now render on our own payment screen — and only in sandbox — so nobody else
loses an evening to it.

**And we were honest about where Prava stops.**

We needed to pay sellers out. Discord said Prava cannot. Instead of taking that
on trust we probed every plausible payout route against the live API alongside a
nonsense control path — all 404, identically, which is a real answer rather than
a rumour. So we built our own payout rail, with the can't-pay-twice rule
enforced by a database column.

Throughout, the app always reports **which** client actually ran, real or
fixture. A demo that narrates a real payment while quietly faking one is the
single worst thing we could ship, so the response says which it was, every time.
