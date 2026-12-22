"""Compatibility route POST /api/ask for automated competition test hooks."""

from __future__ import annotations

from typing import Union

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.api.analyst import enforce_body_size_limit, enforce_rate_limit
from app.services.analytics_service import AnalyticsService
from app.services.ask_compat_service import AskCompatService

router = APIRouter(tags=["analyst-compat"])


class CompatAskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(..., min_length=1, max_length=1000)

    @field_validator("question")
    @classmethod
    def validate_question(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Question must not be empty or whitespace only.")
        return cleaned


class CompatAskResponse(BaseModel):
    answer: str
    value: Union[int, float, str, None]
    sql: str


def get_ask_compat_service(request: Request) -> AskCompatService:
    settings = request.app.state.settings
    db_manager = request.app.state.db_manager
    return AskCompatService(AnalyticsService(settings, db_manager))


@router.post("/ask", response_model=CompatAskResponse)
def compat_ask(
    payload: CompatAskRequest,
    request: Request,
    response: Response,
    _: None = Depends(enforce_body_size_limit),
    __: None = Depends(enforce_rate_limit),
    service: AskCompatService = Depends(get_ask_compat_service),
) -> CompatAskResponse:
    """Direct read-only question-answering endpoint returning {answer, value, sql}."""
    result = service.answer_question(payload.question)
    return CompatAskResponse(
        answer=result["answer"],
        value=result["value"],
        sql=result["sql"],
    )
