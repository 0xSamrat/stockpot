"""Sending sellers their money.

Which rail runs is `PAYOUT_RAIL` in config, the same way every other outside
dependency is chosen. `manual` is the default and the only one that belongs
anywhere near real money.
"""

from __future__ import annotations

from app.clients.payouts.base import (
    Destination,
    PayoutRail,
    PayoutRailError,
    PayoutRequest,
    PayoutResult,
    PayoutState,
)
from app.clients.payouts.fake import FakePayoutRail
from app.clients.payouts.manual import ManualPayoutRail
from app.config import get_settings

__all__ = [
    "Destination",
    "FakePayoutRail",
    "ManualPayoutRail",
    "PayoutRail",
    "PayoutRailError",
    "PayoutRequest",
    "PayoutResult",
    "PayoutState",
    "get_payout_rail",
]


def get_payout_rail() -> PayoutRail:
    """The rail this deployment is configured to use.

    Not cached. A rail holds no connection and no state worth reusing, and a
    cached one would make `PAYOUT_RAIL` un-overridable in a test.
    """
    if get_settings().payout_rail == "fake":
        return FakePayoutRail()
    return ManualPayoutRail()
