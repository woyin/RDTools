"""add indexes on additional foreign-key columns for query performance

Revision ID: 20260713_0017
Revises: 20260713_0016
Create Date: 2026-07-13 23:30:00.000000
"""

from alembic import op
import sqlalchemy as sa

revision = "20260713_0017"
down_revision = "20260713_0016"
branch_labels = None
depends_on = None

_INDEXES = [
    ("issues", "ix_issues_requirement_id", "requirement_id"),
    ("issues", "ix_issues_sprint_id", "sprint_id"),
    ("issues", "ix_issues_test_case_id", "test_case_id"),
    ("issues", "ix_issues_release_id", "release_id"),
    ("issues", "ix_issues_assignee_id", "assignee_id"),
    ("issues", "ix_issues_reporter_id", "reporter_id"),
    ("test_cases", "ix_test_cases_requirement_id", "requirement_id"),
    ("test_cases", "ix_test_cases_assignee_id", "assignee_id"),
    ("requirements", "ix_requirements_reporter_id", "reporter_id"),
    ("comments", "ix_comments_author_id", "author_id"),
    ("comments", "ix_comments_parent_id", "parent_id"),
    ("notifications", "ix_notifications_recipient_id", "recipient_id"),
    ("notifications", "ix_notifications_channel_id", "channel_id"),
    ("wiki_pages", "ix_wiki_pages_space_id", "space_id"),
    ("wiki_pages", "ix_wiki_pages_parent_id", "parent_id"),
    ("wiki_pages", "ix_wiki_pages_project_id", "project_id"),
    ("wiki_pages", "ix_wiki_pages_author_id", "author_id"),
    ("wiki_comments", "ix_wiki_comments_page_id", "page_id"),
    ("wiki_comments", "ix_wiki_comments_author_id", "author_id"),
    ("projects", "ix_projects_owner_id", "owner_id"),
    ("components", "ix_components_lead_id", "lead_id"),
]

def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for table, index_name, column in _INDEXES:
        if table not in inspector.get_table_names():
            continue
        if column not in {item["name"] for item in inspector.get_columns(table)}:
            continue
        existing = [i["name"] for i in inspector.get_indexes(table)]
        if index_name not in existing:
            op.create_index(index_name, table, [column])

def downgrade() -> None:
    for table, index_name, _ in reversed(_INDEXES):
        op.drop_index(index_name, table_name=table)
