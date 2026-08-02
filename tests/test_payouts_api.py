"""The payouts API.

The rule worth the most here is in `TestAKitchenCannotPayItself`. On a manual
rail the only real control is that the person who receives the money is not the
person who says it was sent. If a kitchen could call mark-paid, "paid" would
mean "a seller clicked a button".
"""

from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import get_settings
from app.main import app
from app.models import LedgerEntry
from app.settlement import set_payout_account

SERVICE_KEY = "svc_test_only_not_a_real_secret"
SERVICE_HEADER = "X-Service-Key"
USER_HEADER = "X-Auth-User"
ACCOUNT = "50100412345678"


@pytest.fixture(autouse=True)
def service_key(monkeypatch):
    """Pinned, so a developer's own .env cannot decide whether these pass."""
    monkeypatch.setenv("SERVICE_KEY", SERVICE_KEY)
    # ⚠️ Trap 1 in the handoff: tests inherit the real .env. Pin the rail too,
    # or whatever a developer has configured decides the assertions.
    monkeypatch.setenv("PAYOUT_RAIL", "manual")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
async def client(db_session):
    from app.db import get_session

    async def _override():
        yield db_session

    app.dependency_overrides[get_session] = _override
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c
    app.dependency_overrides.clear()


def svc(user_id: uuid.UUID | str) -> dict[str, str]:
    return {SERVICE_HEADER: SERVICE_KEY, USER_HEADER: str(user_id)}


@pytest.fixture
async def kitchen(db_session, seeded):
    """A signed-in seller with earnings and somewhere to send them."""
    user = uuid.uuid4()
    restaurant = seeded["seller"]
    restaurant.auth_user_id = user
    await set_payout_account(
        db_session,
        restaurant_id=restaurant.id,
        method="bank",
        account_name="Cafe Alpha",
        account=ACCOUNT,
        ifsc="HDFC0001234",
    )
    db_session.add_all(
        [
            LedgerEntry(
                restaurant_id=restaurant.id,
                direction="credit",
                amount_minor=100_000,
                currency="INR",
                kind="sale_payable",
                memo="sold paneer",
            ),
            LedgerEntry(
                restaurant_id=restaurant.id,
                direction="debit",
                amount_minor=2_800,
                currency="INR",
                kind="fee",
                memo="Stockpot fee",
            ),
        ]
    )
    await db_session.flush()
    return user, restaurant


class TestTheBalance:
    async def test_it_shows_what_is_owed_after_the_fee(self, client, kitchen):
        user, _ = kitchen
        res = await client.get("/payouts/balance", headers=svc(user))
        assert res.status_code == 200
        body = res.json()
        assert body["owed_minor"] == 97_200
        assert body["earned_minor"] == 100_000
        assert body["fees_minor"] == 2_800
        assert body["fee_percent"] == "2.8%"
        assert body["can_cash_out"] is True

    async def test_it_says_something_useful_at_the_top(self, client, kitchen):
        user, _ = kitchen
        body = (await client.get("/payouts/balance", headers=svc(user))).json()
        assert body["headline"] == "Ready to send to your account."

    async def test_it_needs_a_destination_before_cashing_out(
        self, client, db_session, seeded
    ):
        user = uuid.uuid4()
        seeded["buyer"].auth_user_id = user
        db_session.add(
            LedgerEntry(
                restaurant_id=seeded["buyer"].id,
                direction="credit",
                amount_minor=100_000,
                currency="INR",
                kind="sale_payable",
                memo="sold something",
            )
        )
        await db_session.flush()

        body = (await client.get("/payouts/balance", headers=svc(user))).json()
        assert body["can_cash_out"] is False
        assert "where to send" in body["headline"].lower()

    async def test_signed_out_is_refused(self, client):
        assert (await client.get("/payouts/balance")).status_code == 401


class TestTheDestination:
    async def test_it_never_returns_the_account_number(self, client, kitchen):
        user, _ = kitchen
        res = await client.get("/payouts/account", headers=svc(user))
        assert ACCOUNT not in res.text
        assert res.json()["masked"] == "••••5678"

    async def test_it_can_be_set(self, client, db_session, seeded):
        user = uuid.uuid4()
        seeded["buyer"].auth_user_id = user
        await db_session.flush()

        res = await client.put(
            "/payouts/account",
            headers=svc(user),
            json={
                "method": "upi",
                "account_name": "Cafe Bravo",
                "account": "bravo@okhdfc",
            },
        )
        assert res.status_code == 200, res.text
        assert res.json()["masked"] == "br••••@okhdfc"
        assert "bravo@okhdfc" not in res.text

    async def test_a_bank_account_needs_an_ifsc(self, client, db_session, seeded):
        user = uuid.uuid4()
        seeded["buyer"].auth_user_id = user
        await db_session.flush()

        res = await client.put(
            "/payouts/account",
            headers=svc(user),
            json={
                "method": "bank",
                "account_name": "Cafe Bravo",
                "account": ACCOUNT,
            },
        )
        assert res.status_code == 400
        assert "IFSC" in res.json()["detail"]

    async def test_it_admits_it_is_unverified(self, client, kitchen):
        """No green tick on something we cannot check."""
        user, _ = kitchen
        note = (await client.get("/payouts/account", headers=svc(user))).json()["note"]
        assert "not checked this with your bank" in note


class TestCashingOut:
    async def test_it_raises_a_payout(self, client, kitchen):
        user, _ = kitchen
        res = await client.post("/payouts/cash-out", headers=svc(user))
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["raised"] is True
        assert body["payout"]["amount_minor"] == 97_200
        assert body["payout"]["status"] == "pending"

    async def test_the_manual_rail_says_a_person_is_involved(self, client, kitchen):
        user, _ = kitchen
        body = (await client.post("/payouts/cash-out", headers=svc(user))).json()
        assert body["payout"]["automatic"] is False
        assert "bank reference appears here" in body["payout"]["detail"]

    async def test_pressing_it_twice_sends_nothing_more(self, client, kitchen):
        user, _ = kitchen
        await client.post("/payouts/cash-out", headers=svc(user))
        second = await client.post("/payouts/cash-out", headers=svc(user))
        assert second.status_code == 200
        assert second.json()["raised"] is False
        assert "nothing to send" in second.json()["detail"].lower()

        listed = (await client.get("/payouts", headers=svc(user))).json()
        assert len(listed) == 1, "a second press must not make a second payout"

    async def test_without_a_destination_it_explains_rather_than_500s(
        self, client, db_session, seeded
    ):
        user = uuid.uuid4()
        seeded["buyer"].auth_user_id = user
        db_session.add(
            LedgerEntry(
                restaurant_id=seeded["buyer"].id,
                direction="credit",
                amount_minor=100_000,
                currency="INR",
                kind="sale_payable",
                memo="sold",
            )
        )
        await db_session.flush()

        res = await client.post("/payouts/cash-out", headers=svc(user))
        assert res.status_code == 409
        assert "where to send" in res.json()["detail"].lower()

    async def test_the_response_never_leaks_the_account(self, client, kitchen):
        user, _ = kitchen
        res = await client.post("/payouts/cash-out", headers=svc(user))
        assert ACCOUNT not in res.text


class TestTheStatement:
    async def test_it_lists_the_lines(self, client, kitchen):
        user, _ = kitchen
        rows = (await client.get("/payouts/statement", headers=svc(user))).json()
        assert {r["kind"] for r in rows} == {"sale_payable", "fee"}
        assert all(r["settled"] is False for r in rows)

    async def test_lines_become_settled_once_cashed_out(self, client, kitchen):
        user, _ = kitchen
        await client.post("/payouts/cash-out", headers=svc(user))
        rows = (await client.get("/payouts/statement", headers=svc(user))).json()
        assert all(r["settled"] is True for r in rows)


class TestAKitchenCannotPayItself:
    """⚠️ THE CONTROL. On a manual rail the person who receives the money must
    not be the person who says it was sent."""

    async def test_a_kitchen_cannot_mark_its_own_payout_paid(self, client, kitchen):
        user, _ = kitchen
        payout_id = (await client.post("/payouts/cash-out", headers=svc(user))).json()[
            "payout"
        ]["id"]

        # A kitchen's own credentials are NOT an operator's.
        res = await client.post(
            f"/admin/payouts/{payout_id}/mark-paid",
            headers={USER_HEADER: str(user)},
            json={"reference": "I PAID MYSELF"},
        )
        assert res.status_code == 403
        assert "not by the kitchen receiving it" in res.json()["detail"]

    async def test_the_worklist_is_not_public(self, client):
        assert (await client.get("/admin/payouts/due")).status_code == 403

    async def test_a_wrong_service_key_is_refused(self, client, kitchen):
        res = await client.get(
            "/admin/payouts/due", headers={SERVICE_HEADER: "svc_wrong"}
        )
        assert res.status_code == 403


class TestTheOperator:
    async def test_the_worklist_shows_who_is_waiting(self, client, kitchen):
        user, restaurant = kitchen
        await client.post("/payouts/cash-out", headers=svc(user))

        due = (
            await client.get(
                "/admin/payouts/due", headers={SERVICE_HEADER: SERVICE_KEY}
            )
        ).json()
        mine = [d for d in due if d["restaurant_id"] == str(restaurant.id)]
        assert len(mine) == 1
        assert mine[0]["amount_minor"] == 97_200
        assert mine[0]["destination_masked"] == "••••5678"

    async def test_the_worklist_never_carries_an_account_number(self, client, kitchen):
        user, _ = kitchen
        await client.post("/payouts/cash-out", headers=svc(user))
        res = await client.get(
            "/admin/payouts/due", headers={SERVICE_HEADER: SERVICE_KEY}
        )
        assert ACCOUNT not in res.text

    async def test_marking_it_paid_records_the_reference(self, client, kitchen):
        user, _ = kitchen
        payout_id = (await client.post("/payouts/cash-out", headers=svc(user))).json()[
            "payout"
        ]["id"]

        res = await client.post(
            f"/admin/payouts/{payout_id}/mark-paid",
            headers={SERVICE_HEADER: SERVICE_KEY},
            json={"reference": "SBIN0428817"},
        )
        assert res.status_code == 200, res.text
        assert res.json()["status"] == "paid"
        assert res.json()["reference"] == "SBIN0428817"

        # And the seller sees it.
        balance = (await client.get("/payouts/balance", headers=svc(user))).json()
        assert balance["paid_minor"] == 97_200
        assert balance["pending_minor"] == 0

    async def test_marking_it_paid_twice_keeps_the_first_reference(
        self, client, kitchen
    ):
        user, _ = kitchen
        payout_id = (await client.post("/payouts/cash-out", headers=svc(user))).json()[
            "payout"
        ]["id"]
        for reference in ("FIRST", "SECOND"):
            res = await client.post(
                f"/admin/payouts/{payout_id}/mark-paid",
                headers={SERVICE_HEADER: SERVICE_KEY},
                json={"reference": reference},
            )
        assert res.json()["reference"] == "FIRST"

    async def test_a_failed_transfer_gives_the_money_back(self, client, kitchen):
        user, _ = kitchen
        payout_id = (await client.post("/payouts/cash-out", headers=svc(user))).json()[
            "payout"
        ]["id"]

        res = await client.post(
            f"/admin/payouts/{payout_id}/mark-failed",
            headers={SERVICE_HEADER: SERVICE_KEY},
            json={"reason": "account closed"},
        )
        assert res.status_code == 200
        assert res.json()["status"] == "failed"
        assert "went back into your balance" in res.json()["detail"]

        balance = (await client.get("/payouts/balance", headers=svc(user))).json()
        assert balance["owed_minor"] == 97_200, "the seller must not lose it"

    async def test_paid_money_cannot_be_marked_failed(self, client, kitchen):
        user, _ = kitchen
        payout_id = (await client.post("/payouts/cash-out", headers=svc(user))).json()[
            "payout"
        ]["id"]
        await client.post(
            f"/admin/payouts/{payout_id}/mark-paid",
            headers={SERVICE_HEADER: SERVICE_KEY},
            json={"reference": "SBIN1"},
        )
        res = await client.post(
            f"/admin/payouts/{payout_id}/mark-failed",
            headers={SERVICE_HEADER: SERVICE_KEY},
            json={"reason": "oops"},
        )
        assert res.status_code == 400
        assert "already paid" in res.json()["detail"]
