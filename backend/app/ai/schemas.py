"""AI Pydantic schemas."""

from pydantic import BaseModel


class AIRequest(BaseModel):
    messages: list[dict[str, str]]


class AIResponse(BaseModel):
    content: str


class ClarifyRequest(BaseModel):
    requirement_text: str


class SplitRequest(BaseModel):
    requirement_text: str
    requirement_type: str = "functional"


class BrainstormRequest(BaseModel):
    requirement_text: str
    context: str = ""


class GenerateTestCaseRequest(BaseModel):
    requirement_text: str
    test_type: str = "functional"
