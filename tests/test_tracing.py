"""P5-04 — LangSmith tracing.

The only property that really matters: tracing must never be able to fail a
decision. A trace is an observability nicety; a trade is the product.
"""

from __future__ import annotations

import pytest

from app.config import get_settings
from app.observability import is_enabled, trace


@pytest.fixture(autouse=True)
def _never_touch_the_network(monkeypatch):
    """⚠️ NO TEST MAY CALL LANGSMITH.

    The bad-key tests below would otherwise POST to api.smith.langchain.com
    from a background thread — a suite that needs the internet is a suite that
    fails on a plane, and one that posts prompts to a third party from CI is
    worse than that. Point it at a port nothing listens on.
    """
    monkeypatch.setenv("LANGSMITH_ENDPOINT", "http://127.0.0.1:1")
    monkeypatch.setenv("LANGCHAIN_ENDPOINT", "http://127.0.0.1:1")
    # Background senders swallow their own errors; keep them quiet too.
    monkeypatch.setenv("LANGSMITH_TRACING", "false")


def test_tracing_is_off_without_a_key(monkeypatch):
    """Unset means no client, no network, no behaviour change at all."""
    monkeypatch.setattr(get_settings(), "langsmith_api_key", None)

    assert is_enabled() is False
    with trace("deliberate", listing_id="l-1") as span:
        pass
    assert span["run_id"] is None


def test_the_off_path_imports_nothing(monkeypatch):
    """A dependency nobody uses should not be paid for. With tracing off the
    langsmith package must not even be imported."""
    import sys

    monkeypatch.setattr(get_settings(), "langsmith_api_key", None)
    for mod in [m for m in sys.modules if m.startswith("langsmith")]:
        del sys.modules[mod]

    with trace("deliberate") as span:
        pass

    assert span["run_id"] is None
    assert not [m for m in sys.modules if m.startswith("langsmith")]


def test_a_broken_tracer_does_not_raise(monkeypatch):
    """THE one that matters. LangSmith down, misconfigured or rejecting the
    key must cost a trace, never a trade.

    The failure is injected into OUR wrapper rather than by handing LangSmith
    a bad key — a real client would spawn a background sender that posts to
    the network and litters the output, and this asserts the same property
    without either.
    """
    from app.observability import tracing

    monkeypatch.setattr(get_settings(), "langsmith_api_key", "ls-x")

    def explode(*_a, **_k):
        raise RuntimeError("LangSmith is having a day")

    monkeypatch.setattr(tracing, "_run", explode)

    with trace("deliberate", listing_id="l-1") as span:
        result = "the work still happened"

    assert result == "the work still happened"
    assert span["run_id"] is None


def test_a_tracer_that_explodes_on_import_still_yields(monkeypatch):
    """Belt and braces: even if the import itself fails, the block runs."""
    import builtins

    monkeypatch.setattr(get_settings(), "langsmith_api_key", "ls-x")
    real_import = builtins.__import__

    def boom(name, *a, **k):
        if name.startswith("langsmith"):
            raise ImportError("pretend langsmith is broken")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", boom)

    ran = False
    with trace("deliberate") as span:
        ran = True

    assert ran, "the decision must still happen"
    assert span["run_id"] is None


async def test_a_decision_records_a_run_id_column(db_session, redis, seeded):
    """The column has existed since the first migration and was never written
    to. It is now at least wired, even if None when tracing is off."""
    from sqlalchemy import select

    from app.agents.rules import RuleDeliberator
    from app.agents.runner import consider_listing
    from app.exchange import service as exchange_service
    from app.exchange.bidding import ListingKind
    from app.models import AgentDecision

    listing = await exchange_service.create_listing(
        db_session,
        redis,
        restaurant_id=seeded["seller"].id,
        kind=ListingKind.SURPLUS,
        item_id=seeded["item"].id,
        qty=seeded["qty"],
        unit="kg",
        reserve_minor=100_000,
        currency="INR",
        closes_in_seconds=300,
    )
    await consider_listing(
        db_session,
        redis,
        RuleDeliberator(),
        restaurant_id=seeded["buyer"].id,
        listing_id=listing.id,
    )

    row = (
        (
            await db_session.execute(
                select(AgentDecision).where(AgentDecision.listing_id == listing.id)
            )
        )
        .scalars()
        .first()
    )

    assert row is not None
    # The attribute exists and is addressable — that is the wiring.
    assert row.langsmith_run_id is None, "tracing is off in tests"
