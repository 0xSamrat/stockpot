"""Per-restaurant API keys.

ADVERSARIAL FINDING B0, 31 Jul — the worst one found. Before this existed, the
API had NO authentication of any kind, and `restaurant_id` came from the
REQUEST BODY. Demonstrated live against the running app:

    POST /exchange/listings/{id}/bids  {"restaurant_id": "<anyone>"}   -> 201
    POST /exchange/listings/{id}/close                                 -> 200

Anyone could bid as any restaurant, and close any auction early to lock in a
winner. On an exchange that moves money, that is total compromise.

The fix, and the important half is the second line:

  1. Every restaurant holds an API key. Only its HMAC is stored.
  2. **Endpoints use the identity from the key and IGNORE any restaurant_id in
     the body.** A body field that names who you are is not authentication, it
     is a suggestion.

Keys are hashed with the same keyed-HMAC approach as delivery codes, so a
stolen database cannot be turned into working credentials.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Restaurant

log = structlog.get_logger("app.security.apikeys")

API_KEY_PREFIX = "sk_stockpot_"
API_KEY_BYTES = 24
API_KEY_HEADER = "X-API-Key"


class ApiKeyNotConfigured(RuntimeError):
    def __init__(self) -> None:
        super().__init__(
            "ENCRYPTION_KEY is not set, so API keys cannot be hashed safely. "
            "Refusing to fall back to an unkeyed hash."
        )


def _pepper() -> bytes:
    raw = (get_settings().encryption_key or "").strip()
    if not raw:
        raise ApiKeyNotConfigured
    return raw.split(",")[0].strip().encode()


def generate_api_key() -> str:
    """A fresh key. Shown ONCE at issue; only its hash is ever stored."""
    return f"{API_KEY_PREFIX}{secrets.token_urlsafe(API_KEY_BYTES)}"


def hash_api_key(key: str) -> str:
    return hmac.new(_pepper(), key.strip().encode(), hashlib.sha256).hexdigest()


def verify_api_key(key: str, key_hash: str) -> bool:
    """Constant-time. A timing difference here leaks key material."""
    if not key or not key_hash:
        return False
    return hmac.compare_digest(hash_api_key(key), key_hash)


async def issue_api_key(
    session: AsyncSession, *, restaurant_id: uuid.UUID
) -> str | None:
    """Mint and store a key for a restaurant. Returns the plaintext ONCE."""
    restaurant = await session.get(Restaurant, restaurant_id)
    if restaurant is None:
        return None
    key = generate_api_key()
    restaurant.api_key_hash = hash_api_key(key)
    await session.flush()
    # Log that a key was issued, NEVER the key itself.
    log.info("apikey.issued", restaurant_id=str(restaurant_id))
    return key


async def restaurant_for_key(
    session: AsyncSession, key: str | None
) -> Restaurant | None:
    """Resolve a key to its restaurant, or None.

    Compares against every stored hash rather than looking one up by value,
    so the work done is the same whether or not the key exists — no timing
    signal about which restaurants have keys.
    """
    if not key:
        return None
    candidate = hash_api_key(key)
    rows = (
        (
            await session.execute(
                select(Restaurant).where(Restaurant.api_key_hash.is_not(None))
            )
        )
        .scalars()
        .all()
    )
    found = None
    for row in rows:
        if hmac.compare_digest(candidate, row.api_key_hash or ""):
            found = row
    return found
