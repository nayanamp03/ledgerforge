"""Add a unique idempotency key to ledger entries."""

from alembic import op
import sqlalchemy as sa

revision = "1ed075ec4795"
down_revision = "943c60769b56"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "journal_entries",
        sa.Column("idempotency_key", sa.String(length=40), nullable=True),
    )
    op.create_index(
        "uq_journal_entries_idempotency_key",
        "journal_entries",
        ["idempotency_key"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "uq_journal_entries_idempotency_key",
        table_name="journal_entries",
    )
    op.drop_column("journal_entries", "idempotency_key")
