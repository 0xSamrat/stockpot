"""Push our ten dishes into each Square sandbox catalog (plan B4).

The six sandbox accounts are EMPTY. Square is a point-of-sale: it holds what a
restaurant SELLS, and nobody has ever sold anything through these accounts. So
there is nothing to pull until we put something there.

This writes the menu from `seeds/recipes.json` into every account's real
catalog through the real Catalog API. The connector then reads it back. The
round trip is genuine — it is our menu, but it is Square's catalog.

IDEMPOTENT. Re-running matches on the variation SKU and updates in place
rather than creating a second "Paneer Butter Masala". Run it as often as you
like.

    uv run python scripts/square-push-menu.py            # all six
    uv run python scripts/square-push-menu.py --dry-run

⚠️ Sandbox locations are USD; Stockpot trades in INR. That does not collide,
because we read QUANTITIES SOLD out of Square and never money — prices here
exist only so Square accepts the object. See docs/05-RISKS.md.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.brain.recipes import default_recipe_book  # noqa: E402

ACCOUNTS = ROOT / "seeds" / "square-accounts.local.json"
SQUARE_VERSION = "2025-06-18"

# A nominal price. Square rejects FIXED_PRICING with no amount, and the number
# is never read back into Stockpot.
NOMINAL_PRICE_CENTS = 1200


def dish_objects(existing: dict[str, dict]) -> list[dict]:
    """One CatalogItem per dish. Reuses the id and version of anything already
    there, which is what makes a second run an update instead of a duplicate."""
    book = default_recipe_book()
    objects = []
    for i, (sku, name) in enumerate(sorted(book.dish_names.items())):
        prior = existing.get(sku)
        variation_prior = (prior or {}).get("variation") or {}
        objects.append(
            {
                "type": "ITEM",
                "id": prior["id"] if prior else f"#dish_{i}",
                **({"version": prior["version"]} if prior else {}),
                "item_data": {
                    "name": name,
                    "description": f"Stockpot demo menu item ({sku})",
                    "variations": [
                        {
                            "type": "ITEM_VARIATION",
                            "id": variation_prior.get("id", f"#var_{i}"),
                            **(
                                {"version": variation_prior["version"]}
                                if variation_prior.get("version")
                                else {}
                            ),
                            "item_variation_data": {
                                "name": "Regular",
                                "sku": sku,
                                "pricing_type": "FIXED_PRICING",
                                "price_money": {
                                    "amount": NOMINAL_PRICE_CENTS,
                                    "currency": "USD",
                                },
                            },
                        }
                    ],
                },
            }
        )
    return objects


async def read_catalog(client: httpx.AsyncClient) -> dict[str, dict]:
    """sku -> {id, version, variation:{id, version}} for what is already up."""
    out: dict[str, dict] = {}
    cursor = None
    while True:
        params = {"types": "ITEM"}
        if cursor:
            params["cursor"] = cursor
        r = await client.get("/v2/catalog/list", params=params)
        r.raise_for_status()
        body = r.json()
        for obj in body.get("objects", []):
            for var in obj.get("item_data", {}).get("variations", []):
                sku = var.get("item_variation_data", {}).get("sku")
                if sku:
                    out[sku] = {
                        "id": obj["id"],
                        "version": obj["version"],
                        "variation": {"id": var["id"], "version": var["version"]},
                    }
        cursor = body.get("cursor")
        if not cursor:
            break
    return out


async def push(name: str, token: str, base: str, dry_run: bool) -> None:
    async with httpx.AsyncClient(
        base_url=base,
        timeout=30.0,
        headers={
            "Authorization": f"Bearer {token}",
            "Square-Version": SQUARE_VERSION,
            "Content-Type": "application/json",
        },
    ) as client:
        existing = await read_catalog(client)
        objects = dish_objects(existing)
        verb = "update" if existing else "create"
        if dry_run:
            print(
                f"  {name:<16} would {verb} {len(objects)} dishes "
                f"({len(existing)} already there)"
            )
            return

        r = await client.post(
            "/v2/catalog/batch-upsert",
            json={
                "idempotency_key": str(uuid.uuid4()),
                "batches": [{"objects": objects}],
            },
        )
        if r.status_code != 200:
            print(f"  {name:<16} FAILED {r.status_code}: {r.text[:300]}")
            return
        body = r.json()
        made = len(body.get("objects", []))
        print(f"  {name:<16} {verb}d — {made} catalog objects now live")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", help="restaurant name substring")
    args = ap.parse_args()

    if not ACCOUNTS.exists():
        sys.exit(f"missing {ACCOUNTS} — see seeds/square-accounts.example.json")
    cfg = json.loads(ACCOUNTS.read_text())
    base = cfg["api_base"]

    print(f"\n  Pushing the menu to Square ({cfg['environment']})\n")
    for r in cfg["restaurants"]:
        if args.only and args.only.lower() not in r["name"].lower():
            continue
        await push(r["name"], r["access_token"], base, args.dry_run)
    print()


if __name__ == "__main__":
    asyncio.run(main())
