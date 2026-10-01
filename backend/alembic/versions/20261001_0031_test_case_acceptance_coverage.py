"""Persist test case coverage against stable work item acceptance item ids."""

from alembic import op
import sqlalchemy as sa


revision = "20261001_0031"
down_revision = "20261001_0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("test_cases") as batch:
        batch.add_column(
            sa.Column(
                "covered_acceptance_item_ids",
                sa.JSON(),
                nullable=False,
                server_default="[]",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("test_cases") as batch:
        batch.drop_column("covered_acceptance_item_ids")
