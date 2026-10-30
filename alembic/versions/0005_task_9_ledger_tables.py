"""Task 9: chart of accounts and double-entry ledger.

Revision ID: 0005
Revises: 0004
"""

from alembic import op
import sqlalchemy as sa


revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chart_of_accounts",
        sa.Column("account_code", sa.String(length=10), primary_key=True),
        sa.Column("account_name", sa.String(length=120), nullable=False),
        sa.Column("account_type", sa.String(length=20), nullable=False),
        sa.Column("normal_balance", sa.String(length=6), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )

    op.create_table(
        "journal_entries",
        sa.Column("entry_id", sa.String(length=20), primary_key=True),
        sa.Column("entry_date", sa.Date(), nullable=False),
        sa.Column("description", sa.String(length=250), nullable=False),
        sa.Column(
            "status",
            sa.String(length=10),
            nullable=False,
            server_default="POSTED",
        ),
        sa.Column("reversal_of_entry_id", sa.String(length=20), nullable=True),
        sa.Column("created_at", sa.String(length=19), nullable=True),
        sa.ForeignKeyConstraint(
            ["reversal_of_entry_id"],
            ["journal_entries.entry_id"],
        ),
    )
    op.create_index(
        "ix_journal_entries_entry_date",
        "journal_entries",
        ["entry_date"],
        unique=False,
    )

    op.create_table(
        "journal_lines",
        sa.Column("line_id", sa.String(length=24), primary_key=True),
        sa.Column("entry_id", sa.String(length=20), nullable=False),
        sa.Column("account_code", sa.String(length=10), nullable=False),
        sa.Column("description", sa.String(length=200), nullable=True),
        sa.Column(
            "debit",
            sa.Numeric(precision=16, scale=2),
            nullable=False,
            server_default="0.00",
        ),
        sa.Column(
            "credit",
            sa.Numeric(precision=16, scale=2),
            nullable=False,
            server_default="0.00",
        ),
        sa.ForeignKeyConstraint(["entry_id"], ["journal_entries.entry_id"]),
        sa.ForeignKeyConstraint(
            ["account_code"],
            ["chart_of_accounts.account_code"],
        ),
        sa.CheckConstraint("debit >= 0", name="ck_journal_lines_debit_nonnegative"),
        sa.CheckConstraint("credit >= 0", name="ck_journal_lines_credit_nonnegative"),
        sa.CheckConstraint(
            "NOT (debit > 0 AND credit > 0)",
            name="ck_journal_lines_one_side_only",
        ),
    )
    op.create_index("ix_journal_lines_entry_id", "journal_lines", ["entry_id"])
    op.create_index("ix_journal_lines_account_code", "journal_lines", ["account_code"])


def downgrade() -> None:
    op.drop_index("ix_journal_lines_account_code", table_name="journal_lines")
    op.drop_index("ix_journal_lines_entry_id", table_name="journal_lines")
    op.drop_table("journal_lines")

    op.drop_index("ix_journal_entries_entry_date", table_name="journal_entries")
    op.drop_table("journal_entries")
    op.drop_table("chart_of_accounts")