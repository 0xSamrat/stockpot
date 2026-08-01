"""B5 — pulling a POS into our tables.

The property that matters is that a re-sync changes nothing. Syncs get run
twice by hand, by a webhook, and by whoever is nervously mashing a button five
minutes before a demo. If the second run doubles the numbers, every usage rate
doubles, every signal fires, and the market floods with nonsense listings.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text

from app.clients.inventory.fake import FakeInventorySource
from app.models import Item, OrderRaw, PosConnection, Restaurant, UsageDaily
from app.sync import SyncError, connect_pos, source_for, sync_all, sync_restaurant


@pytest.fixture
async def kitchen(db_session):
    r = Restaurant(name="Sync Test Kitchen")
    db_session.add(r)
    await db_session.flush()
    return r


async def count(session, model, restaurant_id) -> int:
    return (
        await session.execute(
            select(func.count())
            .select_from(model)
            .where(model.restaurant_id == restaurant_id)
        )
    ).scalar_one()


async def test_a_sync_fills_items_orders_and_usage(db_session, kitchen):
    result = await sync_restaurant(
        db_session,
        restaurant_id=kitchen.id,
        since=datetime.now(UTC) - timedelta(days=5),
        source=FakeInventorySource(),
    )

    assert result.provider == "fake"
    assert result.is_real is False  # the fallback must always announce itself
    assert result.items_upserted == 15
    assert result.orders_inserted > 0
    assert result.usage_rows > 0
    assert await count(db_session, Item, kitchen.id) == 15
    assert await count(db_session, OrderRaw, kitchen.id) == result.orders_inserted


async def test_syncing_twice_changes_nothing(db_session, kitchen):
    """THE one that matters. Same window, same source, run twice."""
    since = datetime.now(UTC) - timedelta(days=5)

    first = await sync_restaurant(
        db_session, restaurant_id=kitchen.id, since=since, source=FakeInventorySource()
    )
    items_after_one = await count(db_session, Item, kitchen.id)
    orders_after_one = await count(db_session, OrderRaw, kitchen.id)
    usage_after_one = await count(db_session, UsageDaily, kitchen.id)

    second = await sync_restaurant(
        db_session, restaurant_id=kitchen.id, since=since, source=FakeInventorySource()
    )

    assert second.orders_seen == first.orders_seen
    assert second.orders_inserted == 0, "nothing new should be inserted"
    assert await count(db_session, Item, kitchen.id) == items_after_one
    assert await count(db_session, OrderRaw, kitchen.id) == orders_after_one
    assert await count(db_session, UsageDaily, kitchen.id) == usage_after_one


async def test_usage_numbers_are_identical_after_a_second_sync(db_session, kitchen):
    """Counting rows is not enough — the rollup could recompute to a DIFFERENT
    number in the same number of rows."""
    since = datetime.now(UTC) - timedelta(days=5)

    async def usage_snapshot():
        rows = (
            await db_session.execute(
                select(UsageDaily.item_id, UsageDaily.day, UsageDaily.qty_used)
                .where(UsageDaily.restaurant_id == kitchen.id)
                .order_by(UsageDaily.item_id, UsageDaily.day)
            )
        ).all()
        return [(str(i), str(d), str(q)) for i, d, q in rows]

    await sync_restaurant(
        db_session, restaurant_id=kitchen.id, since=since, source=FakeInventorySource()
    )
    before = await usage_snapshot()
    await sync_restaurant(
        db_session, restaurant_id=kitchen.id, since=since, source=FakeInventorySource()
    )

    assert before == await usage_snapshot()
    assert before, "the fake should have produced usage at all"


async def test_a_renamed_item_is_updated_not_duplicated(db_session, kitchen):
    restaurant_id = kitchen.id  # captured before any expiry below
    since = datetime.now(UTC) - timedelta(days=2)

    await sync_restaurant(
        db_session,
        restaurant_id=restaurant_id,
        since=since,
        source=FakeInventorySource(),
    )

    paneer = (
        await db_session.execute(
            select(Item).where(
                Item.restaurant_id == restaurant_id, Item.sku == "paneer"
            )
        )
    ).scalar_one()
    paneer.name = "Old Name"
    await db_session.flush()

    await sync_restaurant(
        db_session,
        restaurant_id=restaurant_id,
        since=since,
        source=FakeInventorySource(),
    )

    # Read the DATABASE, not the identity map. The upsert runs as SQL, so the
    # object already loaded in this session still holds "Old Name" — asserting
    # on it would fail even though the row is correct.
    rows = (
        await db_session.execute(
            text("select name from items where restaurant_id = :r and sku = 'paneer'"),
            {"r": restaurant_id},
        )
    ).all()

    assert len(rows) == 1, "the upsert duplicated the item"
    assert rows[0][0] == "Paneer", "the upsert did not update the name"


async def test_a_tuned_reorder_lead_time_survives_a_sync(db_session, kitchen):
    """`reorder_lead_time_days` is OURS. No POS has that field, so a sync that
    reset it would silently undo tuning and change which items look short."""
    await sync_restaurant(
        db_session,
        restaurant_id=kitchen.id,
        since=datetime.now(UTC) - timedelta(days=2),
        source=FakeInventorySource(),
    )
    paneer = (
        await db_session.execute(
            select(Item).where(Item.restaurant_id == kitchen.id, Item.sku == "paneer")
        )
    ).scalar_one()
    paneer.reorder_lead_time_days = 9
    await db_session.flush()

    await sync_restaurant(
        db_session,
        restaurant_id=kitchen.id,
        since=datetime.now(UTC) - timedelta(days=2),
        source=FakeInventorySource(),
    )
    await db_session.refresh(paneer)
    assert paneer.reorder_lead_time_days == 9


async def test_a_restaurant_with_no_connection_is_refused(db_session, kitchen):
    """Rather than silently syncing nothing, which looks identical to a
    restaurant that made no sales."""
    with pytest.raises(SyncError, match="no POS connection"):
        await sync_restaurant(db_session, restaurant_id=kitchen.id)


async def test_a_token_is_never_stored_in_plaintext(db_session, kitchen):
    await connect_pos(
        db_session,
        restaurant_id=kitchen.id,
        provider="square",
        account_id="LTEST",
        access_token="EAAA-super-secret-token",
    )
    row = (
        await db_session.execute(
            select(PosConnection).where(PosConnection.restaurant_id == kitchen.id)
        )
    ).scalar_one()

    assert row.access_token_enc
    assert "EAAA-super-secret-token" not in row.access_token_enc


async def test_reconnecting_updates_rather_than_duplicating(db_session, kitchen):
    await connect_pos(
        db_session,
        restaurant_id=kitchen.id,
        provider="square",
        account_id="OLD",
        access_token="token-1",
    )
    await connect_pos(
        db_session,
        restaurant_id=kitchen.id,
        provider="square",
        account_id="NEW",
        access_token="token-2",
    )

    rows = (
        (
            await db_session.execute(
                select(PosConnection).where(PosConnection.restaurant_id == kitchen.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].account_id == "NEW"


async def test_a_square_connection_with_no_token_is_refused(db_session, kitchen):
    connection = await connect_pos(
        db_session, restaurant_id=kitchen.id, provider="square", account_id="LTEST"
    )
    with pytest.raises(SyncError, match="no token"):
        source_for(connection)


async def test_an_unknown_provider_raises_rather_than_guessing(db_session, kitchen):
    connection = PosConnection(
        restaurant_id=kitchen.id, provider="fake", account_id="x"
    )
    connection.provider = "toast"
    with pytest.raises(SyncError, match="toast"):
        source_for(connection)


async def test_one_broken_kitchen_does_not_stop_the_others(db_session, kitchen):
    """A demo where one expired token blanks the whole market is worse than a
    demo missing one kitchen."""
    good = Restaurant(name="Working Kitchen")
    db_session.add(good)
    await db_session.flush()

    # kitchen: square with no token -> source_for raises
    await connect_pos(
        db_session, restaurant_id=kitchen.id, provider="square", account_id="LTEST"
    )
    await connect_pos(
        db_session, restaurant_id=good.id, provider="fake", account_id="acct"
    )

    # Scoped to these two on purpose. An unscoped sweep would pick up whatever
    # real POS connections are sitting in the dev database and go to the
    # network — which is how this test first went out to live Square.
    results = await sync_all(
        db_session,
        since=datetime.now(UTC) - timedelta(days=2),
        restaurant_ids=[kitchen.id, good.id],
    )

    assert [r.restaurant_id for r in results] == [good.id]
    assert results[0].provider == "fake"


# ==========================================================================
# The 30-minute worker
#
# ⚠️ WHY THIS EXISTS AT ALL. Connecting a till pulls once and then nothing
# ever refreshes it. The agent trades while nobody is watching, so a kitchen
# that sold all through lunch would have it reasoning on breakfast numbers —
# offering to sell paneer that was cooked two hours ago.
# ==========================================================================


async def test_the_sweep_skips_sample_kitchens(db_session, kitchen):
    """A sample kitchen has no till to read.

    Its starter history was a one-time gift at signup. Re-running a generator
    on a timer would make invented sales quietly accumulate as though the
    kitchen were trading, which is the opposite of the labelling rule
    everything else in this project follows.
    """
    from app.workers.possync import real_pos_restaurant_ids

    db_session.add(
        PosConnection(
            restaurant_id=kitchen.id,
            provider="fake",
            account_id="sample-kitchen",
            access_token_enc=None,
        )
    )
    await db_session.flush()

    # Membership, not equality: this runs against the shared dev database,
    # which may already hold a real connection. The property being pinned is
    # that a SAMPLE kitchen is never swept.
    assert kitchen.id not in await real_pos_restaurant_ids(db_session)


async def test_the_sweep_picks_up_a_real_till(db_session, kitchen):
    from app.workers.possync import real_pos_restaurant_ids

    db_session.add(
        PosConnection(
            restaurant_id=kitchen.id,
            provider="square",
            account_id="LOCATION123",
            access_token_enc="whatever",
        )
    )
    await db_session.flush()

    assert kitchen.id in await real_pos_restaurant_ids(db_session)


async def test_a_sweep_with_nothing_to_do_does_no_work(db_session, kitchen):
    """No connected tills means no reason to touch anything.

    ⚠️ SCOPED WITH `only`. Without it this swept every connection in the
    developer's database and made a REAL call to Square — the same mistake the
    Prava tests made. A test suite that talks to a vendor is not a test suite.
    """
    from app.workers.possync import sweep_once

    out = await sweep_once(session=db_session, only=[kitchen.id])
    assert out == {"kitchens": 0, "orders": 0}


async def test_one_broken_till_does_not_stop_the_others(db_session):
    """Already true inside `sync_all`, pinned here because the worker is what
    makes it matter — an expired token on one kitchen must not silently stop
    every other kitchen from ever updating again."""
    good = Restaurant(name="Good Till")
    bad = Restaurant(name="Bad Till")
    db_session.add_all([good, bad])
    await db_session.flush()

    for r, provider, token in (
        (good, "fake", None),
        (bad, "square", "not-decryptable"),
    ):
        db_session.add(
            PosConnection(
                restaurant_id=r.id,
                provider=provider,
                account_id="acc",
                access_token_enc=token,
            )
        )
    await db_session.flush()

    # `sync_all` swallows the broken one and still returns the working one.
    results = await sync_all(
        db_session, restaurant_ids=[good.id, bad.id], since=datetime.now(UTC)
    )
    assert [r.restaurant_id for r in results] == [good.id]
