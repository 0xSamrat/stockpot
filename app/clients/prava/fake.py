"""A fake Prava that replays the recorded fixtures.

Lives in `app/` rather than `tests/` because the DEMO uses it: when Prava is
not configured, or no mandate is bound to a listing, the fulfilment path falls
back to this so a trade can still complete. Application code must never import
from the test tree. `tests/fakes/prava.py` re-exports it, so CLAUDE.md's "a
fake implementation in tests/fakes/" still holds.

⚠️ Whenever this runs instead of the real client, the API response SAYS SO.
A demo that quietly fakes a payment while narrating a real one is the single
worst thing this project could do.

Why it matters: the demo must survive Prava's sandbox being slow, down, or
throwing 500s — all of which happened on 30 Jul. Every settlement test and the
seeded demo path run against this, so nothing in Phase 6 waits on a vendor.

It shares `parse_payment_result` with the real client, so both agree on the
response shape by construction rather than by hope. The contract test in
`tests/test_prava_client.py` checks that.
"""

from __future__ import annotations

import json
import pathlib
from datetime import UTC, datetime, timedelta

from app.clients.prava.base import (
    CardCredential,
    Mandate,
    MandateCharge,
    Merchant,
    PaymentResult,
    PravaError,
    Product,
    Session,
    SessionStatus,
)
from app.clients.prava.client import minor_to_decimal_string, parse_payment_result

FIXTURES = pathlib.Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "prava"


def load_success_fixture() -> dict:
    """The real recorded success, with a usable token swapped in for the
    redacted placeholder."""
    doc = json.loads((FIXTURES / "payment-result-SUCCESS.json").read_text())
    data = doc["response_200"]
    for txn in data.get("transactions", []):
        for line in txn.get("line_items") or []:
            if isinstance(line.get("token"), str) and line["token"].startswith("<"):
                line["token"] = "4323120000006458"
                line["dynamic_cvv"] = "123"
    return data


class FakePravaClient:
    """Deterministic stand-in. Same interface as `HttpPravaClient`."""

    def __init__(
        self,
        *,
        succeed: bool = True,
        cap_minor: int | None = None,
        transient_failures: int = 0,
    ) -> None:
        self.succeed = succeed
        # When set, a charge above this returns THRESHOLD_EXCEEDED — the
        # network refusing an over-cap charge. Beat 3 of the demo.
        self.cap_minor = cap_minor
        # Number of reads that return a mid-flight failure before succeeding,
        # so tests can prove the poller does not give up early.
        self.transient_failures = transient_failures

        self.sessions: dict[str, dict] = {}
        self.mandates: dict[str, Mandate] = {}
        self.charges: dict[str, MandateCharge] = {}
        self.reported: dict[str, bool] = {}
        self._reads: dict[str, int] = {}
        self._n = 0

    async def aclose(self) -> None:  # pragma: no cover - nothing to close
        return None

    async def create_session(
        self,
        *,
        user_id: str,
        user_email: str,
        amount_minor: int,
        currency: str,
        description: str,
        merchant: Merchant,
        products: list[Product],
        effective_until_minutes: int = 15,
    ) -> Session:
        self._n += 1
        sid = f"ses_fake{self._n:020d}"
        self.sessions[sid] = {
            "amount_minor": amount_minor,
            "currency": currency,
            "user_id": user_id,
        }
        return Session(
            session_id=sid,
            order_id=f"ord_fake{self._n:020d}",
            iframe_url=f"https://sandbox.collect.prava.space?session={sid}",
            expires_at=datetime.now(UTC) + timedelta(minutes=effective_until_minutes),
        )

    async def create_mandate(
        self,
        *,
        user_id: str,
        user_email: str,
        cap_minor: int,
        currency: str,
        description: str,
        merchant: Merchant,
        products: list[Product],
        max_charges: int = 5,
        recurring_frequency: str = "one_time",
        merchant_scope: str = "any",
        valid_until: datetime | None = None,
    ) -> Session:
        """A standing authorisation, not a purchase. The real client sends a
        `mandate_setup` block; the fake just records that one was asked for."""
        self._n += 1
        sid = f"ses_fakemandate{self._n:015d}"
        self.mandates[user_id] = Mandate(
            mandate_id=f"mdt_fake{self._n:020d}",
            status="active",
            state="available",
            approved_amount_minor=cap_minor,
            spent_minor=0,
            currency=currency,
        )
        self.cap_minor = cap_minor
        self.sessions[sid] = {
            "amount_minor": cap_minor,
            "currency": currency,
            "user_id": user_id,
            "mandate_setup": True,
        }
        return Session(
            session_id=sid,
            order_id=f"ord_fakemandate{self._n:015d}",
            iframe_url=f"https://sandbox.collect.prava.space?session={sid}",
            expires_at=valid_until or (datetime.now(UTC) + timedelta(days=7)),
        )

    async def find_mandate_for_user(self, user_id: str) -> Mandate | None:
        return self.mandates.get(user_id)

    async def get_payment_result(self, session_id: str) -> PaymentResult:
        if session_id not in self.sessions:
            raise PravaError(f"unknown session {session_id}", status=404)

        seen = self._reads.get(session_id, 0)
        self._reads[session_id] = seen + 1

        # Reproduce the real behaviour: transient failures that then resolve.
        if seen < self.transient_failures:
            return PaymentResult(
                session_id=session_id,
                order_id=f"ord_{session_id}",
                status=SessionStatus.PENDING,
                error_code="VIC_TRANSACTION_ERROR",
                error_message="Request failed with status code 500",
            )

        if not self.succeed:
            return PaymentResult(
                session_id=session_id,
                order_id=f"ord_{session_id}",
                status=SessionStatus.FAILED,
                error_code="PASSKEY_REG_FAILED",
                error_message="Request failed with status code 400",
            )

        data = load_success_fixture()
        data["session_id"] = session_id
        data["order_id"] = f"ord_{session_id}"
        return parse_payment_result(data)

    async def report_status(self, session_id: str, *, approved: bool) -> None:
        if session_id not in self.sessions:
            raise PravaError(f"unknown session {session_id}", status=404)
        self.reported[session_id] = approved

    async def list_mandates(self) -> list[Mandate]:
        return [
            Mandate(
                mandate_id="mnd_fake0001",
                status="active",
                approved_amount_minor=self.cap_minor or 140_000,
                spent_minor=0,
                currency="INR",
            )
        ]

    async def charge_mandate(
        self, mandate_id: str, *, amount_minor: int, currency: str, reference: str
    ) -> MandateCharge:
        # Idempotency: same reference returns the original charge.
        if reference in self.charges:
            prior = self.charges[reference]
            return MandateCharge(
                charge_id=prior.charge_id,
                status=prior.status,
                amount_minor=prior.amount_minor,
                credential=prior.credential,
                deduplicated=True,
            )

        if self.cap_minor is not None and amount_minor > self.cap_minor:
            # The network refusing. Deliberately NOT an exception — it is a
            # normal, expected outcome that the demo shows on screen.
            return MandateCharge(
                charge_id=None,
                status="failed",
                amount_minor=amount_minor,
                error_code="THRESHOLD_EXCEEDED",
                error_message=(
                    f"amount {minor_to_decimal_string(amount_minor)} exceeds the "
                    f"authorised cap {minor_to_decimal_string(self.cap_minor)}"
                ),
            )

        self._n += 1
        charge = MandateCharge(
            charge_id=f"chg_fake{self._n:020d}",
            status="succeeded",
            amount_minor=amount_minor,
            credential=CardCredential(
                token="4323120000006458",
                dynamic_cvv="123",
                expiry_month="12",
                expiry_year="2027",
            ),
        )
        self.charges[reference] = charge
        return charge
