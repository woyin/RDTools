"""Productization spine: portfolios, work items, delivery loop.

Revision ID: 20260502_0002
Revises:
Create Date: 2026-05-02
"""

from alembic import op
import sqlalchemy as sa

revision = "20260502_0002"
down_revision = "20260501_0001"
branch_labels = None
depends_on = None


def guid_column(nullable: bool = True, **kwargs):
    return sa.Column(sa.String(32), nullable=nullable, **kwargs)


def upgrade() -> None:
    op.create_table(
        "portfolios",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("key", sa.String(40), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(50), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_portfolios_key", "portfolios", ["key"], unique=True)

    with op.batch_alter_table("projects") as batch_op:
        batch_op.add_column(guid_column(True, name="portfolio_id"))
        batch_op.create_index("ix_projects_portfolio_id", ["portfolio_id"])
        batch_op.create_foreign_key("fk_projects_portfolio_id", "portfolios", ["portfolio_id"], ["id"])

    op.create_table(
        "teams",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(True, name="portfolio_id"),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("key", sa.String(40), nullable=False),
        sa.Column("description", sa.String(1000), nullable=True),
        sa.Column("status", sa.String(50), nullable=False),
        sa.ForeignKeyConstraint(["portfolio_id"], ["portfolios.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_teams_key", "teams", ["key"], unique=True)
    op.create_index("ix_teams_portfolio_id", "teams", ["portfolio_id"])

    op.create_table(
        "team_members",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="team_id"),
        guid_column(False, name="user_id"),
        sa.Column("role", sa.String(50), nullable=False),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("team_id", "user_id", name="uq_team_member"),
    )
    op.create_index("ix_team_members_team_id", "team_members", ["team_id"])
    op.create_index("ix_team_members_user_id", "team_members", ["user_id"])

    op.create_table(
        "project_teams",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="project_id"),
        guid_column(False, name="team_id"),
        sa.Column("role", sa.String(50), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "team_id", name="uq_project_team"),
    )
    op.create_index("ix_project_teams_project_id", "project_teams", ["project_id"])
    op.create_index("ix_project_teams_team_id", "project_teams", ["team_id"])

    op.create_table(
        "work_items",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(True, name="portfolio_id"),
        guid_column(True, name="team_id"),
        guid_column(True, name="project_id"),
        guid_column(True, name="parent_id"),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("type", sa.String(50), nullable=False),
        sa.Column("status", sa.String(50), nullable=False),
        sa.Column("priority", sa.String(50), nullable=False),
        guid_column(True, name="owner_id"),
        guid_column(True, name="reporter_id"),
        sa.Column("acceptance_criteria", sa.Text(), nullable=True),
        sa.Column("risk", sa.Text(), nullable=True),
        sa.Column("tags", sa.Text(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("source_summary", sa.String(500), nullable=True),
        sa.ForeignKeyConstraint(["portfolio_id"], ["portfolios.id"]),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"]),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["parent_id"], ["work_items.id"]),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["reporter_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in ["portfolio_id", "team_id", "project_id", "parent_id", "type", "status", "priority", "owner_id"]:
        op.create_index(f"ix_work_items_{column}", "work_items", [column])

    op.create_table(
        "intake_sources",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(True, name="work_item_id"),
        sa.Column("source_type", sa.String(50), nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("source_url", sa.String(1000), nullable=True),
        sa.Column("source_reference", sa.String(500), nullable=True),
        guid_column(True, name="created_by_id"),
        sa.Column("ai_suggestion", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["work_item_id"], ["work_items.id"]),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_intake_sources_work_item_id", "intake_sources", ["work_item_id"])
    op.create_index("ix_intake_sources_source_type", "intake_sources", ["source_type"])

    op.create_table(
        "work_item_links",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="source_id"),
        guid_column(False, name="target_id"),
        sa.Column("link_type", sa.String(50), nullable=False),
        sa.ForeignKeyConstraint(["source_id"], ["work_items.id"]),
        sa.ForeignKeyConstraint(["target_id"], ["work_items.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_work_item_links_source_id", "work_item_links", ["source_id"])
    op.create_index("ix_work_item_links_target_id", "work_item_links", ["target_id"])

    with op.batch_alter_table("requirements") as batch_op:
        batch_op.add_column(guid_column(True, name="work_item_id"))
        batch_op.create_index("ix_requirements_work_item_id", ["work_item_id"])
        batch_op.create_foreign_key("fk_requirements_work_item_id", "work_items", ["work_item_id"], ["id"])
    with op.batch_alter_table("test_cases") as batch_op:
        batch_op.add_column(guid_column(True, name="work_item_id"))
        batch_op.create_index("ix_test_cases_work_item_id", ["work_item_id"])
        batch_op.create_foreign_key("fk_test_cases_work_item_id", "work_items", ["work_item_id"], ["id"])
    with op.batch_alter_table("sprint_items") as batch_op:
        batch_op.add_column(guid_column(True, name="work_item_id"))
        batch_op.create_index("ix_sprint_items_work_item_id", ["work_item_id"])
        batch_op.create_foreign_key("fk_sprint_items_work_item_id", "work_items", ["work_item_id"], ["id"])

    op.create_table(
        "releases",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="project_id"),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("version", sa.String(80), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(50), nullable=False),
        sa.Column("target_date", sa.Date(), nullable=True),
        sa.Column("released_at", sa.DateTime(), nullable=True),
        guid_column(True, name="owner_id"),
        sa.Column("release_notes", sa.Text(), nullable=True),
        sa.Column("risk_summary", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_releases_project_id", "releases", ["project_id"])

    op.create_table(
        "release_items",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="release_id"),
        guid_column(True, name="work_item_id"),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("status", sa.String(50), nullable=False),
        guid_column(True, name="owner_id"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("risk", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["release_id"], ["releases.id"]),
        sa.ForeignKeyConstraint(["work_item_id"], ["work_items.id"]),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_release_items_release_id", "release_items", ["release_id"])
    op.create_index("ix_release_items_work_item_id", "release_items", ["work_item_id"])

    op.create_table(
        "test_runs",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="project_id"),
        guid_column(True, name="work_item_id"),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(50), nullable=False),
        guid_column(True, name="sprint_id"),
        guid_column(True, name="release_id"),
        guid_column(True, name="owner_id"),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.ForeignKeyConstraint(["work_item_id"], ["work_items.id"]),
        sa.ForeignKeyConstraint(["sprint_id"], ["sprints.id"]),
        sa.ForeignKeyConstraint(["release_id"], ["releases.id"]),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_test_runs_project_id", "test_runs", ["project_id"])
    op.create_index("ix_test_runs_work_item_id", "test_runs", ["work_item_id"])

    op.create_table(
        "test_run_results",
        guid_column(False, name="id"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        guid_column(False, name="run_id"),
        guid_column(True, name="test_case_id"),
        guid_column(True, name="work_item_id"),
        sa.Column("status", sa.String(50), nullable=False),
        sa.Column("actual_result", sa.Text(), nullable=True),
        sa.Column("failure_analysis", sa.Text(), nullable=True),
        guid_column(True, name="bug_work_item_id"),
        guid_column(True, name="executed_by_id"),
        sa.Column("executed_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["run_id"], ["test_runs.id"]),
        sa.ForeignKeyConstraint(["test_case_id"], ["test_cases.id"]),
        sa.ForeignKeyConstraint(["work_item_id"], ["work_items.id"]),
        sa.ForeignKeyConstraint(["bug_work_item_id"], ["work_items.id"]),
        sa.ForeignKeyConstraint(["executed_by_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_test_run_results_run_id", "test_run_results", ["run_id"])
    op.create_index("ix_test_run_results_work_item_id", "test_run_results", ["work_item_id"])


def downgrade() -> None:
    op.drop_table("test_run_results")
    op.drop_table("test_runs")
    op.drop_table("release_items")
    op.drop_table("releases")
    op.drop_constraint("fk_sprint_items_work_item_id", "sprint_items", type_="foreignkey")
    op.drop_index("ix_sprint_items_work_item_id", table_name="sprint_items")
    op.drop_column("sprint_items", "work_item_id")
    op.drop_constraint("fk_test_cases_work_item_id", "test_cases", type_="foreignkey")
    op.drop_index("ix_test_cases_work_item_id", table_name="test_cases")
    op.drop_column("test_cases", "work_item_id")
    op.drop_constraint("fk_requirements_work_item_id", "requirements", type_="foreignkey")
    op.drop_index("ix_requirements_work_item_id", table_name="requirements")
    op.drop_column("requirements", "work_item_id")
    op.drop_table("work_item_links")
    op.drop_table("intake_sources")
    op.drop_table("work_items")
    op.drop_table("project_teams")
    op.drop_table("team_members")
    op.drop_table("teams")
    op.drop_constraint("fk_projects_portfolio_id", "projects", type_="foreignkey")
    op.drop_index("ix_projects_portfolio_id", table_name="projects")
    op.drop_column("projects", "portfolio_id")
    op.drop_table("portfolios")
