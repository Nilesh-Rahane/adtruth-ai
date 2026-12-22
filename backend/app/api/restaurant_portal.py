"""Protected Restaurant Portal authentication and analytics routes."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.api.analyst import enforce_rate_limit
from app.core.config import Settings
from app.core.security import (
    RESTAURANT_SESSION_COOKIE_NAME,
    RestaurantSessionManager,
    RestaurantSessionPayload,
    verify_access_code,
    verify_csrf_origin,
)
from app.services.restaurant_portal_service import RestaurantPortalService

router = APIRouter(prefix="/restaurant", tags=["restaurant-portal"])

DEMO_RESTAURANT_ID = "RAHM001"


class EmptyDemoSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RestaurantSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    restaurant_id: str = Field(..., min_length=1, max_length=32)
    access_code: str = Field(default="", max_length=256)

    @field_validator("restaurant_id")
    @classmethod
    def validate_rid(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("restaurant_id must not be empty.")
        return cleaned


def get_restaurant_portal_service(request: Request) -> RestaurantPortalService:
    settings: Settings = request.app.state.settings
    db_manager = request.app.state.db_manager
    return RestaurantPortalService(settings=settings, db_manager=db_manager)


def require_restaurant_session(request: Request) -> RestaurantSessionPayload:
    token = request.cookies.get(RESTAURANT_SESSION_COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=401, detail="Authentication required for Restaurant Portal.")
    session_mgr: RestaurantSessionManager = request.app.state.restaurant_session_manager
    claims = session_mgr.verify_token(token)
    if claims is None:
        raise HTTPException(status_code=401, detail="Invalid or expired Restaurant Portal session.")
    return claims


@router.post("/session", summary="Issue a restaurant-scoped signed HttpOnly session cookie")
def create_restaurant_session(
    payload: RestaurantSessionRequest,
    request: Request,
    response: Response,
    service: RestaurantPortalService = Depends(get_restaurant_portal_service),
) -> Dict[str, Any]:
    settings: Settings = request.app.state.settings
    verify_csrf_origin(request, settings)
    enforce_rate_limit(request, response)

    expected_code = settings.restaurant_portal_access_code.strip()
    if settings.is_production and not expected_code:
        raise HTTPException(
            status_code=503,
            detail="Restaurant portal access code is not configured for production.",
        )
    if expected_code and not verify_access_code(payload.access_code, expected_code):
        raise HTTPException(status_code=401, detail="Invalid restaurant portal access code.")

    identity = service.get_restaurant_identity(payload.restaurant_id)
    if identity is None:
        raise HTTPException(status_code=404, detail="Restaurant not found.")

    session_mgr: RestaurantSessionManager = request.app.state.restaurant_session_manager
    token, claims = session_mgr.create_token(identity["restaurant_id"])
    response.set_cookie(
        key=RESTAURANT_SESSION_COOKIE_NAME,
        value=token,
        max_age=session_mgr.ttl_seconds,
        httponly=True,
        secure=settings.resolved_cookie_secure,
        samesite=settings.session_cookie_samesite,
        path="/",
    )
    return {
        "authenticated": True,
        "restaurant": identity,
        "expires_at": claims.exp,
    }


@router.post("/demo-session", summary="Issue a read-only judge demo session cookie for RAHM001")
def create_restaurant_demo_session(
    request: Request,
    response: Response,
    payload: Optional[EmptyDemoSessionRequest] = Body(default=None),
    service: RestaurantPortalService = Depends(get_restaurant_portal_service),
) -> Dict[str, Any]:
    _ = payload
    settings: Settings = request.app.state.settings
    verify_csrf_origin(request, settings)
    enforce_rate_limit(request, response)

    identity = service.get_restaurant_identity(DEMO_RESTAURANT_ID)
    if identity is None:
        raise HTTPException(status_code=404, detail="Demo restaurant not available.")

    session_mgr: RestaurantSessionManager = request.app.state.restaurant_session_manager
    token, claims = session_mgr.create_token(DEMO_RESTAURANT_ID)
    response.set_cookie(
        key=RESTAURANT_SESSION_COOKIE_NAME,
        value=token,
        max_age=session_mgr.ttl_seconds,
        httponly=True,
        secure=settings.resolved_cookie_secure,
        samesite=settings.session_cookie_samesite,
        path="/",
    )
    return {
        "authenticated": True,
        "restaurant": identity,
        "expires_at": claims.exp,
    }


@router.get("/portal", summary="Fetch analytics strictly for the authenticated restaurant session")
def get_restaurant_portal(
    restaurant_id: Optional[str] = Query(default=None),
    claims: RestaurantSessionPayload = Depends(require_restaurant_session),
    service: RestaurantPortalService = Depends(get_restaurant_portal_service),
) -> Dict[str, Any]:
    if restaurant_id is not None and restaurant_id.strip() != claims.restaurant_id:
        raise HTTPException(
            status_code=403,
            detail="Access denied: requested restaurant_id does not match your active session.",
        )
    try:
        return service.get_restaurant_portal(claims.restaurant_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Restaurant not found.") from exc


@router.post("/logout", summary="Clear the restaurant portal session cookie")
def logout_restaurant_session(request: Request, response: Response) -> Dict[str, Any]:
    settings: Settings = request.app.state.settings
    verify_csrf_origin(request, settings)
    response.delete_cookie(
        key=RESTAURANT_SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        secure=settings.resolved_cookie_secure,
        samesite=settings.session_cookie_samesite,
    )
    return {"authenticated": False}
