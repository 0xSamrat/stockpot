"""P1-02 acceptance: the app boots with nothing set except DB/Redis and
reports which integrations are disabled."""

from __future__ import annotations

import pytest

from app.config import INTEGRATION_REQUIREMENTS, Settings

MINIMAL = {
    "database_url": "postgresql+asyncpg://u:p@localhost:5434/db",
    "redis_url": "redis://localhost:6380/0",
}


def test_boots_with_only_db_and_redis(monkeypatch):
    # conftest exports ENV=test for the suite. Clear it here so this test sees
    # the real defaults — `_env_file=None` only disables the .env file, not
    # the process environment.
    for var in ("ENV", "LOG_LEVEL", "CURRENCY"):
        monkeypatch.delenv(var, raising=False)

    settings = Settings(**MINIMAL, _env_file=None)
    assert settings.env == "dev"
    assert settings.currency == "INR"
    assert settings.log_level == "info"


def test_all_integrations_disabled_when_no_keys():
    settings = Settings(**MINIMAL, _env_file=None)
    assert settings.enabled_integrations() == []
    assert set(settings.disabled_integrations()) == set(INTEGRATION_REQUIREMENTS)


def test_integration_enables_only_when_every_required_field_present():
    # Prava needs both a SECRET key and a base url. Renamed from
    # `prava_api_key` on 30 Jul once we learned server-side calls must use the
    # secret key and the publishable key returns an identical-looking
    # AUTH_1001 — the field name now says which key it wants.
    half = Settings(**MINIMAL, prava_secret_key="sk_test_x", _env_file=None)
    assert half.integrations()["prava"] is False

    full = Settings(
        **MINIMAL,
        prava_secret_key="sk_test_x",
        prava_base_url="https://sandbox.api.prava.space",
        _env_file=None,
    )
    assert full.integrations()["prava"] is True
    assert "prava" in full.enabled_integrations()


def test_currency_is_normalised_and_validated():
    assert Settings(**MINIMAL, currency="inr", _env_file=None).currency == "INR"
    with pytest.raises(ValueError):
        Settings(**MINIMAL, currency="1NR", _env_file=None)


def test_bad_log_level_is_rejected():
    with pytest.raises(ValueError):
        Settings(**MINIMAL, log_level="chatty", _env_file=None)
