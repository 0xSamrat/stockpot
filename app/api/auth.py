"""Who is calling?

Before this existed the answer was "whoever the request body claims to be",
which is not authentication. See the adversarial findings in
`app/security/apikeys.py`.

Rule: the caller's identity comes from the API key and NOTHING else. Any
`restaurant_id` in a body is ignored for identity — at most it is checked
against the authenticated one and refused if it disagrees.
"""

from __future__ import annotations

import hmac
import uuid

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.models import Restaurant
from app.security.apikeys import API_KEY_HEADER, restaurant_for_key

SERVICE_KEY_HEADER = "X-Service-Key"
AUTH_USER_HEADER = "X-Auth-User"

UNAUTHORISED = HTTPException(
    status.HTTP_401_UNAUTHORIZED,
    f"a valid {API_KEY_HEADER} header is required",
    headers={"WWW-Authenticate": "ApiKey"},
)


def service_call(service_key: str | None) -> bool:
    """Is this the website's own server, holding the shared secret?

    ⚠️ AN UNSET SECRET MEANS REFUSE. Comparing `None == None` or `"" == ""`
    would turn a missing configuration into "everybody is authorised", which
    is the failure mode this whole function exists to avoid.
    """
    expected = get_settings().service_key
    if not expected or not service_key:
        return False
    return hmac.compare_digest(service_key, expected)


async def service_restaurant(
    session: AsyncSession, service_key: str | None, auth_user: str | None
) -> Restaurant | None:
    """The kitchen owned by this Supabase account, or None.

    ⚠️ NEVER MATCHES AN UNOWNED KITCHEN. All six seeded kitchens have
    `auth_user_id` NULL. A missing or malformed user header returns None
    rather than falling through to a query that could match one of them —
    resolving to a seeded kitchen here would hand a stranger the demo
    kitchen's money.
    """
    if not service_call(service_key) or not auth_user:
        return None
    try:
        user_id = uuid.UUID(auth_user)
    except (ValueError, AttributeError, TypeError):
        return None
    return (
        (
            await session.execute(
                select(Restaurant).where(Restaurant.auth_user_id == user_id)
            )
        )
        .scalars()
        .first()
    )


async def current_restaurant(
    x_api_key: str | None = Header(default=None, alias=API_KEY_HEADER),
    x_service_key: str | None = Header(default=None, alias=SERVICE_KEY_HEADER),
    x_auth_user: str | None = Header(default=None, alias=AUTH_USER_HEADER),
    session: AsyncSession = Depends(get_session),
) -> Restaurant:
    """The authenticated restaurant. Raises 401 if nothing identifies one.

    Two ways in, and only two:

      1. `X-API-Key` — a kitchen's own key. The five demo kitchens, `make
         check` and curl all use this, and it is UNCHANGED.
      2. `X-Service-Key` + `X-Auth-User` — the website's server, having
         already verified the Supabase session with `getUser()`, saying which
         signed-in account this request belongs to.

    Deliberately gives the SAME message whichever failed — telling an attacker
    which one they got wrong is free information.
    """
    restaurant = await restaurant_for_key(session, x_api_key)
    if restaurant is None:
        restaurant = await service_restaurant(session, x_service_key, x_auth_user)
    if restaurant is None:
        raise UNAUTHORISED
    return restaurant


async def optional_restaurant(
    x_api_key: str | None = Header(default=None, alias=API_KEY_HEADER),
    x_service_key: str | None = Header(default=None, alias=SERVICE_KEY_HEADER),
    x_auth_user: str | None = Header(default=None, alias=AUTH_USER_HEADER),
    session: AsyncSession = Depends(get_session),
) -> Restaurant | None:
    """The authenticated restaurant, or None. Never raises.

    For endpoints that must serve a stranger AND an owner — judge mode is the
    only one. A stranger with no account types what they ran out of and watches
    the agents bid, which is on the never-cut list; an owner doing the same
    thing on the same screen should get an auction that belongs to THEM.

    `current_restaurant` cannot do this: it 401s, which would shut the door on
    the stranger. Same two ways in, same order, no exception.
    """
    restaurant = await restaurant_for_key(session, x_api_key)
    if restaurant is None:
        restaurant = await service_restaurant(session, x_service_key, x_auth_user)
    return restaurant


def forbid_impersonation(claimed_id: str | None, actual: Restaurant) -> None:
    """If a body still carries a restaurant_id, it must match the key.

    Kept as a loud 403 rather than silently overriding, so a mis-wired client
    is found in testing instead of quietly acting as the wrong restaurant.
    """
    if claimed_id and str(claimed_id) != str(actual.id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "restaurant_id does not match the authenticated API key",
        )
