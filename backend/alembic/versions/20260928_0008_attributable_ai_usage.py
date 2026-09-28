"""Allow unknown/unallocated calls and retain provider outcome metadata."""

from alembic import op
import sqlalchemy as sa

import app.core.types


revision = "20260928_0008"
down_revision = "20260928_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("ai_usage_records") as batch:
        batch.alter_column(
            "project_id",
            existing_type=app.core.types.GUID(),
            nullable=True,
        )
        for column in (
            "prompt_tokens",
            "completion_tokens",
            "cached_tokens",
            "total_tokens",
        ):
            batch.alter_column(
                column,
                existing_type=sa.Integer(),
                nullable=True,
                existing_server_default="0",
                server_default=None,
            )
        batch.add_column(
            sa.Column(
                "allocation_status",
                sa.String(length=30),
                server_default="allocated",
                nullable=False,
            )
        )
        batch.add_column(
            sa.Column(
                "outcome_status",
                sa.String(length=30),
                server_default="success",
                nullable=False,
            )
        )
        batch.add_column(sa.Column("provider_request_id", sa.String(length=255), nullable=True))
        batch.add_column(sa.Column("provider_details", sa.Text(), nullable=True))


def downgrade() -> None:
    connection = op.get_bind()
    has_unknown = connection.execute(
        sa.text(
            "SELECT count(*) FROM ai_usage_records "
            "WHERE project_id IS NULL OR prompt_tokens IS NULL "
            "OR completion_tokens IS NULL OR cached_tokens IS NULL OR total_tokens IS NULL "
            "OR outcome_status != 'success' OR provider_request_id IS NOT NULL "
            "OR provider_details IS NOT NULL OR allocation_status != 'allocated'"
        )
    ).scalar_one()
    if has_unknown:
        raise RuntimeError(
            "cannot downgrade while usage records contain data unsupported by the previous schema"
        )

    with op.batch_alter_table("ai_usage_records") as batch:
        batch.drop_column("provider_details")
        batch.drop_column("provider_request_id")
        batch.drop_column("outcome_status")
        batch.drop_column("allocation_status")
        for column in (
            "prompt_tokens",
            "completion_tokens",
            "cached_tokens",
            "total_tokens",
        ):
            batch.alter_column(
                column,
                existing_type=sa.Integer(),
                nullable=False,
                server_default="0",
            )
        batch.alter_column(
            "project_id",
            existing_type=app.core.types.GUID(),
            nullable=False,
        )
