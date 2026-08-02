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
from decimal import Decimal

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import (
    AUTH_USER_HEADER,
    SERVICE_KEY_HEADER,
    UNAUTHORISED,
    current_restaurant,
    service_call,
)
from app.brain.distance import point_for
from app.db import get_session
from app.models import Restaurant
from app.security.apikeys import issue_api_key

log = structlog.get_logger("app.api.kitchens")

router = APIRouter(prefix="/kitchens", tags=["kitchens"])


class ClaimRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class RenameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class RenameResponse(BaseModel):
    restaurant_id: str
    name: str
    detail: str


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


@router.post("/rename", response_model=RenameResponse)
async def rename(
    body: RenameRequest,
    restaurant: Restaurant = Depends(current_restaurant),
    session: AsyncSession = Depends(get_session),
) -> RenameResponse:
    """Let an owner call their kitchen what it is actually called.

    ⚠️ WHY THIS EXISTS. A new kitchen is named from the email address, so
    signing up as `bombaycanteen@gmail.com` produced "bombaycanteen's Kitchen".
    That name is not private — it is shown to every other kitchen in the market
    and to a stranger using judge mode. Making people live with a mangled email
    address in front of strangers is a poor look for them AND for the demo.

    ⚠️ NOT ON `POST /kitchens`, DELIBERATELY. That endpoint refuses to rename
    on purpose: the website calls it on every page load, and letting it write
    the name would mean a stale browser tab could silently rename a kitchen
    back. Renaming is its own explicit act.

    Uses `current_restaurant`, so it works with a kitchen's own API key AND
    with the website's service path — and either way it can only ever rename
    the caller's own kitchen.
    """
    name = body.name.strip()
    if not name:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "a kitchen needs a name"
        )

    was = restaurant.name
    restaurant.name = name
    await session.commit()

    log.info("kitchen.renamed", restaurant_id=str(restaurant.id), was=was, now=name)
    return RenameResponse(
        restaurant_id=str(restaurant.id),
        name=name,
        detail=f"Your kitchen is now called {name}.",
    )


class LocationRequest(BaseModel):
    """Where a kitchen is, and how far it will travel.

    Every field optional so a screen can save just the radii, or just the
    pin, without having to send back values it did not change.
    """

    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    deliver_radius_m: int | None = Field(default=None, ge=100, le=200_000)
    accept_radius_m: int | None = Field(default=None, ge=100, le=200_000)


class LocationResponse(BaseModel):
    lat: float | None
    lng: float | None
    deliver_radius_m: int
    accept_radius_m: int
    # True once we can actually judge a distance.
    located: bool
    detail: str


@router.get("/location", response_model=LocationResponse)
async def read_location(
    restaurant: Restaurant = Depends(current_restaurant),
) -> LocationResponse:
    return _location_response(restaurant)


@router.post("/location", response_model=LocationResponse)
async def set_location(
    body: LocationRequest,
    restaurant: Restaurant = Depends(current_restaurant),
    session: AsyncSession = Depends(get_session),
) -> LocationResponse:
    """Save where this kitchen is, and how far it will travel.

    ⚠️ CLEARING IS DELIBERATELY IMPOSSIBLE HERE. Every field is optional so a
    screen can send only what changed, which means `None` has to mean "leave
    it alone" rather than "delete it". A kitchen that wants to disappear from
    the map is a different action, and nobody has asked for it.
    """
    if body.lat is not None and body.lng is not None:
        # Both or neither. Half a coordinate is worse than none: it would sit
        # in the database looking set while `point_for` rejects it anyway.
        restaurant.lat = Decimal(str(body.lat))
        restaurant.lng = Decimal(str(body.lng))
    elif (body.lat is None) != (body.lng is None):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "a location needs both a latitude and a longitude",
        )

    if body.deliver_radius_m is not None:
        restaurant.deliver_radius_m = body.deliver_radius_m
    if body.accept_radius_m is not None:
        restaurant.accept_radius_m = body.accept_radius_m

    await session.commit()
    log.info(
        "kitchen.located",
        restaurant_id=str(restaurant.id),
        located=restaurant.lat is not None,
        deliver_radius_m=restaurant.deliver_radius_m,
        accept_radius_m=restaurant.accept_radius_m,
    )
    return _location_response(restaurant)


def _location_response(restaurant: Restaurant) -> LocationResponse:
    located = point_for(restaurant.lat, restaurant.lng) is not None
    return LocationResponse(
        lat=float(restaurant.lat) if restaurant.lat is not None else None,
        lng=float(restaurant.lng) if restaurant.lng is not None else None,
        deliver_radius_m=restaurant.deliver_radius_m,
        accept_radius_m=restaurant.accept_radius_m,
        located=located,
        detail=(
            "Kitchens outside your range will not be offered your food, and "
            "cannot bid on it."
            if located
            else "Without a location we cannot judge distance, so every "
            "kitchen can trade with you — however far away it is."
        ),
    )
