"""Paying sellers their money.

The test that matters most is in `TestTheSameMoneyCannotBePaidTwice`, and it
uses two REAL database connections rather than gathered coroutines on one
session. Interleaving coroutines on a single connection proves the SQL is
ordered; it does not prove two workers on two connections cannot both claim
the same earnings. Rule 5 deserves the stronger test.
"""

from __future__ import annotations

import asyncio
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.clients.payouts import FakePayoutRail, ManualPayoutRail
from app.models import LedgerEntry, Payout, PayoutAccount
from app.settlement import (
    NoPayoutAccount,
    PayoutError,
    balance,
    get_payout_account,
    list_payouts,
    mark_failed,
    mark_paid,
    payouts_awaiting_transfer,
    request_payout,
    set_payout_account,
    statement,
)

D = Decimal
ACCOUNT = "50100412345678"


@pytest.fixture
async def seller(db_session, seeded):
    """A kitchen with somewhere to send money."""
    await set_payout_account(
        db_session,
        restaurant_id=seeded["seller"].id,
        method="bank",
        account_name="Cafe Alpha",
        account=ACCOUNT,
        ifsc="hdfc0001234",
    )
    return seeded["seller"]


async def earn(db_session, restaurant_id, *, gross: int, fee: int) -> None:
    """Put a completed sale on the ledger, the way charging does."""
    db_session.add_all(
        [
            LedgerEntry(
                restaurant_id=restaurant_id,
                direction="credit",
                amount_minor=gross,
                currency="INR",
                kind="sale_payable",
                memo="test sale",
            ),
            LedgerEntry(
                restaurant_id=restaurant_id,
                direction="debit",
                amount_minor=fee,
                currency="INR",
                kind="fee",
                memo="test fee",
            ),
        ]
    )
    await db_session.flush()


# ==========================================================================
# Where the money goes
# ==========================================================================


class TestTheDestination:
    async def test_the_account_number_is_encrypted_at_rest(self, db_session, seeded):
        """P7-01 applied the same reasoning to delivery codes: read the whole
        row back as text and prove the secret is not in it."""
        await set_payout_account(
            db_session,
            restaurant_id=seeded["seller"].id,
            method="bank",
            account_name="Cafe Alpha",
            account=ACCOUNT,
            ifsc="HDFC0001234",
        )
        # Scoped to this kitchen. Querying the whole table made this depend on
        # whatever else happened to be in the database — a walkthrough script
        # that died mid-run once broke it.
        row = (
            await db_session.execute(
                select(PayoutAccount).where(
                    PayoutAccount.restaurant_id == seeded["seller"].id
                )
            )
        ).scalar_one()
        as_text = " ".join(str(v) for v in row.__dict__.values())
        assert ACCOUNT not in as_text
        assert row.details_enc != ACCOUNT

    async def test_only_the_last_four_digits_are_readable(self, db_session, seeded):
        row = await set_payout_account(
            db_session,
            restaurant_id=seeded["seller"].id,
            method="bank",
            account_name="Cafe Alpha",
            account=ACCOUNT,
            ifsc="HDFC0001234",
        )
        assert row.masked == "••••5678"

    async def test_a_upi_id_keeps_its_provider(self, db_session, seeded):
        """`sa••••@okhdfc` — the provider is how someone recognises their own
        handle, and it is not a secret."""
        row = await set_payout_account(
            db_session,
            restaurant_id=seeded["seller"].id,
            method="upi",
            account_name="Cafe Alpha",
            account="samrat@okhdfc",
        )
        assert row.masked == "sa••••@okhdfc"

    async def test_saving_twice_replaces_rather_than_adds(self, db_session, seeded):
        """One destination per kitchen. Two would mean guessing."""
        for account in (ACCOUNT, "50100499999999"):
            await set_payout_account(
                db_session,
                restaurant_id=seeded["seller"].id,
                method="bank",
                account_name="Cafe Alpha",
                account=account,
                ifsc="HDFC0001234",
            )
        rows = (
            (
                await db_session.execute(
                    select(PayoutAccount).where(
                        PayoutAccount.restaurant_id == seeded["seller"].id
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(rows) == 1
        assert rows[0].masked == "••••9999"

    async def test_the_ifsc_is_stored_upper_case(self, db_session, seeded):
        row = await set_payout_account(
            db_session,
            restaurant_id=seeded["seller"].id,
            method="bank",
            account_name="Cafe Alpha",
            account=ACCOUNT,
            ifsc="hdfc0001234",
        )
        assert row.ifsc == "HDFC0001234"

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"method": "carrier pigeon"}, "bank"),
            ({"account": "  "}, "account number"),
            ({"account_name": " "}, "name on the account"),
            ({"ifsc": ""}, "IFSC"),
        ],
    )
    async def test_nonsense_is_refused(self, db_session, seeded, kwargs, message):
        base = {
            "method": "bank",
            "account_name": "Cafe Alpha",
            "account": ACCOUNT,
            "ifsc": "HDFC0001234",
        }
        with pytest.raises(PayoutError, match=message):
            await set_payout_account(
                db_session, restaurant_id=seeded["seller"].id, **{**base, **kwargs}
            )

    async def test_a_upi_id_must_look_like_one(self, db_session, seeded):
        with pytest.raises(PayoutError, match="name@bank"):
            await set_payout_account(
                db_session,
                restaurant_id=seeded["seller"].id,
                method="upi",
                account_name="Cafe Alpha",
                account="not-a-upi-id",
            )


# ==========================================================================
# What is owed
# ==========================================================================


class TestTheBalance:
    async def test_a_sale_becomes_money_owed(self, db_session, seller):
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        b = await balance(db_session, restaurant_id=seller.id)
        assert b.owed_minor == 97_200
        assert b.earned_minor == 100_000
        assert b.fees_minor == 2_800
        assert b.paid_minor == 0

    async def test_a_buyers_purchase_is_never_counted_as_owed(
        self, db_session, seeded, seller
    ):
        """⚠️ THE BUG THIS PREVENTS: a `purchase` row is the BUYER's record of
        money they already paid by card. Sweeping it in would show every buyer
        a negative balance, and in a kitchen that both buys and sells it would
        net their spending against their earnings."""
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        db_session.add(
            LedgerEntry(
                restaurant_id=seller.id,
                direction="debit",
                amount_minor=500_000,
                currency="INR",
                kind="purchase",
                memo="they bought something too",
            )
        )
        await db_session.flush()

        b = await balance(db_session, restaurant_id=seller.id)
        assert b.owed_minor == 97_200, "buying must not reduce what we owe them"

    async def test_nothing_earned_is_nothing_owed(self, db_session, seller):
        b = await balance(db_session, restaurant_id=seller.id)
        assert b.owed_minor == 0

    async def test_the_statement_shows_buying_as_well_as_selling(
        self, db_session, seller
    ):
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        db_session.add(
            LedgerEntry(
                restaurant_id=seller.id,
                direction="debit",
                amount_minor=500_000,
                currency="INR",
                kind="purchase",
                memo="bought",
            )
        )
        await db_session.flush()
        lines = await statement(db_session, restaurant_id=seller.id)
        assert {line.kind for line in lines} == {"sale_payable", "fee", "purchase"}


# ==========================================================================
# Raising a payout
# ==========================================================================


class TestRaisingAPayout:
    async def test_it_sends_what_is_owed(self, db_session, seller):
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        out = await request_payout(
            db_session, FakePayoutRail(), restaurant_id=seller.id
        )
        assert out.raised
        assert out.payout.amount_minor == 97_200

    async def test_the_money_stops_being_owed(self, db_session, seller):
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        await request_payout(db_session, FakePayoutRail(), restaurant_id=seller.id)
        b = await balance(db_session, restaurant_id=seller.id)
        assert b.owed_minor == 0
        assert b.paid_minor == 97_200

    async def test_asking_again_with_nothing_owed_is_not_an_error(
        self, db_session, seller
    ):
        """Pressing cash-out twice should say "nothing owed", not fail."""
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        await request_payout(db_session, FakePayoutRail(), restaurant_id=seller.id)
        second = await request_payout(
            db_session, FakePayoutRail(), restaurant_id=seller.id
        )
        assert not second.raised
        assert "nothing to send" in second.detail.lower()

    async def test_it_refuses_without_somewhere_to_send_it(self, db_session, seeded):
        await earn(db_session, seeded["seller"].id, gross=100_000, fee=2_800)
        with pytest.raises(NoPayoutAccount):
            await request_payout(
                db_session, FakePayoutRail(), restaurant_id=seeded["seller"].id
            )

    async def test_several_sales_go_out_as_one_transfer(self, db_session, seller):
        for _ in range(3):
            await earn(db_session, seller.id, gross=100_000, fee=2_800)
        out = await request_payout(
            db_session, FakePayoutRail(), restaurant_id=seller.id
        )
        assert out.payout.amount_minor == 3 * 97_200
        assert len(await list_payouts(db_session, restaurant_id=seller.id)) == 1

    async def test_where_it_went_is_snapshotted(self, db_session, seller):
        """Changing bank details later must not rewrite where old money went."""
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        out = await request_payout(
            db_session, FakePayoutRail(), restaurant_id=seller.id
        )
        await set_payout_account(
            db_session,
            restaurant_id=seller.id,
            method="bank",
            account_name="Someone Else",
            account="50100400000000",
            ifsc="HDFC0009999",
        )
        await db_session.refresh(out.payout)
        assert out.payout.destination_masked == "••••5678"
        assert out.payout.destination_name == "Cafe Alpha"

    async def test_the_rail_that_handled_it_is_recorded(self, db_session, seller):
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        out = await request_payout(
            db_session, FakePayoutRail(), restaurant_id=seller.id
        )
        assert out.payout.rail == "fake-payout"


class TestTheManualRailIsHonest:
    async def test_it_stays_pending_until_a_person_sends_it(self, db_session, seller):
        """No green tick next to money still sitting in our account."""
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        out = await request_payout(
            db_session, ManualPayoutRail(), restaurant_id=seller.id
        )
        assert out.payout.status == "pending"
        assert out.payout.reference is None

    async def test_pending_money_is_not_counted_as_paid(self, db_session, seller):
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        await request_payout(db_session, ManualPayoutRail(), restaurant_id=seller.id)
        b = await balance(db_session, restaurant_id=seller.id)
        assert b.paid_minor == 0
        assert b.pending_minor == 97_200
        assert b.owed_minor == 0, "it is claimed, so it is not owed twice"


# ==========================================================================
# Rule 5 — the same money cannot be paid twice
# ==========================================================================


class TestTheSameMoneyCannotBePaidTwice:
    async def test_two_real_connections_racing_produce_one_payout(self):
        """⚠️ TWO SEPARATE CONNECTIONS, COMMITTING FOR REAL.

        Gathering coroutines on one session proves statements are ordered; it
        does not prove two workers on two connections cannot both claim the
        same earnings.

        ⚠️ IT DOES NOT USE `db_session` OR `seeded`. Those live inside an outer
        transaction that is rolled back, so nothing they create is visible from
        another connection — the racers would find no restaurant at all. This
        test makes its own kitchen, commits it, and deletes it in `finally`.
        """
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
        from sqlalchemy.pool import NullPool

        from app.config import get_settings
        from app.models import Restaurant

        engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        restaurant_id: uuid.UUID | None = None

        try:
            # Set the scene on its own connection, and COMMIT it so the racers
            # can see it at all.
            async with maker() as setup:
                kitchen = Restaurant(name=f"Race Cafe {uuid.uuid4().hex[:8]}")
                setup.add(kitchen)
                await setup.flush()
                restaurant_id = kitchen.id
                await set_payout_account(
                    setup,
                    restaurant_id=restaurant_id,
                    method="bank",
                    account_name="Race Cafe",
                    account=ACCOUNT,
                    ifsc="HDFC0001234",
                )
                await earn(setup, restaurant_id, gross=100_000, fee=2_800)
                await setup.commit()

            async def cash_out() -> str:
                async with maker() as s:
                    try:
                        out = await request_payout(
                            s, FakePayoutRail(), restaurant_id=restaurant_id
                        )
                        await s.commit()
                        return "raised" if out.raised else "nothing"
                    except PayoutError:
                        await s.rollback()
                        return "refused"

            results = await asyncio.gather(
                cash_out(), cash_out(), cash_out(), cash_out(), cash_out()
            )

            async with maker() as check:
                payouts = (
                    (
                        await check.execute(
                            select(Payout).where(Payout.restaurant_id == restaurant_id)
                        )
                    )
                    .scalars()
                    .all()
                )
                total = sum(p.amount_minor for p in payouts)

            assert results.count("raised") == 1, f"expected one winner, got {results}"
            assert len(payouts) == 1, f"expected ONE payout row, found {len(payouts)}"
            assert total == 97_200, "the money must be paid exactly once"

        finally:
            # Committed rows, so tidy up by hand. Ledger first: the FK from
            # ledger_entries.payout_id is RESTRICT, so payouts cannot be
            # deleted while a line still points at one.
            if restaurant_id is not None:
                async with maker() as cleanup:
                    await cleanup.execute(
                        LedgerEntry.__table__.delete().where(
                            LedgerEntry.restaurant_id == restaurant_id
                        )
                    )
                    await cleanup.execute(
                        Payout.__table__.delete().where(
                            Payout.restaurant_id == restaurant_id
                        )
                    )
                    await cleanup.execute(
                        PayoutAccount.__table__.delete().where(
                            PayoutAccount.restaurant_id == restaurant_id
                        )
                    )
                    await cleanup.execute(
                        Restaurant.__table__.delete().where(
                            Restaurant.id == restaurant_id
                        )
                    )
                    await cleanup.commit()
            await engine.dispose()

    async def test_a_claimed_line_can_never_be_claimed_again(self, db_session, seller):
        """The guarantee, stated directly against the column."""
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        await request_payout(db_session, FakePayoutRail(), restaurant_id=seller.id)

        claimed = (
            (
                await db_session.execute(
                    select(LedgerEntry).where(
                        LedgerEntry.restaurant_id == seller.id,
                        LedgerEntry.kind.in_(("sale_payable", "fee")),
                    )
                )
            )
            .scalars()
            .all()
        )
        assert claimed, "there should be lines to check"
        assert all(line.payout_id is not None for line in claimed)

    async def test_an_identical_request_returns_the_same_payout(
        self, db_session, seller
    ):
        """The unique idempotency key, per TIER 1 rule 5."""
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        key = "payout:deliberately-fixed"
        first = await request_payout(
            db_session, FakePayoutRail(), restaurant_id=seller.id, idempotency_key=key
        )
        await earn(db_session, seller.id, gross=50_000, fee=1_400)
        second = await request_payout(
            db_session, FakePayoutRail(), restaurant_id=seller.id, idempotency_key=key
        )
        assert second.payout.id == first.payout.id
        assert "already raised" in second.detail.lower()


# ==========================================================================
# Finishing it off
# ==========================================================================


class TestMarkingItPaid:
    async def test_it_records_the_bank_reference(self, db_session, seller):
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        out = await request_payout(
            db_session, ManualPayoutRail(), restaurant_id=seller.id
        )
        paid = await mark_paid(
            db_session, payout_id=out.payout.id, reference="SBIN0428817"
        )
        assert paid.status == "paid"
        assert paid.reference == "SBIN0428817"
        assert paid.paid_at is not None

    async def test_pressing_it_twice_keeps_the_first_reference(
        self, db_session, seller
    ):
        """The first reference is the one that matches the bank statement."""
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        out = await request_payout(
            db_session, ManualPayoutRail(), restaurant_id=seller.id
        )
        await mark_paid(db_session, payout_id=out.payout.id, reference="FIRST")
        again = await mark_paid(db_session, payout_id=out.payout.id, reference="SECOND")
        assert again.reference == "FIRST"

    async def test_a_reference_is_required(self, db_session, seller):
        """It is what lets a seller check the money against their own
        statement. Without it, "paid" is just a word."""
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        out = await request_payout(
            db_session, ManualPayoutRail(), restaurant_id=seller.id
        )
        with pytest.raises(PayoutError, match="reference is required"):
            await mark_paid(db_session, payout_id=out.payout.id, reference="   ")

    async def test_it_then_counts_as_paid(self, db_session, seller):
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        out = await request_payout(
            db_session, ManualPayoutRail(), restaurant_id=seller.id
        )
        await mark_paid(db_session, payout_id=out.payout.id, reference="SBIN1")
        b = await balance(db_session, restaurant_id=seller.id)
        assert b.paid_minor == 97_200
        assert b.pending_minor == 0


class TestWhenItFails:
    async def test_the_money_becomes_owed_again(self, db_session, seller):
        """⚠️ WITHOUT THIS A BANK REJECTION IS A SILENT LOSS — the lines stay
        marked settled and the seller is simply never paid."""
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        out = await request_payout(
            db_session, ManualPayoutRail(), restaurant_id=seller.id
        )
        await mark_failed(db_session, payout_id=out.payout.id, reason="account closed")
        b = await balance(db_session, restaurant_id=seller.id)
        assert b.owed_minor == 97_200
        assert b.pending_minor == 0

    async def test_a_failing_rail_releases_the_money_immediately(
        self, db_session, seller
    ):
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        rail = FakePayoutRail(fail_with="bank rejected the account")
        out = await request_payout(db_session, rail, restaurant_id=seller.id)
        assert out.payout.status == "failed"
        b = await balance(db_session, restaurant_id=seller.id)
        assert b.owed_minor == 97_200

    async def test_paid_money_cannot_be_un_sent(self, db_session, seller):
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        out = await request_payout(
            db_session, ManualPayoutRail(), restaurant_id=seller.id
        )
        await mark_paid(db_session, payout_id=out.payout.id, reference="SBIN1")
        with pytest.raises(PayoutError, match="already paid"):
            await mark_failed(
                db_session, payout_id=out.payout.id, reason="changed my mind"
            )

    async def test_a_failed_payout_cannot_be_marked_paid(self, db_session, seller):
        """Its money went back into the balance, so paying it now would send
        the same earnings twice."""
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        out = await request_payout(
            db_session, ManualPayoutRail(), restaurant_id=seller.id
        )
        await mark_failed(db_session, payout_id=out.payout.id, reason="wrong account")
        with pytest.raises(PayoutError, match="failed"):
            await mark_paid(db_session, payout_id=out.payout.id, reference="SBIN1")

    async def test_the_seller_can_be_paid_after_a_failed_transfer(
        self, db_session, seller
    ):
        """⚠️ REGRESSION. This bug stranded a seller's money permanently.

        The idempotency key is derived from the ledger line ids, and those do
        NOT change when a failed payout releases them. So the next cash-out
        derived the same key, collided with the dead payout and handed it
        straight back: the balance said the money was owed, and every attempt
        to send it answered "already raised".

        Found by scripts/payout-walkthrough.sh, not by the tests — the old
        failure test checked the balance came back but never tried to actually
        cash out afterwards. Which is the whole point of the walkthrough.
        """
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        first = await request_payout(
            db_session, ManualPayoutRail(), restaurant_id=seller.id
        )
        await mark_failed(
            db_session, payout_id=first.payout.id, reason="account closed"
        )

        second = await request_payout(
            db_session, ManualPayoutRail(), restaurant_id=seller.id
        )
        assert second.raised, "the money must be sendable again"
        assert second.payout.id != first.payout.id, "a new payout, not the dead one"
        assert second.payout.status == "pending"
        assert second.payout.amount_minor == 97_200

        paid = await mark_paid(
            db_session, payout_id=second.payout.id, reference="SBIN0428817"
        )
        assert paid.status == "paid"
        b = await balance(db_session, restaurant_id=seller.id)
        assert b.owed_minor == 0
        assert b.paid_minor == 97_200

    async def test_repeated_failures_still_allow_a_further_attempt(
        self, db_session, seller
    ):
        """Three bad account numbers in a row must not strand the money."""
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        seen = set()
        for _ in range(3):
            out = await request_payout(
                db_session, ManualPayoutRail(), restaurant_id=seller.id
            )
            assert out.raised
            assert out.payout.id not in seen, "each attempt is its own payout"
            seen.add(out.payout.id)
            await mark_failed(
                db_session, payout_id=out.payout.id, reason="wrong account"
            )

        b = await balance(db_session, restaurant_id=seller.id)
        assert b.owed_minor == 97_200, "still owed, never lost"

    async def test_a_genuine_duplicate_is_still_refused_after_a_failure(
        self, db_session, seller
    ):
        """The fix must not weaken the guarantee it sits next to: while a
        payout is live, asking again must not raise a second one."""
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        first = await request_payout(
            db_session, ManualPayoutRail(), restaurant_id=seller.id
        )
        await mark_failed(db_session, payout_id=first.payout.id, reason="bad account")
        second = await request_payout(
            db_session, ManualPayoutRail(), restaurant_id=seller.id
        )
        third = await request_payout(
            db_session, ManualPayoutRail(), restaurant_id=seller.id
        )
        assert not third.raised or third.payout.id == second.payout.id
        payouts = await list_payouts(db_session, restaurant_id=seller.id)
        live = [p for p in payouts if p.status != "failed"]
        assert len(live) == 1, f"expected one live payout, got {len(live)}"

    async def test_failing_twice_is_harmless(self, db_session, seller):
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        out = await request_payout(
            db_session, ManualPayoutRail(), restaurant_id=seller.id
        )
        await mark_failed(db_session, payout_id=out.payout.id, reason="one")
        again = await mark_failed(db_session, payout_id=out.payout.id, reason="two")
        assert again.status == "failed"
        b = await balance(db_session, restaurant_id=seller.id)
        assert b.owed_minor == 97_200, "released once, not twice"


class TestTheOperatorWorklist:
    async def test_it_lists_who_is_waiting(self, db_session, seller):
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        await request_payout(db_session, ManualPayoutRail(), restaurant_id=seller.id)
        due = await payouts_awaiting_transfer(db_session)
        mine = [d for d in due if d.restaurant_id == seller.id]
        assert len(mine) == 1
        assert mine[0].amount_minor == 97_200
        assert mine[0].destination_masked == "••••5678"

    async def test_paid_ones_drop_off_the_list(self, db_session, seller):
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        out = await request_payout(
            db_session, ManualPayoutRail(), restaurant_id=seller.id
        )
        await mark_paid(db_session, payout_id=out.payout.id, reference="SBIN1")
        due = await payouts_awaiting_transfer(db_session)
        assert not [d for d in due if d.restaurant_id == seller.id]

    async def test_the_worklist_never_carries_an_account_number(
        self, db_session, seller
    ):
        await earn(db_session, seller.id, gross=100_000, fee=2_800)
        await request_payout(db_session, ManualPayoutRail(), restaurant_id=seller.id)
        due = await payouts_awaiting_transfer(db_session)
        assert ACCOUNT not in repr(due)


async def test_an_unknown_payout_is_refused(db_session):
    with pytest.raises(PayoutError, match="No such payout"):
        await mark_paid(db_session, payout_id=uuid.uuid4(), reference="X")


async def test_the_account_is_readable_back(db_session, seller):
    account = await get_payout_account(db_session, restaurant_id=seller.id)
    assert account is not None
    assert account.masked == "••••5678"
