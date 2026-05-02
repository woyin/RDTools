"""baseline schema

Revision ID: 20260501_0001
Revises:
Create Date: 2026-05-01
"""

from collections.abc import Sequence

from alembic import op

from app.core.database import Base
import app.models  # noqa: F401 - register model metadata

revision: str = "20260501_0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
