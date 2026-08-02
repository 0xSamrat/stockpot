"""Application settings.

Two rules here:

1. Only DATABASE_URL and REDIS_URL are required. Every integration is
   optional, because on a 48-hour build you must be able to boot and work on
   the exchange while a vendor key is still pending. Missing keys disable a
   feature; they never crash the app.
2. The app says out loud which integrations are on. A silently disabled
   integration is how you get to hour 30 believing something works.
"""

from __future__ import annotations

import os
import re
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Integration name -> the settings fields that must all be non-empty for it to
# count as enabled. Keep this in sync with .env.example.
INTEGRATION_REQUIREMENTS: dict[str, tuple[str, ...]] = {
    "square": ("square_access_token",),
    "prava": ("prava_secret_key", "prava_base_url"),
    "linq": ("linq_api_key",),
    "senso": ("senso_api_key",),
    "openai": ("openai_api_key",),
    "langsmith": ("langsmith_api_key",),
}


class Settings(BaseSettings):
    # ⚠️ ONE FILE, CHOSEN BY `STOCKPOT_ENV`.
    #
    # `.env` is what the app reads. `.env.dev` and `.env.prod` are the two
    # real configurations you keep side by side; `make env-dev` / `make
    # env-prod` copy one into place. Setting STOCKPOT_ENV overrides that, so
    # a one-off run can point somewhere else without editing anything.
    #
    # In ACTUAL production there is no file at all — Fly injects secrets as
    # environment variables and Vercel does the same for the web app. Real
    # environment variables always beat the file, which is exactly what you
    # want when a container starts.
    model_config = SettingsConfigDict(
        env_file=os.getenv("STOCKPOT_ENV_FILE", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Required ---
    database_url: str
    redis_url: str

    # --- Core ---
    env: Literal["dev", "test", "prod"] = "dev"
    log_level: str = "info"
    currency: str = Field(default="INR", min_length=3, max_length=3)

    # Fernet key(s) for encrypting POS access tokens at rest. Comma-separated:
    # the FIRST encrypts, all are tried on decrypt, which is what makes
    # rotation possible. Generate one with:
    #   uv run python -m app.security.crypto
    # Without it, storing a POS token raises rather than writing plaintext.
    encryption_key: str | None = None

    # Shared secret the WEBSITE uses to say "this request is for the account
    # with this Supabase user id".
    #
    # ⚠️ WHY A SHARED SECRET AND NOT THE SUPABASE TOKEN. The Next.js server has
    # already verified the session with `supabase.auth.getUser()`, which checks
    # with Supabase rather than trusting the cookie. Re-verifying the JWT here
    # would need a JWT library — a new dependency the night before the demo.
    # So the trust boundary is: only something holding this secret may name a
    # user id, and it is server-to-server only. It must NEVER reach a browser.
    #
    # Unset (the default) disables the whole path — `service_restaurant` refuses
    # every request. A blank or missing secret must never mean "allow".
    service_key: str | None = None

    # Run the auction-close tick INSIDE the api process.
    #
    # In production these are separate processes (docs/01-ARCHITECTURE.md), and
    # they still can be. But a demo where `make dev` alone leaves every auction
    # hanging open — bids placed, no winner ever declared — is a silent killer.
    # It happened: three bids landed and the page said "nobody could supply
    # that", because nothing was closing auctions.
    run_scheduler_in_api: bool = True

    # Run the resource brain inside the api process too: notice spoiling food,
    # list it, let agents bid. Same reasoning as above — on 31 Jul a demo run
    # found that NOTHING published signals into listings in the running app,
    # so a surplus auction could never appear on its own. No error, just a
    # market that never did anything.
    run_brain_in_api: bool = True

    # Keep a connected till in step. See app/workers/possync.py.
    #
    # ⚠️ ITS OWN INTERVAL, MUCH SLOWER THAN THE BRAIN. The brain ticks every
    # few seconds because a market has to feel alive; a till does not change
    # 360 times an hour, and asking Square that often would be rude and
    # pointless. A human who wants it sooner has a button.
    run_pos_sync_in_api: bool = True
    pos_sync_seconds: float = 1800.0

    # Used when opening a Prava authorisation on the owner's behalf.
    owner_email: str | None = None

    # Demo mode lets ONE browser act as both parties of a trade, by serving the
    # seeded API keys to the handover page. That is a real hole — anyone who
    # can reach the app gets every key — so it is announced loudly at boot and
    # must be off anywhere real. It defaults on because the demo IS the
    # deliverable and a silent missing key on stage is worse.
    demo_mode: bool = True

    # ---- polling rates: a money question, so the DEFAULTS are the cheap ones
    #
    # Three loops touch Redis when the market is idle. Hosted Redis bills per
    # command, so the defaults here are the ones that survive a free tier, and
    # `.env.dev` speeds them up for a demo. Cheap by default, fast on purpose —
    # rather than fast by default and expensive by forgetting.
    #
    # The scheduler no longer polls at all: it asks the timer wheel when the
    # next auction is due and sleeps until then. `scheduler_tick_seconds` is
    # the FLOOR (never busier than this) and `scheduler_idle_ceiling_seconds`
    # the ceiling (never quieter, so a timer written by the API process is
    # still noticed).
    #
    # ⚠️ THE CEILING IS SAFE UP TO THE AUCTION LENGTH. On waking, the loop
    # re-reads the next deadline and sleeps exactly to it, so a 30s ceiling
    # against a 30s auction still closes on time — the ceiling only bounds how
    # quickly a BRAND NEW timer is spotted, and it is spotted at worst one
    # ceiling later, which is still on or before its own deadline.
    #
    #                     default        demo (.env.dev)
    #   scheduler floor   1s             1s
    #   idle ceiling      30s            5s
    #   brain             60s            10s
    #   SSE block         30000ms        5000ms
    #   -> per month      ~394,000       ~3,900,000
    #   Upstash free       500,000
    scheduler_tick_seconds: float = 1.0
    scheduler_idle_ceiling_seconds: float = 30.0
    brain_tick_seconds: float = 60.0
    sse_block_ms: int = 30_000

    # Origins allowed to call this API from a browser. Comma-separated.
    # Development default covers the Next.js dev server; production must set
    # this to the real Vercel domain. NEVER "*" — see app/main.py.
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    # --- Square (P2) ---
    square_access_token: str | None = None
    square_environment: Literal["sandbox", "production"] = "sandbox"
    square_webhook_signature_key: str | None = None

    # Square signs `notification_url + body`, so the URL must match EXACTLY
    # what is registered in their dashboard. Behind a tunnel (ngrok) the URL
    # the app sees is not the one Square signed — set this to the public one.
    square_webhook_url: str | None = None

    # --- Prava (P6) ---
    # Server-side calls use the SECRET key. The publishable key is browser-only.
    # Using the publishable key server-side returns AUTH_1001 "Invalid API key",
    # which reads like a bad key rather than the wrong key — verified 30 Jul.
    prava_secret_key: str | None = None
    prava_publishable_key: str | None = None
    # Sandbox is `https://sandbox.api.prava.space`. NOT `api.prava.space` —
    # that host 401s a sk_test_ key. Their skills repo says otherwise and is
    # wrong; see the banner in docs/05-RISKS.md.
    prava_base_url: str | None = None
    prava_merchant_id: str | None = None

    # --- Seller payouts ---
    # What Stockpot keeps from each trade, in BASIS POINTS. 280 = 2.8%.
    #
    # ⚠️ BASIS POINTS, NOT A PERCENTAGE FLOAT. 2.8 cannot be represented
    # exactly in binary floating point, and money never touches a float in
    # this codebase. 280 bps of ₹1,000 is 100000 * 280 // 10000 = 2800 paise,
    # computed entirely in integers.
    #
    # The fee comes off the SELLER, never added onto the buyer: the buyer pays
    # the price that won the auction and not a paisa more.
    platform_fee_bps: int = 280
    # --- How far a kitchen will travel ---
    # Two numbers, not one: how far I will DRIVE to deliver, and how far I
    # will ACCEPT a delivery from. A trade needs both sides happy. One shared
    # figure would force the corner shop and the caterer with a lorry to have
    # the same opinion. Metres, because `radius_m` on `restaurants` is metres.
    default_deliver_radius_m: int = 5_000
    default_accept_radius_m: int = 5_000
    # Which rail sends money to sellers.
    #   manual — a person makes the bank transfer and records the reference.
    #            The only honest option: Prava has no outbound endpoint at all
    #            (R1, probed 2 Aug via scripts/probe-prava-payouts.py).
    #   fake   — tests only. Completes instantly.
    payout_rail: Literal["manual", "fake"] = "manual"

    # --- Linq (P8) ---
    linq_api_key: str | None = None
    # Returned ONCE when the webhook subscription is created and never
    # retrievable again. Written to .env by scripts/linq-register-webhook.py.
    linq_webhook_secret: str | None = None
    # The public HTTPS URL Linq posts to. Part of the signature, so it must be
    # byte-identical to what was registered.
    linq_webhook_url: str | None = None
    # Our own line. Shown in onboarding copy so a judge knows who to text.
    linq_phone_number: str | None = None
    # ⚠️ DEMO ONLY. When set, a phone that texts with no valid linking code is
    # bound to this restaurant BY NAME. Convenient for a one-kitchen demo and
    # dangerous anywhere else — the second kitchen to text would receive the
    # first kitchen's delivery codes. Leave unset in production.
    linq_default_restaurant: str | None = None
    # How long an owner has to answer before the agent gives up and the market
    # moves on without them. A silent phone must never freeze the exchange.
    approval_timeout_seconds: int = 120

    # --- Senso (P9) ---
    senso_api_key: str | None = None

    # --- OpenAI (P5) ---
    openai_api_key: str | None = None
    openai_model: str = "gpt-4o-mini"

    # ---- how the agents think -------------------------------------------
    #
    #   rules   arithmetic only. No key, no network, no cost.
    #   single  one model call. ~2s a kitchen.
    #   tools   the model asks checks first. ~5s a kitchen, and VISIBLE —
    #           the trace shows "checked timing -> checked price -> decided".
    #
    # ⚠️ `single` IS THE DEFAULT ON PURPOSE. Across five kitchens `tools`
    # costs roughly 25 seconds of silence while a judge watches. Turn it on
    # deliberately, for a recording, having watched it — never by accident.
    #
    # With no OPENAI_API_KEY this is ignored and `rules` is used regardless.
    agent_mode: Literal["rules", "single", "tools"] = "single"

    # The whole tool conversation, not one call.
    agent_tool_timeout_seconds: float = 12.0
    # A hard stop for a model that keeps asking questions. On the last round
    # the tools are taken away so it has to answer.
    agent_max_tool_rounds: int = 3

    # --- LangSmith (P5-04) ---
    langsmith_api_key: str | None = None
    langsmith_project: str = "stockpot"

    @field_validator("platform_fee_bps")
    @classmethod
    def _fee_is_sane(cls, v: int) -> int:
        # A fee over 100% would pay the seller a negative amount, and a
        # negative fee would pay them more than the buyer paid. Both are
        # arithmetic that should never reach the ledger.
        if not 0 <= v <= 10_000:
            raise ValueError(
                "PLATFORM_FEE_BPS is in basis points and must be 0–10000 "
                f"(0%–100%). Got {v}. For 2.8% use 280."
            )
        return v

    @field_validator("currency")
    @classmethod
    def _currency_upper(cls, v: str) -> str:
        if not v.isalpha():
            raise ValueError("CURRENCY must be a 3-letter ISO 4217 code, e.g. INR")
        return v.upper()

    @field_validator("log_level")
    @classmethod
    def _log_level_lower(cls, v: str) -> str:
        allowed = {"debug", "info", "warning", "error", "critical"}
        low = v.lower()
        if low not in allowed:
            raise ValueError(f"LOG_LEVEL must be one of {sorted(allowed)}")
        return low

    def integrations(self) -> dict[str, bool]:
        """Map every integration to whether it has the config it needs."""
        return {
            name: all(bool(getattr(self, field)) for field in fields)
            for name, fields in INTEGRATION_REQUIREMENTS.items()
        }

    def enabled_integrations(self) -> list[str]:
        return sorted(n for n, on in self.integrations().items() if on)

    def disabled_integrations(self) -> list[str]:
        return sorted(n for n, on in self.integrations().items() if not on)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from env/.env


def describe_dsn(dsn: str | None) -> str:
    """A connection string with the password removed, for logs and banners.

    NEVER log a raw DSN. It carries the database password, and application
    logs are the least private place in a system — they get pasted into
    tickets, screenshots and chat windows.
    """
    if not dsn:
        return "(unset)"
    cleaned = re.sub(r"://([^:/@]+):[^@]*@", r"://\1:***@", dsn)
    host = re.search(r"@([^/?]+)", cleaned)
    where = host.group(1) if host else cleaned
    if "supabase" in where:
        return f"Supabase ({where})"
    if "upstash" in where:
        return f"Upstash ({where})"
    if "localhost" in where or "127.0.0.1" in where:
        return f"local ({where})"
    return where
