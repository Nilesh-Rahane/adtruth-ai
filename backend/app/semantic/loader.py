"""Loader and DuckDB evaluator for the centralized YAML semantic metric layer."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import yaml

from app.db.duckdb_manager import DuckDBManager

DEFAULT_METRICS_YAML = Path(__file__).resolve().parent / "metrics.yaml"

REQUIRED_METRIC_FIELDS = (
    "display_name",
    "unit",
    "metric_type",
    "requires_causal_model",
    "business_definition",
    "numerator",
    "denominator",
    "required_filters",
    "attribution_window",
    "cancelled_and_failed_treatment",
    "known_limitations",
)


def load_semantic_layer(path: Path | None = None) -> Dict[str, Any]:
    """Parse and validate structural completeness of metrics.yaml."""
    yaml_path = Path(path or DEFAULT_METRICS_YAML)
    if not yaml_path.is_file():
        raise FileNotFoundError(f"Semantic metrics file not found: {yaml_path}")

    data = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "metrics" not in data:
        raise ValueError("Invalid metrics.yaml: missing top-level 'metrics' mapping")

    metrics = data["metrics"]
    if not isinstance(metrics, dict) or not metrics:
        raise ValueError("Invalid metrics.yaml: 'metrics' must be a non-empty mapping")

    for name, spec in metrics.items():
        missing = [field for field in REQUIRED_METRIC_FIELDS if field not in spec]
        if missing:
            raise ValueError(f"Metric '{name}' is missing required fields: {missing}")

    return data


def evaluate_metric(
    db_manager: DuckDBManager, metric_name: str, yaml_path: Path | None = None
) -> Dict[str, Any]:
    """Execute a non-causal metric's SQL definition directly against DuckDB `clean` tables."""
    layer = load_semantic_layer(yaml_path)
    metrics = layer["metrics"]
    if metric_name not in metrics:
        raise KeyError(f"Unknown metric '{metric_name}'")

    spec = metrics[metric_name]
    if spec.get("requires_causal_model"):
        return {
            "metric": metric_name,
            "display_name": spec["display_name"],
            "unit": spec["unit"],
            "value": None,
            "status": spec.get("status", "deferred_to_causal_inference_stage"),
        }

    sql = spec.get("sql")
    if not sql:
        raise ValueError(f"Metric '{metric_name}' has no executable SQL definition")

    with db_manager.connect(read_only=True) as conn:
        row = conn.execute(sql).fetchone()
    value = float(row[0]) if row and row[0] is not None else None
    return {
        "metric": metric_name,
        "display_name": spec["display_name"],
        "unit": spec["unit"],
        "value": value,
        "status": "computed",
    }


def evaluate_all_metrics(
    db_manager: DuckDBManager, yaml_path: Path | None = None
) -> List[Dict[str, Any]]:
    """Evaluate every metric declared in metrics.yaml against DuckDB."""
    layer = load_semantic_layer(yaml_path)
    return [
        evaluate_metric(db_manager, name, yaml_path=yaml_path)
        for name in layer["metrics"].keys()
    ]
