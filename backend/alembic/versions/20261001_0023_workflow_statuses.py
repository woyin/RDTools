"""Add project-scoped work item workflow statuses.

Revision ID: 20261001_0023
Revises: 20260930_0022
Create Date: 2026-10-01
"""

import uuid

from alembic import op
import sqlalchemy as sa

from app.core.types import GUID

revision = "20261001_0023"
down_revision = "20260930_0022"
branch_labels = None
depends_on = None


SYSTEM_STATUSES = (
    ("needs_triage", "待整理", "todo", 10),
    ("needs_review", "待评审", "todo", 20),
    ("ready_for_planning", "待排期", "todo", 30),
    ("in_progress", "进行中", "in_progress", 40),
    ("needs_validation", "待验证", "in_progress", 50),
    ("done", "已完成", "done", 60),
    ("closed", "已关闭", "done", 70),
)


def upgrade() -> None:
    op.create_table(
        "workflow_statuses",
        sa.Column("project_id", GUID(), nullable=False),
        sa.Column("key", sa.String(length=50), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("category", sa.String(length=20), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("is_system", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("id", GUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "category IN ('todo', 'in_progress', 'done')",
            name="ck_workflow_status_category",
        ),
        sa.CheckConstraint("position >= 0", name="ck_workflow_status_position"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "key", name="uq_workflow_status_project_key"),
    )
    op.create_index(
        "ix_workflow_statuses_project_id", "workflow_statuses", ["project_id"]
    )

    bind = op.get_bind()
    project_ids = bind.execute(sa.text("SELECT id FROM projects")).scalars().all()
    rows = [
        {
            "id": uuid.uuid4().hex,
            "project_id": str(project_id),
            "key": key,
            "name": name,
            "category": category,
            "position": position,
            "is_system": True,
            "is_active": True,
        }
        for project_id in project_ids
        for key, name, category, position in SYSTEM_STATUSES
    ]
    if rows:
        bind.execute(
            sa.text(
                "INSERT INTO workflow_statuses "
                "(id, project_id, key, name, category, position, is_system, is_active) "
                "VALUES (:id, :project_id, :key, :name, :category, :position, :is_system, :is_active)"
            ),
            rows,
        )


def downgrade() -> None:
    op.drop_index("ix_workflow_statuses_project_id", table_name="workflow_statuses")
    op.drop_table("workflow_statuses")
