"""CLI script to initialize DuckDB raw tables from backend/data/raw/*.csv."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.duckdb_manager import DuckDBManager


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Initialize AdTruth AI DuckDB database with raw CSV tables."
    )
    parser.add_argument(
        "--no-overwrite",
        action="store_true",
        help="Skip reloading tables that already exist.",
    )
    args = parser.parse_args()

    settings = get_settings()
    configure_logging(settings.log_level)

    manager = DuckDBManager(
        db_path=settings.resolved_duckdb_path,
        raw_data_dir=settings.resolved_raw_data_dir,
    )
    result = manager.initialize_raw_tables(overwrite=not args.no_overwrite)

    summary = {
        "db_path": result.db_path,
        "raw_schema": result.raw_schema,
        "loaded_tables": result.loaded_tables,
        "missing_files": result.missing_files,
        "errors": result.errors,
        "success": result.success,
    }
    print(json.dumps(summary, indent=2))
    return 0 if result.success else 1


if __name__ == "__main__":
    raise SystemExit(main())
