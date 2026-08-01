"""P2-03 / B7 — Square tells us a sale happened.

TWO PROPERTIES, both of which have a test:

1. **The signature is verified.** Square signs with HMAC-SHA256 over
   `notification_url + raw_body`, base64-encoded, in `x-square-hmacsha256-
   signature`. The URL is part of the signed payload, so it must match exactly
   — including scheme and any trailing path.

2. **A replay creates nothing new.** `orders_raw` is unique on
   `(restaurant_id, provider_order_id)` and the insert resolves the conflict in
   the DATABASE, not by reading first and then writing. Square retries webhooks
   on any non-2xx, so this WILL be hit in anger.

⚠️ The body is read as raw bytes BEFORE any JSON parsing. Signing a re-encoded
body compares a different byte string and every valid webhook is rejected — the
kind of bug that looks like "Square is down".

The webhook carries an order ID, not the order. We fetch the order through the
adapter so exactly one code path parses Square's shapes.
"""

from __future__ import annotations

import base64
import hashlib
import hmac

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.brain import store as brain_store
from app.config import get_settings
from app.db import get_session
from app.models import PosConnection

log = structlog.get_logger("app.api.webhooks")

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


def is_signature_valid(
    *, signature_key: str, notification_url: str, raw_body: bytes, signature: str
) -> bool:
    """Square's scheme: HMAC-SHA256 over url + body, base64.

    `compare_digest` rather than `==` so a wrong signature cannot be guessed a
    byte at a time by timing the response.
    """
    mac = hmac.new(
        signature_key.encode(),
        notification_url.encode() + raw_body,
        hashlib.sha256,
    )
    expected = base64.b64encode(mac.digest()).decode()
    return hmac.compare_digest(expected, signature)


@router.post("/square")
async def square_webhook(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Square posts here when an order is created or updated."""
    settings = get_settings()
    raw_body = await request.body()  # BEFORE parsing. See the module docstring.

    if settings.square_webhook_signature_key:
        signature = request.headers.get("x-square-hmacsha256-signature", "")
        url = settings.square_webhook_url or str(request.url)
        if not is_signature_valid(
            signature_key=settings.square_webhook_signature_key,
            notification_url=url,
            raw_body=raw_body,
            signature=signature,
        ):
            log.warning("webhook.bad_signature", url=url)
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad signature")
    else:
        # Loud, because an unverified webhook endpoint accepts anything anyone
        # posts at it. Fine on a laptop, never in front of the internet.
        log.warning("webhook.unverified — SQUARE_WEBHOOK_SIGNATURE_KEY is not set")

    try:
        event = await request.json()
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "body is not JSON") from exc

    order = (event.get("data") or {}).get("object", {}).get("order_created") or (
        event.get("data") or {}
    ).get("object", {}).get("order_updated")
    if not order:
        log.info("webhook.ignored", type=event.get("type"))
        return {"status": "ignored", "reason": f"nothing to do for {event.get('type')}"}

    order_id = order.get("order_id") or order.get("id")
    location_id = order.get("location_id")
    if not order_id or not location_id:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "no order_id or location_id in the event"
        )

    # Matched on the location id, accepting a `fake` connection as well as a
    # real `square` one. The fake exists so this whole path — receive, fetch,
    # store, dedupe — can be exercised without Square being reachable, and an
    # untestable webhook is how P2-03's replay guarantee quietly rots.
    connection = (
        await session.execute(
            select(PosConnection).where(
                PosConnection.provider.in_(("square", "fake")),
                PosConnection.account_id == location_id,
            )
        )
    ).scalar_one_or_none()
    if connection is None:
        # 200, not 404. A non-2xx makes Square retry this forever for a
        # location we will never know about.
        log.warning("webhook.unknown_location", location_id=location_id)
        return {"status": "ignored", "reason": "no restaurant for that location"}

    from app.sync import source_for

    source = source_for(connection)
    try:
        orders = await source.get_orders_by_id([order_id], location_id)
    finally:
        await source.aclose()

    inserted = await brain_store.store_orders(session, connection.restaurant_id, orders)
    await session.commit()

    log.info(
        "webhook.order_received",
        order_id=order_id,
        restaurant_id=str(connection.restaurant_id),
        fetched=len(orders),
        inserted=inserted,
    )
    return {
        "status": "ok",
        "order_id": order_id,
        "fetched": len(orders),
        # 0 on a replay. That is the property, not a failure.
        "inserted": inserted,
    }
