"""The Prava interface, and the types that cross it.

Every field here was seen in a REAL sandbox response, recorded under
`tests/fixtures/prava/`. Nothing is invented — CLAUDE.md rule 4, which matters
more than usual here because Prava's written docs have been wrong seven times.

VERIFIED against the live sandbox on 30 Jul:
    POST /v1/sessions                        -> 201
    GET  /v1/sessions/{id}/payment-result    -> 200, credentials issued
    GET  /v1/mandates                        -> 200

NOT YET VERIFIED — shapes taken from openapi.json, flagged in docs/05-RISKS.md:
    POST /v1/mandates/{id}/charge
    POST /v1/sessions/{id}/report-status
    POST /v1/deleteCard
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Protocol, runtime_checkable


class SessionStatus(StrEnum):
    """Observed values. `AWAITING_RESULT` means SUCCESS, not "still waiting" —
    the card credential exists and it is the merchant's turn to charge it.
    That naming cost us an hour on 30 Jul."""

    PENDING = "pending"
    AWAITING_RESULT = "awaiting_result"
    COMPLETED = "completed"
    FAILED = "failed"


TERMINAL_STATUSES = frozenset(
    {SessionStatus.COMPLETED, SessionStatus.AWAITING_RESULT, SessionStatus.FAILED}
)


class LineStatus(StrEnum):
    PENDING = "pending"
    CREDENTIALS_GENERATED = "credentials_generated"


@dataclass(frozen=True, slots=True)
class Merchant:
    name: str
    url: str
    country_code_iso2: str
    category_code: str = "5499"  # misc food stores


@dataclass(frozen=True, slots=True)
class Product:
    description: str
    unit_price: Decimal
    quantity: int = 1


@dataclass(frozen=True, slots=True)
class Session:
    session_id: str
    order_id: str
    iframe_url: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class CardCredential:
    """A single-use Visa network token, cryptographically capped at the amount
    that was authorised. This is what a merchant charges."""

    token: str
    dynamic_cvv: str
    expiry_month: str
    expiry_year: str


@dataclass(frozen=True, slots=True)
class PaymentResult:
    session_id: str
    order_id: str
    status: SessionStatus
    credential: CardCredential | None = None
    error_code: str | None = None
    error_message: str | None = None
    # Every attempt, newest first. A session accumulates failed attempts, and
    # reading transactions[0] blindly can pick a failed one — on 30 Jul the
    # SUCCESSFUL transaction was second in the array.
    attempts: tuple[dict, ...] = field(default_factory=tuple)

    @property
    def succeeded(self) -> bool:
        return self.credential is not None

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_STATUSES


@dataclass(frozen=True, slots=True)
class Mandate:
    mandate_id: str
    status: str
    approved_amount_minor: int
    spent_minor: int
    currency: str
    charge_count: int = 0
    # `status` can read "active" while `state` is "expired". Only `state`
    # decides whether it can actually be charged — check this one.
    state: str = "unknown"

    @property
    def remaining_minor(self) -> int:
        return max(0, self.approved_amount_minor - self.spent_minor)

    @property
    def is_chargeable(self) -> bool:
        return self.state == "available" and self.remaining_minor > 0


@dataclass(frozen=True, slots=True)
class MandateCharge:
    """Result of charging a mandate.

    `THRESHOLD_EXCEEDED` is the network refusing an over-cap charge. That
    refusal is Beat 3 of the demo — it is not our code checking.
    """

    charge_id: str | None
    status: str  # succeeded | failed
    amount_minor: int
    credential: CardCredential | None = None
    deduplicated: bool = False
    error_code: str | None = None
    error_message: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.status == "succeeded" and not self.error_code

    @property
    def over_cap(self) -> bool:
        return self.error_code == "THRESHOLD_EXCEEDED"

    @property
    def authorization_expired(self) -> bool:
        """Visa refused because the mandate's underlying authorization aged out.

        The mandate can still read `status: active` while this is true — the
        7-day mandate life and the authorization life are NOT the same clock.
        Seen ~2h after the passkey, 31 Jul. Plan the demo around it.
        """
        return self.error_code == "DECLINED" and "expired authorization" in (
            self.error_message or ""
        )


class PravaError(Exception):
    """Transport or API failure. Business refusals are NOT errors — an over-cap
    charge comes back as a normal result with `over_cap` set."""

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status: int | None = None,
    ):
        self.code = code
        self.status = status
        super().__init__(message)


@runtime_checkable
class PravaClient(Protocol):
    """Implemented by the real HTTP client and by the fake in tests/fakes/."""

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
    ) -> Session: ...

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
    ) -> Session: ...

    async def find_mandate_for_user(self, user_id: str) -> Mandate | None: ...

    async def get_payment_result(self, session_id: str) -> PaymentResult: ...

    async def report_status(self, session_id: str, *, approved: bool) -> None: ...

    async def list_mandates(self) -> list[Mandate]: ...

    async def charge_mandate(
        self, mandate_id: str, *, amount_minor: int, currency: str, reference: str
    ) -> MandateCharge: ...

    async def aclose(self) -> None: ...
