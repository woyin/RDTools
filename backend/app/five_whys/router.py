"""Five Whys (五问法) router: HTTP mapping only (use cases live in service)."""

import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.permission import PermissionAction
from app.models.user import User
from app.five_whys import service as svc
from pydantic import BaseModel, Field

router = APIRouter(prefix="/five-whys", tags=["五问法"])


# ---- Schemas ----

class WhyStepCreate(BaseModel):
    level: int = Field(ge=1, le=10)
    question: str
    answer: str
    evidence: str | None = None
    is_root_cause: bool = False


class WhyStepUpdate(BaseModel):
    question: str | None = None
    answer: str | None = None
    evidence: str | None = None
    is_root_cause: bool | None = None


class CorrectiveActionCreate(BaseModel):
    title: str
    description: str | None = None
    assignee_id: uuid.UUID | None = None
    due_date: str | None = None
    status: str = "pending"
    priority: str = "medium"
    target_why_level: int | None = None


class CorrectiveActionUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    assignee_id: uuid.UUID | None = None
    due_date: str | None = None
    status: str | None = None
    priority: str | None = None
    completed_at: str | None = None


class AnalysisCreate(BaseModel):
    project_id: uuid.UUID
    title: str
    description: str | None = None
    problem_statement: str
    occurrence_context: str | None = None
    linked_entity_type: str | None = None
    linked_entity_id: uuid.UUID | None = None
    why_steps: list[WhyStepCreate] | None = None


class AnalysisUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    status: str | None = None
    problem_statement: str | None = None
    occurrence_context: str | None = None
    root_cause_category: str | None = None
    root_cause_summary: str | None = None


class AddParticipantRequest(BaseModel):
    user_id: uuid.UUID
    role: str = "participant"


# ---- Analysis CRUD ----

@router.get("/projects/{project_id}/analyses", response_model=list[dict])
async def list_analyses(
    project_id: uuid.UUID,
    status_: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await svc.authorize_project(db, current_user, project_id, PermissionAction.view)
    analyses = await svc.load_analyses(db, project_id, status_)
    return [svc.enrich_analysis(a) for a in analyses]


@router.post("/analyses", status_code=status.HTTP_201_CREATED)
async def create_analysis(
    data: AnalysisCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    steps = [s.model_dump() for s in data.why_steps] if data.why_steps else None
    return await svc.create_analysis(
        db, current_user,
        project_id=data.project_id,
        title=data.title,
        description=data.description,
        problem_statement=data.problem_statement,
        occurrence_context=data.occurrence_context,
        linked_entity_type=data.linked_entity_type,
        linked_entity_id=data.linked_entity_id,
        why_steps=steps,
    )


@router.get("/analyses/{analysis_id}")
async def get_analysis(
    analysis_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    analysis = await svc.load_analysis(db, analysis_id)
    await svc.authorize_analysis(db, current_user, analysis, PermissionAction.view)
    return svc.enrich_analysis(analysis)


@router.put("/analyses/{analysis_id}")
async def update_analysis(
    analysis_id: uuid.UUID,
    data: AnalysisUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await svc.update_analysis(
        db, current_user, analysis_id, data.model_dump(exclude_unset=True)
    )


@router.delete("/analyses/{analysis_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_analysis(
    analysis_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await svc.delete_analysis(db, current_user, analysis_id)


# ---- Why Steps ----

@router.post("/analyses/{analysis_id}/whys", status_code=status.HTTP_201_CREATED)
async def add_why_step(
    analysis_id: uuid.UUID,
    data: WhyStepCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await svc.add_why_step(db, current_user, analysis_id, data.model_dump())


@router.put("/analyses/{analysis_id}/whys/{step_id}")
async def update_why_step(
    analysis_id: uuid.UUID,
    step_id: uuid.UUID,
    data: WhyStepUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await svc.update_why_step(
        db, current_user, analysis_id, step_id, data.model_dump(exclude_unset=True)
    )


@router.delete(
    "/analyses/{analysis_id}/whys/{step_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_why_step(
    analysis_id: uuid.UUID,
    step_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await svc.delete_why_step(db, current_user, analysis_id, step_id)


# ---- Corrective Actions ----

@router.post("/analyses/{analysis_id}/actions", status_code=status.HTTP_201_CREATED)
async def add_action(
    analysis_id: uuid.UUID,
    data: CorrectiveActionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await svc.add_action(db, current_user, analysis_id, data.model_dump())


@router.put("/analyses/{analysis_id}/actions/{action_id}")
async def update_action(
    analysis_id: uuid.UUID,
    action_id: uuid.UUID,
    data: CorrectiveActionUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await svc.update_action(
        db, current_user, analysis_id, action_id, data.model_dump(exclude_unset=True)
    )


@router.delete(
    "/analyses/{analysis_id}/actions/{action_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_action(
    analysis_id: uuid.UUID,
    action_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await svc.delete_action(db, current_user, analysis_id, action_id)


# ---- Participants ----

@router.post(
    "/analyses/{analysis_id}/participants", status_code=status.HTTP_201_CREATED
)
async def add_participant(
    analysis_id: uuid.UUID,
    data: AddParticipantRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await svc.add_participant(db, current_user, analysis_id, data.model_dump())


@router.delete(
    "/analyses/{analysis_id}/participants/{participant_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_participant(
    analysis_id: uuid.UUID,
    participant_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await svc.remove_participant(db, current_user, analysis_id, participant_id)


# ---- AI-assist ----

@router.post("/analyses/{analysis_id}/ai-suggest")
async def ai_suggest_next_why(
    analysis_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Use AI to suggest the next 'why' question based on current chain."""
    return await svc.suggest_next_why(db, current_user, analysis_id)


# ---- Project summary ----

@router.get("/projects/{project_id}/summary")
async def get_project_summary(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get Five Whys summary for a project."""
    return await svc.project_summary(db, current_user, project_id)
