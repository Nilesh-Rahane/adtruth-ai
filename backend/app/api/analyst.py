"""FastAPI endpoints for the AdTruth AI Analyst tool-calling agent."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings
from app.core.security import (
    SESSION_COOKIE_NAME,
    AnalystSessionManager,
    InMemoryRateLimiter,
    get_client_ip,
    verify_any_access_code,
    verify_csrf_origin,
)
from app.db.duckdb_manager import DuckDBManager
from app.services.ai_agent import SUGGESTED_QUESTIONS, AdTruthAnalystAgent
from app.services.ai_tools import AnalystToolkit, ToolExecutionError
from app.services.analytics_service import AnalyticsService

router = APIRouter(prefix="/analyst", tags=["analyst"])


class ChatTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=4000)


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(..., min_length=1, max_length=1000)
    history: List[ChatTurn] = Field(default_factory=list, max_length=12)


class SessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    access_code: Optional[str] = Field(default=None, max_length=128)


def get_analyst_agent(request: Request) -> AdTruthAnalystAgent:
    settings: Settings = request.app.state.settings
    db_manager: DuckDBManager = request.app.state.db_manager
    analytics = AnalyticsService(settings=settings, db_manager=db_manager)
    toolkit = AnalystToolkit(analytics)
    return AdTruthAnalystAgent(settings=settings, toolkit=toolkit)


async def enforce_body_size_limit(request: Request) -> None:
    settings: Settings = request.app.state.settings
    max_bytes = settings.analyst_max_body_bytes
    content_len = request.headers.get("content-length")
    if content_len:
        try:
            if int(content_len) > max_bytes:
                raise HTTPException(status_code=413, detail="Request payload too large.")
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid Content-Length header.")
    body = await request.body()
    if len(body) > max_bytes:
        raise HTTPException(status_code=413, detail="Request payload too large.")


def enforce_rate_limit(request: Request, response: Response) -> None:
    settings: Settings = request.app.state.settings
    if not settings.rate_limit_enabled:
        return
    limiter: InMemoryRateLimiter = request.app.state.rate_limiter
    client_ip = get_client_ip(request, settings)
    allowed, remaining, retry_after = limiter.check(f"analyst:{client_ip}")
    response.headers["X-RateLimit-Limit"] = str(limiter.max_requests)
    response.headers["X-RateLimit-Remaining"] = str(remaining)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded. Retry after {retry_after} seconds.",
            headers={
                "Retry-After": str(retry_after),
                "X-RateLimit-Limit": str(limiter.max_requests),
                "X-RateLimit-Remaining": "0",
            },
        )


def require_analyst_session(request: Request) -> None:
    settings: Settings = request.app.state.settings
    if not settings.analyst_auth_required:
        return
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=401, detail="Authentication required for AI Analyst.")
    session_mgr: AnalystSessionManager = request.app.state.session_manager
    if session_mgr.verify_token(token) is None:
        raise HTTPException(status_code=401, detail="Invalid or expired AI Analyst session.")


def _has_configured_access_code(settings: Settings) -> bool:
    return bool(settings.analyst_access_code.strip() or settings.judge_demo_access_code.strip())


def _access_code_required(settings: Settings) -> bool:
    if settings.public_demo_mode:
        return False
    return _has_configured_access_code(settings) or settings.is_production


@router.get("/session", summary="Inspect current AI Analyst session and authentication requirements")
def analyst_session_status(request: Request) -> Dict[str, Any]:
    settings: Settings = request.app.state.settings
    session_mgr: AnalystSessionManager = request.app.state.session_manager
    token = request.cookies.get(SESSION_COOKIE_NAME)
    claims = session_mgr.verify_token(token) if token else None
    return {
        "authenticated": claims is not None,
        "auth_required": settings.analyst_auth_required,
        "access_code_required": _access_code_required(settings),
        "public_demo_mode": settings.public_demo_mode,
        "expires_at": claims.exp if claims else None,
    }


@router.post("/session", summary="Issue an HttpOnly signed session cookie for AI Analyst access")
def create_analyst_session(
    payload: SessionRequest,
    request: Request,
    response: Response,
) -> Dict[str, Any]:
    settings: Settings = request.app.state.settings
    verify_csrf_origin(request, settings)
    enforce_rate_limit(request, response)

    if not settings.public_demo_mode:
        has_code = _has_configured_access_code(settings)
        if settings.is_production and not has_code:
            raise HTTPException(
                status_code=503,
                detail="Analyst access code is not configured for production.",
            )
        if has_code and not verify_any_access_code(
            payload.access_code,
            [settings.analyst_access_code, settings.judge_demo_access_code],
        ):
            raise HTTPException(status_code=401, detail="Invalid analyst access code.")

    session_mgr: AnalystSessionManager = request.app.state.session_manager
    token, claims = session_mgr.create_token()
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=session_mgr.ttl_seconds,
        httponly=True,
        secure=settings.resolved_cookie_secure,
        samesite=settings.session_cookie_samesite,
        path="/",
    )
    return {
        "authenticated": True,
        "auth_required": settings.analyst_auth_required,
        "access_code_required": _access_code_required(settings),
        "public_demo_mode": settings.public_demo_mode,
        "expires_at": claims.exp,
    }


@router.delete("/session", summary="Clear the current AI Analyst session cookie")
def clear_analyst_session(request: Request, response: Response) -> Dict[str, Any]:
    settings: Settings = request.app.state.settings
    verify_csrf_origin(request, settings)
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"authenticated": False}


@router.get("/suggestions", summary="List suggested questions and available read-only AI tools")
def analyst_suggestions(
    agent: AdTruthAnalystAgent = Depends(get_analyst_agent),
) -> Dict[str, Any]:
    return {
        "suggestions": SUGGESTED_QUESTIONS,
        "tools": agent.toolkit.tool_names(),
        "provider": agent.settings.llm_provider,
        "llm_configured": agent.is_llm_configured,
        "llm_available": agent.is_llm_configured,
        "model": agent.settings.llm_model if agent.is_llm_configured else None,
        "auth_required": agent.settings.analyst_auth_required,
        "access_code_required": _access_code_required(agent.settings),
        "public_demo_mode": agent.settings.public_demo_mode,
    }


@router.post("/ask", summary="Ask the AdTruth AI Analyst agent using verified backend tools")
async def analyst_ask(
    request: Request,
    response: Response,
    agent: AdTruthAnalystAgent = Depends(get_analyst_agent),
) -> Dict[str, Any]:
    settings: Settings = request.app.state.settings
    verify_csrf_origin(request, settings)
    require_analyst_session(request)
    await enforce_body_size_limit(request)
    enforce_rate_limit(request, response)

    try:
        raw_json = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON request body.") from exc

    try:
        payload = AskRequest.model_validate(raw_json)
    except Exception as exc:
        raise HTTPException(status_code=422, detail="Invalid analyst request payload.") from exc

    try:
        return agent.ask(
            question=payload.question,
            history=[t.model_dump() for t in payload.history],
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ToolExecutionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail="Required analytics artifacts are not initialized.") from exc
