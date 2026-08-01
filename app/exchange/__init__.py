"""The deterministic exchange.

CLAUDE.md TIER 1 rule 2: NEVER put an LLM call in this package. Agents decide;
the exchange clears. If a model call looks like it belongs in the matching
engine, stop and ask.

Everything here is pure: no clock, no database, no randomness, no network.
That is what lets us say "the matching engine is deterministic Python with no
model in the path" and then offer to show the code.
"""

from app.exchange.bidding import (
    REASONS,
    BidView,
    ListingKind,
    ListingView,
    Rejection,
    Validation,
    validate_bid,
)
from app.exchange.clearing import (
    Clearing,
    clear,
    rank_bids,
    settlement_amount_minor,
    sort_key,
)
from app.exchange.state import (
    ALLOWED,
    TERMINAL,
    AlreadyInState,
    IllegalTransition,
    ListingStatus,
    TransitionError,
    assert_transition,
    can_transition,
    is_terminal,
    transition,
)

__all__ = [
    "ALLOWED",
    "REASONS",
    "TERMINAL",
    "AlreadyInState",
    "BidView",
    "Clearing",
    "IllegalTransition",
    "ListingKind",
    "ListingStatus",
    "ListingView",
    "Rejection",
    "TransitionError",
    "Validation",
    "assert_transition",
    "can_transition",
    "clear",
    "is_terminal",
    "rank_bids",
    "settlement_amount_minor",
    "sort_key",
    "transition",
    "validate_bid",
]
