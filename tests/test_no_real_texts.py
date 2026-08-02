"""The suite must not be able to text a real person.

It could, and it did. `build_client()` returns the real Linq client whenever
`LINQ_API_KEY` is set, a developer's `.env` sets it, and the test database is
the development database — which has a real owner's phone linked to a real
kitchen. Every `pytest` run that touched a notifying path sent actual messages
to an actual phone, in a burst each time the suite ran.

These tests guard the guard. If the autouse fixture in conftest is removed or
stops working, this is what says so.
"""

from __future__ import annotations

from app.clients.linq.fake import FakeLinqClient
from app.config import get_settings
from app.notify.service import build_client


def test_the_client_a_test_gets_is_always_the_fake():
    client = build_client()

    assert isinstance(client, FakeLinqClient), (
        f"tests would send through {type(client).__name__} — that is somebody's "
        "real phone"
    )
    assert client.provider != "linq"


def test_no_real_linq_key_is_visible_to_tests():
    """Anything building its own client from settings must get the fake too."""
    assert not get_settings().linq_api_key
