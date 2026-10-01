"""Store confirmed AI-assisted project reports with their data snapshot."""

from alembic import op
import sqlalchemy as sa

from app.core.types import GUID


revision = "20261001_0032"
down_revision = "20261001_0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "project_reports",
        sa.Column("project_id", GUID(), nullable=False),
        sa.Column("draft_id", GUID(), nullable=False),
        sa.Column("report_type", sa.String(length=30), nullable=False),
        sa.Column("date_from", sa.Date(), nullable=False),
        sa.Column("date_to", sa.Date(), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("narrative", sa.JSON(), nullable=False),
        sa.Column("created_by", GUID(), nullable=False),
        sa.Column("published_by", GUID(), nullable=False),
        sa.Column("published_at", sa.DateTime(), nullable=False),
        sa.Column("id", GUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["draft_id"], ["ai_drafts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["published_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("draft_id", name="uq_project_reports_draft"),
    )
    op.create_index("ix_project_reports_project_id", "project_reports", ["project_id"])
    op.create_index(
        "ix_project_reports_project_published",
        "project_reports",
        ["project_id", "published_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_project_reports_project_published", table_name="project_reports")
    op.drop_index("ix_project_reports_project_id", table_name="project_reports")
    op.drop_table("project_reports")
