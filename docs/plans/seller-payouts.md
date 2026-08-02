# Getting the seller their money

Written 2 Aug. Plan first, then build, then test each piece.

---

## The problem in one line

A buyer's card is charged. The money lands with Stockpot. The seller is owed
their share — and today nothing ever sends it to them.

## Why it has to work this way

Prava cannot pay a third party. That is now **proved, not assumed**:
`scripts/probe-prava-payouts.py` calls the live sandbox with our working key,
and every outbound-money route returns the same 404 as a deliberately fake
path, in a run where `/v1/mandates` answers 200. See R1 in `docs/05-RISKS.md`.

So the money has to leave on a rail of our own.

## The shape of it

```
buyer's card  ──charge──▶  Stockpot        (this already works)
                              │
                              ├── fee kept by Stockpot
                              │
                              └── the rest is OWED to the seller
                                       │
                                  payout run
                                       │
                          a human sends the bank transfer
                                       │
                             reference recorded ──▶ PAID
```

The only new idea is the **payout run**: a batch of everything currently owed
to one kitchen, turned into one bank transfer.

---

## Money rules

**The fee.** A flat percentage, `PLATFORM_FEE_BPS`, default 280 = 2.8%.
Charged to the seller, not added onto the buyer. Buyer pays the winning price;
the seller receives that minus the fee.

Basis points, not a float. 2.8% cannot be written exactly in binary floating
point, and money never touches a float in this codebase. 280 bps of ₹1,000 is
`100000 * 280 // 10000` = 2800 paise = ₹28.00, computed entirely in integers.

**Rounding always favours the seller.** `fee = amount * bps // 10000`, floored.
Same principle as P6-04, where rounding always favours the buyer: the party
who did not set the rule gets the rounding.

**Ledger, per trade.** Three rows instead of today's two:

| Restaurant | Direction | Kind | Amount |
|---|---|---|---|
| buyer | debit | `purchase` | the full winning price |
| seller | credit | `sale_payable` | the full winning price |
| seller | debit | `fee` | the fee |

Seller's balance is `credits − debits`, so it nets to price − fee on its own.
Keeping the fee as its own row means the seller can *see* what was taken. A
silently reduced credit would be a worse product and a worse audit trail.

**What is owed** = the sum over that kitchen's ledger rows **that no payout has
claimed yet**.

---

## Schema

Three changes. One migration.

**`ledger_entries.payout_id`** — new nullable FK to `payouts.id`.

This one column is the whole anti-double-pay guarantee. An entry can hold
exactly one payout id, so once claimed it can never be claimed again. "Owed"
is simply `WHERE payout_id IS NULL`. No second table, no reconciliation job,
no way for the two to disagree.

**`payout_accounts`** — where a kitchen wants its money sent. One per kitchen.

- `restaurant_id` unique
- `method` — `bank` or `upi`
- `account_name` — the holder's name, plain text; it is a name
- `details_enc` — account number / IFSC / UPI id, **encrypted** via
  `app.security.encrypt`, the same helper `pos_store.py` uses for POS tokens
- `masked` — plain text, for display: `••••3417`
- timestamps

**`payouts`** — one row per movement of money to a seller.

- `restaurant_id`, `amount_minor`, `currency`
- `status` — `pending` → `paid`, or `pending` → `failed`
- `rail` — which implementation handled it (`manual`, `fake`)
- `reference` — the bank/UPI transaction reference a human types in
- `idempotency_key` unique
- `requested_at`, `paid_at`, `failed_reason`
- a snapshot of where it was sent, so history stays true after details change

## The rail

```python
class PayoutRail(Protocol):
    name: str
    async def send(self, request: PayoutRequest) -> PayoutResult: ...
```

- **`ManualPayoutRail`** — the real one. It cannot move money and says so:
  returns `pending` with "waiting for a person to send it". A human then does
  the transfer and records the reference. Honest about what it is.
- **`FakePayoutRail`** — tests. Deterministic, instant, `paid`, fake reference.

Chosen by `PAYOUT_RAIL` in config, exactly like the POS and Prava clients.
A real vendor drops in as a third implementation and nothing else changes.

## Making it safe

Rule 5 says every money-moving call is idempotent. Two places matter.

**Starting a run.** Create the payout row, then claim entries atomically:

```sql
UPDATE ledger_entries SET payout_id = :new
WHERE restaurant_id = :r AND payout_id IS NULL
RETURNING amount_minor, direction
```

The database decides who wins a race — the same trick `_claim_charge` already
uses for charges. Two simultaneous requests: one claims the rows, the other
claims nothing and its empty payout is discarded. Never two payouts for the
same money.

**Marking it paid.** Already `paid` → return the existing row, touch nothing.
Pressing the button twice must not send twice.

---

## The API

| Method | Path | Who |
|---|---|---|
| `GET` | `/payouts/account` | the kitchen — masked details |
| `PUT` | `/payouts/account` | the kitchen — set destination |
| `GET` | `/payouts/balance` | the kitchen — owed, paid, fees |
| `GET` | `/payouts/statement` | the kitchen — every line, newest first |
| `POST` | `/payouts/run` | the kitchen — cash out what is owed |
| `GET` | `/payouts` | the kitchen — its own payout history |
| `GET` | `/admin/payouts/due` | operator — everyone waiting |
| `POST` | `/admin/payouts/{id}/mark-paid` | operator — record the reference |
| `POST` | `/admin/payouts/{id}/mark-failed` | operator — with a reason |

Admin paths need the service key. A kitchen must never mark its own payout
paid — that is the whole control.

## The screens

**`/earnings`** — the seller's page. What you are owed, big. Where it came
from. What was taken in fees. Where it is going. Every payout and its state.

**`/onboarding/payout`** — "where should we send your money?" Optional and
says so: a kitchen that only buys never needs it. Sits beside the card step,
which is its mirror image — one is money out, one is money in.

**`/admin/payouts`** — the operator console. Who is owed what, mark paid with
a reference, mark failed with a reason.

**The explainer.** The thing that makes this understandable is one diagram,
shown on `/earnings` and again at the point of cashing out: card → Stockpot →
fee → your bank, with the real numbers from your own trades in it. Nobody
should have to be told twice why the money went via us.

Also wired in: the handover screen says what the seller earned once a charge
lands, and the setup hub shows the payout destination alongside the card.

---

## Honesty

The manual rail must never look automatic. A payout says "we send this by
bank transfer, usually within a day" and shows a real state — not a spinner
pretending an API is working. When a human has sent it, the reference is on
screen. That is checkable; a green tick is not.

`docs/00-SPEC.md` lists real payouts as a non-goal, on the condition that we
"record the payable and show it in the ledger". This does that, and then goes
one step further and actually sends it. The spec's non-goals list needs
updating when this lands.

## Order of work, each tested before the next

1. Migration + models.
2. Fee at charge time, with the rounding tests.
3. Rails, with a contract test both implementations must pass.
4. Payout service — claim, run, mark paid — with the concurrency test.
5. API, with a test per rule.
6. UI.
7. Full suite, lint, pre-flight.
