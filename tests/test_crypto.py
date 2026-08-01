"""Encryption at rest for POS tokens.

`docs/01-ARCHITECTURE.md` claims "POS access tokens encrypted at rest" as a
demo talking point. `test_plaintext_token_appears_in_no_database_column` is the
test that makes that claim safe to say out loud — it reads the raw column back
and asserts the token is not in it.
"""

from __future__ import annotations

import uuid

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select, text

from app.clients import pos_store
from app.models import PosConnection, Restaurant
from app.security import crypto

# ⚠️ SYNTHETIC. Shaped like a Square OAuth token so the test exercises a
# realistic length and alphabet, but every character after the `EAAA` prefix is
# invented.
#
# This line previously held Judge's Café's ACTUAL sandbox token, copied out of
# the gitignored `seeds/square-accounts.local.json`. It was caught during the
# first commit audit on 1 Aug — one commit later it would have been a live
# credential in public history, where deleting the line does not remove it.
#
# NEVER paste a real token into a test. If a test needs to look real, make it
# look real and BE fake.
FAKE_SQUARE_TOKEN = "EAAAxxTESTxxNOTxxAxxREALxxTOKENxx0123456789abcdefGHIJKLMNOP"


@pytest.fixture(autouse=True)
def _clear_cipher_cache():
    """The cipher is lru_cached; tests swap keys, so clear between them."""
    crypto._cipher.cache_clear()
    yield
    crypto._cipher.cache_clear()


@pytest.fixture
def key(monkeypatch):
    k = crypto.generate_key()
    monkeypatch.setenv("ENCRYPTION_KEY", k)
    from app.config import get_settings

    get_settings.cache_clear()
    crypto._cipher.cache_clear()
    yield k
    get_settings.cache_clear()


# ==========================================================================
# The primitive
# ==========================================================================


def test_round_trip(key):
    assert crypto.decrypt(crypto.encrypt(FAKE_SQUARE_TOKEN)) == FAKE_SQUARE_TOKEN


def test_ciphertext_does_not_contain_the_plaintext(key):
    blob = crypto.encrypt(FAKE_SQUARE_TOKEN)
    assert FAKE_SQUARE_TOKEN not in blob
    assert blob != FAKE_SQUARE_TOKEN


def test_same_input_encrypts_differently_each_time(key):
    """Fernet includes a random IV. Identical tokens must not produce identical
    ciphertext, or an observer could tell which restaurants share a token."""
    assert crypto.encrypt(FAKE_SQUARE_TOKEN) != crypto.encrypt(FAKE_SQUARE_TOKEN)


def test_tampered_ciphertext_is_rejected_not_silently_wrong(key):
    """Fernet is authenticated. A flipped byte must fail loudly rather than
    decrypt to rubbish that we then send to Square as a token."""
    blob = crypto.encrypt(FAKE_SQUARE_TOKEN)
    tampered = blob[:-4] + ("AAAA" if not blob.endswith("AAAA") else "BBBB")
    with pytest.raises(crypto.DecryptionFailed):
        crypto.decrypt(tampered)


def test_a_different_key_cannot_decrypt(key, monkeypatch):
    blob = crypto.encrypt(FAKE_SQUARE_TOKEN)

    from app.config import get_settings

    monkeypatch.setenv("ENCRYPTION_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()
    crypto._cipher.cache_clear()

    with pytest.raises(crypto.DecryptionFailed):
        crypto.decrypt(blob)


def test_missing_key_raises_rather_than_storing_plaintext(monkeypatch):
    """The whole point. A silent plaintext fallback would mean the one time you
    forget the key is the one time your secrets land in the clear."""
    from app.config import get_settings

    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    monkeypatch.setenv("ENCRYPTION_KEY", "")
    get_settings.cache_clear()
    crypto._cipher.cache_clear()

    assert crypto.is_configured() is False
    with pytest.raises(crypto.EncryptionNotConfigured):
        crypto.encrypt(FAKE_SQUARE_TOKEN)
    get_settings.cache_clear()


def test_refuses_to_encrypt_an_empty_value(key):
    with pytest.raises(ValueError):
        crypto.encrypt("")


# ==========================================================================
# Key rotation — "how do you rotate?" is a fair question in Q&A
# ==========================================================================


def test_old_key_still_decrypts_after_a_new_one_is_added(key, monkeypatch):
    """During rotation both keys are configured, newest first. Old rows must
    keep working until they have been re-encrypted."""
    old_blob = crypto.encrypt(FAKE_SQUARE_TOKEN)

    from app.config import get_settings

    new_key = crypto.generate_key()
    monkeypatch.setenv("ENCRYPTION_KEY", f"{new_key},{key}")
    get_settings.cache_clear()
    crypto._cipher.cache_clear()

    assert crypto.decrypt(old_blob) == FAKE_SQUARE_TOKEN

    rotated = crypto.rotate(old_blob)
    assert rotated != old_blob
    assert crypto.decrypt(rotated) == FAKE_SQUARE_TOKEN
    get_settings.cache_clear()


# ==========================================================================
# End to end through the database — this is the one that backs the claim
# ==========================================================================


async def test_plaintext_token_appears_in_no_database_column(db_session, key):
    """THE test behind `docs/01-ARCHITECTURE.md`'s "encrypted at rest" claim.

    Reads the raw column straight back out of Postgres and asserts the token
    is not in it. If this ever fails, strike that line from the demo script.
    """
    r = Restaurant(name="Crypto Test Kitchen")
    db_session.add(r)
    await db_session.flush()

    await pos_store.save_connection(
        db_session,
        restaurant_id=r.id,
        provider="square",
        account_id="LJ3T4GZP1CYKM",
        access_token=FAKE_SQUARE_TOKEN,
    )
    await db_session.flush()

    raw = (
        await db_session.execute(
            text(
                "SELECT access_token_enc FROM pos_connections "
                "WHERE restaurant_id = :rid"
            ),
            {"rid": r.id},
        )
    ).scalar_one()

    assert raw, "nothing was stored"
    assert FAKE_SQUARE_TOKEN not in raw
    # And not hiding in any other column either.
    row_text = (
        await db_session.execute(
            text(
                "SELECT pos_connections::text FROM pos_connections "
                "WHERE restaurant_id = :rid"
            ),
            {"rid": r.id},
        )
    ).scalar_one()
    assert FAKE_SQUARE_TOKEN not in row_text


async def test_token_round_trips_through_the_database(db_session, key):
    r = Restaurant(name="Crypto Test Kitchen 2")
    db_session.add(r)
    await db_session.flush()

    await pos_store.save_connection(
        db_session,
        restaurant_id=r.id,
        provider="square",
        account_id="acct-1",
        access_token=FAKE_SQUARE_TOKEN,
    )
    await db_session.flush()

    got = await pos_store.load_access_token(
        db_session, restaurant_id=r.id, provider="square"
    )
    assert got == FAKE_SQUARE_TOKEN


async def test_reconnecting_replaces_the_token_rather_than_duplicating(db_session, key):
    r = Restaurant(name="Crypto Test Kitchen 3")
    db_session.add(r)
    await db_session.flush()

    for token in ("token-one", "token-two"):
        await pos_store.save_connection(
            db_session,
            restaurant_id=r.id,
            provider="square",
            account_id="acct-1",
            access_token=token,
        )
    await db_session.flush()

    rows = (
        (
            await db_session.execute(
                select(PosConnection).where(PosConnection.restaurant_id == r.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert (
        await pos_store.load_access_token(
            db_session, restaurant_id=r.id, provider="square"
        )
        == "token-two"
    )


async def test_missing_connection_returns_none(db_session, key):
    assert (
        await pos_store.load_access_token(
            db_session, restaurant_id=uuid.uuid4(), provider="square"
        )
        is None
    )
