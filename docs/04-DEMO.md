# DEMO SCRIPT

Total: 2:30. Judges are remote, watching back-to-back submissions.
You have roughly 30 seconds before they decide whether to pay attention.

## Rule zero

**The market is already running when they arrive.** Seeded with two days
of trade history, live for 3+ hours before recording. A market with a
past is a completely different object to a judge than one that starts
when you click a button.

## Beat 1 — 0:00–0:20 — Lead with money, not architecture

Open on the dashboard. Live ticker, trades scrolling, a running total.

> "This is a live market. Six kitchens, their AI agents trading
> ingredients with each other right now. In the last two days they've
> moved ₹31,000 of food that would have been thrown away."

Do NOT say "agentic", "LLM", or "architecture" in the first 20 seconds.

## Beat 2 — 0:20–1:00 — Make the judge the user

> "You're a café. Go ahead — tell it what you've run out of."

They type: *"I just ran out of paneer."*

On screen: signal fires → SHORTAGE listing posts → six agents bid within
seconds, each with visible reasoning → winner declared at 0:45.

This is the beat that wins. They stopped watching a demo and became the
user.

## Beat 3 — 1:00–1:25 — The cap that cannot be crossed

> "The owner authorised ₹1,400. Watch what happens when the agent tries
> to settle at ₹1,600."

Show the rejection — the literal `THRESHOLD_EXCEEDED` response.

> "That's not our code checking. That's the card network. Even if
> someone took over this agent, it physically cannot overspend."

**Say "settle", not "bid".** A bid is not a payment; the network cannot
refuse one. It refuses a *charge* above the cap. The mandate is created
when the shortage is posted, so the ceiling exists before any bidding
starts. Show the charge being declined and the claim is exactly true.
Fudge it into "the network blocked the bid" and a payments judge will
catch it in Q&A.

## Beat 4 — 1:25–2:00 — Money moves only when food moves

Code arrives in iMessage. Seller marks en route. Seller arrives, asks
for the code, enters it.

Inspection prompt: 15kg ordered, 12kg usable. Buyer taps partial.

> "Mandate was ₹1,400. We charge ₹1,120. The cap is a ceiling, not a
> price. If nothing arrived, nothing is charged."

## Roadmap slide — where the food goes next

Not built. Say it as the roadmap, and say it in one breath — it answers
"what about the food nobody buys?" before a judge asks.

Today the system already computes, per lot, exactly how much the market can
absorb and how much it cannot. On a 60kg lot dying tomorrow, six kitchens can
take about 30kg — and **the other 30kg has no buyer at any price**. That number
is real and on screen.

The roadmap is to cascade the remainder down the internationally recognised
food recovery hierarchy:

    1. other kitchens        pay market price          BUILT
    2. charities / NGOs      free — it feeds people    roadmap
    3. animal shelters       token price               roadmap
    4. biogas                by weight                 roadmap

India already has the legal scaffolding: FSSAI's Recovery and Distribution of
Surplus Food regulations protect a good-faith donor from liability, and
recipient organisations register with FSSAI — so there is an official list of
legitimate takers to match against.

**Be precise about why it is not built:** charities are zero-fund. India's
largest surplus network, the Robin Hood Army, takes no money and pays none.
Tiers 2-4 are food RECOVERY, not commerce — they showcase nothing about
agentic payments, which is what this build is about. The honest line is:

> "We can already tell you exactly how much of a lot is sellable and how much
> is unavoidable waste. Routing that remainder to charities and farms is the
> next build, and the regulations for it already exist."

## Beat 5 — 2:00–2:30 — What it is

> "Every other agent at this hackathon spends your money. This one earns
> it. Two hundred and ninety-seven thousand restaurants on Zomato alone,
> each losing about ₹6 lakh a year to waste, and the café two streets
> away is buying the exact thing they're throwing out."

Close on the running total.

## Have ready but don't volunteer

- **"Who moves the goods?"** — radius-limited, human delivery in v1,
  courier API on the roadmap. Do not pretend logistics is solved.
- **"Does the seller actually get paid?"** — Prava is not P2P, so v1
  settles centrally: the buyer pays Stockpot, and the seller's cut is
  recorded as a payable in the ledger and settled out of band. Show the
  ledger. Direct seller payout needs each seller to be a merchant with a
  checkout, which is the v2 story. Volunteer this before they dig — being
  precise about what you did not build is what buys credibility for what
  you did.
- **"Is this really connected to Toast/Petpooja?"** — one adapter
  interface, Square live, MarketMan against published schema, others
  named. Be precise. Precision is credibility.
- **"What about food safety?"** — real constraint, FSSAI licensing,
  v1 is same-cluster verified kitchens.
- **"Is the auction real?"** — deterministic Python, no model in the
  matching path, full audit log. Offer to show the code.

## Do not

- Open with the tech stack
- Say "we integrated X" for anything you stubbed
- Run anything live that hasn't survived the P11-06 failure drill
