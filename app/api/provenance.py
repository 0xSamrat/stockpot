"""B8 — where every number on screen came from.

`docs/plans/square-and-fulfilment.md`: "Everything not from Square must be
labelled." This makes that CHECKABLE rather than asserted in a slide. A judge
can call it, and so can we before claiming anything in the write-up.

The distinction is drawn from the stored payload, not from a config flag:

    payload_jsonb -> raw -> id        Square's own order id     REAL
    payload_jsonb -> raw -> source    "generated" / fake        NOT REAL

So it reflects what is actually in the database. If someone re-seeds and
forgets to re-sync, this says so immediately instead of a demo quietly
narrating generated numbers as live ones.
"""

from __future__ import annotations

import structlog
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session

log = structlog.get_logger("app.api.provenance")

router = APIRouter(tags=["provenance"])

_BY_SOURCE = text(
    """
    SELECT r.name,
           COUNT(*) FILTER (WHERE o.payload_jsonb->'raw'->>'id' IS NOT NULL)
               AS from_pos,
           COUNT(*) FILTER (WHERE o.payload_jsonb->'raw'->>'source' IS NOT NULL)
               AS generated,
           COUNT(*) AS total,
           MAX(o.occurred_at) AS newest
    FROM restaurants r
    LEFT JOIN orders_raw o ON o.restaurant_id = r.id
    GROUP BY r.name
    ORDER BY r.name
    """
)

_CONNECTIONS = text(
    """
    SELECT r.name, p.provider, p.account_id, p.last_synced_at
    FROM pos_connections p
    JOIN restaurants r ON r.id = p.restaurant_id
    ORDER BY r.name
    """
)


@router.get("/data-sources")
async def data_sources(session: AsyncSession = Depends(get_session)) -> dict:
    """Real vs generated, per kitchen, counted from the database."""
    rows = (await session.execute(_BY_SOURCE)).all()
    connections = (await session.execute(_CONNECTIONS)).all()

    per_kitchen = [
        {
            "restaurant": name,
            "orders_from_pos": from_pos,
            "orders_generated": generated,
            "orders_total": total,
            "newest_order": newest.isoformat() if newest else None,
        }
        for name, from_pos, generated, total, newest in rows
    ]
    real = sum(k["orders_from_pos"] for k in per_kitchen)
    generated = sum(k["orders_generated"] for k in per_kitchen)

    return {
        "summary": {
            "orders_from_a_real_pos": real,
            "orders_generated_locally": generated,
        },
        "what_is_real": {
            "menu": "REAL — pushed into each Square catalog, then read back",
            "todays_sales": "REAL — created through the Square Orders API and paid",
            "payments": (
                "REAL when a Prava mandate is bound; the charge response always "
                "names which client ran"
            ),
            "delivery_codes": "REAL — HMAC-keyed, plaintext never stored",
        },
        "what_is_not": {
            "sales_history": (
                "GENERATED. Square's `closed_at` is read-only and calculated "
                "server-side, so historical sales cannot be created there. "
                "Verified 31 Jul: INVALID_VALUE on any attempt to set it."
            ),
            "ingredient_stock": (
                "DECLARED, via POST /stock/count. Square counts sellable items, "
                "not ingredients — it has no concept of a recipe. Verified 31 "
                "Jul against all six sandbox accounts: empty."
            ),
        },
        "pos_connections": [
            {
                "restaurant": name,
                "provider": provider,
                "account_id": account_id,
                "last_synced_at": synced.isoformat() if synced else None,
            }
            for name, provider, account_id, synced in connections
        ],
        "per_kitchen": per_kitchen,
    }
