"""A payout rail that completes instantly. Tests only.

⚠️ IT NAMES ITSELF `fake-payout`, NEVER `manual`. Same rule as the Linq fake:
the name is written onto every payout row, so a demo accidentally running on
this must be obvious from the data rather than something you find out when a
seller asks where their money is.

Deterministic — the reference is derived from the payout id, never random — so
a test can assert on it and the same input always gives the same answer after
a restart.
"""

from __future__ import annotations

import hashlib

from app.clients.payouts.base import PayoutRequest, PayoutResult


class FakePayoutRail:
    """Pretends the money arrived. Records every call for assertions."""

    name = "fake-payout"
    automatic = True

    def __init__(self, *, fail_with: str | None = None) -> None:
        #: Set to make every send come back failed, for testing that path.
        self.fail_with = fail_with
        self.sent: list[PayoutRequest] = []

    async def send(self, request: PayoutRequest) -> PayoutResult:
        self.sent.append(request)

        if self.fail_with:
            return PayoutResult(state="failed", reference=None, detail=self.fail_with)

        digest = hashlib.sha256(request.idempotency_key.encode()).hexdigest()
        return PayoutResult(
            state="paid",
            reference=f"FAKE{digest[:12].upper()}",
            detail="Sent (fake rail — no real money moved).",
        )
