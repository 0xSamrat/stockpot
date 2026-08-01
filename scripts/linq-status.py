"""Is Linq actually going to work right now? Run this before recording.

Checks the four things that have to be true at once, and says which one is not:

    1. the key works and the line is HEALTHY
    2. a tunnel is up
    3. the webhook Linq holds points at THAT tunnel
    4. somebody has texted us, so there is anyone we are allowed to message
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from app.clients.linq import HttpLinqClient, LinqError  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import get_engine, session_scope  # noqa: E402
from app.models import OwnerContact, Restaurant  # noqa: E402

GREEN, RED, AMBER, OFF = "\033[32m", "\033[31m", "\033[33m", "\033[0m"


def ok(msg: str) -> None:
    print(f"  {GREEN}✓{OFF} {msg}")


def bad(msg: str) -> None:
    print(f"  {RED}✗{OFF} {msg}")


def warn(msg: str) -> None:
    print(f"  {AMBER}!{OFF} {msg}")


async def tunnel_url() -> str | None:
    try:
        async with httpx.AsyncClient(timeout=3.0) as c:
            body = (await c.get("http://127.0.0.1:4040/api/tunnels")).json()
    except Exception:  # noqa: BLE001
        return None
    for t in body.get("tunnels", []):
        if t.get("public_url", "").startswith("https://"):
            return t["public_url"]
    return None


async def main() -> None:
    settings = get_settings()
    print("\n\033[1m  Linq pre-flight\033[0m\n")
    failures = 0

    if not settings.linq_api_key:
        bad("LINQ_API_KEY is not set — everything falls back to the fake")
        failures += 1
        client = None
    else:
        try:
            client = HttpLinqClient()
            numbers = await client.list_numbers()
            if not numbers:
                bad("the key works but there are no phone numbers on it")
                failures += 1
            for n in numbers:
                status = (n.get("reputation") or {}).get("status")
                line = f"line {n.get('phone_number')} — reputation {status}"
                ok(line) if status == "HEALTHY" else warn(line)
        except LinqError as exc:
            bad(f"Linq refused the key: {exc}")
            failures += 1
            client = None

    live = await tunnel_url()
    if live:
        ok(f"tunnel up at {live}")
    else:
        bad("no tunnel — run `make tunnel`. Inbound 👍 cannot reach you.")
        failures += 1

    if client is not None:
        subs = await client.list_webhooks()
        if not subs:
            bad("no webhook registered — run `make linq-webhook`")
            failures += 1
        for sub in subs:
            target = sub.get("target_url", "")
            if live and live in target:
                ok("webhook points at this tunnel")
            else:
                bad(f"webhook points at a STALE url: {target}")
                bad("  the signature covers the URL, so every 👍 will be rejected")
                failures += 1
        await client.aclose()

    if not settings.linq_webhook_secret:
        warn("LINQ_WEBHOOK_SECRET unset — webhooks accepted WITHOUT verification")

    try:
        async with session_scope() as session:
            contacts = (await session.execute(select(OwnerContact))).scalars().all()
            if not contacts:
                bad(
                    f"nobody has texted {settings.linq_phone_number or 'the line'} — "
                    "sandbox is inbound-first, so we cannot message anyone yet"
                )
                failures += 1
            for c in contacts:
                r = await session.get(Restaurant, c.restaurant_id)
                state = "OPTED OUT" if c.opted_out_at else "active"
                ok(
                    f"{c.handle} -> {r.name if r else '?'} "
                    f"({c.service or 'service unknown'}, {state})"
                )
    finally:
        await get_engine().dispose()

    print()
    if failures:
        print(f"  {RED}{failures} problem(s).{OFF} Linq will not work until fixed.\n")
        sys.exit(1)
    print(f"  {GREEN}Linq is ready.{OFF}\n")


if __name__ == "__main__":
    asyncio.run(main())
