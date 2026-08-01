"""Onboarding step 7 — binding a phone to the RIGHT kitchen.

Before this existed, `app/api/linq_webhooks.py` bound every new phone to
whatever `DEFAULT_RESTAURANT` said. That is fine for one demo and wrong for
user number two: the second kitchen to text would have received the first
kitchen's delivery codes.

⚠️ THIS CODE IS A BEARER TOKEN. Whoever holds it receives that kitchen's
delivery codes and its spending approvals. It is short, it travels over SMS,
and it is typed by hand — so every property below is load-bearing:

  SINGLE USE      burned the moment it binds. A code that works twice lets a
                  second phone attach to the same kitchen.
  ~15 MINUTES     long enough to walk to the counter and text; short enough
                  that a code left on a screen overnight is worthless.
  UNGUESSABLE     `secrets`, never `random`, never sequential, never derived
                  from the restaurant id.
  RATE LIMITED    a short code is brute-forceable no matter how well it is
                  generated. 32^6 is large, but unlimited guesses is not a
                  defence, it is an invitation.
  NEVER DEFAULTS  an unknown code binds NOTHING and says so. Guessing wrong
                  sends one kitchen's delivery codes to another kitchen.

Only the HASH is stored, keyed with the same HMAC pepper as delivery codes and
API keys — a leaked database must not hand over live linking codes.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import urllib.parse
import uuid
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import LinkCode

log = structlog.get_logger("app.onboarding.linking")

TTL_SECONDS = 15 * 60

# Crockford-ish: no I, L, O, U, 0, 1 — so a code read aloud or typed on a phone
# keyboard cannot be misheard or mistyped into a DIFFERENT VALID code.
ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"
LENGTH = 6

# Wrong guesses tolerated per phone number before we stop answering. The
# window is the code lifetime, so a locked-out attacker simply runs out of
# codes to guess at.
MAX_ATTEMPTS_PER_HANDLE = 5

PREFIX = "Stockpot: link my kitchen "


class LinkingError(Exception):
    pass


def generate_code() -> str:
    """Unguessable by construction. `secrets`, not `random`."""
    return "".join(secrets.choice(ALPHABET) for _ in range(LENGTH))


def _pepper() -> bytes:
    raw = (get_settings().encryption_key or "").strip()
    if not raw:
        # Same posture as app/security/apikeys.py: refuse rather than store a
        # guessable digest and pretend it is protected.
        raise LinkingError("ENCRYPTION_KEY is not set — cannot hash linking codes")
    return raw.encode()


def hash_code(code: str) -> str:
    return hmac.new(_pepper(), code.upper().encode(), hashlib.sha256).hexdigest()


def message_body(code: str) -> str:
    return f"{PREFIX}{code}"


def quote(text: str) -> str:
    return urllib.parse.quote(text)


def extract_code(text: str) -> str | None:
    """Pull a code out of whatever the human actually typed.

    Deliberately forgiving about everything EXCEPT the code itself: people
    retype the message, autocorrect capitalises, phones add punctuation. What
    is not forgiven is a wrong code — see `redeem`.
    """
    if not text:
        return None
    cleaned = text.upper().replace("-", "").replace("_", "")
    for raw in cleaned.replace(":", " ").replace(".", " ").replace(",", " ").split():
        token = raw.strip()
        if len(token) == LENGTH and all(c in ALPHABET for c in token):
            return token
    return None


async def issue(session: AsyncSession, *, restaurant_id: uuid.UUID) -> str:
    """Mint a code for one kitchen and return the PLAINTEXT once.

    Any earlier unused code for this kitchen is destroyed. Two live codes mean
    two phones could attach, and the owner only ever sees the newest.
    """
    await session.execute(
        delete(LinkCode).where(LinkCode.restaurant_id == restaurant_id)
    )
    code = generate_code()
    session.add(
        LinkCode(
            restaurant_id=restaurant_id,
            code_hash=hash_code(code),
            expires_at=datetime.now(UTC) + timedelta(seconds=TTL_SECONDS),
        )
    )
    await session.flush()
    # Note THAT one was issued. Never WHAT it was.
    log.info("linking.code_issued", restaurant_id=str(restaurant_id))
    return code


async def redeem(
    session: AsyncSession, *, code: str, handle: str, now: datetime | None = None
) -> uuid.UUID | None:
    """Return the restaurant this code belongs to, and burn it.

    None means "no", for every reason: unknown, expired, already used, or the
    handle has guessed too many times. The caller must NOT fall back to a
    default restaurant — that is precisely the bug this module exists to fix.
    """
    now = now or datetime.now(UTC)

    if await attempts_exhausted(session, handle=handle, now=now):
        log.warning("linking.rate_limited", handle=_redact(handle))
        return None

    row = (
        await session.execute(
            select(LinkCode).where(LinkCode.code_hash == hash_code(code))
        )
    ).scalar_one_or_none()

    if row is None or row.used_at is not None or row.expires_at <= now:
        await _record_failure(session, handle=handle, now=now)
        log.info(
            "linking.rejected",
            handle=_redact(handle),
            reason=(
                "unknown"
                if row is None
                else "already_used"
                if row.used_at
                else "expired"
            ),
        )
        return None

    row.used_at = now
    row.used_by_handle = handle
    await session.flush()
    log.info(
        "linking.code_redeemed",
        restaurant_id=str(row.restaurant_id),
        handle=_redact(handle),
    )
    return row.restaurant_id


async def attempts_exhausted(
    session: AsyncSession, *, handle: str, now: datetime | None = None
) -> bool:
    now = now or datetime.now(UTC)
    since = now - timedelta(seconds=TTL_SECONDS)
    from sqlalchemy import func

    failures = (
        await session.execute(
            select(func.count())
            .select_from(LinkCode)
            .where(
                LinkCode.failed_by_handle == handle,
                LinkCode.last_failed_at >= since,
            )
        )
    ).scalar_one()
    return failures >= MAX_ATTEMPTS_PER_HANDLE


async def _record_failure(session: AsyncSession, *, handle: str, now: datetime) -> None:
    """A wrong guess is stored against the HANDLE, not the code — the whole
    point is that the guesser does not know a real code."""
    session.add(
        LinkCode(
            restaurant_id=None,
            code_hash=f"failed-{secrets.token_hex(16)}",
            expires_at=now,
            failed_by_handle=handle,
            last_failed_at=now,
        )
    )
    await session.flush()


async def purge_expired(session: AsyncSession, *, now: datetime | None = None) -> int:
    """Housekeeping. Expired codes and old failures carry no value and should
    not accumulate."""
    now = now or datetime.now(UTC)
    result = await session.execute(
        delete(LinkCode).where(LinkCode.expires_at <= now - timedelta(hours=1))
    )
    return result.rowcount or 0


def _redact(handle: str) -> str:
    return f"{handle[:3]}…{handle[-2:]}" if len(handle) > 6 else "…"
