"""AI router: clarify, split, brainstorm, generate test cases, chat, SP2 endpoints."""

import json
import uuid

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.context import ai_context_manager
from app.ai.schemas import (
    AIRequest,
    AIResponse,
    AcceptanceChecklistRequest,
    AcceptanceReportRequest,
    AnalyzeDependenciesRequest,
    AnalyzeRequirementRequest,
    AnalyzeTestCoverageRequest,
    BrainstormRequest,
    ClarifyRequest,
    DailyReportRequest,
    DecomposeRequest,
    DetectRisksRequest,
    EstimateEffortRequest,
    GenerateStoriesRequest,
    GenerateTestPlanRequest,
    GenerateTestCaseRequest,
    ParseRequirementsRequest,
    PredictCompletionRequest,
    RetrospectiveRequest,
    SplitRequest,
    StreamRequest,
    SuggestScheduleRequest,
    VerifyAcceptanceRequest,
    WeeklyReportRequest,
)
from app.ai.service import AIService, get_ai_service
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.requirement import Requirement
from app.models.user import User
from app.models.work_item import WorkItem

router = APIRouter(prefix="/ai", tags=["AI 助手"])


# ---------------------------------------------------------------------------
# Original endpoints (preserved)
# ---------------------------------------------------------------------------


@router.post("/clarify")
async def clarify(
    request: ClarifyRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    result = await ai_service.clarify_requirement(request.requirement_text)
    return result


@router.post("/split")
async def split(
    request: SplitRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    result = await ai_service.split_requirement(
        request.requirement_text, request.requirement_type
    )
    return result


@router.post("/brainstorm")
async def brainstorm(
    request: BrainstormRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    result = await ai_service.brainstorm_requirement(
        request.requirement_text, request.context
    )
    return result


@router.post("/generate-test-cases")
async def generate_test_cases(
    request: GenerateTestCaseRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    result = await ai_service.generate_test_cases(
        request.requirement_text, request.test_type
    )
    return result


@router.post("/chat", response_model=AIResponse)
async def chat(
    request: AIRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    content = await ai_service.chat(request.messages)
    return AIResponse(content=content)


# ---------------------------------------------------------------------------
# SP2 new endpoints
# ---------------------------------------------------------------------------


async def _fetch_work_item_text(db: AsyncSession, item_id: str) -> str:
    """Fetch a work item by ID and return its text representation."""
    result = await db.execute(
        select(WorkItem).where(WorkItem.id == uuid.UUID(item_id))
    )
    wi = result.scalar_one_or_none()
    if wi:
        parts = [f"标题: {wi.title}"]
        if wi.description:
            parts.append(f"描述: {wi.description}")
        if wi.type:
            parts.append(f"类型: {wi.type}")
        if wi.status:
            parts.append(f"状态: {wi.status}")
        if wi.priority:
            parts.append(f"优先级: {wi.priority}")
        if wi.acceptance_criteria:
            parts.append(f"验收标准: {wi.acceptance_criteria}")
        if wi.due_date:
            parts.append(f"截止日期: {wi.due_date}")
        if wi.completion_percentage is not None:
            parts.append(f"完成百分比: {wi.completion_percentage}%")
        return "\n".join(parts)
    return item_id


async def _fetch_requirement_text(db: AsyncSession, req_id: str) -> str:
    """Fetch a requirement by ID and return its text representation."""
    result = await db.execute(
        select(Requirement).where(Requirement.id == uuid.UUID(req_id))
    )
    req = result.scalar_one_or_none()
    if req:
        parts = [f"标题: {req.title}"]
        if req.description:
            parts.append(f"描述: {req.description}")
        if req.type:
            parts.append(f"类型: {req.type}")
        if req.status:
            parts.append(f"状态: {req.status}")
        if req.priority:
            parts.append(f"优先级: {req.priority}")
        if req.acceptance_criteria:
            parts.append(f"验收标准: {req.acceptance_criteria}")
        return "\n".join(parts)
    return req_id


@router.post("/parse-requirements")
async def parse_requirements(
    request: ParseRequirementsRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    result = await ai_service.parse_requirements(
        request.raw_text, request.project_id, request.source
    )
    return result


@router.post("/analyze-requirement")
async def analyze_requirement(
    request: AnalyzeRequirementRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
    db: AsyncSession = Depends(get_db),
):
    text = request.requirement_id or ""
    if request.requirement_id:
        text = await _fetch_requirement_text(db, request.requirement_id)
    result = await ai_service.analyze_requirement(text, request.analysis_types)
    return result


@router.post("/decompose-requirement")
async def decompose_requirement(
    request: DecomposeRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
    db: AsyncSession = Depends(get_db),
):
    text = request.requirement_id or ""
    if request.requirement_id:
        text = await _fetch_requirement_text(db, request.requirement_id)
    result = await ai_service.decompose_requirement(text, request.strategy)
    return result


@router.post("/generate-stories")
async def generate_stories(
    request: GenerateStoriesRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
    db: AsyncSession = Depends(get_db),
):
    text = request.requirement_id or ""
    if request.requirement_id:
        text = await _fetch_requirement_text(db, request.requirement_id)
    result = await ai_service.generate_stories(text)
    return result


@router.post("/generate-test-plan")
async def generate_test_plan(
    request: GenerateTestPlanRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
    db: AsyncSession = Depends(get_db),
):
    text = request.requirement_id or ""
    if request.requirement_id:
        text = await _fetch_requirement_text(db, request.requirement_id)
    result = await ai_service.generate_test_plan(text)
    return result


@router.post("/analyze-test-coverage")
async def analyze_test_coverage(
    request: AnalyzeTestCoverageRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
    db: AsyncSession = Depends(get_db),
):
    text = request.requirement_id or ""
    if request.requirement_id:
        text = await _fetch_requirement_text(db, request.requirement_id)
    result = await ai_service.analyze_test_coverage(text)
    return result


@router.post("/generate-acceptance-checklist")
async def generate_acceptance_checklist(
    request: AcceptanceChecklistRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
    db: AsyncSession = Depends(get_db),
):
    text = request.work_item_id or ""
    if request.work_item_id:
        text = await _fetch_work_item_text(db, request.work_item_id)
    result = await ai_service.generate_acceptance_checklist(text)
    return result


@router.post("/verify-acceptance")
async def verify_acceptance(
    request: VerifyAcceptanceRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
    db: AsyncSession = Depends(get_db),
):
    text = request.work_item_id or ""
    if request.work_item_id:
        text = await _fetch_work_item_text(db, request.work_item_id)
    result = await ai_service.verify_acceptance(text, request.acceptance_criteria)
    return result


@router.post("/acceptance-report")
async def acceptance_report(
    request: AcceptanceReportRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
    db: AsyncSession = Depends(get_db),
):
    text = request.work_item_id or ""
    if request.work_item_id:
        text = await _fetch_work_item_text(db, request.work_item_id)
    result = await ai_service.generate_acceptance_report(text)
    return result


@router.post("/suggest-schedule")
async def suggest_schedule(
    request: SuggestScheduleRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
    db: AsyncSession = Depends(get_db),
):
    project_context = None
    work_items_data = "[]"

    if request.project_id:
        ctx = await ai_context_manager.get_project_context(
            db, uuid.UUID(request.project_id)
        )
        work_items_data = json.dumps(
            ctx.get("work_items", []), ensure_ascii=False
        )
        project_context = json.dumps(
            ctx.get("statistics", {}), ensure_ascii=False
        )

    result = await ai_service.suggest_schedule(work_items_data, project_context)
    return result


@router.post("/detect-risks")
async def detect_risks(
    request: DetectRisksRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
    db: AsyncSession = Depends(get_db),
):
    project_context = "{}"
    if request.project_id:
        ctx = await ai_context_manager.get_project_context(
            db, uuid.UUID(request.project_id)
        )
        project_context = json.dumps(ctx, ensure_ascii=False)

    result = await ai_service.detect_risks(project_context)
    return result


@router.post("/predict-completion")
async def predict_completion(
    request: PredictCompletionRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
    db: AsyncSession = Depends(get_db),
):
    text = request.target_id or ""
    if request.target_id:
        text = await _fetch_work_item_text(db, request.target_id)
    result = await ai_service.predict_completion(text)
    return result


@router.post("/retrospective")
async def retrospective(
    request: RetrospectiveRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
    db: AsyncSession = Depends(get_db),
):
    text = request.sprint_id or ""
    if request.sprint_id:
        ctx = await ai_context_manager.get_sprint_context(
            db, uuid.UUID(request.sprint_id)
        )
        if ctx:
            text = json.dumps(ctx, ensure_ascii=False)
    result = await ai_service.retrospective(text)
    return result


@router.post("/daily-report")
async def daily_report(
    request: DailyReportRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    text = request.date or ""
    if request.date:
        text = f"报告日期: {request.date}"
    result = await ai_service.generate_daily_report(text)
    return result


@router.post("/weekly-report")
async def weekly_report(
    request: WeeklyReportRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    text = request.week_start or ""
    if request.week_start:
        text = f"周报起始日期: {request.week_start}"
    result = await ai_service.generate_weekly_report(text)
    return result


@router.post("/analyze-dependencies")
async def analyze_dependencies(
    request: AnalyzeDependenciesRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
    db: AsyncSession = Depends(get_db),
):
    items_data = "[]"
    if request.project_id:
        ctx = await ai_context_manager.get_project_context(
            db, uuid.UUID(request.project_id)
        )
        items_data = json.dumps(
            ctx.get("work_items", []), ensure_ascii=False
        )

    result = await ai_service.analyze_dependencies(items_data)
    return result


@router.post("/estimate-effort")
async def estimate_effort(
    request: EstimateEffortRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    work_item_text = json.dumps(request.work_item, ensure_ascii=False) if request.work_item else ""
    context_text = json.dumps(request.context, ensure_ascii=False) if request.context else None
    result = await ai_service.estimate_effort(work_item_text, context_text)
    return result


@router.post("/stream")
async def stream(
    request: StreamRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    system_message = {
        "role": "system",
        "content": (
            "你是RDTools研发管理工具的AI助手。你可以帮助用户进行需求分析、"
            "测试用例设计、项目规划等研发相关的工作。请用中文回答。"
        ),
    }
    full_messages = [system_message] + request.messages
    kwargs = {}
    if request.model:
        kwargs["model"] = request.model

    async def event_generator():
        async for chunk in ai_service.provider.stream_completion(
            full_messages, **kwargs
        ):
            data = json.dumps({"content": chunk}, ensure_ascii=False)
            yield f"data: {data}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
    )
