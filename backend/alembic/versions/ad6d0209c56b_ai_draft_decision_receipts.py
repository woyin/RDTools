"""Add decision receipts with the correct AIDraft foreign key.

Revision ID: ad6d0209c56b
Revises: 82912096c108
Create Date: 2026-09-27
"""

from alembic import op
import sqlalchemy as sa

from app.core.types import GUID


revision = "ad6d0209c56b"
down_revision = "82912096c108"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "work_items",
        sa.Column(
            "clarification_questions",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
    )
    # SQLite cannot run ALTER COLUMN ... DROP DEFAULT; the leftover server
    # default is harmless there because the model relies on a Python-side
    # default and autogenerate does not compare server defaults.
    if op.get_bind().dialect.name != "sqlite":
        op.alter_column("work_items", "clarification_questions", server_default=None)
    op.create_table(
        "ai_draft_adoptions",
        sa.Column("id", GUID(), nullable=False),
        sa.Column("draft_id", GUID(), nullable=False),
        sa.Column("operation_id", sa.String(length=100), nullable=True),
        sa.Column("request_hash", sa.String(length=64), nullable=True),
        sa.Column("decision", sa.Boolean(), nullable=False),
        sa.Column("decided_by", GUID(), nullable=False),
        sa.Column("created_case_ids", sa.JSON(), nullable=True),
        sa.Column("feedback", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["draft_id"], ["ai_drafts.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["decided_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "draft_id", "operation_id", name="uq_ai_draft_operation"
        ),
    )
    op.create_index(
        "ix_ai_draft_adoptions_draft_id",
        "ai_draft_adoptions",
        ["draft_id"],
    )
    # SQLite development databases may have accepted generic receipts in
    # draft_adoptions because SQLite did not enforce its test-case-only FK.
    # Preserve those rows when their draft is an AIDraft.
    op.execute(sa.text("""
        INSERT INTO ai_draft_adoptions (
            id, draft_id, operation_id, request_hash, decision, decided_by,
            created_case_ids, feedback, created_at, updated_at
        )
        SELECT receipt.id, receipt.draft_id, receipt.operation_id,
               receipt.request_hash, receipt.decision, receipt.decided_by,
               receipt.created_case_ids, receipt.feedback,
               receipt.created_at, receipt.updated_at
        FROM draft_adoptions AS receipt
        JOIN ai_drafts AS draft ON draft.id = receipt.draft_id
    """))


def downgrade() -> None:
    recorded = op.get_bind().scalar(sa.text(
        "SELECT count(*) FROM ai_draft_adoptions"
    ))
    if recorded:
        raise RuntimeError(
            "cannot discard AI draft decision receipts; use a forward migration"
        )
    op.drop_index("ix_ai_draft_adoptions_draft_id", table_name="ai_draft_adoptions")
    op.drop_table("ai_draft_adoptions")
    op.drop_column("work_items", "clarification_questions")
