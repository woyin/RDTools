"""Release service layer."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService
from app.automations.service import trigger_automations
from app.core.base_crud import crud_service, not_found_error
from app.core.workflows import ensure_workflow_transition
from app.models.release import Release, ReleaseItem
from app.models.user import User
from app.models.work_item import WorkItem
from app.models.workflow import WorkflowEntityType
from app.releases.schemas import (
    ReleaseCreate,
    ReleaseItemCreate,
    ReleaseItemUpdate,
    ReleaseNotesDraftRequest,
    ReleaseUpdate,
)


class ReleaseService:

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self._crud = crud_service(Release, db)

    async def get_release(self, release_id: uuid.UUID) -> Release:
        return await self._crud.get(release_id)

    async def list_releases(
        self,
        project_id: uuid.UUID | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> list[Release]:
        items, _ = await self._crud.list(project_id=project_id, skip=skip, limit=limit)
        return items

    async def create_release(self, data: ReleaseCreate) -> Release:
        return await self._crud.create(data)

    async def update_release(self, release_id: uuid.UUID, data: ReleaseUpdate, current_user: User) -> Release:
        release = await self._crud.get(release_id)
        update_data = data.model_dump(exclude_unset=True)
        if "status" in update_data:
            next_status = getattr(update_data["status"], "value", update_data["status"])
            await ensure_workflow_transition(
                self.db, current_user, release.project_id,
                WorkflowEntityType.release, release.status, next_status,
            )
            await trigger_automations(
                self.db, release.project_id, "status_changed",
                f"release:{release.id}:{release.status}->{next_status}",
                current_user.id,
            )
            if next_status == "ready":
                await trigger_automations(
                    self.db, release.project_id, "release_ready",
                    f"release:{release.id}:ready",
                    current_user.id,
                )
        for field, value in update_data.items():
            setattr(release, field, getattr(value, "value", value))
        await self.db.flush()
        await self.db.refresh(release)
        return release

    async def delete_release(self, release_id: uuid.UUID) -> None:
        await self._crud.delete(release_id)

    async def list_release_items(self, release_id: uuid.UUID) -> list[ReleaseItem]:
        result = await self.db.execute(
            select(ReleaseItem).where(ReleaseItem.release_id == release_id),
        )
        return list(result.scalars().all())

    async def create_release_item(self, release_id: uuid.UUID, data: ReleaseItemCreate) -> ReleaseItem:
        await self._crud.get(release_id)

        title = data.title
        if data.work_item_id:
            result = await self.db.execute(
                select(WorkItem).where(WorkItem.id == data.work_item_id),
            )
            work_item = result.scalar_one_or_none()
            if not work_item:
                raise not_found_error("事项")
            title = title or work_item.title
        item = ReleaseItem(
            release_id=release_id,
            **data.model_dump(exclude={"title"}),
            title=title,
        )
        self.db.add(item)
        await self.db.flush()
        await self.db.refresh(item)
        return item

    async def update_release_item(self, release_id: uuid.UUID, item_id: uuid.UUID, data: ReleaseItemUpdate) -> ReleaseItem:
        result = await self.db.execute(
            select(ReleaseItem).where(
                ReleaseItem.release_id == release_id,
                ReleaseItem.id == item_id,
            ),
        )
        item = result.scalar_one_or_none()
        if not item:
            raise not_found_error("发布项")
        for field, value in data.model_dump(exclude_unset=True).items():
            setattr(item, field, getattr(value, "value", value))
        await self.db.flush()
        await self.db.refresh(item)
        return item

    async def delete_release_item(self, release_id: uuid.UUID, item_id: uuid.UUID) -> None:
        result = await self.db.execute(
            select(ReleaseItem).where(
                ReleaseItem.release_id == release_id,
                ReleaseItem.id == item_id,
            ),
        )
        item = result.scalar_one_or_none()
        if not item:
            raise not_found_error("发布项")
        await self.db.delete(item)
        await self.db.flush()

    def _release_notes_context(self, release: Release, items: list, data: ReleaseNotesDraftRequest) -> str:
        """Build the prompt context for the AI release-notes draft."""
        context_lines = [
            f"受众：{data.audience}",
            f"发布名称：{release.name}",
            f"版本：{release.version}",
            f"状态：{release.status}",
            f"现有发布说明：{release.release_notes or '无'}",
        ]
        if data.include_risks:
            context_lines.append(f"风险摘要：{release.risk_summary or '无'}")
        if data.include_test_status:
            context_lines.append("验证状态：请根据发布项状态推断，并标注需要人工补充的地方。")
        context_lines.append("发布项：")
        for item in items:
            context_lines.append(
                f"- {item.title} | 状态：{item.status} | 风险：{item.risk or '无'} | 备注：{item.notes or '无'}",
            )
        if data.extra_notes:
            context_lines.append(f"补充说明：{data.extra_notes}")
        return "\n".join(context_lines)

    @staticmethod
    def _fallback_release_notes(release: Release, items: list, exc: Exception) -> str:
        """DEPRECATED template: kept only for the historical regression test.

        R6-F01: the draft endpoint no longer writes this; see
        ``draft_release_notes``.
        """
        return "\n".join([
            f"# {release.name} {release.version}",
            "",
            "## 发布摘要",
            release.description or "待补充发布摘要。",
            "",
            "## 发布项",
            *(f"- {item.title}（{item.status}）" for item in items),
            "",
            "## 已知风险",
            release.risk_summary or f"AI 发布说明生成失败：{exc}",
        ])

    async def draft_release_notes(
        self,
        release_id: uuid.UUID,
        data: ReleaseNotesDraftRequest,
        ai_service: AIService,
    ) -> tuple[str, Release]:
        release = await self._crud.get(release_id)
        items = await self.list_release_items(release_id)
        context = self._release_notes_context(release, items, data)

        # R6-F01: no deterministic template is persisted when the model fails.
        # The explicit provider error propagates (502/503) and the release keeps
        # its existing notes; the caller's input is preserved.
        notes = await ai_service.draft_release_notes(context)
        release.release_notes = notes
        await self.db.flush()
        return notes, release
