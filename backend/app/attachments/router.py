"""Attachment router: upload, download, list, delete."""

import uuid

from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile, status, Query
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.attachments.schemas import AttachmentResponse
from app.attachments.permissions import resolve_attachment_project_id
from app.attachments.service import StorageService
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.attachment import Attachment
from app.models.user import User

router = APIRouter(prefix="/attachments", tags=["attachments"])


@router.post("/upload", response_model=AttachmentResponse, status_code=status.HTTP_201_CREATED)
async def upload_attachment(
    file: UploadFile,
    entity_type: str = Form(...),
    entity_id: uuid.UUID = Form(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project_id = await resolve_attachment_project_id(db, entity_type, entity_id)
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.attachments, PermissionAction.create,
    )
    if not file.filename:
        raise HTTPException(status_code=400, detail="文件名不能为空")

    try:
        storage_path, file_size = await StorageService.save_file(file, entity_type, entity_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    attachment = Attachment(
        entity_type=entity_type,
        entity_id=entity_id,
        uploaded_by=current_user.id,
        filename=__import__("pathlib").Path(file.filename).name,
        content_type=file.content_type or "application/octet-stream",
        file_size=file_size,
        storage_path=storage_path,
    )
    db.add(attachment)
    await db.flush()
    await db.refresh(attachment)
    return attachment


@router.get("/{attachment_id}/download")
async def download_attachment(
    attachment_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    attachment = await db.get(Attachment, attachment_id)
    if not attachment:
        raise HTTPException(status_code=404, detail="附件不存在")
    project_id = await resolve_attachment_project_id(
        db, attachment.entity_type, attachment.entity_id
    )
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.attachments, PermissionAction.view,
    )

    from pathlib import Path

    path = Path(attachment.storage_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="文件不存在")

    return FileResponse(
        path=str(path),
        filename=attachment.filename,
        media_type=attachment.content_type,
        content_disposition_type="attachment",
    )


@router.get("/", response_model=list[AttachmentResponse])
async def list_attachments(
    entity_type: str,
    entity_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project_id = await resolve_attachment_project_id(db, entity_type, entity_id)
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.attachments, PermissionAction.view,
    )
    result = await db.execute(
        select(Attachment)
        .where(Attachment.entity_type == entity_type, Attachment.entity_id == entity_id)
        .order_by(Attachment.created_at.desc())
    )
    return result.scalars().all()


@router.delete("/{attachment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_attachment(
    attachment_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    attachment = await db.get(Attachment, attachment_id)
    if not attachment:
        raise HTTPException(status_code=404, detail="附件不存在")

    project_id = await resolve_attachment_project_id(
        db, attachment.entity_type, attachment.entity_id
    )
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.attachments, PermissionAction.delete,
    )
    if attachment.uploaded_by != current_user.id and current_user.role != "admin":
        raise HTTPException(status_code=403, detail="只能删除自己上传的附件")

    StorageService.delete_file(attachment.storage_path)
    await db.delete(attachment)
    await db.flush()
