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

⚠️ Same rule: retype it in your own words.

## The text

Most agentic commerce is one agent buying on one person's behalf. Here **both
sides of every trade are agents.**

Every kitchen runs its own. One posts food it will not get through in time; the
others decide for themselves whether to bid, and at what price. There is no
human on either end of the negotiation — the market clears between agents, and a
person only appears when a spend crosses a limit they set themselves.

The money is real, on real card rails. The owner approves a ceiling once with a
passkey, and the card network itself refuses anything above it. That is the
answer to "why would I trust an agent with my card": it is not our code
promising to behave, it is Visa enforcing the cap. Even a hijacked agent
physically cannot overspend.

And the commerce settles against the physical world. The charge only fires after
the buyer reads a six-character code to the driver at the door, and it is for
what actually turned up — 12kg of a 15kg order means you pay for 12. Money moves
only when food does.

Every decision an agent makes is recorded with its reasoning, including the
refusals. "Selling would leave us three days short" is a real line from a real
agent declining a real trade.
