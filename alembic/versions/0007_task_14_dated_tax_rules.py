"""task 14: dated tax parameters and a tax rule audit trail

Revision ID: 0007_task_14
Revises: 5893b7777404
"""
from alembic import op
import sqlalchemy as sa

revision = "0007_task_14"
down_revision = "5893b7777404"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. tax_parameters: a parameter may now have several dated versions (primary key = parameter + effective_from).
    #    Existing rows become the version in force since the start of FY2025-26.
    #    SQLite cannot change a primary key in place, so the table is rebuilt (this also works on PostgreSQL).
    bind = op.get_bind()
    rows = bind.execute(sa.text("SELECT parameter, value, note FROM tax_parameters")).fetchall()
    op.drop_table("tax_parameters")
    op.create_table(
        "tax_parameters",
        sa.Column("parameter", sa.String(40), primary_key=True),
        sa.Column("effective_from", sa.Date(), primary_key=True, server_default="2025-04-01"),
        sa.Column("value", sa.Numeric(14, 2), nullable=False),
        sa.Column("note", sa.String(300), nullable=True),
    )
    for r in rows:
        bind.execute(
            sa.text("INSERT INTO tax_parameters (parameter, effective_from, value, note) VALUES (:p, :e, :v, :n)"),
            {"p": r[0], "e": "2025-04-01", "v": r[1], "n": r[2]},
        )

    # 2. the audit trail of rule changes
    op.create_table(
        "tax_rule_audit",
        sa.Column("audit_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("changed_at", sa.String(19), nullable=False),
        sa.Column("changed_by", sa.String(40), nullable=False),
        sa.Column("rule_type", sa.String(12), nullable=False),
        sa.Column("rule_key", sa.String(60), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("old_value", sa.String(300), nullable=True),
        sa.Column("new_value", sa.String(300), nullable=False),
        sa.Column("reason", sa.String(300), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("tax_rule_audit")
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT parameter, value, note FROM tax_parameters t WHERE effective_from = "
                "(SELECT MIN(effective_from) FROM tax_parameters x WHERE x.parameter = t.parameter)")
    ).fetchall()
    op.drop_table("tax_parameters")
    op.create_table(
        "tax_parameters",
        sa.Column("parameter", sa.String(40), primary_key=True),
        sa.Column("value", sa.Numeric(14, 2), nullable=False),
        sa.Column("note", sa.String(300), nullable=True),
    )
    for r in rows:
        bind.execute(sa.text("INSERT INTO tax_parameters (parameter, value, note) VALUES (:p, :v, :n)"), {"p": r[0], "v": r[1], "n": r[2]})
