"""DuckDB initialization, raw CSV loading, and health diagnostics."""

from __future__ import annotations

import logging
import re
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping

import duckdb

from app.core.config import EXPECTED_RAW_FILES

logger = logging.getLogger(__name__)

_SAFE_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _validate_identifier(name: str) -> str:
    if not _SAFE_IDENTIFIER_RE.match(name):
        raise ValueError(f"Invalid SQL identifier: {name!r}")
    return name


def _escape_sql_string(value: str) -> str:
    return value.replace("'", "''")


@dataclass
class RawInitResult:
    """Summary of raw CSV ingestion into DuckDB."""

    db_path: str
    raw_schema: str
    loaded_tables: Dict[str, int] = field(default_factory=dict)
    missing_files: List[str] = field(default_factory=list)
    errors: Dict[str, str] = field(default_factory=dict)

    @property
    def success(self) -> bool:
        return not self.errors and not self.missing_files


class DuckDBManager:
    """Manages DuckDB file lifecycle, raw schema loading, and health checks."""

    def __init__(
        self,
        db_path: Path,
        raw_data_dir: Path,
        expected_files: Mapping[str, str] | None = None,
        raw_schema: str = "raw",
    ) -> None:
        self.db_path = Path(db_path)
        self.raw_data_dir = Path(raw_data_dir)
        self.expected_files = dict(expected_files or EXPECTED_RAW_FILES)
        self.raw_schema = _validate_identifier(raw_schema)

    def ensure_parent_dirs(self) -> None:
        """Ensure database directory exists."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connect(self, read_only: bool = False) -> Iterator[duckdb.DuckDBPyConnection]:
        """Yield a DuckDB connection and close it cleanly."""
        if not read_only:
            self.ensure_parent_dirs()
        conn = duckdb.connect(str(self.db_path), read_only=read_only)
        try:
            yield conn
        finally:
            conn.close()

    def inspect_raw_files(self) -> Dict[str, Any]:
        """Inspect presence and size of all expected raw CSV files."""
        files_info: List[Dict[str, Any]] = []
        missing_files: List[str] = []

        for table_name, filename in self.expected_files.items():
            file_path = self.raw_data_dir / filename
            exists = file_path.is_file()
            size_bytes = file_path.stat().st_size if exists else None
            if not exists:
                missing_files.append(filename)
            files_info.append(
                {
                    "table": table_name,
                    "filename": filename,
                    "exists": exists,
                    "size_bytes": size_bytes,
                }
            )

        return {
            "directory": str(self.raw_data_dir),
            "expected_count": len(self.expected_files),
            "present_count": len(self.expected_files) - len(missing_files),
            "missing_files": missing_files,
            "files": files_info,
        }

    def initialize_raw_tables(self, overwrite: bool = True) -> RawInitResult:
        """Load available raw CSV files into the configured DuckDB raw schema.

        Uses DuckDB's `read_csv_auto(..., sample_size=-1)` so column types are
        inferred across the full file without modifying source CSVs.
        """
        result = RawInitResult(db_path=str(self.db_path), raw_schema=self.raw_schema)
        logger.info("Initializing DuckDB raw schema '%s' at %s", self.raw_schema, self.db_path)

        with self.connect(read_only=False) as conn:
            conn.execute(f"CREATE SCHEMA IF NOT EXISTS {self.raw_schema}")
            conn.execute("CREATE SCHEMA IF NOT EXISTS clean")
            conn.execute("CREATE SCHEMA IF NOT EXISTS analytics")

            for table_name, filename in self.expected_files.items():
                safe_table = _validate_identifier(table_name)
                csv_path = self.raw_data_dir / filename
                if not csv_path.is_file():
                    logger.warning("Missing raw CSV file: %s", csv_path)
                    result.missing_files.append(filename)
                    continue

                escaped_path = _escape_sql_string(csv_path.resolve().as_posix())
                fq_table = f"{self.raw_schema}.{safe_table}"
                try:
                    if overwrite:
                        conn.execute(
                            f"""
                            CREATE OR REPLACE TABLE {fq_table} AS
                            SELECT * FROM read_csv_auto(
                                '{escaped_path}',
                                header = true,
                                sample_size = -1
                            )
                            """
                        )
                    else:
                        conn.execute(
                            f"""
                            CREATE TABLE IF NOT EXISTS {fq_table} AS
                            SELECT * FROM read_csv_auto(
                                '{escaped_path}',
                                header = true,
                                sample_size = -1
                            )
                            """
                        )
                    row_count = int(conn.execute(f"SELECT COUNT(*) FROM {fq_table}").fetchone()[0])
                    result.loaded_tables[table_name] = row_count
                    logger.info("Loaded %s (%d rows)", fq_table, row_count)
                except Exception as exc:
                    logger.exception("Failed to load %s from %s", fq_table, csv_path)
                    result.errors[table_name] = str(exc)

        return result

    def get_table_schemas(self, schema: str | None = None) -> Dict[str, List[Dict[str, str]]]:
        """Return actual column names and types for tables present in DuckDB."""
        target_schema = _validate_identifier(schema or self.raw_schema)
        if not self.db_path.is_file():
            return {}

        schemas: Dict[str, List[Dict[str, str]]] = {}
        with self.connect(read_only=True) as conn:
            tables = conn.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = ?
                ORDER BY table_name
                """,
                [target_schema],
            ).fetchall()
            for (table_name,) in tables:
                cols = conn.execute(
                    """
                    SELECT column_name, data_type
                    FROM information_schema.columns
                    WHERE table_schema = ? AND table_name = ?
                    ORDER BY ordinal_position
                    """,
                    [target_schema, table_name],
                ).fetchall()
                schemas[table_name] = [
                    {"column": col_name, "type": data_type} for col_name, data_type in cols
                ]
        return schemas

    def get_health_status(self, require_raw_files: bool = True) -> Dict[str, Any]:
        """Check DuckDB reachability, loaded raw tables, and raw CSV presence."""
        raw_status = self.inspect_raw_files()
        db_exists = self.db_path.is_file()
        db_info: Dict[str, Any] = {
            "connected": False,
            "exists": db_exists,
            "path": str(self.db_path),
            "raw_schema": self.raw_schema,
            "tables": {},
            "error": None,
        }

        if db_exists:
            try:
                with self.connect(read_only=True) as conn:
                    conn.execute("SELECT 1").fetchone()
                    db_info["connected"] = True
                    tables = conn.execute(
                        """
                        SELECT table_name
                        FROM information_schema.tables
                        WHERE table_schema = ?
                        ORDER BY table_name
                        """,
                        [self.raw_schema],
                    ).fetchall()
                    for (table_name,) in tables:
                        safe_table = _validate_identifier(table_name)
                        row_count = int(
                            conn.execute(
                                f"SELECT COUNT(*) FROM {self.raw_schema}.{safe_table}"
                            ).fetchone()[0]
                        )
                        db_info["tables"][table_name] = row_count
            except Exception as exc:
                logger.exception("DuckDB health check failed")
                db_info["error"] = str(exc)

        raw_ok = len(raw_status["missing_files"]) == 0
        db_ok = db_info["connected"] and set(self.expected_files.keys()).issubset(
            db_info["tables"].keys()
        )
        overall_ok = db_ok and (raw_ok if require_raw_files else True)

        return {
            "status": "ok" if overall_ok else "degraded",
            "database": db_info,
            "raw_data": raw_status,
        }
