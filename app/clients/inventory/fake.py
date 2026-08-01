"""P2-01 — a deterministic `InventorySource` with no network.

Lives in `app/`, not `tests/`, because the app itself uses it: with no Square
token configured the sync falls back to this, and the fallback is announced
rather than silent. Same reasoning as `app/clients/prava/fake.py`.

DETERMINISM IS THE POINT. Same account id and same `since` produce the same
orders every time, so a test can assert exact numbers and a demo re-run looks
identical. Nothing here uses `random` without a seed derived from the inputs.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import cache

from app.clients.inventory.base import Item, Order, OrderLine, StockLevel


@cache
def _book():
    """The ten dishes and fifteen ingredients from seeds/recipes.json.

    Derived from the recipe book rather than a second hardcoded list, so a dish
    can never exist here with no recipe to turn it into ingredients.

    Imported lazily on purpose: `app.brain.recipes` imports this package, so a
    module-level import is a cycle. A client adapter reaching into the brain is
    backwards layering anyway — this is the fake, and only the fake.
    """
    from app.brain.recipes import default_recipe_book

    return default_recipe_book()


def _rng(*parts: str) -> int:
    """A stable pseudo-random integer from the inputs. Not `random` — this must
    survive a process restart and give the same answer."""
    h = hashlib.sha256("|".join(parts).encode()).digest()
    return int.from_bytes(h[:8], "big")


class FakeInventorySource:
    """Implements `InventorySource` with no network at all.

    `provider` says "fake" so anything that logs or stores it makes the source
    of the data obvious downstream. Nothing should ever have to guess whether a
    number came from a real POS.
    """

    def __init__(self, *, dishes_per_day: int = 40) -> None:
        self._dishes_per_day = dishes_per_day

    @property
    def provider(self) -> str:
        return "fake"

    async def list_items(self, account_id: str) -> list[Item]:
        """The ingredients this kitchen stocks — NOT the menu.

        Worth being precise about: a real POS catalog holds DISHES. The
        ingredients behind them come from the recipe book. See
        `SquareInventorySource.list_items`, which has to do that translation
        for real.
        """
        return [
            Item(
                sku=sku,
                name=sku.replace("_", " ").title(),
                unit=_book().units.get(sku, "kg"),
                shelf_life_days=_book().shelf_life_days.get(sku),
            )
            for sku in sorted(_book().units)
        ]

    async def get_stock(self, account_id: str) -> list[StockLevel]:
        """What is in the walk-in, with expiry dates.

        A real Square account CANNOT answer this — Square counts sellable
        items, not ingredients (verified 31 Jul, see docs/05-RISKS.md). The
        fake can, which is exactly why the demo runs on seeded stock and the
        honest path for real data is `POST /stock/count`.
        """
        today = datetime.now(UTC).date()
        out: list[StockLevel] = []
        for sku, unit in sorted(_book().units.items()):
            shelf = _book().shelf_life_days.get(sku, 7)
            seed = _rng(account_id, sku)
            qty = Decimal(seed % 40 + 5) / Decimal(2)  # 2.5 .. 22.0
            # Spread expiry across the shelf life so some things are always
            # close to spoiling — otherwise the brain has nothing to notice.
            days_left = seed % max(1, shelf)
            out.append(
                StockLevel(
                    sku=sku,
                    qty=qty,
                    unit=unit,
                    expires_on=today + timedelta(days=days_left),
                )
            )
        return out

    async def get_orders(self, account_id: str, since: datetime) -> list[Order]:
        """Completed sales since `since`, one order per day.

        Deliberately coarse: the brain rolls orders up to a DAY anyway
        (`usage_daily`), so a per-minute stream of orders would be more data
        for identical output.
        """
        if since.tzinfo is None:
            since = since.replace(tzinfo=UTC)
        now = datetime.now(UTC)
        if since > now:
            return []

        dish_skus = sorted(_book().dishes)
        orders: list[Order] = []
        day = since.date()
        while day <= now.date():
            seed = _rng(account_id, day.isoformat())
            lines = []
            for i, dish in enumerate(dish_skus):
                # Every dish sells, but in different amounts on different days.
                n = (seed >> (i * 3)) % 9
                if n:
                    lines.append(OrderLine(dish_sku=dish, qty=Decimal(n)))
            if lines:
                orders.append(
                    Order(
                        provider_order_id=f"fake-{account_id}-{day.isoformat()}",
                        occurred_at=datetime.combine(
                            day, datetime.min.time(), tzinfo=UTC
                        )
                        + timedelta(hours=20),
                        lines=lines,
                        raw={"source": "FakeInventorySource", "day": day.isoformat()},
                    )
                )
            day += timedelta(days=1)
        return orders

    async def get_orders_by_id(
        self, order_ids: list[str], account_id: str = ""
    ) -> list[Order]:
        """The webhook path, faked. Ids from this source encode the account and
        the day, so an order can be rebuilt from its id alone."""
        wanted = set(order_ids)
        if not wanted:
            return []
        accounts = {i.split("-")[1] for i in wanted if i.startswith("fake-")}
        out: list[Order] = []
        for account in accounts or {account_id}:
            since = datetime.now(UTC) - timedelta(days=90)
            out.extend(
                o
                for o in await self.get_orders(account, since)
                if o.provider_order_id in wanted
            )
        return out

    async def aclose(self) -> None:
        """Here so callers can treat every source the same way."""
        return None


def days_of_life(levels: list[StockLevel], *, today: date | None = None) -> dict:
    """sku -> days until the EARLIEST-expiring lot goes off.

    Earliest, not latest, and not the total: a kitchen holding 20kg expiring
    tomorrow and 20kg expiring next month has a spoilage problem tomorrow.
    """
    today = today or datetime.now(UTC).date()
    out: dict[str, int] = {}
    for level in levels:
        if level.expires_on is None:
            continue
        days = (level.expires_on - today).days
        out[level.sku] = min(out.get(level.sku, days), days)
    return out
