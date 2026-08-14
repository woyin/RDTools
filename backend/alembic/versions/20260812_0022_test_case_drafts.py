"""test case drafts

Revision ID: 20260812_0022
Revises: 20260811_0021
Create Date: 2026-08-12 00:22:00.000000

Adds the ``test_case_drafts`` table: persisted AI Drafts of generated test
cases awaiting human review and adoption (ADR-0013).
"""

from alembic import op
import sqlalchemy as sa

from app.core.types import GUID

revision = "20260812_0022"
down_revision = "20260811_0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "test_case_drafts",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("project_id", GUID(), nullable=False),
        sa.Column("requirement_id", GUID(), nullable=True),
        sa.Column("work_item_id", GUID(), nullable=True),
        sa.Column("suggested_by", GUID(), nullable=False),
        sa.Column("test_type", sa.String(length=50), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("accepted", sa.Boolean(), nullable=True),
        sa.Column("feedback", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["requirement_id"], ["requirements.id"]),
        sa.ForeignKeyConstraint(["work_item_id"], ["work_items.id"]),
        sa.ForeignKeyConstraint(["suggested_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_test_case_drafts_project_id", "test_case_drafts", ["project_id"])
    op.create_index("ix_test_case_drafts_requirement_id", "test_case_drafts", ["requirement_id"])
    op.create_index("ix_test_case_drafts_work_item_id", "test_case_drafts", ["work_item_id"])


def downgrade() -> None:
    op.drop_index("ix_test_case_drafts_work_item_id", table_name="test_case_drafts")
    op.drop_index("ix_test_case_drafts_requirement_id", table_name="test_case_drafts")
    op.drop_index("ix_test_case_drafts_project_id", table_name="test_case_drafts")
    op.drop_table("test_case_drafts")
