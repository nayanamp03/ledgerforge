
"""task 11 vendors and expenses

Revision ID: 756fd85f3d23
Revises: 0006
"""

from alembic import op
import sqlalchemy as sa

revision = "756fd85f3d23"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "vendors",
        sa.Column("vendor_id", sa.String(10), primary_key=True),
        sa.Column("vendor_name", sa.String(120), nullable=False),
        sa.Column("primary_expense_account", sa.String(10), nullable=False),
        sa.Column("payment_terms_days", sa.Integer(), nullable=False),
        sa.Column("city", sa.String(60), nullable=True),
        sa.Column("gst_registration", sa.String(30), nullable=True),
        sa.Column("is_active", sa.String(1), nullable=False),
        sa.ForeignKeyConstraint(
            ["primary_expense_account"],
            ["chart_of_accounts.account_code"],
        ),
    )

    op.create_table(
        "expenses",
        sa.Column("expense_id", sa.String(12), primary_key=True),
        sa.Column("expense_date", sa.Date(), nullable=False),
        sa.Column("category_account", sa.String(10), nullable=False),
        sa.Column("vendor_id", sa.String(10), nullable=False),
        sa.Column("bill_reference", sa.String(30), nullable=False),
        sa.Column("description", sa.String(200), nullable=False),
        sa.Column("department_id", sa.String(10), nullable=True),
        sa.Column("amount_excl_gst", sa.Numeric(16, 2), nullable=False),
        sa.Column("gst_rate_percent", sa.Numeric(5, 2), nullable=False),
        sa.Column("gst_amount", sa.Numeric(16, 2), nullable=False),
        sa.Column("total_amount", sa.Numeric(16, 2), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("paid_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("payment_mode", sa.String(20), nullable=True),
        sa.Column("submitted_by", sa.String(12), nullable=True),
        sa.Column("approved_by", sa.String(12), nullable=True),
        sa.Column("ledger_entry_id", sa.String(12), nullable=True),
        sa.Column("payment_ledger_entry_id", sa.String(12), nullable=True),
        sa.ForeignKeyConstraint(
            ["category_account"], ["chart_of_accounts.account_code"]
        ),
        sa.ForeignKeyConstraint(["vendor_id"], ["vendors.vendor_id"]),
        sa.ForeignKeyConstraint(
            ["department_id"], ["departments.department_id"]
        ),
        sa.ForeignKeyConstraint(
            ["ledger_entry_id"], ["journal_entries.entry_id"]
        ),
        sa.ForeignKeyConstraint(
            ["payment_ledger_entry_id"], ["journal_entries.entry_id"]
        ),
    )

    op.create_index("ix_expenses_expense_date", "expenses", ["expense_date"])
    op.create_index("ix_expenses_vendor_id", "expenses", ["vendor_id"])
    op.create_index("ix_expenses_status", "expenses", ["status"])


def downgrade() -> None:
    op.drop_index("ix_expenses_status", table_name="expenses")
    op.drop_index("ix_expenses_vendor_id", table_name="expenses")
    op.drop_index("ix_expenses_expense_date", table_name="expenses")
    op.drop_table("expenses")
    op.drop_table("vendors")
