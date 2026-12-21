"""Tests for the FastAPI health-check endpoint."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.duckdb_manager import DuckDBManager
from app.main import create_app


def _write_minimal_raw_csvs(raw_dir: Path) -> None:
    raw_dir.mkdir(parents=True, exist_ok=True)
    files = {
        "orders.csv": "order_id,restaurant_id,city\nO1,R1,Bengaluru\n",
        "ad_clicks.csv": "click_id,campaign_id,restaurant_id,cost_inr\nK1,C1,R1,5.0\n",
        "ad_impressions.csv": "campaign_id,date,impressions,viewable_impressions\nC1,2026-06-01,100,60\n",
        "campaigns.csv": "campaign_id,restaurant_id,start_date,end_date\nC1,R1,2026-06-01,2026-06-30\n",
        "restaurants.csv": "restaurant_id,city,cuisine\nR1,Bengaluru,Pizza\n",
        "sessions.csv": "city,date,platform,app_version,sessions\nBengaluru,2026-06-01,android,7.3.2,50\n",
        "calendar.csv": "date,city,rain_mm,is_festival,festival_name\n2026-06-01,Bengaluru,0.0,false,\n",
    }
    for name, content in files.items():
        (raw_dir / name).write_text(content, encoding="utf-8")


def test_health_ok_when_db_initialized_and_all_files_present(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    db_path = tmp_path / "processed" / "test.duckdb"
    _write_minimal_raw_csvs(raw_dir)

    manager = DuckDBManager(db_path=db_path, raw_data_dir=raw_dir)
    init_result = manager.initialize_raw_tables(overwrite=True)
    assert init_result.success

    settings = Settings(
        raw_data_dir=raw_dir,
        duckdb_path=db_path,
        processed_data_dir=tmp_path / "processed",
        profiles_dir=tmp_path / "profiles",
        auto_init_db=False,
    )
    app = create_app(settings)

    with TestClient(app) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["database"]["connected"] is True
    assert payload["database"]["tables"]["orders"] == 1
    assert payload["raw_data"]["missing_files"] == []
    assert payload["raw_data"]["present_count"] == 7


def test_health_degraded_when_files_missing(tmp_path: Path) -> None:
    raw_dir = tmp_path / "empty_raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    db_path = tmp_path / "processed" / "missing.duckdb"

    settings = Settings(
        raw_data_dir=raw_dir,
        duckdb_path=db_path,
        processed_data_dir=tmp_path / "processed",
        profiles_dir=tmp_path / "profiles",
        auto_init_db=False,
    )
    app = create_app(settings)

    with TestClient(app) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "degraded"
    assert payload["database"]["connected"] is False
    assert payload["raw_data"]["present_count"] == 0
    assert len(payload["raw_data"]["missing_files"]) == 7


def test_root_endpoint_returns_metadata(tmp_path: Path) -> None:
    settings = Settings(
        raw_data_dir=tmp_path / "raw",
        duckdb_path=tmp_path / "processed" / "test.duckdb",
        auto_init_db=False,
    )
    app = create_app(settings)

    with TestClient(app) as client:
        response = client.get("/")

    assert response.status_code == 200
    payload = response.json()
    assert payload["health"] == "/api/v1/health"
    assert payload["docs"] == "/docs"
