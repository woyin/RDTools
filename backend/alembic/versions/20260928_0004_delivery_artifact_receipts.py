"""Bind delivery artifacts to their trusted source and idempotent receipt.

Revision ID: 20260928_0004
Revises: 20260928_0003
Create Date: 2026-09-28
"""

from alembic import op
import sqlalchemy as sa

import app.core.types


revision = "20260928_0004"
down_revision = "20260928_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("delivery_artifacts") as batch_op:
        batch_op.add_column(
            sa.Column("attempt_id", app.core.types.GUID(length=32), nullable=True),
        )
        batch_op.add_column(
            sa.Column("work_item_id", app.core.types.GUID(length=32), nullable=True),
        )
        batch_op.add_column(
            sa.Column("repository_id", app.core.types.GUID(length=32), nullable=True),
        )
        batch_op.add_column(sa.Column("input_version", sa.String(length=64), nullable=True))
        batch_op.add_column(
            sa.Column(
                "trust_source", sa.String(length=30),
                server_default="self_reported", nullable=False,
            ),
        )
        batch_op.add_column(sa.Column("operation_id", sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column("request_hash", sa.String(length=64), nullable=True))
        batch_op.create_foreign_key(
            "fk_delivery_artifacts_attempt_id_execution_attempts",
            "execution_attempts", ["attempt_id"], ["id"], ondelete="SET NULL",
        )
        batch_op.create_foreign_key(
            "fk_delivery_artifacts_work_item_id_work_items",
            "work_items", ["work_item_id"], ["id"], ondelete="SET NULL",
        )
        batch_op.create_foreign_key(
            "fk_delivery_artifacts_repository_id_repositories",
            "repositories", ["repository_id"], ["id"], ondelete="SET NULL",
        )
        batch_op.create_index("ix_delivery_artifacts_attempt_id", ["attempt_id"])
        batch_op.create_index("ix_delivery_artifacts_work_item_id", ["work_item_id"])
        batch_op.create_index("ix_delivery_artifacts_repository_id", ["repository_id"])
        batch_op.create_unique_constraint(
            "uq_delivery_artifact_operation", ["created_by", "operation_id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("delivery_artifacts") as batch_op:
        batch_op.drop_constraint("uq_delivery_artifact_operation", type_="unique")
        batch_op.drop_index("ix_delivery_artifacts_repository_id")
        batch_op.drop_index("ix_delivery_artifacts_work_item_id")
        batch_op.drop_index("ix_delivery_artifacts_attempt_id")
        batch_op.drop_constraint(
            "fk_delivery_artifacts_repository_id_repositories", type_="foreignkey",
        )
        batch_op.drop_constraint(
            "fk_delivery_artifacts_work_item_id_work_items", type_="foreignkey",
        )
        batch_op.drop_constraint(
            "fk_delivery_artifacts_attempt_id_execution_attempts", type_="foreignkey",
        )
        batch_op.drop_column("request_hash")
        batch_op.drop_column("operation_id")
        batch_op.drop_column("trust_source")
        batch_op.drop_column("input_version")
        batch_op.drop_column("repository_id")
        batch_op.drop_column("work_item_id")
        batch_op.drop_column("attempt_id")
