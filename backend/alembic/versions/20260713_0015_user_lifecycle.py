"""add user lifecycle security fields

Revision ID: 20260713_0015
Revises: 20260713_0014
Create Date: 2026-07-13 00:15:00.000000
"""

from alembic import op
import sqlalchemy as sa

revision = "20260713_0015"
down_revision = "20260713_0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("must_change_password", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch.add_column(sa.Column("auth_epoch", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("auth_epoch")
        batch.drop_column("must_change_password")
