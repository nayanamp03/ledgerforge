"""Enforce unique once-only ledger source entries."""
from alembic import op
import sqlalchemy as sa

revision = "943c60769b56"
down_revision = "756fd85f3d23"
branch_labels = None
depends_on = None

INDEX_NAME = "uq_journal_entries_once_only_source"
PREDICATE = (
    "source_type IN ("
    "'PAYROLL_RUN', 'INVOICE', 'INVOICE_PAYMENT', "
    "'EXPENSE', 'EXPENSE_PAYMENT'"
    ")"
)


def upgrade() -> None:
    op.create_index(
        INDEX_NAME,
        "journal_entries",
        ["source_type", "source_id"],
        unique=True,
        sqlite_where=sa.text(PREDICATE),
        postgresql_where=sa.text(PREDICATE),
    )


def downgrade() -> None:
    op.drop_index(INDEX_NAME, table_name="journal_entries")
