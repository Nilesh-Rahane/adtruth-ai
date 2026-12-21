"""Health-check API endpoint."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict

from fastapi import APIRouter, Depends, Request

from app.core.config import Settings, get_settings
from app.db.duckdb_manager import DuckDBManager

router = APIRouter(tags=["health"])


def get_db_manager(request: Request) -> DuckDBManager:
    """Resolve the DuckDBManager stored on application state."""
    return request.app.state.db_manager


@router.get("/health", summary="Service, database, and raw data health check")
def health_check(
    request: Request,
    db_manager: DuckDBManager = Depends(get_db_manager),
) -> Dict[str, Any]:
    """Return real-time backend health, DuckDB table counts, and raw CSV status."""
    settings: Settings = request.app.state.settings
    status_payload = db_manager.get_health_status(require_raw_files=not settings.is_production)
    db_data = dict(status_payload["database"])
    raw_data = dict(status_payload["raw_data"])
    if settings.is_production:
        db_data["path"] = "[redacted]"
        raw_data["directory"] = "[redacted]"
    return {
        "status": status_payload["status"],
        "service": settings.app_name,
        "version": settings.app_version,
        "environment": settings.environment,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "database": db_data,
        "raw_data": raw_data,
    }
