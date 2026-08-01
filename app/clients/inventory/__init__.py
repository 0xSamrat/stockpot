"""POS / inventory adapters behind one interface."""

from app.clients.inventory.base import (
    InventorySource,
    Item,
    Order,
    OrderLine,
    StockLevel,
)
from app.clients.inventory.fake import FakeInventorySource

__all__ = [
    "FakeInventorySource",
    "InventorySource",
    "Item",
    "Order",
    "OrderLine",
    "StockLevel",
]
