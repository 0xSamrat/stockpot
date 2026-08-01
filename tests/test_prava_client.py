"""P6-01 — Prava client + fake.

Acceptance: the fake replays recorded fixtures, and a contract test asserts
both implementations agree.

The most valuable test here is
`test_poller_does_not_give_up_on_a_transient_failure`. On 30 Jul a real session
reported AUTH_NOT_SUPPORTED and VIC_TRANSACTION_ERROR and THEN succeeded. A
client that concludes from one read would report false payment failures — the
worst possible bug in a payments demo, and one I actually made by hand before
writing this.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest

from app.clients.prava.base import (
    Merchant,
    PaymentResult,
    PravaClient,
    Product,
    SessionStatus,
)
from app.clients.prava.client import (
    decimal_string_to_minor,
    minor_to_decimal_string,
    parse_payment_result,
)
from tests.fakes.prava import FIXTURES, FakePravaClient, load_success_fixture

MERCHANT = Merchant(name="Stockpot", url="https://prava.space", country_code_iso2="IN")
PRODUCTS = [Product(description="Paneer 15kg", unit_price=Decimal("1400.00"))]


# ==========================================================================
# Money conversion — the boundary where a wrong number reaches the stage
# ==========================================================================


@pytest.mark.parametrize(
    ("minor", "text"),
    [(140_000, "1400.00"), (112_000, "1120.00"), (1, "0.01"), (0, "0.00")],
)
def test_minor_units_to_prava_decimal_string(minor, text):
    assert minor_to_decimal_string(minor) == text


@pytest.mark.parametrize(
    ("text", "minor"), [("1400.00", 140_000), ("1120.00", 112_000), ("0.01", 1)]
)
def test_prava_decimal_string_to_minor_units(text, minor):
    assert decimal_string_to_minor(text) == minor


def test_money_round_trips_without_drift():
    for minor in (1, 99, 100, 140_000, 999_999):
        assert decimal_string_to_minor(minor_to_decimal_string(minor)) == minor


# ==========================================================================
# Parsing the REAL recorded response
# ==========================================================================


def test_the_recorded_success_fixture_still_parses():
    """If this breaks, the fixture was edited and settlement is built on sand."""
    result = parse_payment_result(load_success_fixture())
    assert result.succeeded
    assert result.status is SessionStatus.AWAITING_RESULT
    assert result.credential is not None
    assert result.credential.expiry_month == "12"
    assert result.credential.expiry_year == "2027"


def test_awaiting_result_counts_as_success_and_as_terminal():
    """'awaiting_result' reads like "still going" but means the credential is
    ready. Misreading it cost an hour on 30 Jul."""
    result = parse_payment_result(load_success_fixture())
    assert result.is_terminal
    assert result.succeeded


def test_the_successful_transaction_is_found_even_when_it_is_not_first():
    """The recorded session has a FAILED transaction alongside the successful
    one. Reading transactions[0] would pick the failure."""
    data = load_success_fixture()
    statuses = [t["status"] for t in data["transactions"]]
    assert "failed" in statuses, "fixture should still contain the failed attempt"
    assert parse_payment_result(data).succeeded


def test_a_failed_result_surfaces_the_error_code():
    raw = json.loads(
        (FIXTURES / "payment-result-ses_01KYSN57AW4XFX1805ACHW0R45.json").read_text()
    )
    result = parse_payment_result(raw)
    assert not result.succeeded
    assert result.error_code == "PASSKEY_REG_FAILED"
    assert result.status is SessionStatus.FAILED


def test_an_empty_body_does_not_explode():
    result = parse_payment_result({})
    assert not result.succeeded
    assert result.status is SessionStatus.PENDING


# ==========================================================================
# The fake
# ==========================================================================


async def test_fake_satisfies_the_client_protocol():
    assert isinstance(FakePravaClient(), PravaClient)


async def test_fake_session_and_payment_round_trip():
    client = FakePravaClient()
    session = await client.create_session(
        user_id="u1",
        user_email="a@b.c",
        amount_minor=140_000,
        currency="INR",
        description="test",
        merchant=MERCHANT,
        products=PRODUCTS,
    )
    assert session.session_id.startswith("ses_")
    assert "collect.prava.space" in session.iframe_url

    result = await client.get_payment_result(session.session_id)
    assert result.succeeded
    assert result.credential.token


async def test_fake_returns_the_same_shape_as_the_real_parser():
    """The contract test. Both sides build PaymentResult from the same parser,
    so a change to one cannot silently diverge from the other."""
    client = FakePravaClient()
    session = await client.create_session(
        user_id="u1",
        user_email="a@b.c",
        amount_minor=140_000,
        currency="INR",
        description="t",
        merchant=MERCHANT,
        products=PRODUCTS,
    )
    fake_result = await client.get_payment_result(session.session_id)
    real_result = parse_payment_result(load_success_fixture())

    assert isinstance(fake_result, PaymentResult)
    assert fake_result.status == real_result.status
    assert fake_result.succeeded == real_result.succeeded
    assert fake_result.credential.expiry_year == real_result.credential.expiry_year


async def test_poller_does_not_give_up_on_a_transient_failure():
    """THE important one.

    Two reads return VIC_TRANSACTION_ERROR, the third succeeds — exactly what
    the real sandbox did on 30 Jul. Anything that concludes from the first read
    reports a false payment failure.
    """
    client = FakePravaClient(transient_failures=2)
    session = await client.create_session(
        user_id="u1",
        user_email="a@b.c",
        amount_minor=140_000,
        currency="INR",
        description="t",
        merchant=MERCHANT,
        products=PRODUCTS,
    )

    first = await client.get_payment_result(session.session_id)
    assert not first.succeeded
    assert first.error_code == "VIC_TRANSACTION_ERROR"
    assert not first.is_terminal, "a transient failure must NOT look terminal"

    second = await client.get_payment_result(session.session_id)
    assert not second.succeeded

    third = await client.get_payment_result(session.session_id)
    assert third.succeeded, "the session resolves — the poller must wait for it"


async def test_a_genuinely_failed_session_is_terminal():
    client = FakePravaClient(succeed=False)
    session = await client.create_session(
        user_id="u1",
        user_email="a@b.c",
        amount_minor=140_000,
        currency="INR",
        description="t",
        merchant=MERCHANT,
        products=PRODUCTS,
    )
    result = await client.get_payment_result(session.session_id)
    assert result.is_terminal
    assert not result.succeeded
    assert result.error_code == "PASSKEY_REG_FAILED"


# ==========================================================================
# Mandate charging — including the cap refusal that IS the demo
# ==========================================================================


async def test_charging_within_the_cap_succeeds():
    client = FakePravaClient(cap_minor=140_000)
    charge = await client.charge_mandate(
        "mnd_1", amount_minor=112_000, currency="INR", reference="listing-1:delivery-1"
    )
    assert charge.status == "succeeded"
    assert charge.amount_minor == 112_000
    assert charge.credential is not None


async def test_over_cap_charge_is_refused_by_the_network_not_by_us():
    """Beat 3 of the demo. THRESHOLD_EXCEEDED is a normal result, not an
    exception — the refusal is something we show on screen."""
    client = FakePravaClient(cap_minor=140_000)
    charge = await client.charge_mandate(
        "mnd_1", amount_minor=160_000, currency="INR", reference="listing-1:overspend"
    )
    assert charge.status == "failed"
    assert charge.over_cap
    assert charge.error_code == "THRESHOLD_EXCEEDED"
    assert charge.credential is None


async def test_charging_exactly_the_cap_is_allowed():
    client = FakePravaClient(cap_minor=140_000)
    charge = await client.charge_mandate(
        "mnd_1", amount_minor=140_000, currency="INR", reference="listing-1:exact"
    )
    assert charge.status == "succeeded"


async def test_replaying_the_same_reference_returns_the_original_charge():
    """Prava's own idempotency. Ours in `charges.status` still matters, because
    theirs does not survive a failure."""
    client = FakePravaClient(cap_minor=140_000)
    first = await client.charge_mandate(
        "mnd_1", amount_minor=112_000, currency="INR", reference="same-key"
    )
    second = await client.charge_mandate(
        "mnd_1", amount_minor=112_000, currency="INR", reference="same-key"
    )
    assert second.deduplicated
    assert second.charge_id == first.charge_id
    assert len(client.charges) == 1


# ==========================================================================
# THE REGRESSION GUARD — this is the bug that cost hours on 30 Jul
# ==========================================================================


async def test_create_mandate_sends_a_mandate_setup_block():
    """If this ever fails, we are creating a one-off PURCHASE again.

    A checkout session's amount is consumed by the purchase, so a later charge
    fails with the amounts ADDED together — ask for Rs1,120 against a "Rs1,400
    mandate" and Visa complains about Rs2,520. The error never says "wrong
    endpoint", which is why it took so long to spot.
    """
    import httpx

    from app.clients.prava.client import HttpPravaClient

    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            201,
            json={
                "session_id": "ses_x",
                "order_id": "ord_x",
                "iframe_url": "https://sandbox.collect.prava.space?session=ses_x",
                "expires_at": "2026-08-06T19:41:42.157Z",
            },
        )

    client = HttpPravaClient(
        base_url="https://sandbox.api.prava.space", secret_key="sk_test_x"
    )
    client._client = httpx.AsyncClient(
        base_url="https://sandbox.api.prava.space",
        transport=httpx.MockTransport(handler),
    )

    await client.create_mandate(
        user_id="u1",
        user_email="a@b.c",
        cap_minor=140_000,
        currency="INR",
        description="standing authorisation",
        merchant=MERCHANT,
        products=PRODUCTS,
        max_charges=5,
    )
    await client.aclose()

    setup = captured["body"].get("mandate_setup")
    assert setup, "NO mandate_setup — this is a checkout, not a mandate"
    assert setup["intent"] == "mandate_setup"
    # Prava defaults max_charges to 1. Leaving it unset is what made their own
    # support believe recurring mandates were not live.
    assert setup["max_charges"] == 5
    assert captured["body"]["total_amount"] == "1400.00"


def test_mandate_balance_is_derived_from_remaining_not_spent():
    """The live API returns `remaining`, not `spent`. Reading a missing `spent`
    as zero would report a used-up mandate as untouched — and we would try to
    charge a mandate with nothing left."""
    from app.clients.prava.client import _parse_mandate

    m = _parse_mandate(
        {
            "id": "mdt_1",
            "state": "available",
            "status": "active",
            "approvedAmount": "1400.00",
            "remaining": "280.00",
            "currency": "INR",
        }
    )
    assert m.approved_amount_minor == 140_000
    assert m.spent_minor == 112_000
    assert m.remaining_minor == 28_000
    assert m.is_chargeable


def test_an_expired_mandate_is_not_chargeable_even_when_status_says_active():
    """`status` and `state` disagree. Only `state` decides."""
    from app.clients.prava.client import _parse_mandate

    m = _parse_mandate(
        {
            "id": "mdt_1",
            "state": "expired",
            "status": "active",
            "approvedAmount": "1400.00",
            "remaining": "1400.00",
            "currency": "INR",
        }
    )
    assert m.status == "active"
    assert not m.is_chargeable


def test_a_fully_spent_mandate_is_not_chargeable():
    from app.clients.prava.client import _parse_mandate

    m = _parse_mandate(
        {
            "id": "mdt_1",
            "state": "available",
            "status": "active",
            "approvedAmount": "1400.00",
            "remaining": "0.00",
            "currency": "INR",
        }
    )
    assert m.remaining_minor == 0
    assert not m.is_chargeable
