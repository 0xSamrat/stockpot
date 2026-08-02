"""`/demo/keys` must never hand out a key the API will then reject.

The file it reads is the only plaintext copy of the seeded kitchens' API keys,
and it goes stale the moment the database is re-seeded or ENCRYPTION_KEY is
rotated — the stored hashes move, the file does not.

Stale keys do not fail loudly. `/demo/keys` returns 200, the deliveries screen
loads, and then every single button comes back 401 "a valid X-API-Key header is
required" — which reads like the product is broken rather than the fixture. It
cost a debugging session on 3 Aug with all six keys dead at once. So the
endpoint checks them against the database before serving them.
"""

from __future__ import annotations

import json

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import demo
from app.config import get_settings
from app.main import app
from app.models import Restaurant
from app.security.apikeys import generate_api_key, hash_api_key


@pytest.fixture
async def client(db_session):
    from app.db import get_session

    async def _override():
        yield db_session

    app.dependency_overrides[get_session] = _override
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def demo_mode():
    """DEMO_MODE on for the test, and off again afterwards."""
    settings = get_settings()
    before = settings.demo_mode
    settings.demo_mode = True
    yield
    settings.demo_mode = before


async def _kitchen(db_session, name: str) -> str:
    """A kitchen with a fresh key. Returns the plaintext key."""
    key = generate_api_key()
    db_session.add(Restaurant(name=name, api_key_hash=hash_api_key(key)))
    await db_session.flush()
    return key


def _keys_file(tmp_path, monkeypatch, mapping: dict[str, str]):
    path = tmp_path / "demo-keys.local.json"
    path.write_text(json.dumps(mapping))
    monkeypatch.setattr(demo, "KEYS_FILE", path)


async def test_serves_keys_that_still_work(
    client, db_session, demo_mode, tmp_path, monkeypatch
):
    key = await _kitchen(db_session, "Cafe Working")
    _keys_file(tmp_path, monkeypatch, {"Cafe Working": key})

    res = await client.get("/demo/keys")

    assert res.status_code == 200
    assert res.json()["keys"] == {"Cafe Working": key}
    assert res.json()["stale"] == []


async def test_drops_a_key_the_database_no_longer_accepts(
    client, db_session, demo_mode, tmp_path, monkeypatch
):
    """The whole point: a key that would 401 must not be handed out as if it
    were usable. Serving it is worse than serving nothing, because the failure
    then surfaces four clicks later in a browser."""
    good = await _kitchen(db_session, "Cafe Fresh")
    await _kitchen(db_session, "Cafe Rotated")
    _keys_file(
        tmp_path,
        monkeypatch,
        # The rotated kitchen's file entry is whatever it was BEFORE its key was
        # reissued — a real string, correctly shaped, and completely dead.
        {"Cafe Fresh": good, "Cafe Rotated": generate_api_key()},
    )

    res = await client.get("/demo/keys")

    assert res.status_code == 200
    assert "Cafe Rotated" not in res.json()["keys"]
    assert res.json()["keys"] == {"Cafe Fresh": good}
    assert res.json()["stale"] == ["Cafe Rotated"]


async def test_a_kitchen_that_no_longer_exists_is_stale_not_a_crash(
    client, db_session, demo_mode, tmp_path, monkeypatch
):
    good = await _kitchen(db_session, "Cafe Still Here")
    _keys_file(
        tmp_path,
        monkeypatch,
        {"Cafe Still Here": good, "Cafe Deleted": generate_api_key()},
    )

    res = await client.get("/demo/keys")

    assert res.status_code == 200
    assert res.json()["stale"] == ["Cafe Deleted"]


async def test_all_stale_says_so_instead_of_serving_nothing_useful(
    client, db_session, demo_mode, tmp_path, monkeypatch
):
    """Every key dead is the case that actually happened. An empty `keys` map
    with a 200 would send the browser off to fail one button at a time; the
    error names the cause and the one command that fixes it."""
    await _kitchen(db_session, "Cafe Alpha")
    _keys_file(tmp_path, monkeypatch, {"Cafe Alpha": generate_api_key()})

    res = await client.get("/demo/keys")

    assert res.status_code == 409
    assert "make seed" in res.json()["detail"]


async def test_off_when_demo_mode_is_off(client, tmp_path, monkeypatch):
    """Not a nicety — this endpoint publishes every seeded kitchen's key."""
    settings = get_settings()
    before = settings.demo_mode
    settings.demo_mode = False
    _keys_file(tmp_path, monkeypatch, {"Cafe Alpha": generate_api_key()})
    try:
        res = await client.get("/demo/keys")
    finally:
        settings.demo_mode = before

    assert res.status_code == 404
