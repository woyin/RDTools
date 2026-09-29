"""Drop the requirements table after the merge (JR-M08 commit 3).

Runs only after 20260928_0014 has migrated every requirement row into a
work item: the upgrade asserts that every ``requirements.id`` is present
in ``legacy_id_map`` (``entity_type='requirement'``) and fails otherwise.

- Drops ``requirement_id`` from ``test_cases``, ``test_case_drafts`` and
  ``sprint_items`` (work_item_id was backfilled in 20260928_0014).
  ``issues.requirement_id`` is intentionally kept for JR-M05, which will
  convert it into ``relates_to`` links via ``legacy_id_map``.
- Drops the ``requirements`` table itself.

The downgrade recreates the table and columns empty (schema shape only);
data recovery is out of scope.
"""

import sqlalchemy as sa

import app.core.types
from alembic import op

revision = "20260928_0015"
down_revision = "20260928_0014"
branch_labels = None
depends_on = None

_TABLES_WITH_REQUIREMENT_ID = ("test_cases", "test_case_drafts", "sprint_items")


def upgrade() -> None:
    bind = op.get_bind()
    unmapped = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM requirements r "
            "LEFT JOIN legacy_id_map m "
            "  ON m.entity_type = 'requirement' AND m.legacy_id = r.id "
            "WHERE m.id IS NULL"
        )
    ).scalar_one()
    if unmapped:
        raise RuntimeError(
            f"{unmapped} requirement row(s) are not mapped in legacy_id_map; "
            "refusing to drop the requirements table (JR-M08 coverage invariant)"
        )

    # Drop the requirement_id indexes explicitly first: SQLite batch mode
    # recreates remaining indexes verbatim and would fail on the dropped
    # column (PostgreSQL DROP COLUMN cascades, so these are already gone).
    for table, index in (
        ("test_cases", "ix_test_cases_requirement_id"),
        ("test_case_drafts", "ix_test_case_drafts_requirement_id"),
        ("sprint_items", "ix_sprint_items_requirement_id"),
    ):
        inspector = sa.inspect(bind)
        if index in {i["name"] for i in inspector.get_indexes(table)}:
            op.drop_index(index, table_name=table)

    for table in _TABLES_WITH_REQUIREMENT_ID:
        with op.batch_alter_table(table) as batch:
            batch.drop_column("requirement_id")

    # issues.requirement_id keeps its values for JR-M05 but loses the FK so
    # the requirements table can be dropped.
    inspector = sa.inspect(bind)
    for fk in inspector.get_foreign_keys("issues"):
        if fk.get("referred_table") != "requirements":
            continue
        name = fk.get("name")
        if name:
            with op.batch_alter_table("issues") as batch:
                batch.drop_constraint(name, type_="foreignkey")
        else:
            # SQLite reports FKs unnamed; a naming convention lets the batch
            # recreate locate and drop the parsed constraint.
            with op.batch_alter_table(
                "issues",
                naming_convention={
                    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"
                },
            ) as batch:
                batch.drop_constraint(
                    "fk_issues_requirement_id_requirements", type_="foreignkey"
                )

    op.drop_table("requirements")


def downgrade() -> None:
    guid = app.core.types.GUID

    op.create_table(
        "requirements",
        sa.Column("id", guid(), nullable=False),
        sa.Column("project_id", guid(), nullable=False),
        sa.Column("parent_id", guid(), nullable=True),
        sa.Column("work_item_id", guid(), nullable=True),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("type", sa.String(length=50), nullable=False),
        sa.Column("priority", sa.String(length=50), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("assignee_id", guid(), nullable=True),
        sa.Column("reporter_id", guid(), nullable=False),
        sa.Column("acceptance_criteria", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("business_value", sa.Text(), nullable=True),
        sa.Column("value_outcome", sa.String(length=255), nullable=True),
        sa.Column("value_metric", sa.String(length=255), nullable=True),
        sa.Column("stakeholder", sa.String(length=255), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["parent_id"], ["requirements.id"]),
        sa.ForeignKeyConstraint(["work_item_id"], ["work_items.id"]),
        sa.ForeignKeyConstraint(["assignee_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["reporter_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_requirements_project_id", "requirements", ["project_id"])
    op.create_index("ix_requirements_parent_id", "requirements", ["parent_id"])
    op.create_index("ix_requirements_work_item_id", "requirements", ["work_item_id"])
    op.create_index("ix_requirements_status", "requirements", ["status"])
    op.create_index("ix_requirements_assignee_id", "requirements", ["assignee_id"])
    op.create_index("ix_requirements_reporter_id", "requirements", ["reporter_id"])
    op.create_index("ix_requirements_value_outcome", "requirements", ["value_outcome"])

    for table in _TABLES_WITH_REQUIREMENT_ID:
        with op.batch_alter_table(table) as batch:
            batch.add_column(
                sa.Column("requirement_id", guid(), nullable=True)
            )
    op.create_index(
        "ix_test_cases_requirement_id", "test_cases", ["requirement_id"]
    )
    op.create_index(
        "ix_test_case_drafts_requirement_id", "test_case_drafts", ["requirement_id"]
    )
    op.create_index(
        "ix_sprint_items_requirement_id", "sprint_items", ["requirement_id"]
    )
    with op.batch_alter_table("issues") as batch:
        batch.create_foreign_key(
            "fk_issues_requirement_id", "requirements", ["requirement_id"], ["id"]
        )
