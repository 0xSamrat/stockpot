"""The interface for sending a seller their money.

Same shape as every other outside dependency in this codebase: a typed
protocol, a real implementation, and a fake for tests — see
`app/clients/__init__.py`.

⚠️ WHY THIS INTERFACE EXISTS AT ALL, given there is only one real rail.

Because the real rail is a person, and that will not always be true. Prava has
no outbound endpoint — proved on 2 Aug, see R1 in `docs/05-RISKS.md` and
`scripts/probe-prava-payouts.py`. A payments vendor that CAN push money to a
bank account is the obvious v2, and when one arrives it should be a new class
here and a config change, not surgery on the settlement service.

⚠️ A RAIL NEVER DECIDES WHAT TO PAY. It is handed an amount and a destination
and reports what happened. Choosing who is owed what is
`app/settlement/payouts.py`, and it stays there so the money arithmetic lives
in one place.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable

# `pending` means a human still has to act. There is deliberately no
# `processing` — nothing is in flight anywhere, and a state implying a machine
# is working on it would misrepresent the manual rail.
PayoutState = Literal["pending", "paid", "failed"]


class PayoutRailError(RuntimeError):
    """The rail could not be reached or refused the request outright.

    Distinct from a payout that was accepted and then failed: this means we do
    not know that anything happened, so the caller must leave the payout
    `pending` and let a retry resume it rather than record a failure.
    """


@dataclass(frozen=True, slots=True)
class Destination:
    """Where the money is going, ready to be acted on.

    ⚠️ `account` IS DECRYPTED and must never be logged, echoed into an API
    response, or written anywhere but the rail that needs it. Everything a
    screen shows comes from `masked`.
    """

    method: Literal["bank", "upi"]
    name: str
    account: str
    masked: str
    ifsc: str | None = None

    def __repr__(self) -> str:
        # Defensive: a stray repr in a log or a traceback must not leak the
        # account number. Dataclasses print every field by default.
        return (
            f"Destination(method={self.method!r}, name={self.name!r}, "
            f"masked={self.masked!r}, ifsc={self.ifsc!r})"
        )


@dataclass(frozen=True, slots=True)
class PayoutRequest:
    payout_id: str
    amount_minor: int
    currency: str
    destination: Destination
    # Stable across retries, so a rail that supports idempotency can use it.
    idempotency_key: str
    memo: str


@dataclass(frozen=True, slots=True)
class PayoutResult:
    """What the rail did.

    `state` is what gets written to `payouts.status`. `reference` is the bank's
    transaction id where there is one — the thing a seller can check against
    their statement. `detail` is written for the owner to read, not for a log.
    """

    state: PayoutState
    reference: str | None
    detail: str


@runtime_checkable
class PayoutRail(Protocol):
    """Anything that can move money to a seller."""

    #: Recorded on every payout row, so history stays honest after the
    #: configured rail changes.
    name: str

    #: False when a person has to finish the job. Screens use this to say so
    #: plainly rather than showing a spinner that will never resolve.
    automatic: bool

    async def send(self, request: PayoutRequest) -> PayoutResult:
        """Move the money, or record that a human must.

        Raises `PayoutRailError` only when the outcome is genuinely unknown.
        A refusal the rail is sure about comes back as `state="failed"`.
        """
        ...
