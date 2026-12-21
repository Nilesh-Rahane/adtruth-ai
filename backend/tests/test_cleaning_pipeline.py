"""Automated tests for AdTruth AI data cleaning, validation, preservation, and idempotency."""

from __future__ import annotations

from pathlib import Path

from app.db.duckdb_manager import DuckDBManager
from app.pipeline.cleaning import CITY_ALIAS_MAP, CleaningPipeline
from app.pipeline.validation import DataValidator


def _write_synthetic_raw_csvs(raw_dir: Path) -> None:
    raw_dir.mkdir(parents=True, exist_ok=True)
    files = {
        "restaurants.csv": (
            "restaurant_id,name,city,cuisine,rating,avg_item_price,onboarded_at\n"
            "R1,Ben Pizza,Bengaluru,Pizza,4.2,300,2025-01-01\n"
            "R2,Mum Biryani,Mumbai,Biryani,4.5,350,2025-01-01\n"
            "R3,Kol Sweets,Kolkata,Desserts,4.1,200,2025-01-01\n"
            "R4,Del Curries,Delhi,North Indian,4.0,280,2025-01-01\n"
            "R5,Che Dosa,Chennai,South Indian,4.3,180,2025-01-01\n"
            "R6,Hyd Haleem,Hyderabad,Biryani,4.4,320,2025-01-01\n"
            "R7,Pun Misal,Pune,Street Food,4.0,150,2025-01-01\n"
            "R8,Ahm Dhokla,Ahmedabad,Street Food,4.2,170,2025-01-01\n"
            "R9,Jai Thali,Jaipur,North Indian,4.1,260,2025-01-01\n"
        ),
        "calendar.csv": (
            "date,city,rain_mm,is_festival,festival_name\n"
            "2026-05-30,Bengaluru,0.0,false,\n"
            "2026-06-01,Bengaluru,5.0,false,\n"
            "2026-08-24,Kolkata,1.0,false,\n"
        ),
        "sessions.csv": (
            "city,date,platform,app_version,sessions\n"
            "Bengaluru,2026-06-01,android,7.3.2,1000\n"
            "Kolkata,2026-08-24,android,7.4.0,500\n"
        ),
        "campaigns.csv": (
            "campaign_id,restaurant_id,start_date,end_date,cpc_bid_inr,daily_budget_inr,objective\n"
            "C1,R1,2026-06-01,2026-06-30,10.0,500,orders\n"
        ),
        "ad_impressions.csv": (
            "campaign_id,date,impressions,viewable_impressions\n"
            "C1,2026-05-30,100,60\n"
            "C1,2026-06-01,1000,700\n"
        ),
        "ad_clicks.csv": (
            "click_id,restaurant_id,customer_id,click_ts,campaign_id,cost_inr,platform\n"
            "K1,R1,U1,2026-05-30 12:00:00,C1,8.0,android\n"
            "K2,R1,U1,2026-06-01 12:00:00,C1,9.0,android\n"
            "K3,R1,U1,2026-06-01 12:00:00,C1,9.5,android\n"
        ),
        "orders.csv": (
            "order_id,restaurant_id,customer_id,city,order_ts,platform,app_version,payment_method,items_value_inr,delivery_fee_inr,discount_inr,status\n"
            # Duplicate pair differing only by city alias -> must keep canonical Bengaluru
            "O1,R1,U1,Bangalore,2026-06-01 12:15:00,android,7.3.2,UPI,500.0,25,0.0,delivered\n"
            "O1,R1,U1,Bengaluru,2026-06-01 12:15:00,android,7.3.2,UPI,500.0,25,0.0,delivered\n"
            # Duplicate pair differing only by NULL customer_id -> must recover U2
            "O2,R2,,Bombay,2026-06-01 13:00:00,ios,7.3.4,UPI,400.0,30,0.0,delivered\n"
            "O2,R2,U2,Bombay,2026-06-01 13:00:00,ios,7.3.4,UPI,400.0,30,0.0,delivered\n"
            # Exact duplicate pair
            "O3,R3,U3,Calcutta,2026-08-24 14:00:00,android,7.4.0,UPI,300.0,20,0.0,payment_failed\n"
            "O3,R3,U3,Calcutta,2026-08-24 14:00:00,android,7.4.0,UPI,300.0,20,0.0,payment_failed\n"
            # Sole row with missing customer_id -> must stay NULL and flagged
            "O4,R4,,New Delhi,2026-06-01 15:00:00,web,web,card,600.0,0,50.0,cancelled\n"
        ),
    }
    for name, content in files.items():
        (raw_dir / name).write_text(content, encoding="utf-8")


def _build_fixture_db(tmp_path: Path) -> DuckDBManager:
    raw_dir = tmp_path / "raw"
    db_path = tmp_path / "processed" / "fixture.duckdb"
    _write_synthetic_raw_csvs(raw_dir)
    manager = DuckDBManager(db_path=db_path, raw_data_dir=raw_dir)
    init_result = manager.initialize_raw_tables(overwrite=True)
    assert init_result.success
    return manager


def test_duplicate_reconciliation_and_missing_customer_recovery(tmp_path: Path) -> None:
    manager = _build_fixture_db(tmp_path)
    summary = CleaningPipeline(manager).run()

    assert summary.raw_counts["orders"] == 7
    assert summary.clean_counts["orders"] == 4
    assert summary.rejected_duplicate_orders == 3
    assert summary.recovered_customer_ids == 1
    assert summary.remaining_null_customer_ids == 1

    with manager.connect(read_only=True) as conn:
        rows = {
            r[0]: r
            for r in conn.execute(
                """
                SELECT order_id, customer_id, customer_id_status, is_missing_customer_id,
                       city, city_raw, city_was_standardized, was_deduplicated
                FROM clean.orders
                ORDER BY order_id
                """
            ).fetchall()
        }
        assert rows["O1"][4] == "Bengaluru"
        assert rows["O1"][6] is False  # kept canonical row, not alias
        assert rows["O1"][7] is True

        assert rows["O2"][1] == "U2"
        assert rows["O2"][2] == "recovered_from_duplicate"
        assert rows["O2"][3] is False
        assert rows["O2"][4] == "Mumbai"

        assert rows["O3"][4] == "Kolkata"
        assert rows["O3"][5] == "Calcutta"
        assert rows["O3"][6] is True

        assert rows["O4"][1] is None
        assert rows["O4"][2] == "missing"
        assert rows["O4"][3] is True
        assert rows["O4"][4] == "Delhi"

        # Rejected duplicates must preserve every removed row
        rej_cnt = conn.execute("SELECT COUNT(*) FROM clean.orders_rejected_duplicates").fetchone()[0]
        assert rej_cnt == 3


def test_city_mapping_covers_all_legacy_aliases(tmp_path: Path) -> None:
    assert CITY_ALIAS_MAP == {
        "Bangalore": "Bengaluru",
        "Bombay": "Mumbai",
        "Calcutta": "Kolkata",
        "New Delhi": "Delhi",
    }
    manager = _build_fixture_db(tmp_path)
    CleaningPipeline(manager).run()

    with manager.connect(read_only=True) as conn:
        clean_cities = {
            r[0] for r in conn.execute("SELECT DISTINCT city FROM clean.orders").fetchall()
        }
        assert clean_cities == {"Bengaluru", "Mumbai", "Kolkata", "Delhi"}
        mismatches = conn.execute(
            "SELECT COUNT(*) FROM clean.orders WHERE city_matches_restaurant = FALSE"
        ).fetchone()[0]
        assert mismatches == 0


def test_campaign_date_integrity_flags_pre_start_records(tmp_path: Path) -> None:
    manager = _build_fixture_db(tmp_path)
    summary = CleaningPipeline(manager).run()

    assert summary.flagged_pre_start_clicks == 1
    assert summary.flagged_pre_start_impressions == 1
    assert summary.flagged_kolkata_v740_orders == 1

    with manager.connect(read_only=True) as conn:
        k1 = conn.execute(
            """
            SELECT is_pre_campaign_start, days_before_campaign_start, is_in_campaign_window
            FROM clean.ad_clicks WHERE click_id = 'K1'
            """
        ).fetchone()
        assert k1 == (True, 2, False)

        burst_cnt = conn.execute(
            "SELECT COUNT(*) FROM clean.ad_clicks WHERE is_potential_duplicate_burst = TRUE"
        ).fetchone()[0]
        assert burst_cnt == 2

        imp_pre = conn.execute(
            """
            SELECT is_pre_campaign_start, days_before_campaign_start, non_viewable_impressions
            FROM clean.ad_impressions WHERE date = DATE '2026-05-30'
            """
        ).fetchone()
        assert imp_pre == (True, 2, 40)


def test_raw_data_preservation_and_idempotency(tmp_path: Path) -> None:
    manager = _build_fixture_db(tmp_path)
    with manager.connect(read_only=True) as conn:
        raw_orders_before = conn.execute(
            "SELECT COUNT(*), SUM(items_value_inr) FROM raw.orders"
        ).fetchone()
        raw_clicks_before = conn.execute(
            "SELECT COUNT(*), SUM(cost_inr) FROM raw.ad_clicks"
        ).fetchone()

    pipeline = CleaningPipeline(manager)
    run1 = pipeline.run()
    with manager.connect(read_only=True) as conn:
        clean_orders_1 = conn.execute(
            "SELECT COUNT(*), SUM(items_value_inr) FROM clean.orders"
        ).fetchone()
        rejected_1 = conn.execute(
            "SELECT COUNT(*) FROM clean.orders_rejected_duplicates"
        ).fetchone()[0]

    run2 = pipeline.run()
    with manager.connect(read_only=True) as conn:
        clean_orders_2 = conn.execute(
            "SELECT COUNT(*), SUM(items_value_inr) FROM clean.orders"
        ).fetchone()
        rejected_2 = conn.execute(
            "SELECT COUNT(*) FROM clean.orders_rejected_duplicates"
        ).fetchone()[0]
        raw_orders_after = conn.execute(
            "SELECT COUNT(*), SUM(items_value_inr) FROM raw.orders"
        ).fetchone()
        raw_clicks_after = conn.execute(
            "SELECT COUNT(*), SUM(cost_inr) FROM raw.ad_clicks"
        ).fetchone()

    # Raw tables strictly untouched
    assert raw_orders_before == raw_orders_after
    assert raw_clicks_before == raw_clicks_after

    # Repeated runs produce identical clean state
    assert run1.clean_counts == run2.clean_counts
    assert clean_orders_1 == clean_orders_2
    assert rejected_1 == rejected_2


def test_validator_passes_on_production_database_if_present() -> None:
    real_db = Path(__file__).resolve().parents[1] / "data" / "processed" / "adtruth.duckdb"
    raw_dir = Path(__file__).resolve().parents[1] / "data" / "raw"
    if not real_db.is_file():
        return

    manager = DuckDBManager(db_path=real_db, raw_data_dir=raw_dir)
    report = DataValidator(manager).validate()
    assert report.all_passed, f"Validation failures: {[c for c in report.checks if c.status == 'FAIL']}"
