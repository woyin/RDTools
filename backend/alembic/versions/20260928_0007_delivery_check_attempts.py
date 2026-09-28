"""Persist exact provider check attempts and their Work Item issue link."""

from alembic import op
import sqlalchemy as sa

import app.core.types

revision = "20260928_0007"
down_revision = "20260928_0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("delivery_publication_intents") as batch:
        batch.add_column(sa.Column("provider_head_sha", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("provider_head_observed_at", sa.DateTime(), nullable=True))

    with op.batch_alter_table("issues") as batch:
        batch.add_column(
            sa.Column("related_work_item_id", app.core.types.GUID(length=32), nullable=True),
        )
        batch.add_column(sa.Column("source_key", sa.String(length=255), nullable=True))
        batch.create_foreign_key(
            "fk_issues_related_work_item_id_work_items",
            "work_items",
            ["related_work_item_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index("ix_issues_related_work_item_id", ["related_work_item_id"])
        batch.create_unique_constraint("uq_issues_source_key", ["source_key"])

    op.create_table(
        "delivery_check_attempts",
        sa.Column("id", app.core.types.GUID(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("integration_id", app.core.types.GUID(length=32), nullable=False),
        sa.Column("repository_id", app.core.types.GUID(length=32), nullable=False),
        sa.Column("publication_intent_id", app.core.types.GUID(length=32), nullable=True),
        sa.Column("pull_request_number", sa.Integer(), nullable=False),
        sa.Column("head_sha", sa.String(length=64), nullable=False),
        sa.Column("check_name", sa.String(length=255), nullable=False),
        sa.Column("provider_run_id", sa.String(length=255), nullable=False),
        sa.Column("attempt_number", sa.BigInteger(), nullable=False),
        sa.Column("delivery_id", sa.String(length=255), nullable=False),
        sa.Column("check_status", sa.String(length=30), nullable=False),
        sa.Column("conclusion", sa.String(length=50), nullable=True),
        sa.Column("details_url", sa.String(length=1000), nullable=True),
        sa.Column("provider_created_at", sa.DateTime(), nullable=True),
        sa.Column("provider_updated_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("raw_summary", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["integration_id"],
            ["integrations.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["publication_intent_id"],
            ["delivery_publication_intents.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "integration_id",
            "repository_id",
            "pull_request_number",
            "head_sha",
            "check_name",
            "provider_run_id",
            "attempt_number",
            name="uq_delivery_check_provider_attempt",
        ),
    )
    op.create_index(
        "ix_delivery_check_attempts_publication_intent_id",
        "delivery_check_attempts",
        ["publication_intent_id"],
    )
    op.create_index(
        "ix_delivery_check_revision_identity",
        "delivery_check_attempts",
        ["repository_id", "pull_request_number", "head_sha", "check_name", "attempt_number"],
    )
    op.create_index(
        "ix_delivery_check_pr_updated",
        "delivery_check_attempts",
        ["repository_id", "pull_request_number", "provider_updated_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_delivery_check_pr_updated", table_name="delivery_check_attempts")
    op.drop_index("ix_delivery_check_revision_identity", table_name="delivery_check_attempts")
    op.drop_index(
        "ix_delivery_check_attempts_publication_intent_id",
        table_name="delivery_check_attempts",
    )
    op.drop_table("delivery_check_attempts")
    with op.batch_alter_table("issues") as batch:
        batch.drop_constraint("uq_issues_source_key", type_="unique")
        batch.drop_index("ix_issues_related_work_item_id")
        batch.drop_constraint(
            "fk_issues_related_work_item_id_work_items",
            type_="foreignkey",
        )
        batch.drop_column("source_key")
        batch.drop_column("related_work_item_id")
    with op.batch_alter_table("delivery_publication_intents") as batch:
        batch.drop_column("provider_head_observed_at")
        batch.drop_column("provider_head_sha")
