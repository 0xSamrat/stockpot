from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator

import pytest

# Tests need DB/Redis config before app.config is imported anywhere.
os.environ.setdefault(
    "DATABASE_URL", "postgresql+asyncpg://stockpot:stockpot@localhost:5434/stockpot"
)
os.environ.setdefault("REDIS_URL", "redis://localhost:6380/0")
os.environ.setdefault("ENV", "test")

from app.bus import make_redis  # noqa: E402


@pytest.fixture
async def redis() -> AsyncIterator:
    """A live Redis connection. Skips the test if Redis is not up, rather than
    failing with a confusing connection error."""
    client = make_redis()
    try:
        await client.ping()
    except Exception as exc:  # pragma: no cover - environment guard
        await client.aclose()
        pytest.skip(f"Redis not available at REDIS_URL ({exc}). Run `make up`.")
    try:
        yield client
    finally:
        await client.aclose()


@pytest.fixture
async def db_session() -> AsyncIterator:
    """A session inside a transaction that is rolled back afterwards.

    A dedicated NullPool engine per test, NOT the app's cached one. The cached
    engine pools connections against whichever event loop created it, and
    pytest-asyncio gives each test a fresh loop — reusing it produces
    "attached to a different loop" halfway through a run.

    `join_transaction_mode="create_savepoint"` lets the code under test call
    commit() normally while everything still vanishes at the end, so tests
    leave no rows behind and can run in any order.
    """
    from sqlalchemy.exc import InterfaceError, OperationalError
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    from app.config import get_settings

    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    try:
        try:
            conn = await engine.connect()
        except (OSError, InterfaceError, OperationalError) as exc:
            # Deliberately narrow. A broad `except Exception` here once
            # disguised a real event-loop bug as "Postgres is down" — the
            # exact kind of green-looking failure this project cannot afford.
            pytest.skip(
                f"Postgres not reachable ({exc}). Run `make up && make migrate`."
            )

        trans = await conn.begin()
        maker = async_sessionmaker(
            bind=conn,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        session = maker()
        try:
            yield session
        finally:
            await session.close()
            await trans.rollback()
            await conn.close()
    finally:
        await engine.dispose()


@pytest.fixture
async def seeded(db_session):
    """Two restaurants and one item, for exchange tests."""
    from decimal import Decimal

    from app.models import Item, Restaurant

    seller = Restaurant(name="Seller Kitchen", auto_threshold_minor=100_000)
    buyer = Restaurant(name="Judge's Cafe", auto_threshold_minor=100_000)
    db_session.add_all([seller, buyer])
    await db_session.flush()

    item = Item(
        restaurant_id=seller.id,
        sku="paneer",
        name="Paneer",
        unit="kg",
        shelf_life_days=5,
    )
    db_session.add(item)
    await db_session.flush()

    return {
        "seller": seller,
        "buyer": buyer,
        "item": item,
        "qty": Decimal("15"),
    }


@pytest.fixture
async def stream_name(redis) -> AsyncIterator[str]:
    """A unique stream per test so tests never see each other's messages,
    deleted afterwards so Redis does not fill with test junk."""
    name = f"test.market.events.{uuid.uuid4().hex[:8]}"
    try:
        yield name
    finally:
        await redis.delete(name)


@pytest.fixture(autouse=True)
def _never_text_a_real_phone(monkeypatch):
    """⚠️ THE TEST SUITE MUST NOT BE ABLE TO SEND A REAL MESSAGE.

    It could, and it did. `notify.build_client()` returns the REAL Linq client
    whenever `LINQ_API_KEY` is set — and a developer's `.env` has it set. The
    test database is the development database (same Postgres, same port), and
    that database has a real owner's phone linked to a real kitchen. So every
    `pytest` run that touched a notifying code path texted an actual human.

    On 2 Aug that was dozens of messages to one phone, arriving in a burst
    every time the suite ran, which read like a runaway loop in the product.
    The product was fine. The suite was calling out.

    Nothing here stops a test from asserting on messaging: pass an explicit
    client, or monkeypatch `build_client` yourself, and that wins. This only
    removes the accident.
    """
    import app.notify.service as notify_service
    from app.clients.linq.fake import FakeLinqClient

    monkeypatch.setattr(notify_service, "build_client", lambda: FakeLinqClient())


@pytest.fixture(autouse=True)
def _no_real_linq_key_in_tests(monkeypatch):
    """Belt and braces: blank the key, so anything that builds its own client
    from settings gets the fake too rather than reaching the network."""
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "linq_api_key", None)


@pytest.fixture(autouse=True)
def _strict_roles_by_default(monkeypatch):
    """⚠️ TESTS DESCRIBE THE SHIPPED PRODUCT, NOT THE DEVELOPER'S `.env`.

    DEMO_MODE lets one person play both kitchens in a handover, so with it on
    the buyer CAN verify their own code — which is the exact thing the role
    tests exist to forbid. A laptop with DEMO_MODE=true in its `.env` therefore
    turned those tests red while the product was fine, and worse, a laptop
    without it would have gone green on a build that shipped the relaxation.

    Same reasoning as `_isolate_from_local_env` in test_linq.py: pin the thing
    under test rather than reading it from the environment. Production ships
    with DEMO_MODE off, so off is the default here. A test that wants it on
    says so.
    """
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "demo_mode", False)
