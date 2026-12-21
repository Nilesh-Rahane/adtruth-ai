"""CLI runner: panel build -> 15 business questions -> staggered DiD causal inference."""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.duckdb_manager import DuckDBManager
from app.services.business_questions import BusinessQuestionsService
from app.services.causal_engine import CausalInferenceEngine
from app.services.panel_builder import RestaurantWeekPanelBuilder


def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level)

    db_manager = DuckDBManager(
        db_path=settings.resolved_duckdb_path,
        raw_data_dir=settings.resolved_raw_data_dir,
    )
    profiles_dir = settings.resolved_profiles_dir
    profiles_dir.mkdir(parents=True, exist_ok=True)

    # 1. Build balanced restaurant-week panel
    panel_summary = RestaurantWeekPanelBuilder(db_manager).build()
    (profiles_dir / "panel_summary.json").write_text(
        json.dumps(panel_summary.to_dict(), indent=2), encoding="utf-8"
    )

    # 2. Compute all 15 business questions
    questions_out = BusinessQuestionsService(db_manager).answer_all()
    (profiles_dir / "business_questions.json").write_text(
        json.dumps(questions_out, indent=2), encoding="utf-8"
    )

    # 3. Run full staggered DiD causal inference & robustness suite
    causal_out = CausalInferenceEngine(db_manager, n_boot=400, seed=42).run_full_analysis()
    (profiles_dir / "causal_results.json").write_text(
        json.dumps(causal_out, indent=2), encoding="utf-8"
    )

    print(
        json.dumps(
            {
                "panel": panel_summary.to_dict(),
                "headline_incrementality": causal_out["headline_incrementality"],
                "methodology": causal_out["methodology"],
                "pre_trends_orders": causal_out["primary_orders"]["pre_trend_test"],
                "pre_trends_gmv": causal_out["primary_gmv"]["pre_trend_test"],
                "kolkata_sensitivity_summary": {
                    k: v
                    for k, v in causal_out["kolkata_sensitivity"].items()
                    if k != "incident_summary"
                },
                "question_answers": [
                    {"id": q["id"], "answer": q["answer"]}
                    for q in questions_out["questions"]
                ],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
