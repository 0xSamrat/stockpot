"""Prava payments client.

Built against RECORDED sandbox responses in `tests/fixtures/prava/`, never
against Prava's written docs — those have been wrong seven times, including
the base URL, the health endpoint, and whether mandate endpoints exist at all.
See the banner at the top of `docs/05-RISKS.md`.
"""

from app.clients.prava.base import (
    TERMINAL_STATUSES,
    CardCredential,
    LineStatus,
    Mandate,
    MandateCharge,
    Merchant,
    PaymentResult,
    PravaClient,
    PravaError,
    Product,
    Session,
    SessionStatus,
)
from app.clients.prava.client import (
    HttpPravaClient,
    decimal_string_to_minor,
    minor_to_decimal_string,
    parse_payment_result,
)

__all__ = [
    "TERMINAL_STATUSES",
    "CardCredential",
    "HttpPravaClient",
    "LineStatus",
    "Mandate",
    "MandateCharge",
    "Merchant",
    "PaymentResult",
    "PravaClient",
    "PravaError",
    "Product",
    "Session",
    "SessionStatus",
    "decimal_string_to_minor",
    "minor_to_decimal_string",
    "parse_payment_result",
]
