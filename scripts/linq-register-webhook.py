"""Point Linq at this laptop. Run after `make tunnel`.

ngrok's free tier hands out a NEW random URL every restart, and Linq signs
`notification_url + body` — so a stale registration means every genuine webhook
fails signature verification and the 👍 silently does nothing. Re-run this
whenever the tunnel restarts. It is one command on purpose.

    uv run python scripts/linq-register-webhook.py               # auto-detect
    uv run python scripts/linq-register-webhook.py --url https://x.ngrok-free.dev
    uv run python scripts/linq-register-webhook.py --list

The `signing_secret` is shown ONCE by Linq and can never be retrieved again, so
this writes it straight into `.env` (gitignored). Rotating it means deleting the
subscription and creating a new one, which `--replace` does.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.clients.linq import HttpLinqClient, LinqError  # noqa: E402
from app.clients.linq.base import SUBSCRIBED_EVENTS, WEBHOOK_VERSION  # noqa: E402

ENV = ROOT / ".env"
NGROK_API = "http://127.0.0.1:4040/api/tunnels"


async def detect_tunnel() -> str | None:
    """Ask the local ngrok agent what its public URL is."""
    try:
        async with httpx.AsyncClient(timeout=3.0) as c:
            body = (await c.get(NGROK_API)).json()
    except Exception:  # noqa: BLE001 - ngrok simply is not running
        return None
    for tunnel in body.get("tunnels", []):
        url = tunnel.get("public_url", "")
        if url.startswith("https://"):
            return url
    return None


def write_env(key: str, value: str) -> None:
    """Upsert one key in .env without disturbing the rest."""
    lines = ENV.read_text().splitlines() if ENV.exists() else []
    pattern = re.compile(rf"^{re.escape(key)}=")
    for i, line in enumerate(lines):
        if pattern.match(line):
            lines[i] = f"{key}={value}"
            break
    else:
        lines.append(f"{key}={value}")
    ENV.write_text("\n".join(lines) + "\n")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", help="public https base URL (default: ask ngrok)")
    ap.add_argument("--list", action="store_true", help="show what is registered")
    ap.add_argument(
        "--replace", action="store_true", help="delete existing subscriptions first"
    )
    args = ap.parse_args()

    try:
        client = HttpLinqClient()
    except LinqError as exc:
        sys.exit(f"  {exc}")

    try:
        if args.list:
            for sub in await client.list_webhooks():
                print(json.dumps(sub, indent=2))
            return

        base = args.url or await detect_tunnel()
        if not base:
            sys.exit(
                "  No tunnel found. Run `make tunnel` in another terminal, or "
                "pass --url."
            )
        # The version is pinned in the URL. Linq's older payload shape is
        # completely different, and inheriting "latest at creation time" would
        # silently rewrite every field the webhook reads.
        target = f"{base.rstrip('/')}/webhooks/linq?version={WEBHOOK_VERSION}"

        existing = await client.list_webhooks()
        if existing and args.replace:
            for sub in existing:
                if sub.get("id"):
                    await client.delete_webhook(sub["id"])
                    print(f"  deleted {sub['id']}")
            existing = []
        elif existing:
            print("  Already registered:")
            for sub in existing:
                print(f"    {sub.get('target_url')}")
            print("\n  Re-run with --replace to point at the new tunnel.")
            return

        print(f"\n  Registering {target}\n")
        body = await client.subscribe_webhook(
            target_url=target, events=list(SUBSCRIBED_EVENTS)
        )
        secret = body.get("signing_secret")
        print(f"  id:     {body.get('id')}")
        print(f"  events: {', '.join(SUBSCRIBED_EVENTS)}")

        if secret:
            write_env("LINQ_WEBHOOK_SECRET", secret)
            write_env("LINQ_WEBHOOK_URL", target)
            print(
                "\n  signing secret written to .env (shown once by Linq, never again)"
            )
            print("  ⚠️  RESTART THE APP so it picks up the new secret.")
        else:
            print(
                "\n  ⚠️  No signing_secret in the response — webhooks will be "
                "UNVERIFIED. Body was:"
            )
            print(json.dumps(body, indent=2)[:600])
    finally:
        await client.aclose()
    print()


if __name__ == "__main__":
    asyncio.run(main())
