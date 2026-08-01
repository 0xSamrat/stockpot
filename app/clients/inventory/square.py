"""P2-02 — the Square adapter. Written against real sandbox responses.

Every shape here was recorded from a live call on 31 Jul, not read off a docs
page (CLAUDE.md rule 4). The fixtures are in `tests/fixtures/square/`.

THREE THINGS THE DOCS DO NOT MAKE OBVIOUS, all found by probing:

1. **Order lines do NOT carry the SKU.** A line item has `catalog_object_id`
   — the ITEM_VARIATION id — and a display `name`, and that is all. Mapping a
   sale back to a dish means reading the catalog first and building a
   variation-id -> sku index. Matching on `name` instead would break the
   moment someone renames a dish in Square.

2. **`closed_at` is read-only.** Square calculates it and rejects any attempt
   to set it (`INVALID_VALUE: Read-only field is calculated and cannot be set
   by a client`). Historical sales therefore CANNOT be created in Square. That
   is why 90 days of history is generated locally and labelled as generated.

3. **An order cannot be created COMPLETED.** `state: COMPLETED` on create
   fails with CONFLICTING_PARAMETERS, and moving OPEN -> COMPLETED fails with
   "Orders cannot be completed before payments have been processed". A real
   sale is create-order, then pay it. See `scripts/square-ring-up-sales.py`.

AND THE BIG ONE, already in docs/05-RISKS.md: Square counts what a restaurant
SELLS, not what it COOKS WITH. `get_stock` returns sellable-item counts and for
a restaurant that is nearly always empty. It is NOT ingredient stock. The
method exists so the interface is honest and its docstring says exactly this.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

import httpx
import structlog

from app.clients.inventory.base import Item, Order, OrderLine, StockLevel

log = structlog.get_logger("app.clients.square")

# Pinned deliberately. Square dates its API and an unpinned client silently
# changes shape underneath you on their schedule, not yours.
SQUARE_VERSION = "2025-06-18"
DEFAULT_TIMEOUT = 20.0
SANDBOX_BASE = "https://connect.squareupsandbox.com"
PRODUCTION_BASE = "https://connect.squareup.com"


class SquareError(Exception):
    """Any refusal from Square, with their own message kept intact."""


def _decimal(raw: str | None) -> Decimal:
    if not raw:
        return Decimal(0)
    try:
        return Decimal(raw)
    except InvalidOperation:
        return Decimal(0)


class SquareInventorySource:
    """One instance per restaurant, because one token is one merchant.

    `account_id` is the Square LOCATION id. Pass an empty string and the first
    location on the token is resolved and cached — sandbox accounts have
    exactly one, and guessing is better than making every caller look it up.
    """

    def __init__(
        self,
        access_token: str,
        *,
        base_url: str = SANDBOX_BASE,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        if not access_token:
            raise SquareError("no Square access token")
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Square-Version": SQUARE_VERSION,
                "Content-Type": "application/json",
            },
        )
        self._variation_to_sku: dict[str, str] | None = None
        self._default_location: str | None = None

    @property
    def provider(self) -> str:
        return "square"

    # ---- plumbing --------------------------------------------------------

    async def _get(self, path: str, **params) -> dict:
        try:
            r = await self._client.get(path, params=params or None)
        except httpx.HTTPError as exc:
            raise SquareError(f"GET {path} failed: {exc}") from exc
        return self._body(r, path)

    async def _post(self, path: str, body: dict) -> dict:
        try:
            r = await self._client.post(path, json=body)
        except httpx.HTTPError as exc:
            raise SquareError(f"POST {path} failed: {exc}") from exc
        return self._body(r, path)

    @staticmethod
    def _body(r: httpx.Response, path: str) -> dict:
        if r.status_code >= 400:
            # Square's own error text is far more useful than anything we
            # could write, so it is passed through rather than summarised.
            raise SquareError(f"{path} -> {r.status_code}: {r.text[:400]}")
        return r.json() or {}

    async def location_id(self) -> str:
        if self._default_location is None:
            body = await self._get("/v2/locations")
            locations = body.get("locations") or []
            if not locations:
                raise SquareError("this Square account has no locations")
            self._default_location = locations[0]["id"]
        return self._default_location

    # ---- the catalog -----------------------------------------------------

    async def _catalog_objects(self) -> list[dict]:
        """Every ITEM, following the cursor. Square pages at 100."""
        out: list[dict] = []
        cursor: str | None = None
        while True:
            params: dict[str, str] = {"types": "ITEM"}
            if cursor:
                params["cursor"] = cursor
            body = await self._get("/v2/catalog/list", **params)
            out.extend(body.get("objects") or [])
            cursor = body.get("cursor")
            if not cursor:
                return out

    async def variation_index(self, *, refresh: bool = False) -> dict[str, str]:
        """ITEM_VARIATION id -> our dish sku.

        The index that makes order lines readable at all — see note 1 in the
        module docstring. Cached, because it is needed for every order and the
        menu changes about once a year.
        """
        if self._variation_to_sku is None or refresh:
            index: dict[str, str] = {}
            for obj in await self._catalog_objects():
                for var in obj.get("item_data", {}).get("variations") or []:
                    sku = (var.get("item_variation_data") or {}).get("sku")
                    if sku:
                        index[var["id"]] = sku
            self._variation_to_sku = index
            log.info("square.catalog_indexed", variations=len(index))
        return self._variation_to_sku

    async def list_dishes(self, account_id: str = "") -> list[Item]:
        """The MENU, exactly as Square holds it.

        Distinct from `list_items`, which is ingredients. Square knows dishes;
        it has never heard of paneer.
        """
        dishes: list[Item] = []
        for obj in await self._catalog_objects():
            data = obj.get("item_data") or {}
            for var in data.get("variations") or []:
                sku = (var.get("item_variation_data") or {}).get("sku")
                if sku:
                    dishes.append(
                        Item(sku=sku, name=data.get("name", sku), unit="dish")
                    )
        return dishes

    async def list_items(self, account_id: str = "") -> list[Item]:
        """The INGREDIENTS behind the menu Square is actually holding.

        Square cannot answer this directly, so it is derived: read the real
        catalog, then look up each dish in the recipe book. A kitchen that does
        not sell Palak Paneer never gets spinach in its item list, which is the
        point — the ingredient list follows the real menu.
        """
        from app.brain.recipes import default_recipe_book

        book = default_recipe_book()
        wanted: set[str] = set()
        for dish in await self.list_dishes(account_id):
            wanted.update(book.ingredients_for(dish.sku))

        return [
            Item(
                sku=sku,
                name=sku.replace("_", " ").title(),
                unit=book.units.get(sku, "kg"),
                shelf_life_days=book.shelf_life_days.get(sku),
            )
            for sku in sorted(wanted)
        ]

    # ---- sales -----------------------------------------------------------

    async def get_orders(self, account_id: str, since: datetime) -> list[Order]:
        """Completed sales since `since`, newest first.

        Only COMPLETED orders count. An OPEN order is a tab someone has not
        paid yet — counting it as usage would have the brain reacting to food
        that has not been served.
        """
        location = account_id or await self.location_id()
        if since.tzinfo is None:
            since = since.replace(tzinfo=UTC)
        index = await self.variation_index()

        orders: list[Order] = []
        cursor: str | None = None
        while True:
            query = {
                "location_ids": [location],
                "query": {
                    "filter": {
                        "state_filter": {"states": ["COMPLETED"]},
                        "date_time_filter": {
                            "closed_at": {"start_at": since.isoformat()}
                        },
                    },
                    "sort": {"sort_field": "CLOSED_AT", "sort_order": "DESC"},
                },
                "limit": 500,
            }
            if cursor:
                query["cursor"] = cursor
            body = await self._post("/v2/orders/search", query)

            orders.extend(self._to_orders(body.get("orders") or [], index))
            cursor = body.get("cursor")
            if not cursor:
                break

        log.info("square.orders_fetched", location=location, count=len(orders))
        return orders

    def _to_orders(self, raws: list[dict], index: dict[str, str]) -> list[Order]:
        """Square's order shape -> ours. ONE parser, used by both the polling
        sync and the webhook, so the two can never drift apart."""
        out: list[Order] = []
        for raw in raws:
            lines = []
            for line in raw.get("line_items") or []:
                sku = index.get(line.get("catalog_object_id", ""))
                if sku is None:
                    # A dish sold that we have no recipe for. Skipped, and SAID
                    # so — silently dropping sales shows up later as an
                    # unexplained dip in usage that nobody can account for.
                    log.warning(
                        "square.unmapped_line_item",
                        name=line.get("name"),
                        catalog_object_id=line.get("catalog_object_id"),
                    )
                    continue
                lines.append(
                    OrderLine(dish_sku=sku, qty=_decimal(line.get("quantity")))
                )
            if not lines:
                continue
            closed = raw.get("closed_at") or raw.get("created_at")
            out.append(
                Order(
                    provider_order_id=raw["id"],
                    occurred_at=datetime.fromisoformat(closed.replace("Z", "+00:00")),
                    lines=lines,
                    raw=raw,
                )
            )
        return out

    async def get_orders_by_id(
        self, order_ids: list[str], account_id: str = ""
    ) -> list[Order]:
        """Fetch specific orders. What a webhook needs — the event carries an
        ID, not the order.

        Square caps batch-retrieve at 100 ids per call, so this chunks.
        """
        if not order_ids:
            return []
        location = account_id or await self.location_id()
        index = await self.variation_index()

        out: list[Order] = []
        for start in range(0, len(order_ids), 100):
            body = await self._post(
                "/v2/orders/batch-retrieve",
                {"order_ids": order_ids[start : start + 100], "location_id": location},
            )
            out.extend(self._to_orders(body.get("orders") or [], index))
        return out

    # ---- stock, and the honest caveat ------------------------------------

    async def get_stock(self, account_id: str) -> list[StockLevel]:
        """What Square thinks is in stock — COUNTS OF SELLABLE ITEMS.

        ⚠️ THIS IS NOT INGREDIENT STOCK, and for a restaurant it is nearly
        always empty. Square tracks retail units: a shop selling bottles counts
        bottles. A kitchen selling Paneer Butter Masala does not count paneer,
        because Square has no concept of a recipe.

        Verified 31 Jul against all six sandbox accounts: an empty response.
        This method exists so the interface does not pretend otherwise. Real
        ingredient stock comes from `POST /stock/count`, which is a human
        telling us what is in the walk-in.

        Returned with `expires_on=None` — Square has no expiry field either,
        and inventing one is exactly the kind of thing rule 4 forbids.
        """
        location = account_id or await self.location_id()
        index = await self.variation_index()
        if not index:
            return []

        body = await self._post(
            "/v2/inventory/counts/batch-retrieve",
            {"catalog_object_ids": list(index), "location_ids": [location]},
        )
        counts = body.get("counts") or []
        if not counts:
            log.info("square.no_ingredient_stock", location=location)
            return []

        out: list[StockLevel] = []
        for row in counts:
            sku = index.get(row.get("catalog_object_id", ""))
            if sku is None:
                continue
            out.append(
                StockLevel(
                    sku=sku,
                    qty=_decimal(row.get("quantity")),
                    unit="unit",
                    expires_on=None,
                )
            )
        return out

    async def aclose(self) -> None:
        await self._client.aclose()
