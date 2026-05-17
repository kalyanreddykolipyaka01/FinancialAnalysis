from typing import Any

from pydantic import BaseModel, Field


class CompletionRequest(BaseModel):
    system_prompt: str
    user_prompt: str
    temperature: float = Field(default=0.2, ge=0, le=2)
    metadata: dict[str, Any] = Field(default_factory=dict)


class CompletionResponse(BaseModel):
    provider: str
    model: str
    text: str


class AgentTask(BaseModel):
    task: str = Field(min_length=5)
    ticker: str | None = Field(default=None, min_length=1, max_length=10)
    news_query: str | None = None


class AgentResult(BaseModel):
    run_id: str
    task: str
    ticker: str
    answer: str
    llm_provider: str
    tool_calls: list[str]
    tool_payload: dict[str, Any]
