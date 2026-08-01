"""restaurants: where this kitchen's payment request goes

There was ONE `OWNER_EMAIL` setting shared by every kitchen, falling back to
"owner@example.com". Fine while the only kitchens were seeded; wrong the
moment real people sign up, because every payment request would have gone to
the same person.

⚠️ NOT A STORED CARD. Prava authorisations need the owner's passkey and
expire quickly, so nothing can be authorised in advance. This is only who to
ask when a trade is actually won.

NULL falls back to the setting, so every existing kitchen behaves exactly as
it does today.

Revision ID: c5e29b71f883
Revises: b3d81a5c7f42
Create Date: 2026-08-01 23:10:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c5e29b71f883"
down_revision: str | None = "b3d81a5c7f42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("restaurants", sa.Column("owner_email", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("restaurants", "owner_email")
