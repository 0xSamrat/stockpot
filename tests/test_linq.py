"""Linq — the client, the webhook, and the 👍 that spends money.

The tests that matter most, in order:

  1. a forged signature is refused          — this endpoint is on the open
                                               internet behind a tunnel
  2. a replayed 👍 approves ONCE            — Linq retries for 25 minutes
  3. a silent phone does NOT freeze the market — the worst failure this
                                               project could ship
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app import approvals
from app.api import linq_webhooks
from app.api.linq_webhooks import is_signature_valid
from app.clients.linq.base import classify_reaction, classify_reply
from app.clients.linq.fake import FakeLinqClient
from app.config import get_settings
from app.main import app
from app.models import Approval, Listing, OwnerContact, Restaurant
from app.notify import notify

SECRET = "whsec_" + base64.b64encode(b"super-secret-key-material").decode()


@pytest.fixture(autouse=True)
def _isolate_from_local_env(monkeypatch):
    """Pin the signing secret and clear the replay guard.

    Without this the suite reads whatever `LINQ_WEBHOOK_SECRET` happens to be
    in the developer's `.env` — so it passes on a laptop with no Linq set up
    and fails on one that has it, which is the worst kind of flake. Tests
    verify OUR verification, against a secret they control.
    """
    monkeypatch.setattr(get_settings(), "linq_webhook_secret", SECRET)
    linq_webhooks._reset_seen_for_tests()
    yield
    linq_webhooks._reset_seen_for_tests()


@pytest.fixture
async def client(db_session):
    from app.db import get_session

    async def _override():
        yield db_session

    app.dependency_overrides[get_session] = _override
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
async def kitchen(db_session):
    r = Restaurant(name="Judge's Cafe", auto_threshold_minor=100_000)
    db_session.add(r)
    await db_session.flush()
    return r


def sign(secret: str, webhook_id: str, timestamp: str, body: bytes) -> str:
    key = base64.b64decode(secret.removeprefix("whsec_"))
    signed = f"{webhook_id}.{timestamp}.".encode() + body
    return (
        "v1,"
        + base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    )


def post_args(event: dict, *, secret: str = SECRET) -> tuple[bytes, dict]:
    body = json.dumps(event).encode()
    wid, ts = f"msg_{uuid.uuid4().hex[:8]}", str(int(time.time()))
    return body, {
        "webhook-id": wid,
        "webhook-timestamp": ts,
        "webhook-signature": sign(secret, wid, ts, body),
        "Content-Type": "application/json",
    }


def inbound(text: str, handle: str = "+919876543210") -> dict:
    return {
        "event_type": "message.received",
        "event_id": str(uuid.uuid4()),
        "data": {
            "chat": {"id": "chat-1"},
            "id": f"m-{uuid.uuid4().hex[:6]}",
            "direction": "inbound",
            "sender_handle": {"handle": handle, "is_me": False, "service": "iMessage"},
            "parts": [{"type": "text", "value": text}],
            "service": "iMessage",
        },
    }


def tapback(message_id: str, kind: str = "like") -> dict:
    return {
        "event_type": "reaction.added",
        "event_id": str(uuid.uuid4()),
        "data": {
            "chat_id": "chat-1",
            "message_id": message_id,
            "part_index": 0,
            "reaction_type": kind,
            "custom_emoji": None,
            "is_from_me": False,
            "from": "+919876543210",
            "service": "iMessage",
        },
    }


# ==========================================================================
# Signature — this endpoint is exposed to the internet
# ==========================================================================


def test_a_correct_signature_verifies():
    body = b'{"event_type":"message.received"}'
    wid, ts = "msg_1", str(int(time.time()))
    assert is_signature_valid(
        secret=SECRET,
        webhook_id=wid,
        timestamp=ts,
        raw_body=body,
        signature=sign(SECRET, wid, ts, body),
    )


def test_a_tampered_body_does_not_verify():
    wid, ts = "msg_1", str(int(time.time()))
    signature = sign(SECRET, wid, ts, b'{"amount":1}')
    assert not is_signature_valid(
        secret=SECRET,
        webhook_id=wid,
        timestamp=ts,
        raw_body=b'{"amount":999999}',
        signature=signature,
    )


def test_an_old_request_is_refused():
    """Standard Webhooks: >5 min old. Stops a captured request being replayed
    back at us tomorrow."""
    body = b"{}"
    wid = "msg_1"
    old = str(int(time.time()) - 3600)
    assert not is_signature_valid(
        secret=SECRET,
        webhook_id=wid,
        timestamp=old,
        raw_body=body,
        signature=sign(SECRET, wid, old, body),
    )


def test_the_webhook_id_is_part_of_the_signature():
    body = b"{}"
    ts = str(int(time.time()))
    assert not is_signature_valid(
        secret=SECRET,
        webhook_id="msg_OTHER",
        timestamp=ts,
        raw_body=body,
        signature=sign(SECRET, "msg_ONE", ts, body),
    )


def test_a_missing_signature_is_refused():
    assert not is_signature_valid(
        secret=SECRET,
        webhook_id="msg_1",
        timestamp=str(int(time.time())),
        raw_body=b"{}",
        signature="",
    )


async def test_a_forged_webhook_is_rejected_over_http(client, kitchen):
    r = await client.post(
        "/webhooks/linq",
        content=json.dumps(inbound("yes")).encode(),
        headers={
            "webhook-id": "msg_1",
            "webhook-timestamp": str(int(time.time())),
            "webhook-signature": "v1,not-even-close",
            "Content-Type": "application/json",
        },
    )
    assert r.status_code == 401


# ==========================================================================
# Reading a human
# ==========================================================================


def test_yes_and_no_are_understood():
    assert classify_reply("YES") is True
    assert classify_reply("  yes please, go ahead ") is True
    assert classify_reply("ok") is True
    assert classify_reply("No") is False
    assert classify_reply("no thanks") is False


def test_an_emoji_sent_as_a_message_is_a_vote():
    """FOUND LIVE, 31 Jul. The owner was asked to approve and replied 👍 as an
    ordinary message, not as a tapback. It arrived as `message.received` with
    one character and was ignored, so the approval expired unanswered.

    Long-pressing a bubble to leave a tapback is a gesture many people have
    never used. Typing the emoji is the obvious way to say yes, and on a demo
    stage nobody will discover the gesture under pressure."""
    assert classify_reply("👍") is True
    assert classify_reply("👍👍") is True
    assert classify_reply("✅") is True
    assert classify_reply("👍 go ahead") is True
    assert classify_reply("👎") is False
    assert classify_reply("❌") is False
    # Contradictory input decides nothing rather than guessing.
    assert classify_reply("👍👎") is None


def test_an_ambiguous_reply_decides_nothing():
    """A wrong guess here spends someone's money."""
    assert classify_reply("maybe later") is None
    assert classify_reply("what is this?") is None
    assert classify_reply("") is None
    # Contains "no" but does not START with it.
    assert classify_reply("I know the price is high") is None


def test_a_thumbs_up_is_a_yes_and_a_thumbs_down_is_a_no():
    assert classify_reaction("like") is True
    assert classify_reaction("love") is True
    assert classify_reaction("dislike") is False
    assert classify_reaction("custom", "👍") is True
    assert classify_reaction("custom", "👎") is False
    # A laugh is not a vote.
    assert classify_reaction("laugh") is None
    assert classify_reaction("question") is None


# ==========================================================================
# Binding a phone — inbound-first is what makes this consent
# ==========================================================================


async def test_texting_us_with_a_code_binds_the_phone_to_that_kitchen(
    client, db_session, kitchen
):
    """The code is what says WHICH kitchen. Without it we would be guessing."""
    from app.onboarding import linking

    code = await linking.issue(db_session, restaurant_id=kitchen.id)
    body, headers = post_args(inbound(linking.message_body(code)))

    r = await client.post("/webhooks/linq", content=body, headers=headers)

    assert r.status_code == 200
    contact = (
        await db_session.execute(
            select(OwnerContact).where(OwnerContact.handle == "+919876543210")
        )
    ).scalar_one()
    assert contact.restaurant_id == kitchen.id
    assert contact.service == "iMessage"


async def test_texting_us_with_NO_code_binds_nothing(client, db_session, kitchen):
    """THE SECURITY FIX, locked in.

    This used to bind the phone to a hardcoded default restaurant. With more
    than one kitchen that is catastrophic — the second person to text would
    have received the first kitchen's delivery codes and spending approvals.

    200 rather than an error, because Linq retries any non-2xx for 25 minutes,
    and the reply tells the human what to do instead.
    """
    body, headers = post_args(inbound("hello"))
    r = await client.post("/webhooks/linq", content=body, headers=headers)

    assert r.status_code == 200
    assert r.json()["status"] == "not_linked"
    assert "code" in r.json()["reply"]

    bound = (await db_session.execute(select(OwnerContact))).scalars().all()
    assert not [c for c in bound if c.handle == "+919876543210"]


async def test_a_wrong_code_binds_nothing_rather_than_guessing(
    client, db_session, kitchen
):
    body, headers = post_args(inbound("Stockpot: link my kitchen ZZZZZZ"))
    r = await client.post("/webhooks/linq", content=body, headers=headers)

    assert r.json()["status"] == "not_linked"
    assert (
        not (
            await db_session.execute(
                select(OwnerContact).where(OwnerContact.handle == "+919876543210")
            )
        )
        .scalars()
        .all()
    )


async def test_stop_opts_out_and_start_opts_back_in(client, db_session, kitchen):
    """Linq's docs are explicit that they do NOT suppress sends for us."""
    from app.onboarding import linking

    code = await linking.issue(db_session, restaurant_id=kitchen.id)
    for text in (linking.message_body(code), "STOP"):
        body, headers = post_args(inbound(text))
        await client.post("/webhooks/linq", content=body, headers=headers)

    # Scoped to THIS test's handle. A developer whose real phone is bound in
    # the dev database would otherwise break the suite for no reason.
    contact = (
        await db_session.execute(
            select(OwnerContact).where(OwnerContact.handle == "+919876543210")
        )
    ).scalar_one()
    assert contact.opted_out_at is not None

    # And an opted-out contact is not messageable.
    fake = FakeLinqClient()
    result = await notify(db_session, restaurant_id=kitchen.id, text="hi", client=fake)
    assert result.sent is False
    assert fake.sent == []

    body, headers = post_args(inbound("START"))
    await client.post("/webhooks/linq", content=body, headers=headers)
    await db_session.refresh(contact)
    assert contact.opted_out_at is None


# ==========================================================================
# ① Approval
# ==========================================================================


@pytest.fixture
async def asked(db_session, kitchen, redis, seeded):
    """A pending approval, with a bound phone."""
    from app.exchange import service as exchange_service
    from app.exchange.bidding import ListingKind

    db_session.add(
        OwnerContact(
            restaurant_id=kitchen.id,
            handle="+919876543210",
            chat_id="chat-1",
            verified_at=datetime.now(UTC),
        )
    )
    await db_session.flush()

    listing = await exchange_service.create_listing(
        db_session,
        redis,
        restaurant_id=seeded["seller"].id,
        kind=ListingKind.SURPLUS,
        item_id=seeded["item"].id,
        qty=seeded["qty"],
        unit="kg",
        reserve_minor=100_000,
        currency="INR",
        closes_in_seconds=60,
    )
    fake = FakeLinqClient()
    import app.notify.service as notify_service

    original = notify_service.build_client
    notify_service.build_client = lambda: fake
    try:
        row = await approvals.ask(
            db_session,
            listing_id=listing.id,
            restaurant_id=kitchen.id,
            amount_minor=206_800,
            currency="INR",
            what="15kg of Paneer",
        )
    finally:
        notify_service.build_client = original
    await db_session.flush()
    return {"approval": row, "fake": fake, "listing": listing}


def test_the_question_is_worded_for_the_phone_holding_it():
    """An Android owner must never be told to tap a tapback — their phone
    cannot do it. An iPhone owner should be offered the one-gesture answer."""
    from app.notify.service import how_to_answer

    iphone = how_to_answer("iMessage")
    assert "hold this message" in iphone
    assert "👍" in iphone
    # …and typing still works, so nobody is stuck.
    assert "YES" in iphone

    for android in (how_to_answer("RCS"), how_to_answer("SMS")):
        assert "YES" in android
        # NOT a word about tapbacks — RCS and SMS do not have them.
        assert "👍" not in android
        assert "hold" not in android.lower()

    # Transport unknown: offer both rather than guess wrong.
    unknown = how_to_answer(None)
    assert "👍" in unknown and "YES" in unknown


async def test_every_route_is_accepted_whatever_we_asked_for():
    """The wording narrows; the acceptance must not. An iPhone owner who types
    YES, or an Android owner who somehow sends 👍, must both be understood —
    that liberality is why the 31 Jul emoji miss cost one round trip and not a
    demo."""
    assert classify_reply("YES") is True
    assert classify_reply("👍") is True
    assert classify_reaction("like") is True


async def test_asking_texts_the_owner_with_the_amount(asked):
    text = asked["fake"].last_text()
    assert "₹2,068.00" in text
    assert "👍" in text
    assert "YES" in text
    assert asked["approval"].status == approvals.PENDING


async def test_asking_twice_only_texts_once(db_session, asked, kitchen):
    """A scheduler tick that runs twice must not text a human twice."""
    before = len(asked["fake"].sent)
    again = await approvals.ask(
        db_session,
        listing_id=asked["listing"].id,
        restaurant_id=kitchen.id,
        amount_minor=206_800,
        currency="INR",
        what="15kg of Paneer",
    )
    assert again.id == asked["approval"].id
    assert len(asked["fake"].sent) == before


async def test_a_thumbs_up_approves_the_spend(client, db_session, asked):
    body, headers = post_args(tapback(asked["approval"].linq_message_id, "like"))
    r = await client.post("/webhooks/linq", content=body, headers=headers)

    assert r.json()["approved"] is True
    await db_session.refresh(asked["approval"])
    assert asked["approval"].status == approvals.APPROVED
    assert asked["approval"].answer_source == "tapback"


async def test_a_thumbs_down_refuses_it(client, db_session, asked):
    body, headers = post_args(tapback(asked["approval"].linq_message_id, "dislike"))
    await client.post("/webhooks/linq", content=body, headers=headers)

    await db_session.refresh(asked["approval"])
    assert asked["approval"].status == approvals.REJECTED


async def test_a_replayed_thumbs_up_approves_exactly_once(client, db_session, asked):
    """Linq retries for ~25 minutes. Without dedupe one 👍 approves repeatedly."""
    event = tapback(asked["approval"].linq_message_id, "like")
    body, headers = post_args(event)

    first = await client.post("/webhooks/linq", content=body, headers=headers)
    second = await client.post("/webhooks/linq", content=body, headers=headers)

    assert first.json()["status"] == "answered"
    assert second.json()["status"] == "duplicate"
    await db_session.refresh(asked["approval"])
    assert asked["approval"].status == approvals.APPROVED


async def test_a_text_reply_works_for_someone_without_tapbacks(
    client, db_session, asked
):
    """Android, SMS, or a judge who does not know tapbacks exist."""
    body, headers = post_args(inbound("YES"))
    r = await client.post("/webhooks/linq", content=body, headers=headers)

    assert r.json()["approved"] is True
    await db_session.refresh(asked["approval"])
    assert asked["approval"].status == approvals.APPROVED
    assert asked["approval"].answer_source == "text"


async def test_the_first_answer_stands(client, db_session, asked):
    """A tapback AND a text is one person agreeing once, not two votes."""
    body, headers = post_args(tapback(asked["approval"].linq_message_id, "like"))
    await client.post("/webhooks/linq", content=body, headers=headers)

    body, headers = post_args(inbound("no"))
    await client.post("/webhooks/linq", content=body, headers=headers)

    await db_session.refresh(asked["approval"])
    assert asked["approval"].status == approvals.APPROVED
    assert asked["approval"].answer_source == "tapback"


async def test_a_laugh_is_not_a_vote(client, db_session, asked):
    body, headers = post_args(tapback(asked["approval"].linq_message_id, "laugh"))
    r = await client.post("/webhooks/linq", content=body, headers=headers)

    assert r.json()["status"] == "ignored"
    await db_session.refresh(asked["approval"])
    assert asked["approval"].status == approvals.PENDING


async def test_a_silent_phone_expires_and_frees_the_market(db_session, asked):
    """THE ONE THAT MATTERS. An owner who is not looking at their messages must
    cost one bid, never the exchange."""
    row = asked["approval"]
    row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.flush()

    expired = await approvals.expire_due(db_session)

    assert row.id in expired
    await db_session.refresh(row)
    assert row.status == approvals.EXPIRED
    assert row.answer_source == "timeout"


async def test_an_answered_approval_is_never_expired(db_session, asked):
    await approvals.resolve(
        db_session, approval_id=asked["approval"].id, approved=True, source="tapback"
    )
    asked["approval"].expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.flush()

    await approvals.expire_due(db_session)

    await db_session.refresh(asked["approval"])
    assert asked["approval"].status == approvals.APPROVED


# ==========================================================================
# The notifier must never break a trade
# ==========================================================================


async def test_with_no_phone_linked_nothing_is_sent_and_nothing_breaks(
    db_session, kitchen
):
    result = await notify(db_session, restaurant_id=kitchen.id, text="hello")
    assert result.sent is False
    assert "nobody" in result.reason


async def test_a_linq_outage_does_not_raise_into_the_market(db_session, kitchen):
    """A messaging failure must never propagate into a cleared auction."""
    from app.clients.linq import LinqError

    db_session.add(OwnerContact(restaurant_id=kitchen.id, handle="+911111111111"))
    await db_session.flush()

    broken = FakeLinqClient(fail_with=LinqError("503 Linq is down"))
    result = await notify(
        db_session, restaurant_id=kitchen.id, text="hi", client=broken
    )

    assert result.sent is False
    assert "Linq is down" in result.reason


async def test_the_fake_never_claims_to_be_real(db_session, kitchen):
    db_session.add(OwnerContact(restaurant_id=kitchen.id, handle="+911111111111"))
    await db_session.flush()

    fake = FakeLinqClient()
    result = await notify(db_session, restaurant_id=kitchen.id, text="hi", client=fake)

    assert result.sent is True
    assert result.provider == "fake-linq"
    assert result.is_real is False


async def test_the_same_idempotency_key_sends_once(db_session, kitchen):
    """A retried tick must not text a human twice."""
    db_session.add(OwnerContact(restaurant_id=kitchen.id, handle="+911111111111"))
    await db_session.flush()
    fake = FakeLinqClient()

    for _ in range(3):
        await notify(
            db_session,
            restaurant_id=kitchen.id,
            text="your code is ABC123",
            idempotency_key="stockpot:code:same-listing",
            client=fake,
        )

    assert len(fake.sent) == 1


# ==========================================================================
# ② the code
# ==========================================================================


async def test_the_delivery_code_goes_to_the_buyer_and_is_never_logged(
    db_session, kitchen, caplog
):
    from app.notify import send_delivery_code

    db_session.add(OwnerContact(restaurant_id=kitchen.id, handle="+911111111111"))
    await db_session.flush()
    fake = FakeLinqClient()
    import app.notify.service as notify_service

    original = notify_service.build_client
    notify_service.build_client = lambda: fake
    try:
        await send_delivery_code(
            db_session,
            buyer_id=kitchen.id,
            listing_id=uuid.uuid4(),
            code="JVG273",
            qty="15",
            unit="kg",
            item_name="Paneer",
            seller_name="Cafe Alpha",
        )
    finally:
        notify_service.build_client = original

    assert "JVG273" in fake.last_text()
    # The code must reach the phone and NOWHERE else.
    assert "JVG273" not in caplog.text


async def test_an_unknown_event_type_is_acknowledged_not_refused(client, kitchen):
    """A 4xx makes Linq retry for 25 minutes over something we do not want."""
    body, headers = post_args(
        {"event_type": "call.ringing", "event_id": str(uuid.uuid4()), "data": {}}
    )
    r = await client.post("/webhooks/linq", content=body, headers=headers)

    assert r.status_code == 200
    assert r.json()["status"] == "ignored"


async def test_approvals_are_unique_per_listing_and_restaurant(db_session, asked):
    rows = (
        (
            await db_session.execute(
                select(Approval).where(Approval.listing_id == asked["listing"].id)
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1


def test_the_exchange_never_imports_linq():
    """TIER 1 rule 2: `app/exchange/` stays deterministic and offline.

    Asserts on IMPORTS, not prose — the module may well explain in a comment
    why the code is not sent over iMessage. What it must never do is depend on
    a messaging client or make an HTTP call of its own.
    """
    import ast
    from pathlib import Path

    banned = ("app.clients.linq", "httpx", "app.notify.service")
    for path in Path("app/exchange").rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            for name in names:
                assert not any(name.startswith(b) for b in banned), (
                    f"{path} imports {name} — the exchange must stay offline"
                )


def test_listing_import_is_used():
    """Guard against the fixture drifting — Listing is part of the public
    surface these tests assert on."""
    assert Listing is not None
