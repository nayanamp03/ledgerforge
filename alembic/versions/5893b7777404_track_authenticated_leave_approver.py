"""track authenticated leave approver

Revision ID: 5893b7777404
Revises: 8a81cff90b28
"""

from alembic import op
import sqlalchemy as sa


revision = "5893b7777404"
down_revision = "8a81cff90b28"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    existing_columns = {
        column["name"]
        for column in inspector.get_columns("leave_requests")
    }

    foreign_keys = inspector.get_foreign_keys("leave_requests")

    has_user_fk = any(
        fk.get("referred_table") == "users"
        and fk.get("constrained_columns") == ["decided_by_user_id"]
        and fk.get("referred_columns") == ["user_id"]
        for fk in foreign_keys
    )

    with op.batch_alter_table(
        "leave_requests",
        recreate="always",
    ) as batch_op:

        if "decided_by_user_id" not in existing_columns:
            batch_op.add_column(
                sa.Column(
                    "decided_by_user_id",
                    sa.String(length=36),
                    nullable=True,
                )
            )

        if not has_user_fk:
            batch_op.create_foreign_key(
                "fk_leave_requests_decided_by_user_id_users",
                "users",
                ["decided_by_user_id"],
                ["user_id"],
            )


def downgrade() -> None:
    with op.batch_alter_table(
        "leave_requests",
        recreate="always",
    ) as batch_op:
        batch_op.drop_constraint(
            "fk_leave_requests_decided_by_user_id_users",
            type_="foreignkey",
        )
        batch_op.drop_column("decided_by_user_id")