"""An approval question must be asked at most once, whatever else goes wrong.

On 2 Aug a real phone got 44 copies of the same question — "buy 5.000kg of
Paneer for ₹1,321.60?" — four at a time, roughly every 35 seconds, for hours.
The `approvals` table had ZERO rows in it. Zero rows and 44 delivered messages
is the entire bug stated in one line.

The order of operations was: write the approval row, send the text, and let the
caller commit later. `brain.tick_once` wraps every open listing in ONE
transaction, so a failure on the fourth listing rolled back the row for the
first — whose text was already on somebody's phone. Next tick, no row, so the
agent believed it had never asked. And asked again.

The invariant these tests hold down: **the record of the ask is durable before
the ask is made.** A text cannot be un-sent, so nothing may send one on the
strength of a row that might still vanish.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.exc import IntegrityError

from app import approvals
from app.clients.linq.fake import FakeLinqClient
from app.models import Approval, OwnerContact


@pytest.fixture
async def linked(db_session, seeded):
    """A kitchen with a phone we are allowed to text."""
    kitchen = seeded["buyer"]
    db_session.add(
        OwnerContact(
            restaurant_id=kitchen.id,
            handle="+919876543210",
            chat_id="chat-1",
            verified_at=datetime.now(UTC),
        )
    )
    await db_session.flush()
    return kitchen


@pytest.fixture
async def listing(db_session, redis, seeded):
    from app.exchange import service as exchange_service
    from app.exchange.bidding import ListingKind

    return await exchange_service.create_listing(
        db_session,
        redis,
        restaurant_id=seeded["seller"].id,
        kind=ListingKind.SURPLUS,
        item_id=seeded["item"].id,
        qty=seeded["qty"],
        unit="kg",
        reserve_minor=100_000,
        currency="INR",
        closes_in_seconds=60,
    )


class RecordingClient(FakeLinqClient):
    """A fake that notes what the database looked like at the moment it sent."""

    def __init__(self, watch) -> None:
        super().__init__()
        self.watch = watch
        self.sends: list[str] = []

    async def send_text(self, *, to, text, idempotency_key=None):
        self.watch["committed_when_sent"] = self.watch.get("commits", 0) > 0
        self.sends.append(text)
        return await super().send_text(
            to=to, text=text, idempotency_key=idempotency_key
        )


@pytest.fixture
def spy(db_session, monkeypatch):
    """Counts commits, and hands `ask` a client that watches them."""
    watch: dict = {"commits": 0}

    @event.listens_for(db_session.sync_session, "after_commit")
    def _counted(_sess):
        watch["commits"] += 1

    client = RecordingClient(watch)
    import app.notify.service as notify_service

    monkeypatch.setattr(notify_service, "build_client", lambda: client)
    yield watch, client
    event.remove(db_session.sync_session, "after_commit", _counted)


async def test_the_row_is_committed_before_the_text_goes_out(
    db_session, linked, listing, spy
):
    """THE regression. A text is permanent; the row backing it must be too."""
    watch, client = spy

    await approvals.ask(
        db_session,
        listing_id=listing.id,
        restaurant_id=linked.id,
        amount_minor=132_160,
        currency="INR",
        what="5.000kg of Paneer",
    )

    assert len(client.sends) == 1
    assert watch["committed_when_sent"] is True, (
        "the approval was texted while its row could still be rolled back — "
        "this is exactly how one question became 44 messages"
    )


async def test_asking_twice_for_the_same_listing_texts_once(
    db_session, linked, listing, spy
):
    """What a repeated brain tick does. The second look must stay silent."""
    _watch, client = spy
    args = dict(
        listing_id=listing.id,
        restaurant_id=linked.id,
        amount_minor=132_160,
        currency="INR",
        what="5.000kg of Paneer",
    )

    first = await approvals.ask(db_session, **args)
    second = await approvals.ask(db_session, **args)

    assert first.id == second.id
    assert len(client.sends) == 1, f"texted {len(client.sends)} times, not once"


async def test_the_ask_survives_the_callers_transaction_failing(
    db_session, linked, listing, spy
):
    """The tick that broke it: ask, then something unrelated blows up.

    The row must still be there afterwards, because the message certainly is.
    """
    _watch, client = spy
    # Held as plain values: the rollback below detaches every ORM object, and
    # reading `listing.id` afterwards would be lazy IO, not a test.
    listing_id, kitchen_id = listing.id, linked.id
    args = dict(
        listing_id=listing_id,
        restaurant_id=kitchen_id,
        amount_minor=132_160,
        currency="INR",
        what="5.000kg of Paneer",
    )

    await approvals.ask(db_session, **args)
    # A later listing in the same tick blows up, exactly as brain.tick_once
    # would: one transaction wrapped around every open auction.
    with pytest.raises(IntegrityError):
        await db_session.execute(
            text("INSERT INTO approvals (listing_id, restaurant_id) VALUES (:l, :r)"),
            {"l": str(uuid.uuid4()), "r": str(uuid.uuid4())},
        )
    await db_session.rollback()

    surviving = (
        (
            await db_session.execute(
                select(Approval).where(Approval.listing_id == listing_id)
            )
        )
        .scalars()
        .all()
    )
    assert len(surviving) == 1, (
        "the approval vanished with the failed transaction, so the next tick "
        "will ask again — and the owner gets the same question twice"
    )

    # And the next tick genuinely stays quiet.
    await approvals.ask(db_session, **args)
    assert len(client.sends) == 1


async def test_a_second_open_auction_does_not_text_the_owner_again(
    db_session, linked, listing, redis, seeded, spy
):
    """Four open auctions must not become four questions in the same second.

    A plain "YES" answers the newest open question and nothing else, so two
    questions out at once leaves the owner unable to say which they meant. The
    second auction is not refused — it just waits its turn.
    """
    from app.agents.runner import _human_gate
    from app.exchange import service as exchange_service
    from app.exchange.bidding import ListingKind

    _watch, client = spy
    second = await exchange_service.create_listing(
        db_session,
        redis,
        restaurant_id=seeded["seller"].id,
        kind=ListingKind.SURPLUS,
        item_id=seeded["item"].id,
        qty=seeded["qty"],
        unit="kg",
        reserve_minor=100_000,
        currency="INR",
        closes_in_seconds=60,
    )

    first_reason = await _human_gate(
        db_session,
        restaurant_id=linked.id,
        listing_id=listing.id,
        amount_minor=132_160,
        currency="INR",
    )
    second_reason = await _human_gate(
        db_session,
        restaurant_id=linked.id,
        listing_id=second.id,
        amount_minor=132_160,
        currency="INR",
    )

    assert first_reason == "waiting for the owner to approve"
    assert second_reason == "already waiting on the owner for another trade"
    assert len(client.sends) == 1, (
        f"the owner got {len(client.sends)} questions at once — they can only "
        "answer the newest one, so the rest are noise"
    )
