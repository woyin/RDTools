"""persist frozen run context and authorization

Revision ID: fa17b30182ce
Revises: ad6d0209c56b
Create Date: 2026-09-27 00:00:00.000000
"""

from alembic import op
import sqlalchemy as sa

import app.core.types


revision = "fa17b30182ce"
down_revision = "ad6d0209c56b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("agent_runs", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("context_bundle_id", app.core.types.GUID(length=32), nullable=True)
        )
        batch_op.add_column(sa.Column("authorization_snapshot", sa.JSON(), nullable=True))
        batch_op.create_index(
            batch_op.f("ix_agent_runs_context_bundle_id"),
            ["context_bundle_id"],
            unique=False,
        )
        batch_op.create_foreign_key(
            "fk_agent_runs_context_bundle_id",
            "context_bundles",
            ["context_bundle_id"],
            ["id"],
            ondelete="SET NULL",
        )

    with op.batch_alter_table("coding_agent_runs", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("context_bundle_id", app.core.types.GUID(length=32), nullable=True)
        )
        batch_op.add_column(sa.Column("input_version", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("authorization_snapshot", sa.JSON(), nullable=True))
        batch_op.create_index(
            batch_op.f("ix_coding_agent_runs_context_bundle_id"),
            ["context_bundle_id"],
            unique=False,
        )
        batch_op.create_foreign_key(
            "fk_coding_agent_runs_context_bundle_id",
            "context_bundles",
            ["context_bundle_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("coding_agent_runs", schema=None) as batch_op:
        batch_op.drop_constraint(
            "fk_coding_agent_runs_context_bundle_id", type_="foreignkey"
        )
        batch_op.drop_index(batch_op.f("ix_coding_agent_runs_context_bundle_id"))
        batch_op.drop_column("authorization_snapshot")
        batch_op.drop_column("input_version")
        batch_op.drop_column("context_bundle_id")

    with op.batch_alter_table("agent_runs", schema=None) as batch_op:
        batch_op.drop_constraint(
            "fk_agent_runs_context_bundle_id", type_="foreignkey"
        )
        batch_op.drop_index(batch_op.f("ix_agent_runs_context_bundle_id"))
        batch_op.drop_column("authorization_snapshot")
        batch_op.drop_column("context_bundle_id")
