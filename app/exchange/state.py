"""P4-01 — the listing state machine.

Deterministic, pure, no I/O. Illegal transitions raise a typed error rather
than silently corrupting a listing.

    open ──▶ closed ──▶ settled
      │         │
      │         └──▶ cancelled     (rejected on inspection, or timed out)
      ├──▶ expired                 (auction closed with no bids)
      └──▶ cancelled

`settled`, `expired` and `cancelled` are terminal.

**On idempotency.** The scheduler's `ZRANGEBYSCORE` → close → `ZREM` is not
atomic, and P11-06 restarts the scheduler mid-auction on purpose. So closing
an already-closed listing WILL happen. That is not a bug and must not crash a
worker: catch `AlreadyInState` and carry on. `IllegalTransition` is different —
that means a real logic error and should be allowed to surface.
"""

from __future__ import annotations

from enum import StrEnum


class ListingStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"
    SETTLED = "settled"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


TERMINAL: frozenset[ListingStatus] = frozenset(
    {ListingStatus.SETTLED, ListingStatus.EXPIRED, ListingStatus.CANCELLED}
)

ALLOWED: dict[ListingStatus, frozenset[ListingStatus]] = {
    ListingStatus.OPEN: frozenset(
        {ListingStatus.CLOSED, ListingStatus.EXPIRED, ListingStatus.CANCELLED}
    ),
    ListingStatus.CLOSED: frozenset({ListingStatus.SETTLED, ListingStatus.CANCELLED}),
    ListingStatus.SETTLED: frozenset(),
    ListingStatus.EXPIRED: frozenset(),
    ListingStatus.CANCELLED: frozenset(),
}


class TransitionError(Exception):
    """Base class so callers can catch every state error in one clause."""


class AlreadyInState(TransitionError):
    """The listing is already where you are trying to put it.

    Expected during normal operation — a scheduler retry, a redelivered
    message. Swallow it.
    """

    def __init__(self, status: ListingStatus) -> None:
        self.status = status
        super().__init__(f"listing is already {status}")


class IllegalTransition(TransitionError):
    """A transition the state machine does not permit. A real bug."""

    def __init__(self, current: ListingStatus, target: ListingStatus) -> None:
        self.current = current
        self.target = target
        allowed = sorted(ALLOWED[current]) or ["(terminal)"]
        super().__init__(
            f"cannot move a listing from {current} to {target}; "
            f"allowed from {current}: {', '.join(allowed)}"
        )


def is_terminal(status: ListingStatus) -> bool:
    return status in TERMINAL


def can_transition(current: ListingStatus, target: ListingStatus) -> bool:
    return target in ALLOWED[current]


def assert_transition(current: ListingStatus, target: ListingStatus) -> None:
    """Raise unless `current -> target` is legal.

    Raises `AlreadyInState` when they are equal, so callers can distinguish a
    harmless retry from a genuine logic error.
    """
    if current == target:
        raise AlreadyInState(current)
    if not can_transition(current, target):
        raise IllegalTransition(current, target)


def transition(current: ListingStatus, target: ListingStatus) -> ListingStatus:
    assert_transition(current, target)
    return target
