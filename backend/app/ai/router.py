"""AI router: clarify, split, brainstorm, generate test cases, chat, SP2 endpoints."""

import json
import uuid

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.context import ai_context_manager
from app.ai.decisions import project_decision_metrics
from app.ai.entity_text import check_project, fetch_requirement_text, fetch_work_item_text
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
    DuplicateDetectionRequest,
    ReleaseReadinessRequest,
    SmartAssignmentRequest,
    TestFailureAnalysisRequest,
    CodeReviewRequest,
    MeetingIntelligenceRequest,
    SprintPlanningRequest,
    AutomationSuggestionRequest,
    CodeTraceabilityRequest,
    SemanticSearchRequest,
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
from app.ai.schemas import AIStatusResponse
from app.ai.status import AiNotConfiguredError, ai_status
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User


def require_ai_configured() -> None:
    """Router guard: refuse every AI feature while no provider is set up."""
    if not ai_status()["configured"]:
        raise AiNotConfiguredError()


router = APIRouter(
    prefix="/ai", tags=["AI 助手"], dependencies=[Depends(require_ai_configured)],
)

# /status must stay reachable while unconfigured — it is exactly the endpoint
# the frontend consults to decide whether AI features are usable.
status_router = APIRouter(prefix="/ai", tags=["AI 助手"])


@status_router.get("/status", response_model=AIStatusResponse)
async def get_ai_status() -> AIStatusResponse:
    """Report provider availability; never includes key material."""
    return AIStatusResponse(**ai_status())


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
    topic = request.requirement_text
    if request.context:
        topic = f"{topic}\n\n上下文：{request.context}"
    result = await ai_service.brainstorm_requirement(
        topic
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


@router.get("/decision-metrics")
async def get_decision_metrics(
    project_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return AI draft decision outcomes scoped to a project the caller can view."""
    await check_project(db, current_user, project_id)
    return await project_decision_metrics(db, project_id)


# ---------------------------------------------------------------------------
# SP2 new endpoints
# ---------------------------------------------------------------------------


@router.post("/parse-requirements")
async def parse_requirements(
    request: ParseRequirementsRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
):
    await check_project(db, current_user, request.project_id)
    result = await ai_service.parse_requirements(
        request.raw_text, request.project_id or "", request.source or ""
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
        text = await fetch_requirement_text(db, request.requirement_id)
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
        text = await fetch_requirement_text(db, request.requirement_id)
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
        text = await fetch_requirement_text(db, request.requirement_id)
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
        text = await fetch_requirement_text(db, request.requirement_id)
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
        text = await fetch_requirement_text(db, request.requirement_id)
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
        text = await fetch_work_item_text(db, request.work_item_id)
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
        text = await fetch_work_item_text(db, request.work_item_id)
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
        text = await fetch_work_item_text(db, request.work_item_id)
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
        await check_project(db, current_user, request.project_id)
        ctx = await ai_context_manager.get_project_context(
            db, uuid.UUID(request.project_id)
        )
        work_items_data = json.dumps(
            ctx.get("work_items", []), ensure_ascii=False
        )
        project_context = json.dumps(
            ctx.get("statistics", {}), ensure_ascii=False
        )

    result = await ai_service.suggest_schedule(work_items_data, project_context or "")
    if not isinstance(result, dict):
        result = {"raw_response": str(result)}

    # D11: persist the suggestion (reviewable, sprint untouched) with the
    # permission-filtered candidate set and its revisions.
    from app.ai.schedule_drafts import (
        collect_schedule_candidates,
        save_schedule_suggestion,
    )
    from app.work_items.access import WorkItemPrincipal

    sprint_id = (
        uuid.UUID(request.sprint_id) if getattr(request, "sprint_id", None) else None
    )
    candidates = await collect_schedule_candidates(
        db,
        WorkItemPrincipal.from_request(current_user),
        uuid.UUID(request.project_id) if request.project_id else uuid.uuid4(),
        sprint_id=sprint_id,
    )
    provider = getattr(ai_service, "provider", None)
    row = await save_schedule_suggestion(
        db,
        WorkItemPrincipal.from_request(current_user),
        project_id=uuid.UUID(request.project_id),
        sprint_id=sprint_id,
        suggestion=result,
        candidates=candidates,
        generation_mode=type(provider).__name__ if provider else None,
        generation_model=getattr(provider, "model", None),
    )
    return {"suggestion_id": str(row.id), "suggestion": result}


@router.post("/detect-risks")
async def detect_risks(
    request: DetectRisksRequest,
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
    db: AsyncSession = Depends(get_db),
):
    project_context = "{}"
    if request.project_id:
        await check_project(db, current_user, request.project_id)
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
        text = await fetch_work_item_text(db, request.target_id)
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
        await check_project(db, current_user, request.project_id)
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
    context_text = json.dumps(request.context, ensure_ascii=False) if request.context else ""
    result = await ai_service.estimate_effort(work_item_text, context_text)
    return result





@router.post("/detect-duplicates")
async def detect_duplicates(
    data: DuplicateDetectionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Detect potential duplicate work items using AI semantic comparison."""
    await check_project(db, current_user, data.project_id)
    service = AIService(db=db, current_user=current_user)
    result = await service.detect_duplicates(data.text, data.project_id)
    return {"status": "success", "data": result}


@router.post("/assess-release-readiness")
async def assess_release_readiness(
    data: ReleaseReadinessRequest,
    current_user: User = Depends(get_current_user),
):
    """AI assessment of release readiness based on project context."""
    service = AIService()
    result = await service.assess_release_readiness(data.project_context)
    return {"status": "success", "data": result}


@router.post("/suggest-assignment")
async def suggest_assignment(
    data: SmartAssignmentRequest,
    current_user: User = Depends(get_current_user),
):
    """AI-powered smart assignment suggestion based on team skills and workload."""
    import json
    service = AIService()
    result = await service.suggest_assignment(
        data.work_item_description,
        json.dumps(data.team_members, ensure_ascii=False),
    )
    return {"status": "success", "data": result}


@router.post("/analyze-test-failure")
async def analyze_test_failure(
    data: TestFailureAnalysisRequest,
    current_user: User = Depends(get_current_user),
):
    """AI root cause analysis for test failures."""
    service = AIService()
    result = await service.analyze_test_failure(data.test_output, data.test_name)
    return {"status": "success", "data": result}


@router.post("/review-code")
async def review_code(
    data: CodeReviewRequest,
    current_user: User = Depends(get_current_user),
):
    """AI code review for a diff."""
    service = AIService()
    result = await service.review_code_change(data.diff, data.context)
    return {"status": "success", "data": result}





@router.post("/meeting-intelligence")
async def meeting_intelligence(
    data: MeetingIntelligenceRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Extract action items from meeting notes using AI.
    Optionally auto-creates work items for each action item."""
    await check_project(db, current_user, data.project_id)
    service = AIService(db=db if data.auto_create else None, current_user=current_user)
    result = await service.extract_meeting_actions(
        data.meeting_notes,
        project_id=data.project_id,
    )
    return {"status": "success", "data": result}


@router.post("/plan-sprint")
async def plan_sprint(
    data: SprintPlanningRequest,
    current_user: User = Depends(get_current_user),
):
    """AI-driven sprint planning: select items, estimate hours, suggest assignments."""
    service = AIService()
    result = await service.plan_sprint(
        data.project_context,
        sprint_goal=data.sprint_goal,
        capacity_hours=data.capacity_hours,
    )
    return {"status": "success", "data": result}


@router.post("/suggest-automations")
async def suggest_automations(
    data: AutomationSuggestionRequest,
    current_user: User = Depends(get_current_user),
):
    """AI analysis of project patterns to suggest new automation rules."""
    service = AIService()
    result = await service.suggest_automation_rules(
        data.project_context,
        existing_json=data.existing_rules,
    )
    return {"status": "success", "data": result}


@router.post("/link-code-to-requirements")
async def link_code_to_requirements(
    data: CodeTraceabilityRequest,
    current_user: User = Depends(get_current_user),
):
    """AI-powered code traceability: analyze diffs and link to requirements."""
    service = AIService()
    result = await service.link_code_to_requirements(
        data.diff,
        commit_message=data.commit_message,
        requirements_json=data.requirements,
    )
    return {"status": "success", "data": result}


@router.post("/semantic-search")
async def semantic_search(
    data: SemanticSearchRequest,
    current_user: User = Depends(get_current_user),
):
    """AI-powered semantic search over candidate entities.
    Uses LLM to rank by relevance (lightweight, no vector DB required)."""
    service = AIService()
    result = await service.semantic_search(
        data.query,
        data.candidates,
    )
    return {"status": "success", "data": result}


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
