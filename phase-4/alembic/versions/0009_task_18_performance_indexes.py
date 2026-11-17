"""task 18: indexes chosen from EXPLAIN output (see docs/PERFORMANCE.md)

Revision ID: 0009_task_18
Revises: 0008_task_16
"""
from alembic import op

revision = "0009_task_18"
down_revision = "0008_task_16"
branch_labels = None
depends_on = None

INDEXES = [
    # Trial balance / P&L / balance sheet: the join + group-by reads entry_id, account_code, debit, credit from the same index.
    ("ix_journal_lines_entry_account_amounts", "journal_lines", ["entry_id", "account_code", "debit", "credit"]),
    # Ledger lines of one account, filtered and ordered by entry date: the date range and status filter live on the entry.
    ("ix_journal_entries_status_date", "journal_entries", ["status", "entry_date"]),
    ("ix_journal_lines_account_entry", "journal_lines", ["account_code", "entry_id"]),
    # "Expenses of one vendor, newest first" no longer needs a temporary sort.
    ("ix_expenses_vendor_date", "expenses", ["vendor_id", "expense_date"]),
]


def upgrade() -> None:
    for name, table, cols in INDEXES:
        op.create_index(name, table, cols)


def downgrade() -> None:
    for name, table, _cols in reversed(INDEXES):
        op.drop_index(name, table_name=table)
