"""Cache summaries against the exact work item revision and content hash."""

from alembic import op
import sqlalchemy as sa

from app.core.types import GUID


revision = "20261001_0030"
down_revision = "20261001_0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_work_item_summaries",
        sa.Column("work_item_id", GUID(), nullable=False),
        sa.Column("project_id", GUID(), nullable=False),
        sa.Column("source_hash", sa.String(length=64), nullable=False),
        sa.Column("source_revision", sa.Integer(), nullable=False),
        sa.Column("max_length", sa.String(length=20), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("key_points", sa.JSON(), nullable=False),
        sa.Column("generation_model", sa.String(length=255), nullable=True),
        sa.Column("prompt_version", sa.String(length=100), nullable=False),
        sa.Column("id", GUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["work_item_id"], ["work_items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "work_item_id", "source_hash", "max_length",
            name="uq_ai_work_item_summary_source_length",
        ),
    )
    op.create_index(
        "ix_ai_work_item_summaries_work_item_id", "ai_work_item_summaries", ["work_item_id"]
    )
    op.create_index(
        "ix_ai_work_item_summaries_project_id", "ai_work_item_summaries", ["project_id"]
    )
    op.create_index(
        "ix_ai_work_item_summaries_work_item_source",
        "ai_work_item_summaries", ["work_item_id", "source_hash"],
    )


def downgrade() -> None:
    op.drop_index("ix_ai_work_item_summaries_work_item_source", table_name="ai_work_item_summaries")
    op.drop_index("ix_ai_work_item_summaries_project_id", table_name="ai_work_item_summaries")
    op.drop_index("ix_ai_work_item_summaries_work_item_id", table_name="ai_work_item_summaries")
    op.drop_table("ai_work_item_summaries")
