"""P3-01/P3-02 — turn dishes sold into ingredients used.

The POS knows "3 Paneer Butter Masala". The brain needs "450g of paneer".
This module is that translation, and nothing else.

Everything here is pure and Decimal. No database, no clock, no I/O beyond
loading the seed file once. That makes the arithmetic testable on its own,
which matters because a wrong number here silently poisons every signal,
every listing and every price downstream.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from app.clients.inventory import Order

SEED_PATH = Path(__file__).resolve().parents[2] / "seeds" / "recipes.json"

# (item_sku, day) -> qty used
UsageMap = dict[tuple[str, date], Decimal]


@dataclass(frozen=True, slots=True)
class RecipeBook:
    """dish_sku -> {item_sku: qty_per_dish}, plus item metadata."""

    dishes: dict[str, dict[str, Decimal]]
    dish_names: dict[str, str]
    units: dict[str, str]
    shelf_life_days: dict[str, int]

    def ingredients_for(self, dish_sku: str) -> dict[str, Decimal]:
        return self.dishes.get(dish_sku, {})

    @property
    def item_skus(self) -> list[str]:
        return sorted(self.units)


def load_recipe_book(path: Path | None = None) -> RecipeBook:
    raw = json.loads((path or SEED_PATH).read_text())
    return RecipeBook(
        dishes={
            sku: {i: Decimal(q) for i, q in body["ingredients"].items()}
            for sku, body in raw["dishes"].items()
        },
        dish_names={sku: body["name"] for sku, body in raw["dishes"].items()},
        units=dict(raw["units"]),
        shelf_life_days={k: int(v) for k, v in raw["shelf_life_days"].items()},
    )


@lru_cache
def default_recipe_book() -> RecipeBook:
    return load_recipe_book()


def expand_order(order: Order, book: RecipeBook) -> UsageMap:
    """One order -> ingredient usage on the day it happened.

    An unknown dish contributes nothing rather than raising. A POS will always
    contain something we have no recipe for (a drink, a special), and one
    unmapped item must not stop the whole rollup.
    """
    day = order.occurred_at.date()
    usage: UsageMap = defaultdict(Decimal)
    for line in order.lines:
        for item_sku, per_dish in book.ingredients_for(line.dish_sku).items():
            usage[(item_sku, day)] += per_dish * line.qty
    return dict(usage)


def expand_orders(orders: list[Order], book: RecipeBook) -> UsageMap:
    """Many orders -> total ingredient usage per item per day.

    This is a full recomputation from source, which is what makes P3-02
    idempotent: running it twice produces the same totals rather than doubling
    them. Never write this as an increment.
    """
    totals: UsageMap = defaultdict(Decimal)
    for order in orders:
        for key, qty in expand_order(order, book).items():
            totals[key] += qty
    return dict(totals)


def average_daily_usage(
    usage: UsageMap,
    item_sku: str,
    *,
    window_days: int,
    today: date,
) -> Decimal:
    """Mean daily usage over the trailing window, ending yesterday.

    Days with no sales count as zero — they are real days on which nothing was
    used, and dropping them would overstate demand and make everything look
    short. Today is excluded because it is still in progress.
    """
    if window_days <= 0:
        return Decimal(0)

    total = Decimal(0)
    for (sku, day), qty in usage.items():
        if sku != item_sku:
            continue
        age = (today - day).days
        if 1 <= age <= window_days:
            total += qty
    return (total / Decimal(window_days)).quantize(Decimal("0.001"))
