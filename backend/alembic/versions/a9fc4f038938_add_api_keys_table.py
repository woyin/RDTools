"""add_api_keys_table

Revision ID: a9fc4f038938
Revises: 856990c6b901
Create Date: 2026-05-25 14:05:17.356615
"""

from alembic import op
import sqlalchemy as sa

from app.core.types import GUID


# revision identifiers, used by Alembic.
revision = "a9fc4f038938"
down_revision = "856990c6b901"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "api_keys",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("key_prefix", sa.String(length=30), nullable=False),
        sa.Column("user_id", GUID(), nullable=False),
        sa.Column("scope_projects", sa.Text(), server_default="[]", nullable=False),
        sa.Column("scope_entities", sa.Text(), server_default="[]", nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column("last_used_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key_hash"),
    )


def downgrade() -> None:
    op.drop_table("api_keys")
