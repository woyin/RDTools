"""saved filters: rql + favorite columns, legacy conditions converted (JR-U06).

Revision ID: 20260928_0019
Revises: 20260928_0018
Create Date: 2026-09-29

The ``conditions`` JSON column is intentionally kept for one version so a
rollback can restore the legacy reader. Rows whose conditions cannot be
expressed in RQL keep ``rql`` NULL and are listed in the migration report.
"""

import json
import logging
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.filters.rql_convert import conditions_to_rql
from app.filters.schemas import FilterCondition

revision: str = "20260928_0019"
down_revision: str | None = "20260928_0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

logger = logging.getLogger("alembic.runtime.migration")


def _load_conditions(raw: object) -> list[FilterCondition] | None:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return None
    if not isinstance(raw, list):
        return None
    parsed: list[FilterCondition] = []
    for item in raw:
        if isinstance(item, dict) and "field" in item and "operator" in item:
            try:
                parsed.append(FilterCondition(**item))
            except Exception:  # noqa: BLE001 - legacy data may be malformed
                continue
    return parsed or None


def upgrade() -> None:
    with op.batch_alter_table("saved_filters") as batch:
        batch.add_column(sa.Column("favorite", sa.Boolean(), nullable=False,
                                   server_default=sa.false()))
        batch.add_column(sa.Column("rql", sa.Text(), nullable=True))

    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT id, name, conditions, sort FROM saved_filters")
    ).fetchall()

    # Resolve project UUIDs referenced by conditions to project keys.
    project_keys: dict[str, str] = {}
    for row in rows:
        conditions = _load_conditions(row.conditions)
        if not conditions:
            continue
        for cond in conditions:
            if cond.field == "project_id":
                values = cond.value if isinstance(cond.value, list) else [cond.value]
                for value in values:
                    project_keys.setdefault(str(value), str(value))

    if project_keys:
        from app.core.types import GUID  # noqa: PLC0415 - migration-scoped import
        from app.models.project import Project  # noqa: PLC0415

        id_col = sa.cast(Project.id, GUID()).label("pid")
        # GUID storage may hand back UUID objects (dashed) while legacy
        # condition values may be dashed or hex32 — normalize both sides.
        rows_by_id = {
            str(pid).replace("-", ""): key
            for pid, key in bind.execute(sa.select(id_col, Project.key)).all()
        }
        for raw_id in list(project_keys):
            resolved = rows_by_id.get(raw_id.replace("-", ""))
            if resolved is not None:
                project_keys[raw_id] = resolved

    converted = 0
    skipped = 0
    for row in rows:
        conditions = _load_conditions(row.conditions)
        if conditions is None:
            skipped += 1
            continue
        sort = row.sort
        if isinstance(sort, str):
            try:
                sort = json.loads(sort)
            except (json.JSONDecodeError, TypeError):
                sort = None
        rql, report = conditions_to_rql(conditions, sort if isinstance(sort, dict) else None,
                                        project_keys)
        if rql is None:
            skipped += 1
            logger.warning(
                "[filters-rql-migration] saved_filter %s (%s): rql 留空，未迁移条件 %s",
                row.id, row.name, report,
            )
        else:
            bind.execute(
                sa.text("UPDATE saved_filters SET rql = :rql WHERE id = :id"),
                {"rql": rql, "id": str(row.id)},
            )
            converted += 1
    logger.info(
        "[filters-rql-migration] converted=%d skipped=%d total=%d",
        converted, skipped, len(rows),
    )


def downgrade() -> None:
    with op.batch_alter_table("saved_filters") as batch:
        batch.drop_column("rql")
        batch.drop_column("favorite")
