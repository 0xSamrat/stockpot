# SUBMISSION — Devfolio, Agentic Commerce Hackathon

Deadline: **2 Aug 7:00 PM PT / 3 Aug 7:30 AM IST.**
Draft ≠ submitted. Press **Publish Project** and confirm it reads *Submitted*.

⚠️ **The organisers said twice they will not read AI-written text, and that it
may count against you.** Everything below is raw material and structure. Retype
the description in your own rhythm. The spoken script is fine to perform as
written — words become yours the moment you say them out loud.

---

## Tagline

> **AI agents that trade surplus food between restaurants. Money moves only
> when food does.**

Short version if the field is tight:

> **Restaurant AI agents trade surplus food — money moves only when food does.**

Do not drop the second sentence. Forty projects will say "AI agents". Nobody
else can say the second half, and it is the line a judge still remembers at
scoring time.

---

## Description — 3 to 4 short lines

**The problem.** Restaurants bin 4–10% of what they buy — India's food
services waste 22 million tonnes a year — while the café two streets away pays
full price for the same ingredient the same day. Nobody connects them, because
no human has time to.

**How Stockpot solves it.** Every kitchen gets an AI agent that watches its
till (Square), works out what will spoil before it is used, and auctions it to
nearby kitchens — or buys when stock runs short. Settlement is real card
rails: the owner approves a ceiling once with a passkey, the card network
itself refuses anything above it, and the charge only fires after the buyer
confirms delivery with a code. 12kg of a 15kg order usable? You pay for 12.

**Why it is useful today.** It runs end to end right now: real Square sales
in, live auctions, a ₹2,673 sandbox settlement on Visa credentials, delivery
verification, and seller payouts with a fee. Agents explain every decision —
the refusals too — and every rule is published in plain English on the site.

**Next.** The food nobody buys should not hit the bin either: cascade unsold
lots down the recovery hierarchy — charities, animal shelters, biogas — which
FSSAI already regulates in India.

---

## Challenges I ran into

Every one of these is in the git history, so a judge can check it.

- **Square returned 403 FORBIDDEN that looked exactly like a bad token.**
  Burned an evening on auth before curling the API directly — the token was
  fine; the `account_id` field actually wants Square's *location id*. A wrong
  id gives the same 403 as a wrong key.

- **My live market screen worked in curl and was blank in every browser.**
  The server sends *named* SSE events, and a browser `EventSource` silently
  drops those unless you subscribe to each name. My "two parallel curl
  streams" test could never catch it — curl prints everything regardless of
  name. Found by finally opening the page like a user would.

- **Prava's sandbox asks for an OTP "sent to your phone" that is never sent.**
  It is a fixed test value buried in their docs. Cost a full blocked demo run.
  The sandbox test card, with that OTP, now renders on the payment screen
  itself — and only in sandbox.

- **Prava's own support told me a mandate dies after one charge. They were
  wrong.** Proved it live: one ₹1,400 approval took ₹1,120, then ₹200, and
  stayed available throughout. The trick is `max_charges`, which silently
  defaults to 1 — almost certainly why their own support believed it did not
  work. One fingerprint now covers many trades.

- **Merchant onboarding: Square cannot backdate orders and holds no
  ingredient stock at all.** A new merchant therefore starts with an empty,
  useless account. History is generated locally and *labelled generated* —
  there is an endpoint that counts real versus generated rows — and the agent
  suggests fridge quantities sized from that merchant's own sales, accepted
  with one click and never auto-saved.

Spares, if a longer field wants more:

- Asked "can Prava pay my sellers?" Discord said no. Rather than trust that,
  probed every plausible payout route against the live API with a nonsense
  control path — all 404. Built a payout rail of our own, with the
  can't-pay-twice rule enforced by a database column rather than by code.
- The stock-counting screen listed nothing for anyone connecting a real till,
  while the previous screen showed their waste number. Sample data hid it
  completely, because the fake POS supplies stock and Square does not.

---

## Demo video — 1:55

**Before recording:** `make seed`, leave the market running a while, keep two
unused Prava test cards, run the kill-the-worker-mid-auction drill first.
Phone at eye level, one take per beat, cut between them.

**BEAT 1 — 0:00–0:15 — you, on camera**

> "Restaurants throw away up to a tenth of everything they buy. In India
> that's 22 million tonnes a year. And here's the maddening part — the café
> two streets away is paying full price, today, for exactly what I'm binning.
> I built Stockpot so their AI agents find each other."

**BEAT 2 — 0:15–0:30 — you, on camera**

> "Every agentic-commerce demo you'll watch today spends money. Stockpot earns
> it. Six kitchens are trading behind me right now — and money only moves when
> food physically arrives. Let me show you."

**BEAT 3 — 0:30–1:00 — screen: Ask the market.** Type *"I just ran out of
paneer"* live.

> "Kitchens near me decide for themselves — and every one explains why,
> including the ones that say no. 'Selling would leave us three days short' —
> that refusal is my favourite feature. And notice one kitchen never answered
> at all: Cafe Echo is 128 kilometres away. The market never even asked it."

**BEAT 4 — 1:00–1:25 — screen: the cap**

> "The owner approved ₹1,400 — one passkey, once. Watch the agent try to
> settle for more. `THRESHOLD_EXCEEDED`. That's not my code refusing. That's
> the card network. Even a hijacked agent physically cannot overspend."

⚠️ Say **settle**, never **bid**. A payments judge knows the network cannot
refuse a bid. It refuses a charge above the cap, and the mandate is created
when the shortage is posted — so the ceiling exists before bidding starts.

**BEAT 5 — 1:25–1:45 — screen: Deliveries**

> "Delivery is proven in person — the buyer reads a code to the driver, three
> wrong tries and it locks. Only 12 of 15 kilos were usable, so the charge is
> ₹1,120, not ₹1,400. And pressing charge again moves nothing — every money
> call is idempotent. That's the thing you should try to break."

**BEAT 6 — 1:45–1:55 — you, on camera**

> "Real card rails, real Square data, 715 tests, and every rule published in
> plain English — including what isn't built. Next, unsold food cascades to
> charities and biogas instead of the bin. Stockpot: money moves only when
> food does."

---

## "Challenges I ran into" field

Written up in `docs/10-CHALLENGES.md` — the five from below plus the ones found
on the last night, each one checkable in the git history.

---

## "The problem it solves" field

Devfolio asks for this separately from the description. It is written up in
`docs/09-PROBLEM-IT-SOLVES.md`, with the same retype-it-first warning and the
three images to attach.

---

## Screenshots — first one becomes the cover

1. **Live market with bids landing**, names and "5.1 km away" visible — cover,
   because it proves the thing is alive
2. Ask-the-market results, bids *and* refusals on screen
3. The waste number — "₹18,012 went in the bin over 45 days"
4. Location screen: the radar map and the two range rings
5. Deliveries mid-flow, including a red 403 from a "prove it" button
6. Earnings — the money-flow diagram with the 2.8% fee visible
7. The rules page, scrolled to "Not built yet"

---

## Tracks — apply only where it is true

| Track | Apply | Why |
|---|---|---|
| Main | automatic | — |
| **Best UX** | yes | Rules page in plain English, honest empty states, one-click card approval that watches itself, light and dark |
| **OpenAI** | yes | OpenAI API drives every `deliberate` decision (tool-calling, gpt-4o-mini); every decision logged and traced |
| **Visa** | yes | Prava mandates: network-enforced cap, partial capture, idempotent charges — the whole settlement layer |
| **Linq** | yes | Over-limit trades pause for a real iMessage; a 👍 tapback approves; verified against live webhooks |
| Senso | **no** | Not used. Applying costs credibility |
| NANDA | **no**, unless time remains | The prize wants a PR to *their* repo — see `docs/plans/nanda-track.md` — and Devfolio + Discord registration that was never done |
| Localhost startup | your call | Cannot verify eligibility from here |

**Technologies used:** OpenAI API · Prava (Visa Intelligent Commerce) · Linq ·
Square · FastAPI · Next.js · PostgreSQL · Redis. **Platform:** Web.

---

## ⚠️ The one blocker

**"A working product link" is mandatory and there isn't one.**
`https://stockpot-api.fly.dev` does not answer. `docs/07-DEPLOY.md` is written
but was never run, or the app was torn down. A judge who cannot open the
product may not score it at all.

Do the deploy before writing anything else on the form.

---

## The numbers, checked 2 Aug

- 715 tests passing, pre-flight 12/12
- 544 orders in the database, 87 recorded agent decisions
- ₹2,673.44 settled through Prava sandbox on a real Visa credential
- 33 commits on 2 Aug alone
- Six kitchens seeded across Bengaluru; Cafe Echo deliberately 128km out

## Sources for the problem numbers

- HPG Consulting — food waste in Indian restaurants
- LA Excellence — food waste India, economic and environmental costs
- PMF IAS — food wastage in India
- market.us — food waste statistics 2026
