"""Tests for DuckDB initialization and schema inspection."""

from __future__ import annotations

from pathlib import Path

from app.db.duckdb_manager import DuckDBManager


def test_initialize_raw_tables_reports_missing_files(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / "restaurants.csv").write_text(
        "restaurant_id,city\nR1,Pune\nR2,Mumbai\n",
        encoding="utf-8",
    )
    db_path = tmp_path / "processed" / "adtruth.duckdb"

    manager = DuckDBManager(
        db_path=db_path,
        raw_data_dir=raw_dir,
        expected_files={"restaurants": "restaurants.csv", "orders": "orders.csv"},
    )
    result = manager.initialize_raw_tables(overwrite=True)

    assert not result.success
    assert result.loaded_tables == {"restaurants": 2}
    assert result.missing_files == ["orders.csv"]
    assert result.errors == {}

    schemas = manager.get_table_schemas()
    assert "restaurants" in schemas
    assert [col["column"] for col in schemas["restaurants"]] == ["restaurant_id", "city"]


def test_health_status_reports_uninitialized_db(tmp_path: Path) -> None:
    manager = DuckDBManager(
        db_path=tmp_path / "does_not_exist.duckdb",
        raw_data_dir=tmp_path / "raw",
        expected_files={"orders": "orders.csv"},
    )
    status = manager.get_health_status()
    assert status["status"] == "degraded"
    assert status["database"]["exists"] is False
    assert status["database"]["connected"] is False
    assert status["raw_data"]["missing_files"] == ["orders.csv"]
