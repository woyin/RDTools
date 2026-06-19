"""Add watches, votes, components, versions, security levels, project templates.

Revision ID: 20260619_0008
Revises: cd3b5f67890a
Create Date: 2026-06-19
"""

from alembic import op
import sqlalchemy as sa

revision = "20260619_0008"
down_revision = "cd3b5f67890a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # --- watches ---
    op.create_table(
        "watches",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False, index=True),
        sa.Column("entity_type", sa.String(50), nullable=False, index=True),
        sa.Column("entity_id", sa.String(32), nullable=False, index=True),
        sa.UniqueConstraint("user_id", "entity_type", "entity_id", name="uq_watch_user_entity"),
    )
    op.create_index("ix_watch_entity", "watches", ["entity_type", "entity_id"])

    # --- votes ---
    op.create_table(
        "votes",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False, index=True),
        sa.Column("entity_type", sa.String(50), nullable=False, index=True),
        sa.Column("entity_id", sa.String(32), nullable=False, index=True),
        sa.UniqueConstraint("user_id", "entity_type", "entity_id", name="uq_vote_user_entity"),
    )
    op.create_index("ix_vote_entity", "votes", ["entity_type", "entity_id"])

    # --- components ---
    op.create_table(
        "components",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False, index=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("lead_id", sa.String(32), sa.ForeignKey("users.id"), nullable=True),
        sa.UniqueConstraint("project_id", "name", name="uq_component_project_name"),
    )

    # --- work_item_components ---
    op.create_table(
        "work_item_components",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.Column("work_item_id", sa.String(32), sa.ForeignKey("work_items.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("component_id", sa.String(32), sa.ForeignKey("components.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.UniqueConstraint("work_item_id", "component_id", name="uq_wi_component"),
    )

    # --- security_levels ---
    op.create_table(
        "security_levels",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False, index=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("allowed_roles", sa.String(200), nullable=False, server_default="owner,admin"),
        sa.UniqueConstraint("project_id", "name", name="uq_security_level_project_name"),
    )

    # --- work_item_security_levels ---
    op.create_table(
        "work_item_security_levels",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.Column("work_item_id", sa.String(32), sa.ForeignKey("work_items.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("security_level_id", sa.String(32), sa.ForeignKey("security_levels.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.UniqueConstraint("work_item_id", name="uq_wi_security_level"),
    )

    # --- project_templates ---
    op.create_table(
        "project_templates",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.Column("name", sa.String(200), nullable=False, unique=True),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("template_type", sa.String(50), nullable=False, server_default="simple", index=True),
        sa.Column("icon", sa.String(50), nullable=True),
        sa.Column("workflow_config", sa.Text, nullable=True),
        sa.Column("custom_fields_config", sa.Text, nullable=True),
        sa.Column("board_config", sa.Text, nullable=True),
        sa.Column("issue_types_config", sa.Text, nullable=True),
        sa.Column("is_system", sa.Boolean, nullable=False, server_default=sa.text("0")),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("1")),
    )

    # --- project_versions ---
    op.create_table(
        "project_versions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("projects.id"), nullable=False, index=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("release_date", sa.Date, nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="unreleased", index=True),
        sa.Column("released_by", sa.String(32), sa.ForeignKey("users.id"), nullable=True),
        sa.UniqueConstraint("project_id", "name", name="uq_version_project_name"),
    )

    # --- work_item_versions ---
    op.create_table(
        "work_item_versions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.Column("work_item_id", sa.String(32), sa.ForeignKey("work_items.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("version_id", sa.String(32), sa.ForeignKey("project_versions.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("version_type", sa.String(20), nullable=False),
        sa.UniqueConstraint("work_item_id", "version_id", "version_type", name="uq_wi_version"),
    )


def downgrade() -> None:
    op.drop_table("work_item_versions")
    op.drop_table("project_versions")
    op.drop_table("project_templates")
    op.drop_table("work_item_security_levels")
    op.drop_table("security_levels")
    op.drop_table("work_item_components")
    op.drop_table("components")
    op.drop_index("ix_vote_entity", table_name="votes")
    op.drop_table("votes")
    op.drop_index("ix_watch_entity", table_name="watches")
    op.drop_table("watches")
