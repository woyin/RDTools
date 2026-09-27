"""Version acceptance rules and retire unbound legacy verification.

Revision ID: e19a42cf730b
Revises: b8c4d0e2f6a3
"""

from alembic import op
import sqlalchemy as sa

revision = "e19a42cf730b"
down_revision = "b8c4d0e2f6a3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("executable_specs", sa.Column("rule_version", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("executable_specs", sa.Column("content_hash", sa.String(64), nullable=True))
    op.add_column("executable_specs", sa.Column("verification_method", sa.String(20), nullable=False, server_default="manual"))
    # Keep the original payload and timestamp for historical inspection. An old
    # boolean pass has no content-bound receipt and cannot attest today's rule.
    op.execute("UPDATE executable_specs SET status = 'legacy_unverified' WHERE status = 'passed'")
    op.execute("UPDATE executable_specs SET verification_method = 'automated' WHERE assertion_type IN ('unit_test', 'api_contract', 'regex_output')")
    op.execute("UPDATE executable_specs SET auto_verifiable = false")


def downgrade() -> None:
    # Do not resurrect a legacy pass when returning to the previous schema.
    op.execute("UPDATE executable_specs SET status = 'unverified' WHERE status = 'legacy_unverified'")
    with op.batch_alter_table("executable_specs") as batch:
        batch.drop_column("verification_method")
        batch.drop_column("content_hash")
        batch.drop_column("rule_version")
