"""Restaurants, inventory, usage, and the two signals.

Everything the resource brain reads or writes lives here.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Qty, TimestampMixin, TZDateTime, uuid_pk

SIGNAL_KINDS = ("SHORTAGE", "SURPLUS")
POS_PROVIDERS = ("square", "marketman", "fake")


class Restaurant(TimestampMixin, Base):
    __tablename__ = "restaurants"

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(Text, nullable=False)
    # NULL until the owner sets one, and that is a real state, not a bug.
    # `app/brain/distance.py` treats an unknown location as "cannot judge this"
    # and lets the trade through, because refusing would have emptied the
    # market the day distance checks shipped.
    lat: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    lng: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))

    # ⚠️ TWO RADII, NOT ONE, AND THAT IS THE POINT.
    #
    # There used to be a single `radius_m`, set to 5000 for everyone, which no
    # line of code ever read — while docs/00-SPEC.md promised "radius-limited"
    # delivery. A dead column is what let that claim look implemented for a
    # fortnight. It is gone; these two replace it and are actually used.
    #
    # How far I will DRIVE to deliver, and how far I will ACCEPT a delivery
    # from. A trade needs both sides happy, so the stricter of the two wins.
    # One shared number would force the corner shop that will walk 500m and
    # the caterer with a refrigerated lorry to hold the same opinion.
    #
    # Defaults are server_default as well as default, so a plain SQL INSERT
    # works. Seed scripts and mid-demo repairs go through psql, not the ORM.
    deliver_radius_m: Mapped[int] = mapped_column(
        Integer, nullable=False, default=5000, server_default=text("5000")
    )
    accept_radius_m: Mapped[int] = mapped_column(
        Integer, nullable=False, default=5000, server_default=text("5000")
    )

    # Trades below this value the agent does silently. Above it, iMessage
    # approval via LangGraph interrupt(). See docs/00-SPEC.md "Autonomy policy".
    auto_threshold_minor: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=100_000,
        server_default=text("100000"),
    )

    # Onboarding step 4. TRUE = the agent decides and records, but never
    # bids. "Watch the automation work on real cases before handing it the
    # keys" — trust earned in public rather than requested up front.
    #
    # Defaults FALSE so every existing kitchen, and the whole demo, keeps
    # trading exactly as before. A new signup is switched on deliberately.
    shadow_mode: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    # HMAC of this restaurant's API key. Never the key itself.
    # Added after the 31 Jul adversarial pass found the API had no
    # authentication at all — see app/security/apikeys.py.
    api_key_hash: Mapped[str | None] = mapped_column(Text)

    # The Supabase account that owns this kitchen.
    #
    # ⚠️ NULL MEANS "SEEDED, NOBODY OWNS IT". All six demo kitchens are NULL
    # and stay NULL — that is what keeps the demo working untouched while real
    # signups get kitchens of their own. Before this column the website used
    # one API key for every visitor, so every account WAS the same kitchen.
    #
    # UNIQUE, so one account can never end up holding two kitchens: the claim
    # in app/api/kitchens.py is idempotent and the database enforces it rather
    # than trusting it.
    auth_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), unique=True
    )

    # Where the payment request goes when this kitchen WINS a trade.
    #
    # ⚠️ THIS IS NOT A STORED CARD. A card CAN be authorised in advance —
    # `POST /onboarding/mandate` does exactly that — but the authorisation
    # lapses quickly, so knowing WHO to ask still matters.
    # Before this column there was ONE `OWNER_EMAIL` setting shared by every
    # kitchen, so every payment request would have gone to the same person
    # once real signups existed.
    #
    # NULL falls back to that setting, which keeps the seeded demo working.
    owner_email: Mapped[str | None] = mapped_column(Text)

    # 0.000 - 1.000. New restaurants bootstrap at neutral (P9-01).
    reputation: Mapped[Decimal] = mapped_column(
        Numeric(5, 4),
        nullable=False,
        default=Decimal("0.5000"),
        server_default=text("0.5"),
    )

    __table_args__ = (
        CheckConstraint("reputation >= 0 AND reputation <= 1", name="reputation_range"),
        CheckConstraint("auto_threshold_minor >= 0", name="auto_threshold_nonneg"),
    )


class PosConnection(TimestampMixin, Base):
    __tablename__ = "pos_connections"

    id: Mapped[uuid.UUID] = uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("restaurants.id", ondelete="CASCADE"),
        nullable=False,
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    account_id: Mapped[str] = mapped_column(Text, nullable=False)
    # Encrypted at rest — see docs/01-ARCHITECTURE.md "Security notes".
    access_token_enc: Mapped[str | None] = mapped_column(Text)
    last_synced_at: Mapped[datetime | None] = mapped_column(TZDateTime)

    __table_args__ = (
        UniqueConstraint("restaurant_id", "provider", name="uq_pos_connection"),
        CheckConstraint(
            "provider IN ('square', 'marketman', 'fake')", name="provider_known"
        ),
    )


class Item(TimestampMixin, Base):
    __tablename__ = "items"

    id: Mapped[uuid.UUID] = uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("restaurants.id", ondelete="CASCADE"),
        nullable=False,
    )
    sku: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)  # kg, l, unit
    shelf_life_days: Mapped[int | None] = mapped_column(Integer)

    # DELTA 7 vs docs/01-ARCHITECTURE.md. The SHORTAGE rule is literally
    # `days_of_cover < reorder_lead_time_days`, and the spec'd schema had
    # nowhere to put that number. Per item, because paneer arrives tomorrow
    # and basmati takes a week.
    reorder_lead_time_days: Mapped[int] = mapped_column(
        Integer, nullable=False, default=3, server_default=text("3")
    )

    __table_args__ = (
        # Natural key. P2-02 upserts from Square on this — without it, every
        # sync duplicates the catalogue.
        UniqueConstraint("restaurant_id", "sku", name="uq_item_sku"),
        CheckConstraint("reorder_lead_time_days >= 0", name="reorder_lead_time_nonneg"),
    )


class Recipe(TimestampMixin, Base):
    """One row per (dish, ingredient) pair. P3-01 expands sold dishes into
    ingredient usage through this table."""

    __tablename__ = "recipes"

    id: Mapped[uuid.UUID] = uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("restaurants.id", ondelete="CASCADE"),
        nullable=False,
    )
    dish_sku: Mapped[str] = mapped_column(Text, nullable=False)
    item_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("items.id", ondelete="CASCADE"), nullable=False
    )
    qty_per_unit: Mapped[Decimal] = mapped_column(Qty, nullable=False)

    __table_args__ = (
        UniqueConstraint("restaurant_id", "dish_sku", "item_id", name="uq_recipe_line"),
        CheckConstraint("qty_per_unit > 0", name="qty_per_unit_positive"),
    )


class StockSnapshot(Base):
    """A lot of stock with its own expiry. One item can have several open lots
    with different expiry dates — days_of_life resolves across them."""

    __tablename__ = "stock_snapshots"

    id: Mapped[uuid.UUID] = uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("restaurants.id", ondelete="CASCADE"),
        nullable=False,
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("items.id", ondelete="CASCADE"), nullable=False
    )
    qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    expires_on: Mapped[date | None] = mapped_column(Date)
    taken_at: Mapped[datetime] = mapped_column(
        TZDateTime, nullable=False, server_default=func.now(), index=True
    )

    # Did a PERSON count this, or did we make it up?
    #
    # ⚠️ THIS IS WHAT KEEPS "count what is on your shelf" HONEST. Starting
    # with sample sales writes stock too, so onboarding ticked the counting
    # step for a shelf nobody had looked at — and the guided flow then skipped
    # that screen entirely. Only 'counted' rows come from POST /stock/count.
    #
    # Defaults to 'counted' so every existing row keeps its current meaning;
    # generated stock has to say so deliberately.
    source: Mapped[str] = mapped_column(
        Text, nullable=False, default="counted", server_default=text("'counted'")
    )

    __table_args__ = (
        CheckConstraint("qty >= 0", name="qty_nonneg"),
        CheckConstraint(
            "source IN ('counted', 'generated')", name="stock_source_known"
        ),
    )


class OrderRaw(Base):
    """Untouched POS payloads. Idempotent on the provider's own order id, so
    replaying a webhook cannot double-count usage (P2-03)."""

    __tablename__ = "orders_raw"

    id: Mapped[uuid.UUID] = uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("restaurants.id", ondelete="CASCADE"),
        nullable=False,
    )
    provider_order_id: Mapped[str] = mapped_column(Text, nullable=False)
    payload_jsonb: Mapped[dict] = mapped_column(JSONB, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        TZDateTime, nullable=False, index=True
    )

    __table_args__ = (
        UniqueConstraint(
            "restaurant_id", "provider_order_id", name="uq_order_provider_id"
        ),
    )


class UsageDaily(Base):
    """Rolled-up ingredient usage per day. PK on all three columns makes P3-02
    an idempotent upsert — running the rollup twice cannot double-count."""

    __tablename__ = "usage_daily"

    restaurant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("restaurants.id", ondelete="CASCADE"),
        primary_key=True,
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("items.id", ondelete="CASCADE"),
        primary_key=True,
    )
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    qty_used: Mapped[Decimal] = mapped_column(Qty, nullable=False)

    __table_args__ = (CheckConstraint("qty_used >= 0", name="qty_used_nonneg"),)


class Signal(TimestampMixin, Base):
    """SHORTAGE or SURPLUS for one item on one day.

    DELTA 3 vs docs/01-ARCHITECTURE.md: added `day` plus
    UNIQUE(restaurant_id, item_id, kind, day). P3-04 requires the same signal
    not to re-fire on every brain tick, and there was no key to hang that on.
    """

    __tablename__ = "signals"

    id: Mapped[uuid.UUID] = uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("restaurants.id", ondelete="CASCADE"),
        nullable=False,
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("items.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    day: Mapped[date] = mapped_column(Date, nullable=False)

    # How much is short / spare. The listing quantity comes from this.
    qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)

    days_of_cover: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    days_of_life: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))

    consumed_at: Mapped[datetime | None] = mapped_column(TZDateTime)

    __table_args__ = (
        UniqueConstraint(
            "restaurant_id", "item_id", "kind", "day", name="uq_signal_per_day"
        ),
        CheckConstraint("kind IN ('SHORTAGE', 'SURPLUS')", name="kind_known"),
        CheckConstraint("qty > 0", name="qty_positive"),
    )


class ReferencePrice(TimestampMixin, Base):
    """DELTA 4 vs docs/01-ARCHITECTURE.md — new table.

    Nothing in the spec'd schema carries a price, so an agent had no basis to
    compute a bid and P4-02 had nothing to validate a reserve against. Keyed on
    sku rather than item_id because a reference price is market-wide, while
    `items` rows are per-restaurant.
    """

    __tablename__ = "reference_prices"

    id: Mapped[uuid.UUID] = uuid_pk()
    item_sku: Mapped[str] = mapped_column(Text, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    price_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    source: Mapped[str] = mapped_column(
        String(32), nullable=False, default="seed", server_default=text("'seed'")
    )
    as_of: Mapped[date] = mapped_column(Date, nullable=False)

    __table_args__ = (
        UniqueConstraint("item_sku", "unit", "source", name="uq_reference_price"),
        CheckConstraint("price_minor > 0", name="price_positive"),
    )


class OwnerContact(TimestampMixin, Base):
    """Which phone speaks for which restaurant.

    Bound when a handle texts our Linq number. Sandbox is inbound-first, so we
    ALWAYS learn a handle before we could ever send to it — which is also the
    consent story: nobody is messaged who did not start the conversation.

    `chat_id` is Linq's, kept so a reply can be traced back without a lookup.
    """

    __tablename__ = "owner_contacts"

    id: Mapped[uuid.UUID] = uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("restaurants.id", ondelete="CASCADE"),
        nullable=False,
    )
    # E.164, e.g. +919876543210
    handle: Mapped[str] = mapped_column(Text, nullable=False)
    chat_id: Mapped[str | None] = mapped_column(Text)
    # Which transport actually reached them — iMessage / RCS / SMS. NULL until
    # a webhook confirms it; SMS never confirms at all.
    service: Mapped[str | None] = mapped_column(String(16))
    verified_at: Mapped[datetime | None] = mapped_column(TZDateTime)
    # Set when they text STOP. Linq does NOT suppress sends for us — their
    # docs say so plainly — so honouring opt-out is our job.
    opted_out_at: Mapped[datetime | None] = mapped_column(TZDateTime)

    __table_args__ = (UniqueConstraint("handle", name="uq_owner_contact_handle"),)


class Approval(TimestampMixin, Base):
    """P8-03. The agent asks a human before spending over the threshold.

    A row is created BEFORE any message is sent, so a retried tick finds the
    existing row instead of texting twice — the unique key does the work, not
    a read-then-write race.

    `expires_at` is not decoration. If the phone never answers, the approval
    expires and the market carries on without it. A silent phone must never
    freeze the exchange.
    """

    __tablename__ = "approvals"

    id: Mapped[uuid.UUID] = uuid_pk()
    listing_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("listings.id", ondelete="CASCADE"),
        nullable=False,
    )
    restaurant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("restaurants.id", ondelete="CASCADE"),
        nullable=False,
    )
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)

    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default=text("'pending'")
    )
    # The Linq message the owner reacts TO. A tapback names the message it hit,
    # so this is how a 👍 finds its way back to the right decision.
    linq_message_id: Mapped[str | None] = mapped_column(Text)
    # tapback | text | timeout | auto — always recorded, because "who said yes
    # to this payment" is an audit question.
    answer_source: Mapped[str | None] = mapped_column(String(16))
    asked_at: Mapped[datetime | None] = mapped_column(TZDateTime)
    answered_at: Mapped[datetime | None] = mapped_column(TZDateTime)
    expires_at: Mapped[datetime] = mapped_column(TZDateTime, nullable=False)

    __table_args__ = (
        UniqueConstraint("listing_id", "restaurant_id", name="uq_approval_listing"),
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'expired')",
            name="approval_status_known",
        ),
        CheckConstraint("amount_minor >= 0", name="approval_amount_nonneg"),
    )


class LinkCode(TimestampMixin, Base):
    """A short-lived, single-use code that binds a phone to a kitchen.

    ⚠️ ONLY THE HASH IS STORED, HMAC-keyed with the same pepper as delivery
    codes and API keys. A leaked database must not hand over live codes.

    Rows serve two purposes. A row with a `restaurant_id` is an issued code; a
    row with `failed_by_handle` is a wrong guess, recorded so that a handle
    cannot brute-force a six-character code at leisure. Failures carry no
    restaurant, which is why that column is nullable.
    """

    __tablename__ = "link_codes"

    id: Mapped[uuid.UUID] = uuid_pk()
    restaurant_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("restaurants.id", ondelete="CASCADE")
    )
    code_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(TZDateTime, nullable=False, index=True)
    used_at: Mapped[datetime | None] = mapped_column(TZDateTime)
    used_by_handle: Mapped[str | None] = mapped_column(Text)

    # Brute-force accounting. Not a code — a record that somebody guessed.
    failed_by_handle: Mapped[str | None] = mapped_column(Text, index=True)
    last_failed_at: Mapped[datetime | None] = mapped_column(TZDateTime)
