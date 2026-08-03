"""Linq posts here: inbound texts, and the 👍 that approves a payment.

THREE THINGS THIS MUST GET RIGHT.

1. **The signature.** Standard Webhooks: HMAC-SHA256 over the literal string
   `{webhook-id}.{webhook-timestamp}.{body}`, base64, sent as `v1,<sig>`. The
   secret arrives as `whsec_<base64>` and the `whsec_` prefix is STRIPPED and
   the rest base64-DECODED to get the key bytes. Signing the prefixed string,
   or the base64 text rather than its decoded bytes, produces a value that is
   wrong in a way that looks exactly like a wrong secret.

2. **The raw body.** Signed over the bytes Linq sent. Re-serialising the parsed
   JSON reorders keys and changes whitespace, so the digest never matches and
   every genuine webhook is rejected.

3. **Replays.** Delivery is at-least-once with 10 retries over ~25 minutes.
   Deduping on `event_id` is not optional — without it one 👍 could approve,
   then approve again, then approve again.

⚠️ ALWAYS 200 ON A SIGNED EVENT WE SIMPLY DO NOT CARE ABOUT. A 4xx/5xx makes
Linq retry for 25 minutes. Unknown event types are acknowledged, not refused.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
import uuid

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import approvals
from app.clients.linq.base import (
    ID_HEADER,
    SIGNATURE_HEADER,
    TIMESTAMP_HEADER,
    classify_reaction,
    classify_reply,
)
from app.config import get_settings
from app.db import get_session
from app.models import OwnerContact, Restaurant
from app.onboarding import linking

log = structlog.get_logger("app.api.linq")

router = APIRouter(prefix="/webhooks", tags=["webhooks"])

# Standard Webhooks: reject anything older than five minutes, so a captured
# request cannot be replayed back at us tomorrow.
MAX_AGE_SECONDS = 300


# ⚠️ DEMO ONLY, AND OFF UNLESS ASKED FOR.
#
# When set, a phone that texts us with NO valid linking code is bound to this
# restaurant by name. That is convenient for a single-kitchen demo and utterly
# wrong for anyone else: the second kitchen to text would receive the first
# kitchen's delivery codes and spending approvals.
#
# Unset (the default) an unknown code binds NOTHING and we say so. See
# app/onboarding/linking.py.
def _demo_fallback_name() -> str | None:
    return get_settings().linq_default_restaurant or None


# Linq's own opt-out words. Their docs are explicit that they do NOT suppress
# sends for us — honouring these is our job, and matching is exact.
STOP_WORDS = {"stop", "unsubscribe", "optout", "cancel", "end", "quit"}
START_WORDS = {"start", "optin", "unstop"}

_seen_events: dict[str, float] = {}
_SEEN_TTL = 3600.0


def already_seen(event_id: str, *, now: float | None = None) -> bool:
    """In-process replay guard, keyed on Linq's `event_id`.

    In memory on purpose: the window that matters is ~25 minutes of retries,
    a restart during a demo is a bigger problem than a duplicate 👍, and this
    keeps a hot path off the database. `resolve()` is idempotent anyway — the
    first answer stands — so this is belt AND braces.
    """
    now = now or time.time()
    for key, seen_at in list(_seen_events.items()):
        if now - seen_at > _SEEN_TTL:
            _seen_events.pop(key, None)
    if event_id in _seen_events:
        return True
    _seen_events[event_id] = now
    return False


def is_signature_valid(
    *, secret: str, webhook_id: str, timestamp: str, raw_body: bytes, signature: str
) -> bool:
    """Standard Webhooks verification. See the module docstring for the traps."""
    if not (secret and webhook_id and timestamp and signature):
        return False

    try:
        age = abs(time.time() - int(timestamp))
    except ValueError:
        return False
    if age > MAX_AGE_SECONDS:
        log.warning("linq.webhook_too_old", age_seconds=age)
        return False

    key = secret.removeprefix("whsec_")
    try:
        key_bytes = base64.b64decode(key)
    except Exception:  # noqa: BLE001 - a malformed secret is just invalid
        return False

    signed = f"{webhook_id}.{timestamp}.".encode() + raw_body
    expected = base64.b64encode(hmac.new(key_bytes, signed, hashlib.sha256).digest())

    # The header may carry several space-separated versioned signatures.
    for candidate in signature.split():
        _, _, value = candidate.partition(",")
        if value and hmac.compare_digest(expected.decode(), value):
            return True
    return False


@router.post("/linq")
async def linq_webhook(
    request: Request, session: AsyncSession = Depends(get_session)
) -> dict:
    settings = get_settings()
    raw_body = await request.body()  # BEFORE parsing. See the module docstring.

    if settings.linq_webhook_secret:
        if not is_signature_valid(
            secret=settings.linq_webhook_secret,
            webhook_id=request.headers.get(ID_HEADER, ""),
            timestamp=request.headers.get(TIMESTAMP_HEADER, ""),
            raw_body=raw_body,
            signature=request.headers.get(SIGNATURE_HEADER, ""),
        ):
            log.warning("linq.bad_signature")
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad signature")
    else:
        log.warning("linq.webhook_unverified — LINQ_WEBHOOK_SECRET is not set")

    try:
        event = await request.json()
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "body is not JSON") from exc

    event_id = event.get("event_id", "")
    event_type = event.get("event_type", "")
    if event_id and already_seen(event_id):
        log.info("linq.replay_ignored", event_id=event_id, event_type=event_type)
        return {"status": "duplicate", "event_type": event_type}

    data = event.get("data") or {}

    if event_type == "message.received":
        return await _on_message(session, data)
    if event_type == "reaction.added":
        return await _on_reaction(session, data)

    # Signed, understood, and irrelevant. 200 so Linq stops retrying.
    log.info("linq.ignored", event_type=event_type)
    return {"status": "ignored", "event_type": event_type}


async def _on_message(session: AsyncSession, data: dict) -> dict:
    """Someone texted us. This is also how a handle first becomes known."""
    handle = (data.get("sender_handle") or {}).get("handle", "")
    chat_id = (data.get("chat") or {}).get("id")
    service = data.get("service")
    text = " ".join(
        part.get("value", "")
        for part in (data.get("parts") or [])
        if part.get("type") == "text"
    ).strip()

    if not handle:
        return {"status": "ignored", "reason": "no sender handle"}

    contact = await _bind(
        session, handle=handle, chat_id=chat_id, service=service, text=text
    )
    if contact is None:
        # No valid linking code. 200 so Linq stops retrying, and a reply the
        # human can act on — never a silent drop, and never a guess.
        await session.commit()
        return {
            "status": "not_linked",
            "reply": (
                "I do not recognise that code. Open Stockpot on the web, tap "
                "\u201clink my phone\u201d and text me the code it shows."
            ),
        }

    word = text.strip().lower()

    if word in STOP_WORDS:
        contact.opted_out_at = _now()
        await session.commit()
        log.info("linq.opted_out", handle=_redact(handle))
        return {"status": "opted_out"}

    if word in START_WORDS:
        contact.opted_out_at = None
        await session.commit()
        log.info("linq.opted_in", handle=_redact(handle))
        return {"status": "opted_in"}

    # Does this answer an open question?
    answer = classify_reply(text)
    if answer is not None:
        pending = await approvals.newest_pending_for_handle(
            session, restaurant_id=contact.restaurant_id
        )
        if pending is not None:
            await approvals.resolve(
                session, approval_id=pending.id, approved=answer, source="text"
            )
            await session.commit()
            return {
                "status": "answered",
                "approval_id": str(pending.id),
                "approved": answer,
            }

    await session.commit()
    log.info(
        "linq.message_received",
        handle=_redact(handle),
        chars=len(text),
        service=service,
    )
    return {"status": "ok", "bound_to": str(contact.restaurant_id)}


async def _on_reaction(session: AsyncSession, data: dict) -> dict:
    """A tapback. 👍 approves the message it landed on."""
    if data.get("is_from_me"):
        return {"status": "ignored", "reason": "our own reaction"}

    answer = classify_reaction(data.get("reaction_type", ""), data.get("custom_emoji"))
    if answer is None:
        log.info("linq.reaction_not_a_vote", reaction=data.get("reaction_type"))
        return {"status": "ignored", "reason": "not a yes or a no"}

    message_id = data.get("message_id", "")
    resolved = await approvals.resolve_by_message(
        session, linq_message_id=message_id, approved=answer, source="tapback"
    )
    if resolved is None:
        log.info("linq.reaction_no_approval", message_id=message_id)
        return {"status": "ignored", "reason": "no approval for that message"}

    await session.commit()
    log.info(
        "linq.approval_by_tapback",
        approval_id=str(resolved.id),
        status=resolved.status,
    )
    return {
        "status": "answered",
        "approval_id": str(resolved.id),
        "approved": answer,
    }


async def _bind(
    session: AsyncSession,
    *,
    handle: str,
    chat_id: str | None,
    service: str | None,
    text: str,
) -> OwnerContact | None:
    """Attach a phone to a kitchen. None means we refused, deliberately.

    Inbound-first is what makes this consent: we only learn a handle because
    its owner chose to text us. The LINKING CODE is what makes it correct —
    it says WHICH kitchen, instead of us guessing.
    """
    contact = (
        await session.execute(select(OwnerContact).where(OwnerContact.handle == handle))
    ).scalar_one_or_none()

    if contact is not None:
        if chat_id and not contact.chat_id:
            contact.chat_id = chat_id
        if service and not contact.service:
            contact.service = service

        # ⚠️ A CODE MUST STILL BE ABLE TO MOVE THIS PHONE.
        #
        # This used to return here, before ever reading the message. So a
        # handle belonged permanently to the first kitchen that claimed it, and
        # somebody linking the same phone to a second kitchen texted their code
        # into silence — not refused with a reason, which would at least have
        # been visible on screen. Ignored, while the setup page waited for ever.
        #
        # A linking code is explicit consent naming one kitchen, readable only
        # from that kitchen's own screen. That is the same bar the first link
        # had to clear, so honouring it here is no weaker than the original
        # binding. A wrong or expired code moves nothing: taking an owner's
        # alerts away over a typo would be far worse than refusing.
        moved = None
        if (code := linking.extract_code(text)) is not None:
            moved = await linking.redeem(session, code=code, handle=handle)
        if moved is not None and moved != contact.restaurant_id:
            log.info(
                "linking.moved",
                handle=_redact(handle),
                to_restaurant=str(moved),
            )
            contact.restaurant_id = moved
            contact.verified_at = _now()

        await session.flush()
        return contact

    code = linking.extract_code(text)
    restaurant_id: uuid.UUID | None = None

    if code:
        restaurant_id = await linking.redeem(session, code=code, handle=handle)
        if restaurant_id is None:
            # Unknown, expired, already used, or too many guesses. Bind
            # NOTHING. Falling back to a default here is exactly how one
            # kitchen's delivery codes reach another kitchen's phone.
            log.warning("linking.refused", handle=_redact(handle))
            return None

    if restaurant_id is None:
        fallback = _demo_fallback_name()
        if not fallback:
            log.info("linking.no_code", handle=_redact(handle))
            return None
        restaurant = (
            (
                await session.execute(
                    select(Restaurant)
                    .where(Restaurant.name == fallback)
                    .order_by(Restaurant.created_at.desc())
                    .limit(1)
                )
            )
            .scalars()
            .first()
        )
        if restaurant is None:
            log.warning("linking.demo_fallback_missing", name=fallback)
            return None
        log.warning(
            "linking.demo_fallback_used",
            handle=_redact(handle),
            restaurant=fallback,
            note="LINQ_DEFAULT_RESTAURANT is set — never do this in production",
        )
        restaurant_id = restaurant.id

    contact = OwnerContact(
        restaurant_id=restaurant_id,
        handle=handle,
        chat_id=chat_id,
        service=service,
        verified_at=_now(),
    )
    session.add(contact)
    await session.flush()
    log.info("linking.contact_bound", handle=_redact(handle))
    return contact


def _now():
    from datetime import UTC, datetime

    return datetime.now(UTC)


def _redact(handle: str) -> str:
    return f"{handle[:3]}…{handle[-2:]}" if len(handle) > 6 else "…"


def _reset_seen_for_tests() -> None:
    _seen_events.clear()


__all__ = [
    "already_seen",
    "is_signature_valid",
    "router",
    "_reset_seen_for_tests",
]
