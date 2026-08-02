"""The real rail: a person makes the bank transfer.

⚠️ THIS IS NOT A STUB, AND IT IS NOT A PLACEHOLDER.

It is the honest implementation of the only option available. Prava cannot
push money to a third party — every outbound route 404s exactly like a
nonsense control path (R1, probed 2 Aug). No other payments vendor is wired
into this project. So the money genuinely moves when a human sends it, and the
job of this class is to say so clearly and record it faithfully.

What it does NOT do is pretend. It never returns `paid`. A rail that reported
success while nothing had happened would put a green tick next to money that
is still sitting in our account, which is the worst failure this code could
have.

The seller sees "we are sending this", then later the actual bank reference
typed in by whoever sent it. A reference can be checked against a bank
statement. A tick cannot.
"""

from __future__ import annotations

import structlog

from app.clients.payouts.base import PayoutRequest, PayoutResult

log = structlog.get_logger("app.clients.payouts.manual")


class ManualPayoutRail:
    """Records the intent to pay. A person does the rest."""

    name = "manual"
    automatic = False

    async def send(self, request: PayoutRequest) -> PayoutResult:
        # Amount and destination are logged in masked form only. The account
        # number is on `request.destination.account` and stays there.
        log.info(
            "payout.awaiting_human",
            payout_id=request.payout_id,
            amount_minor=request.amount_minor,
            currency=request.currency,
            method=request.destination.method,
            destination=request.destination.masked,
        )
        return PayoutResult(
            state="pending",
            reference=None,
            detail=(
                "Queued for transfer. Someone at Stockpot sends this to your "
                "account and records the bank reference here, usually within "
                "one working day."
            ),
        )
