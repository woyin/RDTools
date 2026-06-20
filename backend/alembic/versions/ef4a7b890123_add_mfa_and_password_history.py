"""Add MFA fields and password history to users table.

Revision ID: ef4a7b890123
Revises: cd3b5f67890a
Create Date: 2026-06-20
"""

from alembic import op
import sqlalchemy as sa

revision = "ef4a7b890123"
down_revision = "cd3b5f67890a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("mfa_enabled", sa.Boolean(), nullable=False, server_default=sa.text("0")))
    op.add_column("users", sa.Column("mfa_secret", sa.String(64), nullable=True))
    op.add_column("users", sa.Column("password_history", sa.String(1500), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "password_history")
    op.drop_column("users", "mfa_secret")
    op.drop_column("users", "mfa_enabled")
