"""P2-02 — the Square adapter, against RECORDED REAL RESPONSES.

Every fixture in `tests/fixtures/square/` came off a live sandbox call on
31 Jul. No shape here was invented (CLAUDE.md rule 4), and no test here touches
the network — a suite that needs Square to be up is a suite that fails on a
plane, and the tokens expire on 29 Aug anyway.

The one that matters most is `test_a_sale_is_mapped_back_to_its_dish`. Square
line items carry `catalog_object_id`, NOT the sku, so the whole sales pipeline
hangs on that index being built correctly.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from app.clients.inventory import InventorySource
from app.clients.inventory.square import SquareError, SquareInventorySource

FIXTURES = Path(__file__).parent / "fixtures" / "square"


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


def make_source(handler) -> SquareInventorySource:
    """A real SquareInventorySource whose transport replays fixtures."""
    src = SquareInventorySource("fake-token", base_url="https://square.test")
    src._client = httpx.AsyncClient(
        base_url="https://square.test",
        transport=httpx.MockTransport(handler),
        headers={"Authorization": "Bearer fake-token"},
    )
    return src


def default_handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == "/v2/locations":
        return httpx.Response(
            200, json={"locations": [{"id": "LTEST", "currency": "USD"}]}
        )
    if path == "/v2/catalog/list":
        return httpx.Response(200, json=load("catalog-list.json"))
    if path == "/v2/orders/search":
        return httpx.Response(200, json=load("orders-search.json"))
    if path == "/v2/inventory/counts/batch-retrieve":
        return httpx.Response(200, json=load("inventory-counts.json"))
    return httpx.Response(404, json={"errors": [{"detail": f"no route {path}"}]})


@pytest.fixture
async def square():
    src = make_source(default_handler)
    yield src
    await src.aclose()


async def test_it_satisfies_the_interface(square):
    assert isinstance(square, InventorySource)
    assert square.provider == "square"


async def test_the_real_catalog_yields_our_ten_dishes(square):
    dishes = await square.list_dishes()
    skus = {d.sku for d in dishes}

    assert len(dishes) == 10
    assert "PANEER_BUTTER_MASALA" in skus
    assert "BUTTER_CHICKEN" in skus


async def test_ingredients_are_derived_from_the_menu_square_actually_holds(square):
    """Square has never heard of paneer. The ingredient list is the recipe
    book applied to the real catalog — so a kitchen that stopped selling every
    paneer dish would stop stocking paneer."""
    from app.brain.recipes import default_recipe_book

    items = await square.list_items()
    skus = {i.sku for i in items}
    book = default_recipe_book()

    assert "paneer" in skus
    assert all(i.unit == book.units[i.sku] for i in items)
    assert all(i.shelf_life_days == book.shelf_life_days[i.sku] for i in items)
    # Never a dish. Dishes are `list_dishes`.
    assert not skus & set(book.dishes)


async def test_a_sale_is_mapped_back_to_its_dish(square):
    """THE load-bearing one. A Square line item has `catalog_object_id` and a
    display name — no sku. If the variation index is wrong, every sale silently
    turns into zero ingredient usage and the brain goes blind."""
    orders = await square.get_orders("LTEST", datetime.now(UTC) - timedelta(days=2))

    assert orders, "the recorded fixture holds one completed order"
    order = orders[0]
    assert order.lines
    assert all(line.dish_sku.isupper() for line in order.lines)
    assert all(line.qty > 0 for line in order.lines)
    assert order.occurred_at.tzinfo is not None


async def test_the_provider_order_id_is_squares_own(square):
    """`orders_raw` is unique on (restaurant, provider_order_id). Using
    anything but Square's id would let a re-sync double-count every sale."""
    orders = await square.get_orders("LTEST", datetime.now(UTC) - timedelta(days=2))
    raw = load("orders-search.json")["orders"][0]

    assert orders[0].provider_order_id == raw["id"]


async def test_square_reports_no_ingredient_stock(square):
    """VERIFIED 31 Jul against all six sandbox accounts: empty. Square counts
    sellable items, not what is in the walk-in. If this ever returns data, it
    is retail units and still not ingredients."""
    assert await square.get_stock("LTEST") == []


async def test_an_unknown_dish_is_skipped_not_guessed(square):
    """Someone adds a dish in Square with no recipe. It must not crash, and it
    must not be silently attributed to some other dish."""
    orders_body = load("orders-search.json")
    orders_body["orders"][0]["line_items"].append(
        {
            "uid": "mystery",
            "catalog_object_id": "NOT_IN_OUR_CATALOG",
            "quantity": "5",
            "name": "Mystery Special",
        }
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v2/orders/search":
            return httpx.Response(200, json=orders_body)
        return default_handler(request)

    src = make_source(handler)
    try:
        orders = await src.get_orders("LTEST", datetime.now(UTC) - timedelta(days=2))
        skus = {line.dish_sku for line in orders[0].lines}
        assert "NOT_IN_OUR_CATALOG" not in skus
        assert len(orders[0].lines) == len(orders_body["orders"][0]["line_items"]) - 1
    finally:
        await src.aclose()


async def test_a_square_error_is_raised_with_squares_own_message():
    """Swallowing this would turn "your token expired on 29 Aug" into "no
    sales today", which is the same thing as a silent outage."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401, json={"errors": [{"code": "UNAUTHORIZED", "detail": "expired token"}]}
        )

    src = make_source(handler)
    try:
        with pytest.raises(SquareError, match="expired token"):
            await src.list_dishes()
    finally:
        await src.aclose()


async def test_a_missing_token_fails_immediately():
    with pytest.raises(SquareError):
        SquareInventorySource("")


async def test_the_catalog_cursor_is_followed():
    """Square pages at 100. A kitchen with a big menu would silently lose
    everything past the first page."""
    page1 = {"objects": load("catalog-list.json")["objects"][:4], "cursor": "MORE"}
    page2 = {"objects": load("catalog-list.json")["objects"][4:]}
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v2/catalog/list":
            cursor = request.url.params.get("cursor")
            seen.append(cursor)
            return httpx.Response(200, json=page2 if cursor else page1)
        return default_handler(request)

    src = make_source(handler)
    try:
        dishes = await src.list_dishes()
        assert len(dishes) == 10
        assert seen == [None, "MORE"]
    finally:
        await src.aclose()
