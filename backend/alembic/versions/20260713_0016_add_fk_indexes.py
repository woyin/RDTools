"""add indexes on foreign-key columns for query performance

Revision ID: 20260713_0016
Revises: 20260713_0015
Create Date: 2026-07-13 00:16:00.000000
"""

from alembic import op
import sqlalchemy as sa

revision = "20260713_0016"
down_revision = "20260713_0015"
branch_labels = None
depends_on = None

_INDEXES = [
    ("work_items", "ix_work_items_reporter_id", "reporter_id"),
    ("intake_sources", "ix_intake_sources_created_by_id", "created_by_id"),
    ("releases", "ix_releases_owner_id", "owner_id"),
    ("release_items", "ix_release_items_owner_id", "owner_id"),
    ("test_runs", "ix_test_runs_sprint_id", "sprint_id"),
    ("test_runs", "ix_test_runs_release_id", "release_id"),
    ("test_runs", "ix_test_runs_owner_id", "owner_id"),
    ("test_run_results", "ix_test_run_results_executed_by_id", "executed_by_id"),
]


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for table, index_name, column in _INDEXES:
        existing = [i["name"] for i in inspector.get_indexes(table)]
        if index_name not in existing:
            op.create_index(index_name, table, [column])


def downgrade() -> None:
    for table, index_name, _ in reversed(_INDEXES):
        op.drop_index(index_name, table_name=table)
