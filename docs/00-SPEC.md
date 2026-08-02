# SPEC — Stockpot

## One sentence

Restaurants' AI agents trade surplus and shortage ingredients with each
other in a live exchange, paying by card, with money released only when
the goods physically arrive and the buyer confirms.

## The problem

- 4–10% of food in commercial kitchens is wasted, mostly from
  over-ordering, spoilage and poor tracking.
- The average full-service restaurant loses roughly $72,000 a year to
  preventable waste and spoilage (USDA ERS estimate).
- Food is 28–35% of restaurant sales, so this comes straight off a
  razor-thin margin.
- Only ~42% of restaurants use inventory software at all.

Meanwhile the café two streets away is about to pay full retail for the
exact ingredient this kitchen is about to throw out. Nobody connects
them, because no human has time to.

## What makes this different

Every other agentic-commerce product spends the user's money.
**This one earns it.** The first thing a new user sees is not a shopping
cart — it is "you are about to throw away ₹8,400 this week."

## Core loop

```
POS/inventory tool ──▶ resource brain ──▶ signal ──▶ agent ──▶ listing
                                                                 │
                        other agents bid ◀───────────────────────┘
                                │
                          exchange clears
                                │
                    mandate created (buyer commits)
                                │
                    seller delivers physically
                                │
                    buyer's agent inspects → accept / partial / reject
                                │
                         charge fires (≤ mandate cap)
```

## The two signals

For every ingredient, per restaurant, per day:

- `days_of_cover = current_stock / avg_daily_usage`
- `days_of_life  = expiry_date - today`

Then:

- `days_of_cover < reorder_lead_time_days` → **SHORTAGE**
- `days_of_cover > days_of_life` → **SURPLUS**
  (you will throw this away before you can use it)

That second line is the whole product in one comparison. It must be
explainable to a judge in five seconds.

## The two auctions — they run in opposite directions

| | SURPLUS | SHORTAGE |
|---|---|---|
| Who posts | Seller | Buyer |
| Who bids | Buyers | Sellers |
| Direction | Ascending — highest wins | Descending — lowest wins |
| Clock driven by | Spoilage date | Reorder lead time |
| Cap meaning | Reserve price (floor) | Walk-away price (ceiling) |

In a SHORTAGE auction the buyer's Prava mandate cap **is** the walk-away
price. The agent is physically incapable of paying above what the owner
authorised, because the card network rejects it. This is the single best
line in the pitch — say it out loud in the demo.

## Payment model (this is the part that must be right)

Prava's model: a **mandate** is a permission — this merchant, up to this
amount, for this long. A **payment token** is the single-use credential
issued against it.

**Settlement is central, not peer-to-peer.** Confirmed by Prava 29 Jul —
"Prava isn't P2P" — and **proved first-hand on 2 Aug**, because a Discord
answer is exactly what R8 caught being wrong. Every outbound-money route on
their API returns the same 404 as a deliberately nonsensical control path
(`scripts/probe-prava-payouts.py`). A token can only be consumed by a merchant
with a card checkout page, and a restaurant is not one.

So money moves **buyer → Stockpot → seller**:

| | |
|---|---|
| Buyer's card | charged the full winning price, on delivery confirmation |
| Stockpot keeps | `PLATFORM_FEE_BPS`, default 280 = **2.8%**, off the seller |
| Seller is owed | the rest, as its own `sale_payable` line, fee shown separately |
| Seller is paid | a payout sweeps what is owed; a person makes the bank transfer and records its reference |

Say this plainly; do not imply restaurants pay each other directly. The fee is
its own ledger row rather than a quietly reduced credit — it nets to the same
number, and only one of the two can be pointed at and questioned. See R1 in
`docs/05-RISKS.md` and `docs/plans/seller-payouts.md`.

Map it:

| Moment | Prava action |
|---|---|
| **Shortage listed** | **Create mandate: cap = the owner's walk-away price.** One passkey. This is what makes the cap real. |
| Bids arrive | Nothing. Bidding is not paying. |
| Bid won | Nothing — the mandate already bounds the trade |
| Seller marks en route | Nothing — delivery window opens |
| Buyer confirms with code | Charge **actual accepted amount** against the mandate. No passkey. |
| Partial accept | Charge less than the cap. Cap holds. |
| Reject | No charge. Mandate cancelled. Seller reputation hit. |
| Auction/delivery timeout | Mandate cancelled, listing relisted |

**The mandate is created when the shortage is posted, not when a bid
wins.** This is the whole point. If the mandate is only created after a
winner is picked, then nothing at the card network ever bounds the
auction — our Python does, and the best line in the pitch becomes false.
Authorise first, and the ceiling is enforced by Visa.

The mandate is a **ceiling, not a price**. Approved ₹1,400, only 12 of
15kg usable → charge ₹1,120. This is what turns "agents move money" into
"agents move money safely."

An over-cap charge is refused by the network with `THRESHOLD_EXCEEDED`.
That error code is the demo.

## Delivery verification

- Buyer receives a 6-character code over iMessage when the bid is won.
- Seller marks "en route" → opens a 2-hour verification window.
- Seller physically arrives, asks the buyer for the code, enters it.
- Code is: single-use, bound to that `listing_id`, valid only in the
  window, max 3 attempts, then locked and escalated.
- Code entry triggers the inspection prompt to the buyer, not the charge.

## Autonomy policy

The owner sets thresholds once at onboarding:

- Trade value **under** `auto_threshold_minor` → agent acts silently.
- **Over** it → iMessage approval required, LangGraph interrupt, 15-min
  expiry then auto-decline.

Show BOTH paths in the demo. Silent autonomy proves capability;
the approval prompt proves judgment.

**What "silently" means, precisely.** The threshold gates whether the
agent *bids* without asking. Money is gated separately, by the mandate:
one passkey when the mandate is created, then charges within its caps
need no further human step (R6 in `docs/05-RISKS.md` —
`POST /v1/mandates/{id}/charge` takes a secret key or Ed25519 signature,
no passkey). So the honest claim is:

> The agent can never move money outside a limit the owner authorised
> with their fingerprint.

That is a stronger line than "it spends while you sleep," and unlike that
one, it is true. Note `max_charges` **defaults to 1** — set it explicitly
or one mandate buys you exactly one trade.

## Integrations and what each is for

| Service | Used for | Access difficulty |
|---|---|---|
| **Square** | Inventory, Catalog, Orders APIs + webhooks. Multiple sandbox test accounts = multiple demo restaurants. | Instant, self-serve, free |
| **Prava** | Mandates and charges | Sandbox — get key day 0 |
| **Linq** | iMessage to the owner | Request key day 0 |
| **Senso** | Grounded context for trust/quality judgments | Request key day 0 |
| **OpenAI** | The model behind every `deliberate` node. Largest prize track — use it, name it, trace it. | Have key day 0 |
| **NANDA** | Agent discovery / registry adapter | Small, do last |
| **MarketMan** | Second `InventorySource` implementation | Public docs, gated key — build against schema, stub it |
| **Toast, Petpooja** | Named in the adapter interface only | Partner agreement, weeks. DO NOT attempt. |

**Swiggy/Zomato are explicitly out of scope.** Order volume comes from
Square. Their APIs are POS-partner programmes we cannot access, and they
add a hard blocker for zero demo value. Roadmap slide only.

## Non-goals for the 48 hours

- Real logistics. Delivery is human, radius-limited, marked in the UI.
- Real food-safety compliance. Named as a known constraint.
- Multi-tenant auth beyond a simple session.
- Mobile app. Web dashboard + iMessage only.
- ~~Real seller payouts if Prava says central settlement only — in that
  case, record the payable and show it in the ledger.~~
  **DONE, and one step further (2 Aug).** Prava genuinely cannot pay a third
  party — probed, not assumed, see R1. So the payable is recorded *and* sent:
  Stockpot keeps 2.8%, the rest is swept into a payout, and a person makes the
  bank transfer and records its reference. `/earnings` shows a seller what they
  are owed and where it went; `/admin/payouts` is the operator's worklist.
  The rail is behind a `PayoutRail` interface, so a vendor that can push money
  to a bank drops in as one new class. See `docs/plans/seller-payouts.md`.

## Success criteria

The build is done when a stranger can open a link, type "I just ran out
of paneer," and watch six agents bid for their business, a winner get
declared, and a real sandbox card charge settle on delivery
confirmation — in under 90 seconds, with no operator intervention.
