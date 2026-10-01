"""Add project AI controls, feature attribution and in-flight budgets.

Revision ID: 20261001_0029
Revises: 20261001_0028
Create Date: 2026-10-01
"""

from alembic import op
import sqlalchemy as sa

from app.core.types import GUID


revision = "20261001_0029"
down_revision = "20261001_0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("projects") as batch:
        batch.add_column(sa.Column("ai_settings", sa.JSON(), nullable=False, server_default="{}"))

    with op.batch_alter_table("ai_usage_records") as batch:
        batch.add_column(sa.Column("feature_id", sa.String(length=100), nullable=True))
        batch.add_column(sa.Column("budget_reservation_id", GUID(), nullable=True))
        batch.create_index("ix_ai_usage_records_feature_id", ["feature_id"])
        batch.create_index("ix_ai_usage_records_budget_reservation_id", ["budget_reservation_id"])

    op.create_table(
        "ai_budget_reservations",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("project_id", GUID(), nullable=False),
        sa.Column("feature_id", sa.String(length=100), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("reserved_tokens", sa.Integer(), nullable=False),
        sa.Column("reserved_cost_usd", sa.Numeric(12, 6), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("settled_tokens", sa.Integer(), nullable=True),
        sa.Column("settled_cost_usd", sa.Numeric(12, 6), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ai_budget_reservations_project_id", "ai_budget_reservations", ["project_id"])
    op.create_index("ix_ai_budget_reservations_feature_id", "ai_budget_reservations", ["feature_id"])
    op.create_index("ix_ai_budget_reservations_period_start", "ai_budget_reservations", ["period_start"])
    op.create_index("ix_ai_budget_reservations_status", "ai_budget_reservations", ["status"])
    op.create_index("ix_ai_budget_reservations_expires_at", "ai_budget_reservations", ["expires_at"])
    with op.batch_alter_table("ai_usage_records") as batch:
        batch.create_foreign_key(
            "fk_ai_usage_budget_reservation",
            "ai_budget_reservations",
            ["budget_reservation_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("ai_usage_records") as batch:
        batch.drop_constraint("fk_ai_usage_budget_reservation", type_="foreignkey")
        batch.drop_index("ix_ai_usage_records_budget_reservation_id")
        batch.drop_index("ix_ai_usage_records_feature_id")
        batch.drop_column("budget_reservation_id")
        batch.drop_column("feature_id")
    op.drop_index("ix_ai_budget_reservations_expires_at", table_name="ai_budget_reservations")
    op.drop_index("ix_ai_budget_reservations_status", table_name="ai_budget_reservations")
    op.drop_index("ix_ai_budget_reservations_period_start", table_name="ai_budget_reservations")
    op.drop_index("ix_ai_budget_reservations_feature_id", table_name="ai_budget_reservations")
    op.drop_index("ix_ai_budget_reservations_project_id", table_name="ai_budget_reservations")
    op.drop_table("ai_budget_reservations")
    with op.batch_alter_table("projects") as batch:
        batch.drop_column("ai_settings")
