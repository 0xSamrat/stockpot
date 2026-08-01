"""restaurants: link a kitchen to the account that owns it

Before this, the website used one API key for every visitor, so every signed-in
account was the SAME kitchen. Nothing in the database said who owned what.

NULL means "seeded, nobody owns it". Every existing row — the five demo
kitchens and Judge's Cafe — stays NULL and keeps working exactly as before.
Only a real signup sets it.

UNIQUE so one account can never hold two kitchens. The claim endpoint is
idempotent; this makes the database enforce that rather than trust it.

Revision ID: a1f7c3e94d20
Revises: 8632c415082e
Create Date: 2026-08-01 21:45:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a1f7c3e94d20"
down_revision: str | None = "8632c415082e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "restaurants",
        sa.Column("auth_user_id", sa.UUID(), nullable=True),
    )
    # A partial index is not needed: UNIQUE in Postgres already allows many
    # NULLs, which is exactly what the six seeded kitchens rely on.
    op.create_unique_constraint(
        "uq_restaurants_auth_user_id", "restaurants", ["auth_user_id"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_restaurants_auth_user_id", "restaurants", type_="unique")
    op.drop_column("restaurants", "auth_user_id")
