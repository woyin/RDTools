"""AI router: clarify, split, brainstorm, generate test cases, chat."""

from fastapi import APIRouter, Depends

from app.ai.schemas import (
    AIRequest,
    AIResponse,
    BrainstormRequest,
    ClarifyRequest,
    GenerateTestCaseRequest,
    SplitRequest,
)
from app.ai.service import AIService, get_ai_service
from app.core.deps import get_current_user
from app.models.user import User

router = APIRouter(prefix="/ai", tags=["AI 助手"])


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
