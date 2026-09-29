"""Issues router: gone since JR-M06 — issues merged into work items.

Issues were absorbed into work items by JR-M05 (a defect is a work item
with ``type=bug``; the former issue_key stays resolvable through
``GET /api/v1/work-items/by-key/{key}``). The endpoints below stay mounted
as stable 410 stubs so old clients get an explicit "moved" signal instead
of a 404.
"""

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.core.deps import get_current_user
from app.models.user import User

router = APIRouter(prefix="/issues", tags=["Issue 管理"])

_GONE_DETAIL = (
    "issues 已并入工作事项（缺陷 = type=bug）：请改用 /api/v1/work-items；"
    "历史 issue_key 仍可通过 GET /api/v1/work-items/by-key/{key} 解析"
)


def _gone() -> JSONResponse:
    return JSONResponse(
        status_code=410,
        content={"detail": {"code": "issues_retired", "message": _GONE_DETAIL}},
    )


@router.get("/", include_in_schema=False)
async def list_issues(current_user: User = Depends(get_current_user)):
    return _gone()


@router.get("/{issue_id}", include_in_schema=False)
async def get_issue(issue_id: str, current_user: User = Depends(get_current_user)):
    return _gone()


@router.post("/", include_in_schema=False)
async def create_issue(current_user: User = Depends(get_current_user)):
    return _gone()


@router.put("/{issue_id}", include_in_schema=False)
async def update_issue(issue_id: str, current_user: User = Depends(get_current_user)):
    return _gone()


@router.patch("/{issue_id}/status", include_in_schema=False)
async def update_issue_status(issue_id: str, current_user: User = Depends(get_current_user)):
    return _gone()


@router.delete("/{issue_id}", include_in_schema=False)
async def delete_issue(issue_id: str, current_user: User = Depends(get_current_user)):
    return _gone()


@router.post("/{issue_id}/triage", include_in_schema=False)
async def triage_issue(issue_id: str, current_user: User = Depends(get_current_user)):
    return _gone()
