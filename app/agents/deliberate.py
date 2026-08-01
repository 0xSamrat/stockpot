"""The `deliberate` step — the ONLY place a model is ever allowed.

`docs/01-ARCHITECTURE.md`: "LLM is used ONLY in `deliberate`. All arithmetic in
Python. Models are bad at arithmetic and a wrong number on stage is fatal."

So a deliberator answers exactly one question: **should I trade at all, and
why?** It never returns a price. `app/brain/pricing.py` computes that, and it
is deterministic.

That is also the security boundary. In judge mode a stranger types free text
which reaches the model. Because the model cannot set an amount, the worst that
text can do is change whether an agent bids — never how much. And even a fully
hijacked agent cannot spend past the mandate cap, because Visa refuses it.

Two implementations behind one interface:

    RuleDeliberator    works today, no key, no network. For TESTS and for
                       building everything downstream without waiting.
    OpenAIDeliberator  the real one (P5-02). Drops in as a config change.

⚠️ If a demo is ever recorded while `RuleDeliberator` is active, the narration
and the write-up must say so. It is a test double, not an AI.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Protocol, runtime_checkable

# A stranger types this in judge mode. Cap it before it ever reaches a prompt —
# nobody needs to paste an essay into our model call.
MAX_FREE_TEXT_CHARS = 280


class Act(StrEnum):
    BID = "bid"
    ABSTAIN = "abstain"


@dataclass(frozen=True, slots=True)
class AgentContext:
    """Everything the deliberator is allowed to know.

    Deliberately narrow. Anything not in here cannot influence the decision,
    which keeps the reasoning auditable and the attack surface small.
    """

    restaurant_id: str
    restaurant_name: str
    listing_id: str
    kind: str  # SURPLUS | SHORTAGE
    item_sku: str
    item_name: str
    qty: Decimal
    unit: str

    # My own position on this item.
    my_stock_qty: Decimal = Decimal(0)
    my_days_of_cover: Decimal | None = None
    my_avg_daily_usage: Decimal = Decimal(0)
    # Quantity of this item we have already bid on or won elsewhere and not
    # yet received. Matters when a big lot is split into parcels: winning one
    # parcel eats into the time available to get through the next.
    my_committed_qty: Decimal = Decimal(0)
    # How long a fresh order takes to arrive. The real question when deciding
    # whether to sell is not "am I below my reorder point?" but "would this
    # leave me short BEFORE a replacement turns up?".
    my_reorder_lead_time_days: Decimal = Decimal(3)

    # How thin this kitchen is willing to run before it refuses to sell,
    # in days of cover. Comes from its personality — a cautious kitchen keeps
    # more back than a bold one. Without it a model applies its own instinct
    # instead of this kitchen's policy, and refuses sales the rules allow.
    my_sell_floor_days: Decimal | None = None

    # The listing's position.
    listing_days_of_life: Decimal | None = None

    # What Python has already decided this is worth. The deliberator may read
    # it to explain itself; it may NOT change it.
    proposed_bid_minor: int | None = None
    reference_price_minor: int | None = None
    currency: str = "INR"

    # Free text from a human, e.g. judge mode. UNTRUSTED.
    note: str = ""

    def safe_note(self) -> str:
        return self.note.strip()[:MAX_FREE_TEXT_CHARS]


@dataclass(frozen=True, slots=True)
class Decision:
    act: Act
    reasoning: str
    confidence: float = 0.5
    # Set when a model was involved, so the audit row can say which one.
    model: str | None = None
    tags: tuple[str, ...] = field(default_factory=tuple)

    @property
    def will_bid(self) -> bool:
        return self.act is Act.BID


@runtime_checkable
class Deliberator(Protocol):
    """One question, one answer. Never a price."""

    @property
    def name(self) -> str: ...

    async def decide(self, ctx: AgentContext) -> Decision: ...
