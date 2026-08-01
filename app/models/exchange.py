"""Listings and bids — the deterministic core.

NO LLM EVER TOUCHES THESE TABLES' LOGIC. Agents decide; the exchange clears.

The two auctions run in opposite directions (docs/00-SPEC.md):

    SURPLUS   seller posts, buyers bid, ASCENDING  — highest wins
              reserve_minor is a FLOOR (reserve price)
    SHORTAGE  buyer posts, sellers bid, DESCENDING — lowest wins
              reserve_minor is a CEILING (walk-away price)

One column, two opposite meanings. Every comparison against `reserve_minor`
must branch on `kind`. Getting this backwards is silent and expensive.

The SHORTAGE ceiling must NEVER be published on `market.events`. If sellers
can see the buyer's walk-away price they all bid one unit under it and the
descending auction stops being an auction.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Qty, TimestampMixin, TZDateTime, uuid_pk

LISTING_KINDS = ("SURPLUS", "SHORTAGE")
LISTING_STATUSES = ("open", "closed", "settled", "expired", "cancelled")
BID_STATUSES = ("live", "superseded", "won", "lost", "withdrawn")


class Listing(TimestampMixin, Base):
    __tablename__ = "listings"

    id: Mapped[uuid.UUID] = uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("restaurants.id", ondelete="CASCADE"),
        nullable=False,
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    item_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("items.id", ondelete="CASCADE"), nullable=False
    )
    qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)

    # SURPLUS: floor. SHORTAGE: ceiling (== the Prava mandate cap). Never
    # broadcast for SHORTAGE.
    reserve_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)  # DELTA 6

    closes_at: Mapped[datetime] = mapped_column(TZDateTime, nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="open",
        server_default=text("'open'"),
        index=True,
    )

    # A big spoiling lot is split into parcels so several kitchens can each
    # take a share — see app/brain/parcels.py. These link the parcels of one
    # lot together. NULL when a listing was never split.
    parcel_group_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), index=True
    )
    parcel_index: Mapped[int | None] = mapped_column(Integer)  # 1-based
    parcel_count: Mapped[int | None] = mapped_column(Integer)

    # Circular FK with bids — created with use_alter so the migration can
    # order the two tables.
    winner_bid_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("bids.id", use_alter=True, name="fk_listings_winner_bid_id"),
    )

    __table_args__ = (
        CheckConstraint("kind IN ('SURPLUS', 'SHORTAGE')", name="kind_known"),
        CheckConstraint(
            "status IN ('open', 'closed', 'settled', 'expired', 'cancelled')",
            name="status_known",
        ),
        CheckConstraint("qty > 0", name="qty_positive"),
        CheckConstraint("reserve_minor > 0", name="reserve_positive"),
    )


class Bid(TimestampMixin, Base):
    """DELTA 1 vs docs/01-ARCHITECTURE.md.

    The spec'd `UNIQUE(listing_id, restaurant_id)` meant a restaurant could
    never raise its bid without overwriting the previous row — which both
    breaks an ascending auction and destroys the audit trail.

    Replaced with a PARTIAL unique index on `status = 'live'`: one live bid per
    restaurant per listing, unlimited superseded history. That is what P4-02
    actually asks for.
    """

    __tablename__ = "bids"

    id: Mapped[uuid.UUID] = uuid_pk()
    listing_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("listings.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    restaurant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("restaurants.id", ondelete="CASCADE"),
        nullable=False,
    )
    price_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)  # DELTA 6
    qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="live", server_default=text("'live'")
    )

    __table_args__ = (
        Index(
            "uq_bid_one_live_per_restaurant",
            "listing_id",
            "restaurant_id",
            unique=True,
            postgresql_where=text("status = 'live'"),
        ),
        # P4-03 tie-break is (earliest created_at, then lowest restaurant id).
        # This index makes that ordering cheap and, more importantly, makes the
        # clearing query deterministic.
        Index("ix_bid_clearing_order", "listing_id", "price_minor", "created_at"),
        CheckConstraint(
            "status IN ('live', 'superseded', 'won', 'lost', 'withdrawn')",
            name="status_known",
        ),
        CheckConstraint("price_minor > 0", name="price_positive"),
        CheckConstraint("qty > 0", name="qty_positive"),
    )
