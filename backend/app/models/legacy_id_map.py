"""JR-M08/M05: generic legacy-id → work-item mapping table."""

from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.types import GUID
from app.models.base import BaseModelMixin


class LegacyIdMap(BaseModelMixin, Base):
    """Maps a legacy entity id (e.g. a merged Requirement) to its WorkItem.

    Shared by JR-M08 (requirements) and JR-M05 (issues → delivery items):
    ``entity_type`` names the legacy source, ``(entity_type, legacy_id)`` is
    unique so a legacy row can never map twice.
    """

    __tablename__ = "legacy_id_map"
    __table_args__ = (
        UniqueConstraint("entity_type", "legacy_id", name="uq_legacy_id_map_entity_legacy"),
    )

    entity_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    legacy_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    work_item_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("work_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
