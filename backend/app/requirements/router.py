"""Requirements router: gone since JR-M08 — requirements merged into work items.

Requirements were absorbed into work items (``requirement_kind`` plus the
value fields). The endpoints below stay mounted as stable 410 stubs so old
clients get an explicit "moved" signal instead of a 404; the data itself is
reachable through the work-items API.
"""

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.core.deps import get_current_user
from app.models.user import User

router = APIRouter(prefix="/requirements", tags=["需求管理"])

_GONE_DETAIL = "需求已并入事项：请改用 /api/v1/work-items（requirement_kind 非空即为需求）"


def _gone() -> JSONResponse:
    return JSONResponse(status_code=410, content={"detail": _GONE_DETAIL})


@router.get("/", include_in_schema=False)
async def list_requirements(current_user: User = Depends(get_current_user)):
    return _gone()


@router.get("/{requirement_id}", include_in_schema=False)
async def get_requirement(requirement_id: str, current_user: User = Depends(get_current_user)):
    return _gone()


@router.post("/", include_in_schema=False)
async def create_requirement(current_user: User = Depends(get_current_user)):
    return _gone()


@router.put("/{requirement_id}", include_in_schema=False)
async def update_requirement(requirement_id: str, current_user: User = Depends(get_current_user)):
    return _gone()


@router.delete("/{requirement_id}", include_in_schema=False)
async def delete_requirement(requirement_id: str, current_user: User = Depends(get_current_user)):
    return _gone()


@router.patch("/{requirement_id}/status", include_in_schema=False)
async def update_requirement_status(
    requirement_id: str, current_user: User = Depends(get_current_user)
):
    return _gone()


@router.get("/{requirement_id}/children", include_in_schema=False)
async def list_requirement_children(
    requirement_id: str, current_user: User = Depends(get_current_user)
):
    return _gone()


@router.post("/{requirement_id}/split", include_in_schema=False)
async def split_requirement(requirement_id: str, current_user: User = Depends(get_current_user)):
    return _gone()


@router.post("/{requirement_id}/clarify", include_in_schema=False)
async def clarify_requirement(requirement_id: str, current_user: User = Depends(get_current_user)):
    return _gone()
