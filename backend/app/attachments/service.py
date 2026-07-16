"""File storage service for attachments."""

import uuid
from pathlib import Path

from fastapi import UploadFile

from app.core.observability.logging import get_logger

logger = get_logger("app.attachments.service")

# Upload base directory
UPLOAD_DIR = Path("./uploads")

# Max file size: 25 MB
MAX_FILE_SIZE = 25 * 1024 * 1024

# Allowed MIME types
ALLOWED_CONTENT_TYPES: set[str] = {
    # Images
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
    "image/svg+xml",
    # Documents
    "application/pdf",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-powerpoint",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    # Text
    "text/plain",
    "text/csv",
    "text/markdown",
    # Archives
    "application/zip",
    "application/x-tar",
    "application/gzip",
    # Code / data
    "application/json",
    "application/xml",
    "text/html",
}


class StorageService:
    """Local file-system storage for uploaded attachments."""

    @staticmethod
    def _entity_dir(entity_type: str, entity_id: uuid.UUID) -> Path:
        if not entity_type or not entity_type.replace("_", "").isalnum():
            raise ValueError("无效的实体类型")
        return UPLOAD_DIR / entity_type / str(entity_id)

    @staticmethod
    def validate_content_type(content_type: str) -> None:
        if content_type not in ALLOWED_CONTENT_TYPES:
            raise ValueError(f"不允许的文件类型: {content_type}")

    @staticmethod
    def validate_file_size(size: int) -> None:
        if size > MAX_FILE_SIZE:
            raise ValueError(f"文件大小超过限制 (最大 {MAX_FILE_SIZE // (1024 * 1024)}MB)")

    @staticmethod
    async def save_file(
        file: UploadFile,
        entity_type: str,
        entity_id: uuid.UUID,
    ) -> tuple[str, int]:
        """Save uploaded file to disk. Returns (storage_path, file_size)."""
        StorageService.validate_content_type(file.content_type or "application/octet-stream")
        entity_dir = StorageService._entity_dir(entity_type, entity_id)
        entity_dir.mkdir(parents=True, exist_ok=True)

        original_name = Path(file.filename or "upload").name
        storage_path = entity_dir / f"{uuid.uuid4().hex}_{original_name}"
        file_size = 0
        try:
            with storage_path.open("xb") as output:
                while chunk := await file.read(1024 * 1024):
                    file_size += len(chunk)
                    StorageService.validate_file_size(file_size)
                    output.write(chunk)
        except Exception:
            storage_path.unlink(missing_ok=True)
            raise
        return str(storage_path), file_size

    @staticmethod
    def delete_file(storage_path: str) -> None:
        path = Path(storage_path)
        if path.exists():
            path.unlink()
