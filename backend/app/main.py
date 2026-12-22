"""FastAPI application entrypoint for AdTruth AI."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.analytics import router as analytics_router
from app.api.analyst import router as analyst_router
from app.api.ask_compat import router as ask_compat_router
from app.api.health import router as health_router
from app.api.restaurant_portal import router as restaurant_portal_router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.core.security import AnalystSessionManager, InMemoryRateLimiter, RestaurantSessionManager
from app.db.duckdb_manager import DuckDBManager

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    app_settings = settings or get_settings()
    configure_logging(app_settings.log_level)

    db_manager = DuckDBManager(
        db_path=app_settings.resolved_duckdb_path,
        raw_data_dir=app_settings.resolved_raw_data_dir,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "Starting %s v%s (%s)",
            app_settings.app_name,
            app_settings.app_version,
            app_settings.environment,
        )
        app.state.settings = app_settings
        app.state.db_manager = db_manager

        if app_settings.auto_init_db and not db_manager.db_path.is_file():
            result = db_manager.initialize_raw_tables(overwrite=True)
            if not result.success:
                logger.warning(
                    "DuckDB auto-init completed with issues. missing=%s errors=%s",
                    result.missing_files,
                    result.errors,
                )
        yield
        logger.info("Shutting down %s", app_settings.app_name)

    app = FastAPI(
        title=app_settings.app_name,
        version=app_settings.app_version,
        description=(
            "Restaurant advertising incrementality intelligence platform "
            "(backend foundation)."
        ),
        lifespan=lifespan,
    )
    app.state.settings = app_settings
    app.state.db_manager = db_manager
    app.state.session_manager = AnalystSessionManager(
        secret=app_settings.session_secret,
        ttl_seconds=app_settings.session_ttl_seconds,
    )
    app.state.restaurant_session_manager = RestaurantSessionManager(
        secret=app_settings.restaurant_session_secret or app_settings.session_secret,
        ttl_seconds=app_settings.restaurant_session_ttl_seconds,
    )
    app.state.rate_limiter = InMemoryRateLimiter(
        max_requests=app_settings.analyst_rate_limit_requests,
        window_seconds=app_settings.analyst_rate_limit_window_seconds,
    )

    @app.middleware("http")
    async def security_headers_middleware(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")

        path = request.url.path
        if path.startswith("/docs") or path.startswith("/redoc") or path == "/openapi.json":
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
                "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; img-src 'self' data: https://fastapi.tiangolo.com; "
                "frame-ancestors 'none'; base-uri 'self'",
            )
        else:
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            )

        if app_settings.enable_hsts:
            peer_ip = request.client.host if request.client and request.client.host else ""
            trusted = {ip.strip() for ip in app_settings.trusted_proxy_ips if ip.strip()}
            is_https = request.url.scheme == "https" or (
                peer_ip in trusted and request.headers.get("x-forwarded-proto", "").lower() == "https"
            )
            if is_https:
                response.headers.setdefault(
                    "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
                )
        return response

    app.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "X-Requested-With"],
    )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.status_code, "message": exc.detail}},
            headers=exc.headers,
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": 500,
                    "message": "Internal server error",
                }
            },
        )

    @app.get("/", tags=["root"], summary="API metadata")
    def root() -> dict[str, str]:
        return {
            "service": app_settings.app_name,
            "version": app_settings.app_version,
            "health": f"{app_settings.api_v1_prefix}/health",
            "docs": "/docs",
        }

    app.include_router(health_router, prefix=app_settings.api_v1_prefix)
    app.include_router(analytics_router, prefix=app_settings.api_v1_prefix)
    app.include_router(analyst_router, prefix=app_settings.api_v1_prefix)
    app.include_router(restaurant_portal_router, prefix=app_settings.api_v1_prefix)
    app.include_router(ask_compat_router, prefix="/api")
    return app


app = create_app()
