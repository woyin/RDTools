"""Normalize AI schedule suggestion payloads to JSON.

Revision ID: 20260811_0021
Revises: 01a4a4ac7091
Create Date: 2026-08-11

The original schema stored ``suggestion`` as TEXT even though the application
contract has always treated it as a structured JSON payload.  Validate legacy
values before changing the column so a deployment cannot silently reinterpret
or discard an existing suggestion.
"""

from __future__ import annotations

import json

from alembic import op
import sqlalchemy as sa
from sqlalchemy.engine import Connection


revision = "20260811_0021"
down_revision = "01a4a4ac7091"
branch_labels = None
depends_on = None


def _invalid_suggestion_ids(bind: Connection) -> list[str]:
    """Return IDs whose legacy TEXT payload is not valid JSON."""

    rows = bind.execute(
        sa.text(
            "SELECT id, suggestion "
            "FROM ai_schedule_suggestions "
            "WHERE suggestion IS NOT NULL"
        )
    ).mappings()
    invalid: list[str] = []
    for row in rows:
        value = row["suggestion"]
        if isinstance(value, bytes):
            value = value.decode("utf-8")
        if not isinstance(value, str):
            continue
        try:
            json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            invalid.append(str(row["id"]))
    return invalid


def _alter_suggestion_type(bind: Connection, target_type: sa.types.TypeEngine) -> None:
    """Alter the column using the dialect-specific safe cast when needed."""

    if bind.dialect.name == "postgresql":
        using = "suggestion::json" if isinstance(target_type, sa.JSON) else "suggestion::text"
        op.alter_column(
            "ai_schedule_suggestions",
            "suggestion",
            existing_type=sa.Text(),
            type_=target_type,
            existing_nullable=False,
            postgresql_using=using,
        )
        return

    with op.batch_alter_table("ai_schedule_suggestions") as batch:
        batch.alter_column(
            "suggestion",
            existing_type=sa.Text(),
            type_=target_type,
            existing_nullable=False,
        )


def upgrade() -> None:
    bind = op.get_bind()
    if "ai_schedule_suggestions" not in sa.inspect(bind).get_table_names():
        return

    invalid_ids = _invalid_suggestion_ids(bind)
    if invalid_ids:
        preview = ", ".join(invalid_ids[:20])
        suffix = " ..." if len(invalid_ids) > 20 else ""
        raise RuntimeError(
            "Cannot migrate ai_schedule_suggestions.suggestion to JSON: "
            f"invalid JSON payloads for IDs [{preview}{suffix}]"
        )

    _alter_suggestion_type(bind, sa.JSON())


def downgrade() -> None:
    bind = op.get_bind()
    if "ai_schedule_suggestions" not in sa.inspect(bind).get_table_names():
        return

    if bind.dialect.name == "postgresql":
        op.alter_column(
            "ai_schedule_suggestions",
            "suggestion",
            existing_type=sa.JSON(),
            type_=sa.Text(),
            existing_nullable=False,
            postgresql_using="suggestion::text",
        )
        return

    with op.batch_alter_table("ai_schedule_suggestions") as batch:
        batch.alter_column(
            "suggestion",
            existing_type=sa.JSON(),
            type_=sa.Text(),
            existing_nullable=False,
        )
