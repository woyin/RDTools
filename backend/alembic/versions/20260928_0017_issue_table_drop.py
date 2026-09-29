"""Issue table drop (JR-M06): consumers read defects from work items.

- Refuses to run unless every ``issues`` row is recorded in
  ``legacy_id_map`` under ``entity_type='issue'`` (the JR-M05 mapping).
  Any unmapped row is a hard error — data would be lost.
- Adds ``work_items.source_key`` (external dedup key, formerly
  ``issues.source_key``) and backfills it from ``issues`` through the
  legacy map, then applies the ``uq_work_items_source_key`` unique
  constraint.
- Drops the ``issues`` table.

Downgrade recreates the ``issues`` table with its original structure
(empty — rows live on in ``work_items`` and cannot be faithfully
reconstructed as issues). It also drops ``work_items.source_key``
(rollback keeps structure, CI dedup keys are not restored).
"""

from alembic import op
import sqlalchemy as sa

from app.core.types import GUID

revision = "20260928_0017"
down_revision = "20260928_0016"
branch_labels = None
depends_on = None

_TABLE = "issues"


def _assert_all_issues_mapped(bind: sa.engine.Connection) -> None:
    unmapped = bind.execute(sa.text(
        "SELECT COUNT(*) FROM issues i "
        "LEFT JOIN legacy_id_map m "
        "ON m.entity_type = 'issue' AND m.legacy_id = i.id "
        "WHERE m.legacy_id IS NULL"
    )).scalar()
    if unmapped:
        raise RuntimeError(
            f"{unmapped} issue(s) have no legacy_id_map(entity_type='issue') "
            "record; refusing to drop the issues table (run the JR-M05 merge "
            "migration first)"
        )


def upgrade() -> None:
    bind = op.get_bind()
    _assert_all_issues_mapped(bind)

    op.add_column(
        "work_items",
        sa.Column("source_key", sa.String(255), nullable=True),
    )
    bind.execute(sa.text(
        "UPDATE work_items SET source_key = ("
        "  SELECT i.source_key FROM issues i "
        "  JOIN legacy_id_map m "
        "  ON m.entity_type = 'issue' AND m.legacy_id = i.id "
        "  WHERE m.work_item_id = work_items.id) "
        "WHERE EXISTS ("
        "  SELECT 1 FROM issues i "
        "  JOIN legacy_id_map m "
        "  ON m.entity_type = 'issue' AND m.legacy_id = i.id "
        "  WHERE m.work_item_id = work_items.id AND i.source_key IS NOT NULL)"
    ))
    with op.batch_alter_table("work_items") as batch:
        batch.create_unique_constraint("uq_work_items_source_key", ["source_key"])
    op.drop_table(_TABLE)


def downgrade() -> None:
    with op.batch_alter_table("work_items") as batch:
        batch.drop_constraint("uq_work_items_source_key")
    op.drop_column("work_items", "source_key")

    op.create_table(
        _TABLE,
        sa.Column("id", GUID(), primary_key=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("project_id", GUID(), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("issue_key", sa.String(80), nullable=False),
        sa.Column("issue_type", sa.String(50), nullable=True),
        sa.Column("summary", sa.String(500), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(50), nullable=True),
        sa.Column("priority", sa.String(50), nullable=True),
        sa.Column("severity", sa.String(50), nullable=True),
        sa.Column("labels", sa.Text(), nullable=True),
        sa.Column("environment", sa.Text(), nullable=True),
        sa.Column("reproduction_steps", sa.Text(), nullable=True),
        sa.Column("acceptance_criteria", sa.Text(), nullable=True),
        sa.Column("story_points", sa.Integer(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("ai_triage", sa.Text(), nullable=True),
        sa.Column("requirement_id", GUID(), nullable=True),
        sa.Column("sprint_id", GUID(), sa.ForeignKey("sprints.id"), nullable=True),
        sa.Column("test_case_id", GUID(), sa.ForeignKey("test_cases.id"), nullable=True),
        sa.Column("release_id", GUID(), sa.ForeignKey("releases.id"), nullable=True),
        sa.Column("assignee_id", GUID(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("reporter_id", GUID(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "related_work_item_id",
            GUID(),
            # Named to match 20260928_0007's batch.create_foreign_key so its
            # downgrade can drop it by name (SQLite reflection).
            sa.ForeignKey(
                "work_items.id",
                ondelete="SET NULL",
                name="fk_issues_related_work_item_id_work_items",
            ),
            nullable=True,
        ),
        sa.Column("source_key", sa.String(255), nullable=True),
        sa.UniqueConstraint("issue_key", name="uq_issues_issue_key"),
        sa.UniqueConstraint("source_key", name="uq_issues_source_key"),
    )
    op.create_index("ix_issues_project_id", _TABLE, ["project_id"])
    op.create_index("ix_issues_issue_key", _TABLE, ["issue_key"])
    op.create_index("ix_issues_status", _TABLE, ["status"])
    op.create_index("ix_issues_requirement_id", _TABLE, ["requirement_id"])
    op.create_index("ix_issues_sprint_id", _TABLE, ["sprint_id"])
    op.create_index("ix_issues_test_case_id", _TABLE, ["test_case_id"])
    op.create_index("ix_issues_release_id", _TABLE, ["release_id"])
    op.create_index("ix_issues_assignee_id", _TABLE, ["assignee_id"])
    op.create_index("ix_issues_reporter_id", _TABLE, ["reporter_id"])
    op.create_index("ix_issues_related_work_item_id", _TABLE, ["related_work_item_id"])
