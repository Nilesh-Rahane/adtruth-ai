"""AST-validated read-only DuckDB SQL guard for AdTruth AI."""

from __future__ import annotations

import json
import re
import threading
from typing import Any, Dict, List

import sqlglot
from sqlglot import exp

from app.db.duckdb_manager import DuckDBManager

MAX_SQL_ROWS = 200
MAX_SQL_LENGTH = 4000
QUERY_TIMEOUT_SECONDS = 5.0

ALLOWED_TABLES = frozenset(
    {
        "clean.orders",
        "clean.restaurants",
        "clean.campaigns",
        "clean.ad_clicks",
        "clean.ad_impressions",
        "analytics.restaurant_week_panel",
    }
)

FORBIDDEN_KEYWORDS = (
    "insert",
    "update",
    "delete",
    "drop",
    "alter",
    "create",
    "attach",
    "detach",
    "copy",
    "truncate",
    "pragma",
    "call",
    "grant",
    "revoke",
    "vacuum",
    "export",
    "import",
    "install",
    "load",
    "merge",
    "replace",
)

_FORBIDDEN_KW_RE = re.compile(
    r"\b(" + "|".join(FORBIDDEN_KEYWORDS) + r")\b",
    re.IGNORECASE,
)

_COMMENT_RE = re.compile(r"(--|/\*|\*/)")

FORBIDDEN_FUNC_PREFIXES = (
    "read_",
    "duckdb_",
    "pg_",
    "pragma_",
    "http_",
    "sqlite_",
    "postgres_",
    "mysql_",
    "iceberg_",
    "delta_",
)

FORBIDDEN_FUNC_NAMES = frozenset(
    {
        "glob",
        "ls",
        "parquet_scan",
        "csv_scan",
        "json_scan",
        "sniff_csv",
        "from_csv",
        "from_parquet",
        "current_database",
        "current_schemas",
        "current_schema",
        "currentversion",
        "version",
        "getenv",
        "system",
        "eval",
        "exec",
        "query",
        "query_table",
        "export_database",
        "copy_database",
        "sleep",
    }
)

_DISALLOWED_AST_NAMES = (
    "Insert",
    "Update",
    "Delete",
    "Drop",
    "Alter",
    "Create",
    "Command",
    "Commit",
    "Rollback",
    "Transaction",
    "Set",
    "Use",
    "Show",
    "Describe",
    "Explain",
    "Pragma",
    "Merge",
    "Grant",
    "Revoke",
    "Copy",
    "TruncateTable",
    "Attach",
    "Detach",
)
_DISALLOWED_AST_TYPES = tuple(
    getattr(exp, name) for name in _DISALLOWED_AST_NAMES if hasattr(exp, name)
)


class SQLValidationError(ValueError):
    """Raised when a SQL query violates read-only or allowlist rules."""


def validate_and_rewrite_sql(raw_sql: str, max_rows: int = MAX_SQL_ROWS) -> str:
    """Parse, validate, and enforce LIMIT on a single read-only DuckDB SELECT query."""
    if not isinstance(raw_sql, str):
        raise SQLValidationError("SQL query must be a string.")
    sql = raw_sql.strip()
    if not sql:
        raise SQLValidationError("SQL query must not be empty.")
    if len(sql) > MAX_SQL_LENGTH:
        raise SQLValidationError(f"SQL query exceeds maximum length of {MAX_SQL_LENGTH} characters.")
    if _COMMENT_RE.search(sql):
        raise SQLValidationError("SQL comments are not permitted.")

    # Allow at most a single trailing semicolon
    if sql.endswith(";"):
        sql = sql[:-1].rstrip()
    if ";" in sql:
        raise SQLValidationError("Multiple SQL statements are not permitted.")

    try:
        parsed = sqlglot.parse(sql, read="duckdb")
    except sqlglot.errors.ParseError as exc:
        raise SQLValidationError("Invalid SQL syntax.") from exc

    if len(parsed) != 1 or parsed[0] is None:
        raise SQLValidationError("Exactly one SQL statement is required.")

    root = parsed[0]
    if not isinstance(root, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        raise SQLValidationError("Only SELECT or WITH ... SELECT queries are permitted.")

    # Reject any DML/DDL/admin nodes anywhere in AST
    for node in root.walk():
        if isinstance(node, _DISALLOWED_AST_TYPES):
            raise SQLValidationError("Write, DDL, or administrative SQL operations are not permitted.")
        if isinstance(node, exp.Into):
            raise SQLValidationError("SELECT INTO is not permitted.")

    # Reject forbidden keywords in non-string tokens
    stripped_literals = re.sub(r"'(?:''|[^'])*'", "''", sql)
    if _FORBIDDEN_KW_RE.search(stripped_literals):
        raise SQLValidationError("Query contains a forbidden SQL keyword.")

    # Collect CTE names defined inside WITH clauses
    cte_names = {
        cte.alias_or_name.lower()
        for cte in root.find_all(exp.CTE)
        if cte.alias_or_name
    }

    # Validate every table reference across the full AST (CTEs, subqueries, joins)
    for tbl in root.find_all(exp.Table):
        if tbl.catalog:
            raise SQLValidationError("Cross-catalog table references are not permitted.")
        if not isinstance(tbl.this, exp.Identifier):
            raise SQLValidationError("Table-valued expressions or file functions are not permitted.")
        table_name = tbl.name.lower()
        schema_name = tbl.db.lower() if tbl.db else ""
        if not schema_name:
            if table_name in cte_names:
                continue
            raise SQLValidationError(
                f"Unqualified or unapproved table '{tbl.name}'. Use schema-qualified approved tables."
            )
        fq_name = f"{schema_name}.{table_name}"
        if fq_name not in ALLOWED_TABLES:
            raise SQLValidationError(
                f"Table '{fq_name}' is not in the approved read-only allowlist."
            )

    # Validate every function call
    for fn in root.find_all(exp.Func):
        if isinstance(fn, exp.Anonymous):
            fn_name = str(fn.this or "").lower()
        else:
            fn_name = (fn.sql_name() if hasattr(fn, "sql_name") else str(fn.name or "")).lower()
        fn_key = str(getattr(fn, "key", "") or "").lower()
        if (
            fn_name in FORBIDDEN_FUNC_NAMES
            or fn_key in FORBIDDEN_FUNC_NAMES
            or any(fn_name.startswith(prefix) for prefix in FORBIDDEN_FUNC_PREFIXES)
        ):
            raise SQLValidationError(f"Function '{fn_name or fn_key}' is not permitted.")

    # Enforce outer LIMIT <= max_rows
    capped_limit = max(1, min(int(max_rows), MAX_SQL_ROWS))
    existing_limit = root.args.get("limit")
    if isinstance(existing_limit, exp.Limit) and isinstance(existing_limit.expression, exp.Literal):
        try:
            requested = int(existing_limit.expression.name)
            if requested < 1:
                raise SQLValidationError("LIMIT must be at least 1.")
            final_limit = min(requested, capped_limit)
        except ValueError:
            final_limit = capped_limit
    else:
        final_limit = capped_limit

    root.set("limit", exp.Limit(expression=exp.Literal.number(final_limit)))
    return root.sql(dialect="duckdb")


def execute_guarded_sql(
    db_manager: DuckDBManager,
    raw_sql: str,
    max_rows: int = MAX_SQL_ROWS,
    timeout_seconds: float = QUERY_TIMEOUT_SECONDS,
) -> Dict[str, Any]:
    """Validate and execute a single read-only SQL query against DuckDB."""
    safe_sql = validate_and_rewrite_sql(raw_sql, max_rows=max_rows)
    with db_manager.connect(read_only=True) as conn:
        timer = threading.Timer(timeout_seconds, conn.interrupt)
        timer.daemon = True
        timer.start()
        try:
            df = conn.execute(safe_sql).fetchdf()
        except Exception as exc:
            msg = str(exc)
            if "interrupt" in msg.lower():
                raise SQLValidationError("Query exceeded maximum execution time limit.") from exc
            raise SQLValidationError("Query execution failed due to invalid SQL or column reference.") from exc
        finally:
            timer.cancel()

    if len(df) > MAX_SQL_ROWS:
        df = df.head(MAX_SQL_ROWS)
    columns = [str(c) for c in df.columns]
    rows: List[Dict[str, Any]] = json.loads(df.to_json(orient="records", date_format="iso")) if not df.empty else []
    return {
        "executed_sql": safe_sql,
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
    }
