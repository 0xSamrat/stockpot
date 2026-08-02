"""Demo-only helpers. Off unless DEMO_MODE is set.

⚠️ `/demo/keys` hands out every seeded restaurant's API key. That is exactly as
bad as it sounds and it exists for one reason: the handover needs TWO parties
and a demo has ONE browser. Driving both sides from one screen is the only way
to show a buyer and a seller in a 2:30 video.

What it does NOT do is weaken the roles. The page still calls every endpoint
with the correct party's key, so a buyer trying to verify their own code still
gets a 403. The mechanism is real; only the key distribution is a shortcut.

Anywhere that is not a demo: set DEMO_MODE=false and this router 404s.
"""

from __future__ import annotations

import json
from pathlib import Path

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.models import Restaurant
from app.security.apikeys import verify_api_key

log = structlog.get_logger("app.api.demo")

router = APIRouter(prefix="/demo", tags=["demo"])

KEYS_FILE = Path(__file__).resolve().parents[2] / "seeds" / "demo-keys.local.json"


@router.get("/keys")
async def demo_keys(session: AsyncSession = Depends(get_session)) -> dict:
    """Seeded restaurant name -> API key. Written by `make seed`."""
    if not get_settings().demo_mode:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found")
    if not KEYS_FILE.exists():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "no demo keys yet — run `make seed` (keys are hashed in the "
            "database and cannot be recovered afterwards)",
        )
    try:
        keys = json.loads(KEYS_FILE.read_text())
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, f"demo keys unreadable: {exc}"
        ) from exc

    # ⚠️ SERVE ONLY KEYS THAT STILL WORK.
    #
    # This file is the only plaintext copy, and it goes stale the moment the
    # database is re-seeded or ENCRYPTION_KEY is rotated — the hashes move, the
    # file does not. A stale key is not an obvious failure: /demo/keys returns
    # 200, and every button on the deliveries screen then 401s with "a valid
    # X-API-Key header is required", which reads like a bug in the product
    # rather than a bug in the fixture. Found 3 Aug, mid-demo-prep, with all
    # six keys dead. Check them here, where the fix is one command.
    hashes = dict(
        (await session.execute(select(Restaurant.name, Restaurant.api_key_hash))).all()
    )
    live = {
        name: key
        for name, key in keys.items()
        if (h := hashes.get(name)) and verify_api_key(key, h)
    }
    stale = sorted(set(keys) - set(live))
    if stale:
        log.error("demo.keys_stale", stale=stale, live=len(live))
    if not live:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "every demo key in seeds/demo-keys.local.json is stale — the "
            "database was re-seeded or ENCRYPTION_KEY changed after it was "
            "written. Run `make seed` to reissue them.",
        )

    log.warning("demo.keys_served", count=len(live))
    return {
        "keys": live,
        "stale": stale,
        "warning": "DEMO_MODE is on — every API key is public",
    }
