"""Validated read-only analytics tools exposed to the AdTruth AI Analyst agent.

No arbitrary SQL execution tool is provided — every tool validates inputs
with Pydantic and delegates strictly to existing read-only analytics services
and the centralized YAML semantic layer.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.pipeline.cleaning import CITY_ALIAS_MAP
from app.pipeline.validation import CANONICAL_CITIES
from app.semantic.loader import load_semantic_layer
from app.services.analytics_service import AnalyticsService
from app.services.sql_guard import SQLValidationError, execute_guarded_sql

logger = logging.getLogger(__name__)


def _normalize_city(value: Optional[str]) -> Optional[str]:
    if value is None or str(value).strip() == "":
        return None
    cleaned = str(value).strip()
    if cleaned in CITY_ALIAS_MAP:
        cleaned = CITY_ALIAS_MAP[cleaned]
    canonical_lookup = {c.lower(): c for c in CANONICAL_CITIES}
    if cleaned.lower() not in canonical_lookup:
        valid = ", ".join(sorted(CANONICAL_CITIES))
        raise ValueError(f"Unsupported city '{value}'. Valid cities: {valid}")
    return canonical_lookup[cleaned.lower()]


class EmptyArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CityMetricsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    city: Optional[str] = Field(
        default=None,
        description="Canonical city name (optional). Omit for all 9 cities.",
    )

    @field_validator("city")
    @classmethod
    def validate_city(cls, v: Optional[str]) -> Optional[str]:
        return _normalize_city(v)


class CampaignMetricsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    city: Optional[str] = Field(default=None, description="Optional city filter.")
    objective: Optional[str] = Field(
        default=None,
        description="Optional campaign objective filter: 'orders' or 'visibility'.",
    )
    limit: int = Field(default=20, ge=1, le=100)

    @field_validator("city")
    @classmethod
    def validate_city(cls, v: Optional[str]) -> Optional[str]:
        return _normalize_city(v)

    @field_validator("objective")
    @classmethod
    def validate_objective(cls, v: Optional[str]) -> Optional[str]:
        if v is None or str(v).strip() == "":
            return None
        cleaned = str(v).strip().lower()
        if cleaned not in {"orders", "visibility"}:
            raise ValueError("objective must be 'orders' or 'visibility'")
        return cleaned


class MetricDefinitionArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    metric_name: str = Field(..., min_length=1, max_length=64)

    @field_validator("metric_name")
    @classmethod
    def validate_metric_name(cls, v: str) -> str:
        return v.strip().lower()


class ExecuteReadOnlySqlArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sql: str = Field(
        ...,
        min_length=1,
        max_length=4000,
        description="Single read-only DuckDB SELECT or WITH ... SELECT query using approved clean.* or analytics.* tables.",
    )
    chart_title: Optional[str] = Field(default=None, max_length=120)
    chart_x: Optional[str] = Field(default=None, max_length=64)
    chart_y: Optional[str] = Field(default=None, max_length=64)


class ToolExecutionError(Exception):
    """Raised when tool lookup or argument validation fails."""


class AnalystToolkit:
    """Registry of validated read-only analytics tools for tool-calling LLMs."""

    def __init__(self, analytics_service: AnalyticsService) -> None:
        self.analytics = analytics_service
        self._schemas: Dict[str, type[BaseModel]] = {
            "get_overview": EmptyArgs,
            "get_business_questions": EmptyArgs,
            "get_city_metrics": CityMetricsArgs,
            "get_campaign_metrics": CampaignMetricsArgs,
            "get_incrementality": EmptyArgs,
            "get_anomalies": EmptyArgs,
            "get_metric_definition": MetricDefinitionArgs,
            "execute_read_only_sql": ExecuteReadOnlySqlArgs,
        }
        self._handlers: Dict[str, Callable[[BaseModel], Dict[str, Any]]] = {
            "get_overview": self._get_overview,
            "get_business_questions": self._get_business_questions,
            "get_city_metrics": self._get_city_metrics,
            "get_campaign_metrics": self._get_campaign_metrics,
            "get_incrementality": self._get_incrementality,
            "get_anomalies": self._get_anomalies,
            "get_metric_definition": self._get_metric_definition,
            "execute_read_only_sql": self._execute_read_only_sql,
        }

    def tool_names(self) -> List[str]:
        return list(self._handlers.keys())

    def openai_tool_specs(self) -> List[Dict[str, Any]]:
        """Return OpenAI-compatible JSON function-calling specifications."""
        descriptions = {
            "get_overview": "Fetch executive KPIs, semantic metrics, causal headline summary, and 26-week trend.",
            "get_business_questions": "Fetch all 15 verified business question answers with SQL logic and caveats.",
            "get_city_metrics": "Fetch city-level GMV, CTR, failure rates, and within-city DiD estimates.",
            "get_campaign_metrics": "Fetch top campaigns and summary metrics filtered by optional city and objective.",
            "get_incrementality": "Fetch Callaway & Sant'Anna DiD estimates, CIs, event study, pre-trends, wave/city results, and robustness checks.",
            "get_anomalies": "Fetch data audit anomalies, validation gate summary, and Kolkata week 21 UPI outage sensitivity.",
            "get_metric_definition": "Fetch the official YAML semantic definition, formula, filters, and limitations for a named metric.",
            "execute_read_only_sql": "Execute a single validated read-only DuckDB SELECT (or WITH...SELECT) query against approved clean.* and analytics.* tables (max 200 rows) for ad-hoc analytical slicing, joins, or groupings.",
        }
        specs: List[Dict[str, Any]] = []
        for name, model in self._schemas.items():
            specs.append(
                {
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": descriptions[name],
                        "parameters": model.model_json_schema(),
                    },
                }
            )
        return specs

    def execute(self, tool_name: str, arguments: Dict[str, Any] | None = None) -> Dict[str, Any]:
        """Validate tool name and arguments strictly, then execute read-only handler."""
        if tool_name not in self._handlers:
            raise ToolExecutionError(
                f"Unknown or disallowed tool '{tool_name}'. Allowed tools: {self.tool_names()}"
            )
        raw_args = arguments or {}
        if not isinstance(raw_args, dict):
            raise ToolExecutionError(f"Tool arguments for '{tool_name}' must be a JSON object.")

        schema = self._schemas[tool_name]
        try:
            validated = schema.model_validate(raw_args)
        except ValidationError as exc:
            raise ToolExecutionError(
                f"Invalid arguments for '{tool_name}': {exc.errors()}"
            ) from exc

        logger.info("Executing AI tool '%s' with args=%s", tool_name, validated.model_dump())
        return self._handlers[tool_name](validated)

    def _get_overview(self, _: BaseModel) -> Dict[str, Any]:
        data = self.analytics.get_overview()
        return {
            "period": data["period"],
            "summary": data["summary"],
            "semantic_metrics": data["semantic_metrics"],
            "causal_incrementality": data["causal_incrementality"],
            "caveats": data["caveats"],
        }

    def _get_business_questions(self, _: BaseModel) -> Dict[str, Any]:
        data = self.analytics.get_questions()
        return {
            "period": data["period"],
            "questions": [
                {
                    "id": q["id"],
                    "question": q["question"],
                    "answer": q["answer"],
                    "metric_key": q["metric_key"],
                    "caveat": q["caveat"],
                }
                for q in data["questions"]
            ],
        }

    def _get_city_metrics(self, args: BaseModel) -> Dict[str, Any]:
        assert isinstance(args, CityMetricsArgs)
        data = self.analytics.get_cities()
        cities = data["cities"]
        if args.city:
            cities = [c for c in cities if c["city"] == args.city]
        return {
            "filter_city": args.city,
            "cities": cities,
            "definitions": data["definitions"],
            "caveats": data["caveats"],
        }

    def _get_campaign_metrics(self, args: BaseModel) -> Dict[str, Any]:
        assert isinstance(args, CampaignMetricsArgs)
        data = self.analytics.get_campaigns(
            limit=args.limit,
            city=args.city,
            objective=args.objective,
        )
        return {
            "summary": data["summary"],
            "filters": data["filters"],
            "campaigns": data["campaigns"],
            "definitions": data["definitions"],
            "caveats": data["caveats"],
        }

    def _get_incrementality(self, _: BaseModel) -> Dict[str, Any]:
        data = self.analytics.get_incrementality()
        missing_ci_msg = "Confidence interval not available in the returned analysis."
        return {
            "methodology": data["methodology"],
            "headline_incrementality": data["headline_incrementality"],
            "selection_diagnostics": data["selection_diagnostics"],
            "pre_trend_orders": data["primary_orders"]["pre_trend_test"],
            "pre_trend_gmv": data["primary_gmv"]["pre_trend_test"],
            "wave_heterogeneity": data["wave_heterogeneity"],
            "city_heterogeneity": data["city_heterogeneity"],
            "kolkata_sensitivity": data["kolkata_sensitivity"],
            "robustness_highlights": {
                "post_start_itt_iroas_point": data["robustness_checks"]["cs_did_post_start_itt_inc_roas_point"],
                "full_active_weeks_iroas_point": data["robustness_checks"]["cs_did_full_active_weeks_inc_roas_point"],
                "ipw_iroas": data["robustness_checks"]["cs_did_ipw_inc_roas"],
                "ipw_pretrend_pass": data["robustness_checks"]["cs_did_ipw_orders_pretrend"]["parallel_trends_pass"],
                "ipw_pretrend_p": data["robustness_checks"]["cs_did_ipw_orders_pretrend"]["p_value"],
                "psm_iroas_point": data["robustness_checks"]["cs_did_psm_matched_inc_roas_point"],
                "psm_pretrend_pass": data["robustness_checks"]["cs_did_psm_matched_orders_pretrend"]["parallel_trends_pass"],
                "orders_objective_iroas_point": data["robustness_checks"]["objective_orders_only"]["inc_roas_point"],
                "visibility_objective_iroas_point": data["robustness_checks"]["objective_visibility_only"]["inc_roas_point"],
                "approx_pct_order_lift": data["robustness_checks"]["cs_did_approx_pct_order_lift"],
            },
            "ci_availability": {
                "missing_ci_statement": missing_ci_msg,
                "point_estimate_only_fields": [
                    "headline_incrementality.observational_click_attributed_roas_24h",
                    "headline_incrementality.cost_per_incremental_order_inr",
                    "kolkata_sensitivity.*.inc_roas_point",
                    "wave_heterogeneity.*.incremental_roas_point",
                    "city_heterogeneity[*].incremental_roas",
                    "robustness_highlights.post_start_itt_iroas_point",
                    "robustness_highlights.full_active_weeks_iroas_point",
                    "robustness_highlights.psm_iroas_point",
                    "robustness_highlights.orders_objective_iroas_point",
                    "robustness_highlights.visibility_objective_iroas_point",
                    "robustness_highlights.approx_pct_order_lift",
                ],
                "note": "Only objects containing ci_95_low and ci_95_high have confidence intervals.",
            },
            "definitions": data["definitions"],
            "caveats": data["caveats"],
        }

    def _get_anomalies(self, _: BaseModel) -> Dict[str, Any]:
        return self.analytics.get_anomalies()

    def _get_metric_definition(self, args: BaseModel) -> Dict[str, Any]:
        assert isinstance(args, MetricDefinitionArgs)
        layer = load_semantic_layer()
        metrics = layer["metrics"]
        aliases = {
            "roas": "click_attributed_roas",
            "attributed_roas": "click_attributed_roas",
            "iroas": "incremental_roas",
            "aov": "average_order_value",
            "conversion_rate": "click_conversion_rate",
            "spend": "ad_spend",
        }
        key = aliases.get(args.metric_name, args.metric_name)
        if key not in metrics:
            raise ToolExecutionError(
                f"Unknown metric '{args.metric_name}'. Available metrics: {sorted(metrics.keys())}"
            )
        spec = metrics[key]
        return {
            "metric_name": key,
            "display_name": spec["display_name"],
            "unit": spec["unit"],
            "metric_type": spec["metric_type"],
            "requires_causal_model": spec["requires_causal_model"],
            "business_definition": spec["business_definition"].strip(),
            "numerator": spec["numerator"],
            "denominator": spec["denominator"],
            "required_filters": spec["required_filters"],
            "attribution_window": spec["attribution_window"],
            "cancelled_and_failed_treatment": spec["cancelled_and_failed_treatment"].strip(),
            "known_limitations": spec["known_limitations"],
            "sql": spec.get("sql"),
        }

    def _execute_read_only_sql(self, args: BaseModel) -> Dict[str, Any]:
        assert isinstance(args, ExecuteReadOnlySqlArgs)
        try:
            res = execute_guarded_sql(self.analytics.db_manager, args.sql)
        except SQLValidationError as exc:
            raise ToolExecutionError(str(exc)) from exc
        if args.chart_title and args.chart_x and args.chart_y:
            res["chart_hint"] = {
                "title": args.chart_title,
                "xKey": args.chart_x,
                "yKey": args.chart_y,
            }
        return res
