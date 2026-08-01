# Plan — authorise a card during setup (optional)

> On approval this is copied to `docs/plans/standing-mandate.md`.
> (The previous contents — the onboarding UI plan — shipped in `1535dbd`..
> `adf2204` and live in `docs/plans/onboarding-ui.md`.)

## Context

You asked why setup never offers a Prava mandate, and said to change the rule
if the rule was the problem. **You were right and I was wrong.** I had been
saying a card "cannot be authorised in advance". That is not what the evidence
says.

What `docs/05-RISKS.md` actually records, from a real charge on 31 Jul:

> the mandate still read `status: active` … Mandate lifetime (7 days) and
> AUTHORIZATION lifetime are two different clocks, and only the short one
> matters at charge time.

So the mandate is real and lasts a week; the **authorisation inside it goes
stale after roughly two hours**. That is a durability limit, not an
impossibility. Setting one up during onboarding is a genuine, working feature
— it simply may need redoing before a trade settles.

And Prava supports it directly:
`create_mandate(..., merchant_scope="any", max_charges=5, valid_until=…)`
([app/clients/prava/base.py:195](app/clients/prava/base.py#L195)) is a
standing permission, not a single purchase.

**Outcome:** an optional setup step where you authorise a card with your
passkey, capped, before you have traded anything — and honest wording about
the two-hour clock.

---

## The finding that makes this cheap

`find_mandate_for_user(user_id)` already filters on `externalUserId` and
`state == "available"`
([app/clients/prava/client.py:272](app/clients/prava/client.py#L272)), and the
charge path already calls it with `f"stockpot-{buyer_id}"`
([app/api/fulfilment.py:337](app/api/fulfilment.py#L337)).

So a mandate created during setup **under that same user id** is found and
bound automatically when a trade is won — and once stale, `state` is no longer
`available`, it is ignored, and the existing code opens a fresh authorisation
exactly as it does today.

**No schema change. No change to the charge path. Nothing to undo if the
authorisation expires.**

⚠️ Specifically NOT doing: adding a listing-less `Mandate` row. That table is
per-listing by design, with `UNIQUE(listing_id)` and `NOT NULL`
([app/models/settlement.py:109](app/models/settlement.py#L109)). Loosening
either on the money path, to store something Prava already holds, would be
real risk for no gain. TIER 1 rule 5 says charges stay keyed on
`(listing_id, delivery_confirmation_id)`, and this leaves that untouched.

---

## Design

### 1. One new settlement function

`open_standing_authorisation(prava, *, restaurant, cap_minor, currency)` in
`app/settlement/service.py`, beside the existing `open_authorisation`.

- user id `f"stockpot-{restaurant.id}"` — **the same string the charge path
  builds**, which is the entire mechanism
- reuses `PLATFORM_MERCHANT`, `MANDATE_MAX_CHARGES`, `MANDATE_VALID_DAYS`
- returns the approve URL only; **writes no row**

### 2. Two endpoints

| | |
|---|---|
| `POST /onboarding/mandate` | `{cap_minor?}` → `{approve_url, cap_minor}`. Cap defaults to the kitchen's spending limit. |
| `GET /onboarding/mandate` | live from Prava → `{authorised, cap_minor, remaining_minor}` |

⚠️ **`GET /onboarding/state` must NOT call Prava.** It runs on every page load
and gates every protected page; a third-party call there would put Prava in
the path of the whole site. Step 8 stays `done` on the email alone, and card
status is fetched only by the payment page itself.

### 3. Step 8 does both jobs, still optional

The page becomes two parts under one idea — paying for what you buy:

1. **Where to send the request** — the email, already built
2. **Authorise a card now** — new, and clearly labelled as a head start rather
   than a requirement

⚠️ **The two-hour clock goes ON THE SCREEN.** A green tick that quietly stops
working is worse than no tick. The page says the authorisation is good for
about two hours, that nothing breaks when it lapses, and that you will simply
be asked again when a trade is actually won.

### 4. Correct the record

`docs/05-RISKS.md` gets a correction: the 31 Jul finding kills *pre-authorising
hours ahead*, not pre-authorising as such. Same for the comment I wrote in
`app/api/onboarding.py` and the copy in `web/app/onboarding/payment/`.

---

## Files

| Area | Files |
|---|---|
| Settlement | `app/settlement/service.py` (+ export in `__init__.py`) |
| API | `app/api/onboarding.py` — the two endpoints |
| Web | `web/app/onboarding/payment/` — card section; `[...path]/route.ts` whitelist |
| Docs | `docs/05-RISKS.md`, `docs/03-PLAN.md` |
| Tests | `tests/test_kitchens.py`, `tests/test_settlement.py` |

No new packages. No migration.

---

## Tests

Driven by `FakePravaClient`, which keys mandates by `user_id`
([app/clients/prava/fake.py:111](app/clients/prava/fake.py#L111)) — so the
whole loop is testable offline.

The ones that carry weight:

- a mandate set up in onboarding is **found by the charge path** — the claim
  the whole design rests on
- `GET /onboarding/state` makes **no Prava call** (assert with a client that
  raises if touched)
- one kitchen's setup never yields another kitchen's mandate
- with Prava unconfigured the step degrades to a clear message, never a 500
- a stale mandate is ignored and a fresh authorisation opens — today's
  behaviour, pinned so this cannot regress it

## Verification

```bash
make test              # existing green, plus the new ones
make lint
./scripts/check.sh     # still 12/12
```

Then, signed in:

1. `/onboarding/payment` → set the email, tick appears
2. "Authorise my card" → real Prava URL, capped at your spending limit
3. Complete the passkey on your phone
4. "Check again" → shows authorised, with the two-hour caveat stated
5. `/onboarding` still loads at normal speed (no Prava call in `state`)
6. A won trade binds that mandate instead of asking again — the point of it

I paste the output rather than saying it works (TIER 1 rule 7). Small commits,
one subject each, you as the only author.

## Out of scope

No change to how charges work, to idempotency, or to the per-listing mandate
table. Not making this required — an authorisation that reliably lapses must
never be able to block setup.
