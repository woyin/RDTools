"""Persist immutable publication intents and provider receipts."""

from alembic import op
import sqlalchemy as sa

import app.core.types

revision = "20260928_0006"
down_revision = "20260928_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "delivery_publication_intents",
        sa.Column("id", app.core.types.GUID(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("project_id", app.core.types.GUID(length=32), nullable=False),
        sa.Column("repository_id", app.core.types.GUID(length=32), nullable=False),
        sa.Column("artifact_id", app.core.types.GUID(length=32), nullable=False),
        sa.Column("approval_id", app.core.types.GUID(length=32), nullable=False),
        sa.Column("created_by", app.core.types.GUID(length=32), nullable=False),
        sa.Column("operation_id", sa.String(length=100), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("external_marker", sa.String(length=100), nullable=False),
        sa.Column("provider", sa.String(length=255), nullable=False),
        sa.Column("target_branch", sa.String(length=255), nullable=False),
        sa.Column("publication_branch", sa.String(length=255), nullable=False),
        sa.Column("head_revision", sa.String(length=64), nullable=True),
        sa.Column("target_tree", sa.String(length=64), nullable=False),
        sa.Column("artifact_sha256", sa.String(length=64), nullable=False),
        sa.Column("workspace_tree_digest", sa.String(length=64), nullable=False),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("lease_token", app.core.types.GUID(length=32), nullable=True),
        sa.Column("claimed_by", sa.String(length=100), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(), nullable=True),
        sa.Column("provider_pr_id", sa.String(length=100), nullable=True),
        sa.Column("provider_pr_url", sa.String(length=1000), nullable=True),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.ForeignKeyConstraint(
            ["approval_id"],
            ["approval_requests.id"],
            name="fk_publication_approval_id_approval_requests",
        ),
        sa.ForeignKeyConstraint(
            ["artifact_id"],
            ["delivery_artifacts.id"],
            name="fk_publication_artifact_id_delivery_artifacts",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name="fk_publication_created_by_users",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name="fk_publication_project_id_projects",
        ),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name="fk_publication_repository_id_repositories",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_delivery_publication_intents"),
        sa.UniqueConstraint(
            "created_by",
            "operation_id",
            name="uq_publication_created_operation",
        ),
        sa.UniqueConstraint("external_marker", name="uq_publication_external_marker"),
    )
    op.create_index(
        "ix_delivery_publication_intents_project_id",
        "delivery_publication_intents",
        ["project_id"],
    )
    op.create_index(
        "ix_delivery_publication_intents_repository_id",
        "delivery_publication_intents",
        ["repository_id"],
    )
    op.create_index(
        "ix_delivery_publication_intents_artifact_id",
        "delivery_publication_intents",
        ["artifact_id"],
    )
    op.create_index(
        "ix_delivery_publication_intents_approval_id",
        "delivery_publication_intents",
        ["approval_id"],
    )
    op.create_index(
        "ix_delivery_publication_intents_status",
        "delivery_publication_intents",
        ["status"],
    )
    op.create_index(
        "ix_publication_project_created",
        "delivery_publication_intents",
        ["project_id", "created_at"],
    )
    op.create_index(
        "ix_publication_status_lease",
        "delivery_publication_intents",
        ["status", "lease_expires_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_publication_status_lease",
        table_name="delivery_publication_intents",
    )
    op.drop_index(
        "ix_publication_project_created",
        table_name="delivery_publication_intents",
    )
    op.drop_index(
        "ix_delivery_publication_intents_status",
        table_name="delivery_publication_intents",
    )
    op.drop_index(
        "ix_delivery_publication_intents_approval_id",
        table_name="delivery_publication_intents",
    )
    op.drop_index(
        "ix_delivery_publication_intents_artifact_id",
        table_name="delivery_publication_intents",
    )
    op.drop_index(
        "ix_delivery_publication_intents_repository_id",
        table_name="delivery_publication_intents",
    )
    op.drop_index(
        "ix_delivery_publication_intents_project_id",
        table_name="delivery_publication_intents",
    )
    op.drop_table("delivery_publication_intents")
