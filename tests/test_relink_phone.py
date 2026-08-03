"""A linking code must be able to MOVE a phone to another kitchen.

Samrat, on production, at 4am: he had linked his phone to one kitchen earlier
in the day, then signed up a second kitchen and tried to link the same phone to
it. The page sat on "Waiting for your message…" for ever.

`_bind` returned the existing contact the moment it recognised the handle —
before it ever looked at the code. So a phone belonged permanently to the first
kitchen that claimed it, and every later attempt was silently ignored. Not
refused with a reason, which would at least have been visible. Ignored.

A linking code is explicit consent naming one kitchen: you can only read it off
that kitchen's own screen, which is the same bar the first link had to clear.
Honouring it is therefore no weaker than the original binding — and refusing to
honour it, silently, is the bug.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.api.linq_webhooks import _bind
from app.models import OwnerContact, Restaurant
from app.onboarding import linking

HANDLE = "+919876500011"


async def _kitchen(db_session, name: str) -> Restaurant:
    r = Restaurant(name=name, auto_threshold_minor=100_000)
    db_session.add(r)
    await db_session.flush()
    return r


@pytest.fixture
async def kitchens(db_session):
    first = await _kitchen(db_session, "First Kitchen")
    second = await _kitchen(db_session, "Second Kitchen")
    db_session.add(
        OwnerContact(
            restaurant_id=first.id,
            handle=HANDLE,
            service="SMS",
            verified_at=datetime.now(UTC),
        )
    )
    await db_session.flush()
    return first, second


async def _contact(db_session) -> OwnerContact:
    return (
        await db_session.execute(
            select(OwnerContact).where(OwnerContact.handle == HANDLE)
        )
    ).scalar_one()


async def test_a_code_moves_an_already_linked_phone(db_session, kitchens):
    """THE REGRESSION. Same phone, second kitchen, valid code — it must move."""
    _first, second = kitchens
    code = await linking.issue(db_session, restaurant_id=second.id)

    result = await _bind(
        db_session, handle=HANDLE, chat_id="c1", service="SMS", text=code
    )

    assert result is not None
    assert (await _contact(db_session)).restaurant_id == second.id, (
        "the phone stayed with the first kitchen — the second kitchen's setup "
        "screen will wait for ever"
    )


async def test_a_plain_message_leaves_the_link_alone(db_session, kitchens):
    """No code, no move. Answering "YES" to an approval must not re-bind."""
    first, _second = kitchens

    await _bind(db_session, handle=HANDLE, chat_id="c1", service="SMS", text="YES")

    assert (await _contact(db_session)).restaurant_id == first.id


async def test_a_wrong_code_does_not_move_it_either(db_session, kitchens):
    """⚠️ A BAD GUESS MUST NOT DETACH A WORKING PHONE. Refusing to move is
    right; unbinding it would take an owner's alerts away on a typo."""
    first, _second = kitchens

    await _bind(db_session, handle=HANDLE, chat_id="c1", service="SMS", text="ZZZZZZ")

    assert (await _contact(db_session)).restaurant_id == first.id


async def test_re_texting_its_own_kitchen_s_code_is_harmless(db_session, kitchens):
    first, _second = kitchens
    code = await linking.issue(db_session, restaurant_id=first.id)

    await _bind(db_session, handle=HANDLE, chat_id="c1", service="SMS", text=code)

    assert (await _contact(db_session)).restaurant_id == first.id
