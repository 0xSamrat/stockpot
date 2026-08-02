"""The payout rails, and the contract both must honour.

The rule worth the most here is the last class: an account number must not
escape through a log line, a repr, or a traceback. That is the kind of leak
nobody notices until the logs are somewhere they should not be.
"""

from __future__ import annotations

import pytest

from app.clients.payouts import (
    Destination,
    FakePayoutRail,
    ManualPayoutRail,
    PayoutRail,
    PayoutRequest,
    get_payout_rail,
)

ACCOUNT = "50100412345678"


def a_request(**over: object) -> PayoutRequest:
    base = {
        "payout_id": "pay_1",
        "amount_minor": 97_200,
        "currency": "INR",
        "destination": Destination(
            method="bank",
            name="Cafe Alpha",
            account=ACCOUNT,
            masked="••••5678",
            ifsc="HDFC0001234",
        ),
        "idempotency_key": "payout:alpha:1",
        "memo": "3 sales",
    }
    return PayoutRequest(**{**base, **over})  # type: ignore[arg-type]


RAILS = [ManualPayoutRail, FakePayoutRail]


class TestTheContract:
    """Every rail must satisfy all of this, whatever it does underneath."""

    @pytest.mark.parametrize("rail_cls", RAILS)
    def test_it_satisfies_the_protocol(self, rail_cls: type) -> None:
        assert isinstance(rail_cls(), PayoutRail)

    @pytest.mark.parametrize("rail_cls", RAILS)
    def test_it_names_itself(self, rail_cls: type) -> None:
        """The name goes onto every payout row, so it cannot be blank."""
        assert rail_cls().name

    @pytest.mark.parametrize("rail_cls", RAILS)
    async def test_it_returns_a_known_state(self, rail_cls: type) -> None:
        result = await rail_cls().send(a_request())
        assert result.state in {"pending", "paid", "failed"}

    @pytest.mark.parametrize("rail_cls", RAILS)
    async def test_it_explains_itself_to_the_owner(self, rail_cls: type) -> None:
        """`detail` is shown on screen, so it must be a real sentence."""
        result = await rail_cls().send(a_request())
        assert result.detail and len(result.detail) > 10


class TestTheManualRail:
    async def test_it_never_claims_the_money_arrived(self) -> None:
        """The whole point. A tick next to money still sitting in our account
        is the worst failure this code could have."""
        result = await ManualPayoutRail().send(a_request())
        assert result.state == "pending"
        assert result.reference is None

    async def test_it_admits_a_person_is_involved(self) -> None:
        assert ManualPayoutRail().automatic is False

    async def test_it_says_what_happens_next(self) -> None:
        result = await ManualPayoutRail().send(a_request())
        assert "bank reference" in result.detail.lower()


class TestTheFakeRail:
    async def test_it_completes(self) -> None:
        result = await FakePayoutRail().send(a_request())
        assert result.state == "paid"
        assert result.reference

    async def test_the_reference_is_deterministic(self) -> None:
        """Same input, same answer, after a restart. Never random."""
        a = await FakePayoutRail().send(a_request())
        b = await FakePayoutRail().send(a_request())
        assert a.reference == b.reference

    async def test_a_different_payout_gets_a_different_reference(self) -> None:
        a = await FakePayoutRail().send(a_request(idempotency_key="payout:alpha:1"))
        b = await FakePayoutRail().send(a_request(idempotency_key="payout:alpha:2"))
        assert a.reference != b.reference

    async def test_it_cannot_be_mistaken_for_the_real_thing(self) -> None:
        """The name is written onto every payout row. A demo accidentally
        running on this must be obvious from the data."""
        assert FakePayoutRail().name == "fake-payout"
        assert "manual" not in FakePayoutRail().name

    async def test_it_can_be_told_to_fail(self) -> None:
        rail = FakePayoutRail(fail_with="bank rejected the account")
        result = await rail.send(a_request())
        assert result.state == "failed"
        assert result.reference is None

    async def test_it_records_what_it_was_asked_to_send(self) -> None:
        rail = FakePayoutRail()
        await rail.send(a_request())
        assert len(rail.sent) == 1
        assert rail.sent[0].amount_minor == 97_200


class TestTheAccountNumberDoesNotLeak:
    """A bank account in a log file is fine right up until the logs move."""

    def test_repr_does_not_contain_it(self) -> None:
        d = Destination(
            method="bank",
            name="Cafe Alpha",
            account=ACCOUNT,
            masked="••••5678",
            ifsc="HDFC0001234",
        )
        assert ACCOUNT not in repr(d)
        assert "••••5678" in repr(d)

    def test_it_does_not_leak_through_the_request(self) -> None:
        """A traceback prints the whole request, so this is the realistic path
        by which an account number ends up somewhere it should not be."""
        assert ACCOUNT not in repr(a_request())

    async def test_the_manual_rail_does_not_log_it(self, caplog) -> None:
        import logging

        with caplog.at_level(logging.INFO):
            await ManualPayoutRail().send(a_request())
        assert ACCOUNT not in caplog.text


class TestChoosingARail:
    def test_the_default_is_the_manual_one(self, monkeypatch) -> None:
        """Never the fake. Falling back to a rail that reports success would
        mean silent non-payment."""
        from app.config import get_settings

        get_settings.cache_clear()
        monkeypatch.delenv("PAYOUT_RAIL", raising=False)
        try:
            assert get_payout_rail().name == "manual"
        finally:
            get_settings.cache_clear()

    def test_it_can_be_switched_to_the_fake(self, monkeypatch) -> None:
        from app.config import get_settings

        get_settings.cache_clear()
        monkeypatch.setenv("PAYOUT_RAIL", "fake")
        try:
            assert get_payout_rail().name == "fake-payout"
        finally:
            get_settings.cache_clear()
