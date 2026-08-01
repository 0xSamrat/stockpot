"""Ring up a day of real sales through the Square Orders API (plan B4/B5).

A real sale in Square is TWO calls, not one — this was probed on 31 Jul, not
read off a docs page:

    POST /v2/orders                order created OPEN
    POST /v2/payments              sandbox nonce, autocomplete -> COMPLETED

Creating an order with `state: COMPLETED` fails (CONFLICTING_PARAMETERS: due
and settled amounts not zero-sum), and moving an OPEN order to COMPLETED fails
with "Orders cannot be completed before payments have been processed".

⚠️ THESE ORDERS ARE STAMPED NOW. `closed_at` is read-only in Square, so past
sales cannot be created — history is generated locally by `make seed` and
labelled as generated. This script produces TODAY's sales, and those are real.

    uv run python scripts/square-ring-up-sales.py
    uv run python scripts/square-ring-up-sales.py --only Alpha --dishes 6
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ACCOUNTS = ROOT / "seeds" / "square-accounts.local.json"
SQUARE_VERSION = "2025-06-18"
SANDBOX_NONCE = "cnon:card-nonce-ok"  # Square's own always-approves test source


def qty_for(account: str, sku: str, spread: int) -> int:
    """Deterministic per (kitchen, dish) so two kitchens never sell the same
    mix — without that there is no surplus anywhere and no shortage anywhere,
    and six identical restaurants have nothing to trade."""
    h = hashlib.sha256(f"{account}|{sku}".encode()).digest()
    return int.from_bytes(h[:4], "big") % spread + 1


async def ring_up(name: str, token: str, base: str, dishes: int, dry: bool) -> None:
    async with httpx.AsyncClient(
        base_url=base,
        timeout=30.0,
        headers={
            "Authorization": f"Bearer {token}",
            "Square-Version": SQUARE_VERSION,
            "Content-Type": "application/json",
        },
    ) as c:
        locations = (await c.get("/v2/locations")).json().get("locations") or []
        if not locations:
            print(f"  {name:<16} no location")
            return
        loc = locations[0]["id"]

        catalog = (await c.get("/v2/catalog/list", params={"types": "ITEM"})).json()
        variations = [
            (v["id"], v["item_variation_data"]["sku"])
            for obj in catalog.get("objects") or []
            for v in obj.get("item_data", {}).get("variations") or []
            if v.get("item_variation_data", {}).get("sku")
        ]
        if not variations:
            print(f"  {name:<16} empty catalog — run scripts/square-push-menu.py first")
            return

        chosen = sorted(variations)[:dishes]
        line_items = [
            {"catalog_object_id": vid, "quantity": str(qty_for(name, sku, 8))}
            for vid, sku in chosen
        ]
        if dry:
            total = sum(int(li["quantity"]) for li in line_items)
            print(f"  {name:<16} would sell {total} dishes across {len(chosen)} items")
            return

        r = await c.post(
            "/v2/orders",
            json={
                "idempotency_key": str(uuid.uuid4()),
                "order": {"location_id": loc, "line_items": line_items},
            },
        )
        if r.status_code != 200:
            print(f"  {name:<16} order FAILED {r.status_code}: {r.text[:200]}")
            return
        order = r.json()["order"]

        # Pay it, which is what actually completes it.
        p = await c.post(
            "/v2/payments",
            json={
                "idempotency_key": str(uuid.uuid4()),
                "source_id": SANDBOX_NONCE,
                "amount_money": order["total_money"],
                "order_id": order["id"],
                "location_id": loc,
                "autocomplete": True,
            },
        )
        if p.status_code != 200:
            print(f"  {name:<16} payment FAILED {p.status_code}: {p.text[:200]}")
            return

        check = (await c.get(f"/v2/orders/{order['id']}")).json().get("order", {})
        sold = sum(int(li["quantity"]) for li in line_items)
        print(
            f"  {name:<16} {check.get('state'):<10} {sold:>3} dishes  "
            f"order {order['id'][:12]}…  closed {check.get('closed_at', '-')}"
        )


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", help="restaurant name substring")
    ap.add_argument("--dishes", type=int, default=10, help="how many menu items")
    args = ap.parse_args()

    if not ACCOUNTS.exists():
        sys.exit(f"missing {ACCOUNTS}")
    cfg = json.loads(ACCOUNTS.read_text())

    print(f"\n  Ringing up today's sales in Square ({cfg['environment']})\n")
    for r in cfg["restaurants"]:
        if args.only and args.only.lower() not in r["name"].lower():
            continue
        await ring_up(
            r["name"], r["access_token"], cfg["api_base"], args.dishes, args.dry_run
        )
    print()


if __name__ == "__main__":
    asyncio.run(main())
