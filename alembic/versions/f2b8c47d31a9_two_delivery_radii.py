"""two delivery radii, replacing the dead radius_m column

`radius_m` was set to 5000 for every restaurant and read by nothing, while
docs/00-SPEC.md promised "radius-limited" delivery. A column that exists but
is never consulted is exactly what let that claim look implemented for a
fortnight. It is dropped here rather than left to mislead the next person.

Two replace it, because a trade needs both sides happy: how far I will DRIVE
to deliver, and how far I will ACCEPT a delivery from. The stricter wins.

Revision ID: f2b8c47d31a9
Revises: e4a7b2f19c65
Create Date: 2026-08-02 16:55:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f2b8c47d31a9"
down_revision: str | None = "e4a7b2f19c65"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "restaurants",
        sa.Column(
            "deliver_radius_m",
            sa.Integer(),
            server_default=sa.text("5000"),
            nullable=False,
        ),
    )
    op.add_column(
        "restaurants",
        sa.Column(
            "accept_radius_m",
            sa.Integer(),
            server_default=sa.text("5000"),
            nullable=False,
        ),
    )
    # Carry the old value across rather than stamping the default over it, in
    # case anyone had set one by hand.
    op.execute(
        "UPDATE restaurants SET deliver_radius_m = radius_m, "
        "accept_radius_m = radius_m"
    )
    op.drop_column("restaurants", "radius_m")


def downgrade() -> None:
    op.add_column(
        "restaurants",
        sa.Column(
            "radius_m",
            sa.Integer(),
            server_default=sa.text("5000"),
            nullable=False,
        ),
    )
    # The two collapse back into the stricter of the pair, which is the one
    # that was actually being enforced.
    op.execute(
        "UPDATE restaurants SET radius_m = LEAST(deliver_radius_m, accept_radius_m)"
    )
    op.drop_column("restaurants", "accept_radius_m")
    op.drop_column("restaurants", "deliver_radius_m")
