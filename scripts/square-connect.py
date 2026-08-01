"""Register the six Square sandbox accounts against the six seeded kitchens.

Reads `seeds/square-accounts.local.json`, matches each account to a restaurant
by name, resolves its Square location id, and stores the token ENCRYPTED in
`pos_connections`. After this, `make sync` pulls real data.

Run it AFTER `make seed` — the restaurants have to exist, and `make seed` wipes
the database, which takes their connections with it.

    uv run python scripts/square-connect.py
    uv run python scripts/square-connect.py --sync     # connect, then sync
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_engine, session_scope  # noqa: E402
from app.logging import configure_logging  # noqa: E402
from app.sync import connect_pos, restaurant_by_name, sync_restaurant  # noqa: E402

ACCOUNTS = ROOT / "seeds" / "square-accounts.local.json"

# The Square account names carry an accent the seeded restaurants do not.
ALIASES = {"Judge's Café": "Judge's Cafe"}


async def location_of(token: str, base: str) -> str | None:
    async with httpx.AsyncClient(
        base_url=base,
        timeout=20.0,
        headers={"Authorization": f"Bearer {token}", "Square-Version": "2025-06-18"},
    ) as c:
        r = await c.get("/v2/locations")
        if r.status_code != 200:
            return None
        locations = r.json().get("locations") or []
        return locations[0]["id"] if locations else None


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sync", action="store_true", help="sync straight after")
    ap.add_argument("--days", type=int, default=30)
    args = ap.parse_args()

    configure_logging("INFO", json_output=False)
    if not ACCOUNTS.exists():
        sys.exit(f"missing {ACCOUNTS}")
    cfg = json.loads(ACCOUNTS.read_text())
    base = cfg["api_base"]

    print(f"\n  Connecting Square ({cfg['environment']}) to the seeded kitchens\n")
    try:
        async with session_scope() as session:
            for account in cfg["restaurants"]:
                name = ALIASES.get(account["name"], account["name"])
                restaurant = await restaurant_by_name(session, name)
                if restaurant is None:
                    print(f"  {name:<16} NO SUCH RESTAURANT — run `make seed` first")
                    continue

                location = await location_of(account["access_token"], base)
                if location is None:
                    print(f"  {name:<16} could not read locations — token expired?")
                    continue

                await connect_pos(
                    session,
                    restaurant_id=restaurant.id,
                    provider="square",
                    account_id=location,
                    access_token=account["access_token"],
                )
                print(f"  {name:<16} connected  location={location}")

                if args.sync:
                    result = await sync_restaurant(
                        session,
                        restaurant_id=restaurant.id,
                        since=datetime.now(UTC) - timedelta(days=args.days),
                    )
                    print(
                        f"  {'':<16} synced     {result.items_upserted} items, "
                        f"{result.orders_seen} orders ({result.orders_inserted} new), "
                        f"{result.usage_rows} usage rows  [{result.provider}]"
                    )
    finally:
        await get_engine().dispose()
    print()


if __name__ == "__main__":
    asyncio.run(main())
