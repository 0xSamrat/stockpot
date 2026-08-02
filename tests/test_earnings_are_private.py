"""Your money is yours. Nobody else's page may ever show it.

Samrat: "Only logged in user can see his trade data, not others."

Every endpoint the earnings page reads resolves the kitchen from the caller's
own credentials, and each is checked here against a second kitchen that has
money of its own. A leak on this page is not a cosmetic bug — it is one
restaurant reading another's takings.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import get_settings
from app.main import app
from app.models import LedgerEntry, Restaurant
from app.security.apikeys import issue_api_key

D = Decimal


@pytest.fixture
async def client(db_session):
    from app.db import get_session

    async def _override():
        yield db_session

    app.dependency_overrides[get_session] = _override
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


async def _kitchen_with_money(db_session, name: str, earned: int, spent: int):
    r = Restaurant(name=name, auto_threshold_minor=100_000)
    r.auth_user_id = uuid.uuid4()
    db_session.add(r)
    await db_session.flush()
    if earned:
        db_session.add(
            LedgerEntry(
                restaurant_id=r.id,
                direction="credit",
                amount_minor=earned,
                currency="INR",
                kind="sale_payable",
                memo=f"{name} sold something",
            )
        )
    if spent:
        db_session.add(
            LedgerEntry(
                restaurant_id=r.id,
                direction="debit",
                amount_minor=spent,
                currency="INR",
                kind="purchase",
                memo=f"{name} bought something",
            )
        )
    await db_session.flush()
    key = await issue_api_key(db_session, restaurant_id=r.id)
    await db_session.flush()
    return r, key


@pytest.fixture
async def two(db_session):
    mine, my_key = await _kitchen_with_money(db_session, "Mine", 111_111, 22_222)
    theirs, their_key = await _kitchen_with_money(db_session, "Theirs", 999_999, 88_888)
    return {
        "mine": mine,
        "theirs": theirs,
        "my_headers": {"X-API-Key": my_key},
        "their_headers": {"X-API-Key": their_key},
    }


async def test_the_balance_is_only_ever_your_own(client, two):
    mine = (await client.get("/payouts/balance", headers=two["my_headers"])).json()
    theirs = (await client.get("/payouts/balance", headers=two["their_headers"])).json()

    assert mine["earned_minor"] == 111_111
    assert theirs["earned_minor"] == 999_999
    assert mine["earned_minor"] != theirs["earned_minor"], "one kitchen sees both"


async def test_the_statement_never_carries_another_kitchen_s_lines(client, two):
    mine = (await client.get("/payouts/statement", headers=two["my_headers"])).json()

    memos = " ".join(line.get("memo") or "" for line in mine)
    assert "Mine" in memos
    assert "Theirs" not in memos, "another kitchen's trades are on this statement"


async def test_the_website_acting_for_an_account_sees_only_that_account(client, two):
    """The route the browser actually takes: the site proves the session, and
    the API resolves the kitchen from it. Never from a shared key."""
    r = await client.get(
        "/payouts/balance",
        headers={
            "X-Service-Key": get_settings().service_key or "",
            "X-Auth-User": str(two["mine"].auth_user_id),
        },
    )

    assert r.status_code == 200
    assert r.json()["earned_minor"] == 111_111


async def test_money_endpoints_refuse_a_stranger(client):
    """No key, no money. Not an empty page — a refusal."""
    for path in (
        "/payouts/balance",
        "/payouts/statement",
        "/payouts",
        "/payouts/account",
    ):
        r = await client.get(path)
        assert r.status_code == 401, f"{path} answered a stranger with {r.status_code}"
