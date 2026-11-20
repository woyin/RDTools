"""AI workflow evidence, schedule receipts, and quality feedback column.

Revision ID: 20261117_0040
Revises: 20261001_0035

The single schema change for the 2026-11-17 AI workflow round:

  * ``ai_schedule_adoptions``  — F5 apply receipts (fixes the receipt that was
    written into ``draft_adoptions``, whose foreign key points at test-case
    drafts), including ``quality_feedback``;
  * ``work_item_acceptance_evidence`` — F3 human acceptance evidence;
  * ``ai_draft_adoptions.quality_feedback`` — F4 feedback value; the existing
    ``feedback`` column keeps its original meaning and is not touched.

No other column of any existing table changes.
"""

from alembic import op
import sqlalchemy as sa

from app.core.types import GUID

revision = "20261117_0040"
down_revision = "20261001_0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_schedule_adoptions",
        sa.Column("id", GUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("suggestion_id", GUID(), nullable=False),
        sa.Column("operation_id", sa.String(length=100), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("decided_by", GUID(), nullable=False),
        sa.Column("created_ids", sa.JSON(), nullable=True),
        sa.Column("updated_ids", sa.JSON(), nullable=True),
        sa.Column("quality_feedback", sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(
            ["suggestion_id"],
            ["ai_schedule_suggestions.id"],
            name="fk_ai_schedule_adoptions_suggestion_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["users.id"], name="fk_ai_schedule_adoptions_decided_by"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "suggestion_id",
            "operation_id",
            name="uq_ai_schedule_adoption_operation",
        ),
    )
    op.create_index(
        "ix_ai_schedule_adoptions_suggestion_id",
        "ai_schedule_adoptions",
        ["suggestion_id"],
    )
    # No index on decided_by: the model declares none, and ``alembic check``
    # compares against the mapper.

    op.create_table(
        "work_item_acceptance_evidence",
        sa.Column("id", GUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("project_id", GUID(), nullable=False),
        sa.Column("work_item_id", GUID(), nullable=False),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("url", sa.String(length=2000), nullable=True),
        sa.Column("title", sa.String(length=500), nullable=True),
        sa.Column("sha", sa.String(length=40), nullable=True),
        sa.Column("test_name", sa.String(length=200), nullable=True),
        sa.Column("test_status", sa.String(length=20), nullable=True),
        sa.Column("verdict", sa.String(length=10), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("work_item_revision", sa.Integer(), nullable=False),
        sa.Column("created_by", GUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name="fk_work_item_acceptance_evidence_project_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["work_item_id"],
            ["work_items.id"],
            name="fk_work_item_acceptance_evidence_work_item_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name="fk_work_item_acceptance_evidence_created_by",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "work_item_id",
            "fingerprint",
            name="uq_work_item_evidence_fingerprint",
        ),
    )
    op.create_index(
        "ix_work_item_acceptance_evidence_project_id",
        "work_item_acceptance_evidence",
        ["project_id"],
    )
    op.create_index(
        "ix_work_item_acceptance_evidence_work_item_id",
        "work_item_acceptance_evidence",
        ["work_item_id"],
    )
    op.create_index(
        "ix_work_item_acceptance_evidence_created_by",
        "work_item_acceptance_evidence",
        ["created_by"],
    )

    op.add_column(
        "ai_draft_adoptions", sa.Column("quality_feedback", sa.JSON(), nullable=True)
    )


def downgrade() -> None:
    """Refuse to discard durable rows, then remove this revision's schema.

    Every check runs before any DDL, so a refusal leaves the database exactly
    at this revision. Non-null ``quality_feedback`` values are user-authored
    feedback and are refused explicitly instead of being dropped silently.
    """
    bind = op.get_bind()
    receipts = bind.scalar(sa.text("SELECT count(*) FROM ai_schedule_adoptions"))
    if receipts:
        raise RuntimeError(
            "cannot drop ai_schedule_adoptions while schedule-apply receipts exist"
        )
    evidence = bind.scalar(
        sa.text("SELECT count(*) FROM work_item_acceptance_evidence")
    )
    if evidence:
        raise RuntimeError(
            "cannot drop work_item_acceptance_evidence while evidence rows exist"
        )
    feedback = bind.scalar(
        sa.text(
            "SELECT count(*) FROM ai_draft_adoptions WHERE quality_feedback IS NOT NULL"
        )
    )
    if feedback:
        raise RuntimeError(
            "cannot drop ai_draft_adoptions.quality_feedback while feedback exists"
        )

    with op.batch_alter_table("ai_draft_adoptions") as batch_op:
        batch_op.drop_column("quality_feedback")

    op.drop_index(
        "ix_work_item_acceptance_evidence_created_by",
        table_name="work_item_acceptance_evidence",
    )
    op.drop_index(
        "ix_work_item_acceptance_evidence_work_item_id",
        table_name="work_item_acceptance_evidence",
    )
    op.drop_index(
        "ix_work_item_acceptance_evidence_project_id",
        table_name="work_item_acceptance_evidence",
    )
    op.drop_table("work_item_acceptance_evidence")

    op.drop_index(
        "ix_ai_schedule_adoptions_suggestion_id", table_name="ai_schedule_adoptions"
    )
    op.drop_table("ai_schedule_adoptions")
