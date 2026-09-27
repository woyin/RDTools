"""durable work item spec operation receipts

Revision ID: 82912096c108
Revises: f2a3b4c5d6e7
Create Date: 2026-09-27 17:52:40.878534
"""

from alembic import op
import sqlalchemy as sa
from app.core.types import GUID


# revision identifiers, used by Alembic.
revision = '82912096c108'
down_revision = 'f2a3b4c5d6e7'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "work_item_spec_operations",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("work_item_id", GUID(), nullable=False),
        sa.Column("operation_id", sa.String(length=100), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("response_payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["work_item_id"], ["work_items.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "work_item_id", "operation_id", name="uq_work_item_spec_operation"
        ),
    )
    op.create_index(
        "ix_work_item_spec_operations_work_item_id",
        "work_item_spec_operations",
        ["work_item_id"],
    )


def downgrade() -> None:
    recorded = op.get_bind().scalar(sa.text(
        "SELECT count(*) FROM work_item_spec_operations"
    ))
    if recorded:
        raise RuntimeError(
            "cannot discard executable spec operation receipts; use a forward migration"
        )
    op.drop_index(
        "ix_work_item_spec_operations_work_item_id",
        table_name="work_item_spec_operations",
    )
    op.drop_table("work_item_spec_operations")
