"""Claiming a kitchen for a signed-up account.

Before this, the website held one API key and used it for every visitor, so
every signed-in account was the SAME kitchen — a new user could see the demo
kitchen's stock, trades and money.

The website calls this once, straight after signup. Everything else about the
five demo kitchens is untouched: they keep `auth_user_id` NULL, keep their own
API keys, and keep trading exactly as they did.

⚠️ IT MUST BE IDEMPOTENT. A retry, a double-click, or a refresh after signup
must not leave one account owning two kitchens. The endpoint checks first and
the `UNIQUE` constraint on `auth_user_id` enforces it underneath, so a race
between two simultaneous calls loses rather than duplicates.
"""

from __future__ import annotations

import uuid

import structlog
from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import (
    AUTH_USER_HEADER,
    SERVICE_KEY_HEADER,
    UNAUTHORISED,
    service_call,
)
from app.db import get_session
from app.models import Restaurant
from app.security.apikeys import issue_api_key

log = structlog.get_logger("app.api.kitchens")

router = APIRouter(prefix="/kitchens", tags=["kitchens"])


class ClaimRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class ClaimResponse(BaseModel):
    restaurant_id: str
    name: str
    # True only the first time. The website uses this to decide whether to
    # show "welcome" or just carry on to the checklist.
    created: bool
    shadow_mode: bool


@router.post("", response_model=ClaimResponse)
async def claim(
    body: ClaimRequest,
    x_service_key: str | None = Header(default=None, alias=SERVICE_KEY_HEADER),
    x_auth_user: str | None = Header(default=None, alias=AUTH_USER_HEADER),
    session: AsyncSession = Depends(get_session),
) -> ClaimResponse:
    """Give this account its kitchen, or hand back the one it already has."""
    if not service_call(x_service_key) or not x_auth_user:
        raise UNAUTHORISED
    try:
        user_id = uuid.UUID(x_auth_user)
    except (ValueError, AttributeError, TypeError):
        raise UNAUTHORISED from None

    existing = (
        (
            await session.execute(
                select(Restaurant).where(Restaurant.auth_user_id == user_id)
            )
        )
        .scalars()
        .first()
    )
    if existing is not None:
        # ⚠️ Do NOT rename. A second call carrying a different name must not
        # rewrite the kitchen out from under someone who has already set up.
        return ClaimResponse(
            restaurant_id=str(existing.id),
            name=existing.name,
            created=False,
            shadow_mode=existing.shadow_mode,
        )

    kitchen = Restaurant(
        name=body.name.strip(),
        auth_user_id=user_id,
        # A brand new kitchen WATCHES before it spends: the agent decides and
        # records, but places no bids until the owner turns it on. That is
        # onboarding step 4 — trust earned in public rather than asked for up
        # front. See app/models/core.py.
        shadow_mode=True,
    )
    session.add(kitchen)
    try:
        await session.flush()
    except IntegrityError:
        # Two signups raced. The UNIQUE constraint won; hand back the row that
        # got there first rather than failing the person's very first click.
        await session.rollback()
        winner = (
            (
                await session.execute(
                    select(Restaurant).where(Restaurant.auth_user_id == user_id)
                )
            )
            .scalars()
            .first()
        )
        if winner is None:
            raise
        return ClaimResponse(
            restaurant_id=str(winner.id),
            name=winner.name,
            created=False,
            shadow_mode=winner.shadow_mode,
        )

    # Its own key, so this kitchen can be driven by curl the same way the
    # seeded ones can. The plaintext is returned once and never stored — the
    # website does not need it, because it uses the service path.
    await issue_api_key(session, restaurant_id=kitchen.id)
    await session.commit()

    log.info("kitchen.claimed", restaurant_id=str(kitchen.id), name=kitchen.name)
    return ClaimResponse(
        restaurant_id=str(kitchen.id),
        name=kitchen.name,
        created=True,
        shadow_mode=kitchen.shadow_mode,
    )
