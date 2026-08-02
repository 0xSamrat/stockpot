"""Settlement — mandates, idempotent charging, partial accept, the ledger.

CLAUDE.md rule 5: "Every money-moving call is idempotent. Charges are keyed on
(listing_id, delivery_confirmation_id). A retry must never double-charge.
IMPORTANT: this is the one thing judges will probe."
"""

from app.settlement.fees import Split, split_charge
from app.settlement.payouts import (
    Balance,
    Due,
    NoPayoutAccount,
    PayoutError,
    PayoutOutcome,
    balance,
    get_payout_account,
    list_payouts,
    mark_failed,
    mark_paid,
    payouts_awaiting_transfer,
    request_payout,
    set_payout_account,
    statement,
)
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
    "Balance",
    "ChargeOutcome",
    "Due",
    "NoPayoutAccount",
    "PayoutError",
    "PayoutOutcome",
    "SettlementError",
    "Split",
    "balance",
    "bind_mandate",
    "cancel_authorisation",
    "charge_for_delivery",
    "get_payout_account",
    "idempotency_reference",
    "list_payouts",
    "mark_failed",
    "mark_paid",
    "open_authorisation",
    "open_standing_authorisation",
    "payouts_awaiting_transfer",
    "request_payout",
    "set_payout_account",
    "split_charge",
    "statement",
]
