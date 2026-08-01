"""Who is calling?

Before this existed the answer was "whoever the request body claims to be",
which is not authentication. See the adversarial findings in
`app/security/apikeys.py`.

Rule: the caller's identity comes from the API key and NOTHING else. Any
`restaurant_id` in a body is ignored for identity — at most it is checked
against the authenticated one and refused if it disagrees.
"""

from __future__ import annotations

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import Restaurant
from app.security.apikeys import API_KEY_HEADER, restaurant_for_key

UNAUTHORISED = HTTPException(
    status.HTTP_401_UNAUTHORIZED,
    f"a valid {API_KEY_HEADER} header is required",
    headers={"WWW-Authenticate": "ApiKey"},
)


async def current_restaurant(
    x_api_key: str | None = Header(default=None, alias=API_KEY_HEADER),
    session: AsyncSession = Depends(get_session),
) -> Restaurant:
    """The authenticated restaurant. Raises 401 if the key is missing or wrong.

    Deliberately gives the SAME message for "no key" and "bad key" — telling an
    attacker which one they got wrong is free information.
    """
    restaurant = await restaurant_for_key(session, x_api_key)
    if restaurant is None:
        raise UNAUTHORISED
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
