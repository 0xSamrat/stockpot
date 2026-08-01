"""Delivery verification — the proof that food physically moved.

No code, no charge. This package is what makes "money only moves when food
moves" true rather than a slogan.
"""

from app.delivery.codes import (
    ALPHABET,
    CODE_LENGTH,
    MAX_ATTEMPTS,
    DeliveryCodeNotConfigured,
    generate_code,
    hash_code,
    normalise,
    verify_code,
)
from app.delivery.service import (
    REASONS,
    WINDOW_HOURS,
    DeliveryError,
    Outcome,
    Verification,
    VerifyResult,
    issue_code,
    mark_enroute,
    record_inspection,
    unlock_delivery_code,
    verify_delivery_code,
)

__all__ = [
    "ALPHABET",
    "CODE_LENGTH",
    "MAX_ATTEMPTS",
    "REASONS",
    "WINDOW_HOURS",
    "DeliveryCodeNotConfigured",
    "DeliveryError",
    "Outcome",
    "Verification",
    "VerifyResult",
    "generate_code",
    "hash_code",
    "issue_code",
    "mark_enroute",
    "normalise",
    "record_inspection",
    "unlock_delivery_code",
    "verify_code",
    "verify_delivery_code",
]
