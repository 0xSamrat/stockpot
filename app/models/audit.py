"""Agent decision audit trail.

CLAUDE.md TIER 3: "the audit trail IS a product feature, not debug output."
Append-only and attributable — every row says which restaurant, which node,
what went in, what the model said, what came out, and which LangSmith trace to
open. Beat 5 of the demo leans on this.
"""

from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, uuid_pk


class AgentDecision(TimestampMixin, Base):
    __tablename__ = "agent_decisions"

    id: Mapped[uuid.UUID] = uuid_pk()
    restaurant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("restaurants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    listing_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("listings.id", ondelete="SET NULL"), index=True
    )
    # perceive | deliberate | policy_gate | act | await_human | record
    node: Mapped[str] = mapped_column(String(32), nullable=False)
    input_jsonb: Mapped[dict | None] = mapped_column(JSONB)
    reasoning: Mapped[str | None] = mapped_column(Text)
    output_jsonb: Mapped[dict | None] = mapped_column(JSONB)
    langsmith_run_id: Mapped[str | None] = mapped_column(Text)
