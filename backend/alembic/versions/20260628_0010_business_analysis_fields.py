"""add business analysis fields to requirements

Revision ID: 20260628_0010
Revises: 20260619_0009
Create Date: 2026-06-28 00:10:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "20260628_0010"
down_revision = "20260619_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("requirements", sa.Column("business_value", sa.Text(), nullable=True))
    op.add_column("requirements", sa.Column("value_outcome", sa.String(length=255), nullable=True))
    op.add_column("requirements", sa.Column("value_metric", sa.String(length=255), nullable=True))
    op.add_column("requirements", sa.Column("stakeholder", sa.String(length=255), nullable=True))
    op.create_index("ix_requirements_value_outcome", "requirements", ["value_outcome"])


def downgrade() -> None:
    op.drop_index("ix_requirements_value_outcome", table_name="requirements")
    op.drop_column("requirements", "stakeholder")
    op.drop_column("requirements", "value_metric")
    op.drop_column("requirements", "value_outcome")
    op.drop_column("requirements", "business_value")
