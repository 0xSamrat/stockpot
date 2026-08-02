"""seller payouts: accounts, payout runs, and claiming ledger entries

Prava cannot send money out — every outbound route 404s exactly like a
nonsense control path (R1, probed 2 Aug, scripts/probe-prava-payouts.py). So
what we owe a seller has to leave on a rail of our own, and this is the schema
that tracks it.

The load-bearing part is one nullable column: `ledger_entries.payout_id`.
A row holds at most one payout id, so claiming with `WHERE payout_id IS NULL`
lets the database decide who wins a race, and the same money can never be paid
twice. "Still owed" is just the unclaimed rows.

Revision ID: e4a7b2f19c65
Revises: c5e29b71f883
Create Date: 2026-08-02 13:45:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e4a7b2f19c65"
down_revision: str | None = "c5e29b71f883"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "payout_accounts",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("method", sa.String(length=8), nullable=False),
        sa.Column("account_name", sa.Text(), nullable=False),
        # Fernet ciphertext. Never the account number in the clear.
        sa.Column("details_enc", sa.Text(), nullable=False),
        sa.Column("ifsc", sa.String(length=16), nullable=True),
        sa.Column("masked", sa.String(length=32), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "method IN ('bank', 'upi')", name=op.f("ck_payout_accounts_method_known")
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name=op.f("fk_payout_accounts_restaurant_id_restaurants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payout_accounts")),
        # One destination per kitchen. Two would mean guessing which to use.
        sa.UniqueConstraint(
            "restaurant_id", name=op.f("uq_payout_accounts_restaurant_id")
        ),
    )
    op.create_index(
        op.f("ix_payout_accounts_created_at"),
        "payout_accounts",
        ["created_at"],
        unique=False,
    )

    op.create_table(
        "payouts",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("restaurant_id", sa.UUID(), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column(
            "status",
            sa.String(length=16),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column("rail", sa.String(length=32), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        # Snapshotted, so changing bank details later cannot rewrite history.
        sa.Column("destination_masked", sa.String(length=32), nullable=True),
        sa.Column("destination_name", sa.Text(), nullable=True),
        sa.Column("destination_method", sa.String(length=8), nullable=True),
        sa.Column("reference", sa.Text(), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "amount_minor > 0", name=op.f("ck_payouts_amount_positive")
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'paid', 'failed')",
            name=op.f("ck_payouts_status_known"),
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name=op.f("fk_payouts_restaurant_id_restaurants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payouts")),
        # TIER 1 rule 5: a retry must never send the money twice.
        sa.UniqueConstraint("idempotency_key", name="uq_payout_idempotency"),
    )
    op.create_index(
        op.f("ix_payouts_created_at"), "payouts", ["created_at"], unique=False
    )
    op.create_index(
        op.f("ix_payouts_restaurant_id"), "payouts", ["restaurant_id"], unique=False
    )

    # The anti-double-pay column. NULL means still owed.
    op.add_column(
        "ledger_entries", sa.Column("payout_id", sa.UUID(), nullable=True)
    )
    op.create_index(
        op.f("ix_ledger_entries_payout_id"),
        "ledger_entries",
        ["payout_id"],
        unique=False,
    )
    # RESTRICT, not CASCADE: deleting a payout that has already cleared ledger
    # rows would silently make that money owed again.
    op.create_foreign_key(
        op.f("fk_ledger_entries_payout_id_payouts"),
        "ledger_entries",
        "payouts",
        ["payout_id"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_ledger_entries_payout_id_payouts"),
        "ledger_entries",
        type_="foreignkey",
    )
    op.drop_index(op.f("ix_ledger_entries_payout_id"), table_name="ledger_entries")
    op.drop_column("ledger_entries", "payout_id")

    op.drop_index(op.f("ix_payouts_restaurant_id"), table_name="payouts")
    op.drop_index(op.f("ix_payouts_created_at"), table_name="payouts")
    op.drop_table("payouts")

    op.drop_index(op.f("ix_payout_accounts_created_at"), table_name="payout_accounts")
    op.drop_table("payout_accounts")
