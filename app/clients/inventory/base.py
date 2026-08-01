"""The `InventorySource` interface — the thing that makes the pitch honest.

One interface. Square live, MarketMan written against their published schema,
everything else named and not claimed. Say exactly that in the submission;
claiming integrations you don't have is how you lose credibility in Q&A.

Types here are plain dataclasses, not ORM models, so an adapter can be written
and tested without a database.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class Item:
    """An ingredient as the POS knows it."""

    sku: str
    name: str
    unit: str  # kg, l, unit
    shelf_life_days: int | None = None


@dataclass(frozen=True, slots=True)
class StockLevel:
    """One lot of stock. A single sku can have several lots with different
    expiry dates — `days_of_life` resolves across them by taking the earliest,
    because that is the one that spoils first."""

    sku: str
    qty: Decimal
    unit: str
    expires_on: date | None = None


@dataclass(frozen=True, slots=True)
class OrderLine:
    dish_sku: str
    qty: Decimal


@dataclass(frozen=True, slots=True)
class Order:
    """A completed sale. Ingredient usage is derived from these via recipes —
    the POS knows dishes, not grams of paneer."""

    provider_order_id: str
    occurred_at: datetime
    lines: list[OrderLine] = field(default_factory=list)
    raw: dict = field(default_factory=dict)


@runtime_checkable
class InventorySource(Protocol):
    """Every POS integration implements exactly this.

    Implementations:
      - SquareInventorySource      fully working          (P2-02)
      - MarketManInventorySource   built against their published schema,
                                   key pending            (cut list #3)
      - FakeInventorySource        drives tests and the seeded demo
    """

    @property
    def provider(self) -> str: ...

    async def list_items(self, account_id: str) -> list[Item]: ...

    async def get_stock(self, account_id: str) -> list[StockLevel]: ...

    async def get_orders(self, account_id: str, since: datetime) -> list[Order]: ...
