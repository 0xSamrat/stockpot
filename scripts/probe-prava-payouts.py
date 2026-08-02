#!/usr/bin/env python
"""Ask Prava, first-hand, whether it can send money OUT to a seller.

    PYTHONPATH=. .venv/bin/python scripts/probe-prava-payouts.py

Why this exists
---------------
R1 in `docs/05-RISKS.md` was answered on 29 Jul by a message on Prava's
Discord: "Prava isn't P2P." That is precisely the class of source this project
learned to distrust — R8 records their support being confidently wrong about
`max_charges`, which cost hours. The repo's own rule is to trust `openapi.json`
and recorded responses, and nobody had ever actually *called* a payout
endpoint.

So this calls them. It prints status codes only and never prints the key.

How to read the output
----------------------
The list deliberately mixes three kinds of path:

  * controls that WORK      — `/v1/mandates` should be 200
  * a control that CANNOT   — a nonsense path, to learn what "no such route"
    exist                     looks like on this API
  * every name a payments   — payouts, transfers, disbursements, ...
    API might use for
    outbound money

A payout endpoint exists only if it answers something OTHER than the nonsense
control's 404. A `401` is interesting — it means the route is real but our key
is the wrong kind. A `404` matching the control means it is simply not there.

Result on 2 Aug 2026: every outbound-money name 404s exactly like the control.
`/v1/cards` and `/v1/merchants` answer 401 — real routes, shut to this key.
"""

import asyncio

import httpx

from app.config import get_settings

CANDIDATES: list[tuple[str, str]] = [
    # --- controls: these tell us what "works" and "does not exist" look like
    ("GET", "/v1/mandates"),
    ("GET", "/v1/definitely-not-a-real-endpoint-xyz"),
    # --- every name an API might give to sending money out
    ("GET", "/v1/payouts"),
    ("POST", "/v1/payouts"),
    ("GET", "/v1/transfers"),
    ("POST", "/v1/transfers"),
    ("GET", "/v1/disbursements"),
    ("GET", "/v1/payments"),
    ("POST", "/v1/payments"),
    ("GET", "/v1/beneficiaries"),
    ("GET", "/v1/recipients"),
    ("GET", "/v1/accounts"),
    ("GET", "/v1/connected-accounts"),
    ("GET", "/v1/subaccounts"),
    ("GET", "/v1/splits"),
    ("GET", "/v1/settlements"),
    ("GET", "/v1/withdrawals"),
    ("GET", "/v1/bank-accounts"),
    ("GET", "/v1/balance"),
    ("GET", "/v1/balances"),
    ("GET", "/v1/refunds"),
    ("POST", "/v1/refunds"),
    # --- exist, but not to us. Kept so the 401/404 distinction stays visible.
    ("GET", "/v1/cards"),
    ("GET", "/v1/merchants"),
]


async def main() -> None:
    settings = get_settings()
    base = (settings.prava_base_url or "").rstrip("/")
    key = settings.prava_secret_key

    if not base or not key:
        print("Prava is not configured — set PRAVA_BASE_URL and PRAVA_SECRET_KEY")
        raise SystemExit(1)

    # Never print the key itself. Length only, so a truncated paste is obvious.
    print(f"base = {base}")
    print(f"key  = set, {len(key)} chars\n")

    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    async with httpx.AsyncClient(timeout=20) as http:
        for method, path in CANDIDATES:
            try:
                res = await http.request(
                    method,
                    f"{base}{path}",
                    headers=headers,
                    json={} if method == "POST" else None,
                )
            except Exception as exc:  # noqa: BLE001 — a probe reports, never raises
                print(f"{method:5} {path:45} ERROR {type(exc).__name__}")
                continue

            body = res.text[:120].replace("\n", " ")
            print(f"{method:5} {path:45} {res.status_code}  {body}")


if __name__ == "__main__":
    asyncio.run(main())
