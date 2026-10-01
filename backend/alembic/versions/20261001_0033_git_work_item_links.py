"""Persist Git commit, branch, and PR links against work item keys."""

from alembic import op
import sqlalchemy as sa

from app.core.types import GUID


revision = "20261001_0033"
down_revision = "20261001_0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "git_work_item_links",
        sa.Column("integration_id", GUID(), nullable=False),
        sa.Column("project_id", GUID(), nullable=False),
        sa.Column("work_item_id", GUID(), nullable=False),
        sa.Column("link_type", sa.String(length=30), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("url", sa.String(length=2000), nullable=True),
        sa.Column("branch", sa.String(length=255), nullable=True),
        sa.Column("author", sa.String(length=255), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("id", GUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["integration_id"], ["integrations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["work_item_id"], ["work_items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "integration_id", "link_type", "external_id", "work_item_id",
            name="uq_git_work_item_link_external",
        ),
    )
    op.create_index("ix_git_work_item_links_integration_id", "git_work_item_links", ["integration_id"])
    op.create_index("ix_git_work_item_links_project_id", "git_work_item_links", ["project_id"])
    op.create_index("ix_git_work_item_links_work_item_id", "git_work_item_links", ["work_item_id"])
    op.create_index(
        "ix_git_work_item_links_item_created", "git_work_item_links", ["work_item_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_git_work_item_links_item_created", table_name="git_work_item_links")
    op.drop_index("ix_git_work_item_links_work_item_id", table_name="git_work_item_links")
    op.drop_index("ix_git_work_item_links_project_id", table_name="git_work_item_links")
    op.drop_index("ix_git_work_item_links_integration_id", table_name="git_work_item_links")
    op.drop_table("git_work_item_links")
