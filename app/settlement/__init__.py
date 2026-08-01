"""Settlement — mandates, idempotent charging, partial accept, the ledger.

CLAUDE.md rule 5: "Every money-moving call is idempotent. Charges are keyed on
(listing_id, delivery_confirmation_id). A retry must never double-charge.
IMPORTANT: this is the one thing judges will probe."
"""

from app.settlement.service import (
    MANDATE_VALID_DAYS,
    PLATFORM_MERCHANT,
    ChargeOutcome,
    SettlementError,
    bind_mandate,
    cancel_authorisation,
    charge_for_delivery,
    idempotency_reference,
    open_authorisation,
    open_standing_authorisation,
)

__all__ = [
    "MANDATE_VALID_DAYS",
    "PLATFORM_MERCHANT",
    "ChargeOutcome",
    "SettlementError",
    "bind_mandate",
    "cancel_authorisation",
    "charge_for_delivery",
    "idempotency_reference",
    "open_authorisation",
    "open_standing_authorisation",
]
