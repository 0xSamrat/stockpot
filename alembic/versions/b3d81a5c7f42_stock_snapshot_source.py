"""stock_snapshots: did a person count this, or did we make it up

Starting a new kitchen with sample sales writes stock as well as orders, so
onboarding ticked "count what is on your shelf" for a shelf nobody had looked
at — and the guided setup then skipped that screen entirely, because it
thought the job was done.

A tick has to mean the owner did it. Only rows written by POST /stock/count
are 'counted'.

Defaults to 'counted' so every existing row keeps exactly the meaning it has
today; generated stock has to declare itself.

Revision ID: b3d81a5c7f42
Revises: a1f7c3e94d20
Create Date: 2026-08-01 22:45:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b3d81a5c7f42"
down_revision: str | None = "a1f7c3e94d20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "stock_snapshots",
        sa.Column(
            "source",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'counted'"),
        ),
    )
    op.create_check_constraint(
        "stock_source_known",
        "stock_snapshots",
        "source IN ('counted', 'generated')",
    )


def downgrade() -> None:
    op.drop_constraint("stock_source_known", "stock_snapshots", type_="check")
    op.drop_column("stock_snapshots", "source")
