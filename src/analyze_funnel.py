"""Python analysis & mart exporter for NBFC Loan Funnel Intelligence (Phase 4 MVP).

Executes sql/06_marts.sql against DuckDB, identifies the biggest funnel bottleneck
(both relative conversion drop and absolute mature applications lost), exports
Parquet + CSV marts to data/processed/, and writes strict JSON analysis_summary.json.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

# pyrefly: ignore[missing-import]
import duckdb
import pandas as pd

DEFAULT_DB_PATH = Path("data/nbfc_funnel.duckdb")
DEFAULT_MARTS_SQL = Path("sql/06_marts.sql")
DEFAULT_PROCESSED_DIR = Path("data/processed")

MART_TABLES = [
    "mart_funnel_summary",
    "mart_dropoff_reasons",
    "mart_channel_scorecard",
    "mart_stage_tat",
    "mart_open_event_aging",
    "mart_monthly_trends",
    "mart_weekly_trends",
    "mart_guardrails",
]


def _clean_json_value(value: Any) -> Any:
    """Convert NaN/NaT/inf/numpy scalars into strict JSON-safe Python values."""
    if value is None:
        return None
    if isinstance(value, (bool, str)):
        return value
    if isinstance(value, (int,)):
        return int(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return float(value)
    if hasattr(value, "item"):
        return _clean_json_value(value.item())
    if pd.isna(value):
        return None
    return str(value)


def analyze_and_export(
    db_path: Path = DEFAULT_DB_PATH,
    marts_sql_path: Path = DEFAULT_MARTS_SQL,
    processed_dir: Path = DEFAULT_PROCESSED_DIR,
) -> dict[str, Any]:
    """Build SQL marts, export Parquet/CSV files, and return analysis summary dict."""
    if not db_path.exists():
        raise FileNotFoundError(
            f"DuckDB file not found: '{db_path}'. Run 'python src/load_db.py' first."
        )
    if not marts_sql_path.exists():
        raise FileNotFoundError(f"Marts SQL not found: '{marts_sql_path}'.")

    processed_dir.mkdir(parents=True, exist_ok=True)
    marts_sql = marts_sql_path.read_text(encoding="utf-8")

    con = duckdb.connect(str(db_path))
    try:
        con.execute(marts_sql)

        # Export every mart as Parquet (dashboard speed/dtypes) + CSV (inspection).
        for table in MART_TABLES:
            df = con.execute(f"SELECT * FROM {table}").df()
            df.to_parquet(processed_dir / f"{table}.parquet", index=False)
            df.to_csv(processed_dir / f"{table}.csv", index=False, encoding="utf-8")

        meta = con.execute("SELECT * FROM pipeline_metadata WHERE run_id = 1").df().iloc[0]
        funnel_df = con.execute("SELECT * FROM mart_funnel_summary ORDER BY stage_order ASC").df()
        channels_df = con.execute("SELECT * FROM mart_channel_scorecard").df()
        top_reasons_df = con.execute(
            "SELECT stage_name, outcome_type, reason_code, reason_label, app_count, pct_of_mature_apps "
            "FROM mart_dropoff_reasons ORDER BY app_count DESC, reason_code ASC LIMIT 5"
        ).df()

        overall_tat_row = con.execute(
            """
            SELECT
                MEDIAN(total_tat_hours) AS med_tat,
                COUNT(*) AS disbursed_count
            FROM applications
            WHERE final_stage = 'disbursement' AND final_status = 'disbursed'
            """
        ).fetchone()
        overall_disbursed_median_tat = overall_tat_row[0]

        cd_row = con.execute(
            """
            SELECT
                COUNT(DISTINCT CASE WHEN stage_status != 'in_progress' THEN application_id END) AS mature_cd,
                COUNT(DISTINCT CASE WHEN stage_status = 'rejected' THEN application_id END) AS cd_rej,
                COUNT(DISTINCT CASE WHEN reason_code = 'CD_FIELD_VERIFICATION_FAILED' THEN application_id END) AS fv_rej,
                COUNT(DISTINCT CASE WHEN stage_status = 'dropped_off' THEN application_id END) AS cd_withdrawn
            FROM stage_events
            WHERE stage_name = 'credit_decision'
            """
        ).fetchone()
        status_counts = dict(
            con.execute("SELECT final_status, COUNT(*) FROM applications GROUP BY final_status").fetchall()
        )
    finally:
        con.close()

    # Deterministic bottleneck attribution (tie-break by stage_order ASC).
    rel_row = funnel_df.sort_values(
        by=["stage_conversion_rate", "stage_order"], ascending=[True, True]
    ).iloc[0]
    abs_row = funnel_df.sort_values(
        by=["mature_lost", "stage_order"], ascending=[False, True]
    ).iloc[0]

    best_ch = channels_df.sort_values(
        by=["mature_disbursal_rate", "channel_id"], ascending=[False, True]
    ).iloc[0]
    slowest_ch = channels_df.sort_values(
        by=["disbursed_median_tat_hours", "channel_id"], ascending=[False, True]
    ).iloc[0]
    fastest_ch = channels_df.sort_values(
        by=["disbursed_median_tat_hours", "channel_id"], ascending=[True, True]
    ).iloc[0]

    top = funnel_df.iloc[0]
    mature_cd = int(cd_row[0])
    cd_rej = int(cd_row[1])
    fv_rej = int(cd_row[2])
    cd_withdrawn = int(cd_row[3])

    summary: dict[str, Any] = {
        "metadata": {
            "seed": int(meta["seed"]),
            "config_hash": _clean_json_value(meta["config_hash"]),
            "snapshot_at": str(meta["snapshot_at"]),
            "stall_threshold_days": float(meta["stall_threshold_days"]),
            "generated_at_utc": str(meta["generated_at_utc"]),
            "synthetic_disclaimer": str(meta["synthetic_disclaimer"]),
        },
        "headline_kpis": {
            "total_applications": int(top["total_apps"]),
            "mature_applications": int(top["mature_apps"]),
            "disbursed_applications": int(top["disbursed_apps"]),
            "in_progress_applications": int(status_counts.get("in_progress", 0)),
            "stalled_applications": int(status_counts.get("stalled", 0)),
            "mature_disbursal_rate": _clean_json_value(top["north_star_mature_conversion_rate"]),
            "overall_disbursed_median_tat_hours": _clean_json_value(overall_disbursed_median_tat),
            "approved_not_disbursed_apps": int(top["approved_not_disbursed_apps"]),
            "approved_not_disbursed_rate": _clean_json_value(top["approved_not_disbursed_rate"]),
            "credit_rejection_rate": _clean_json_value(cd_rej / mature_cd if mature_cd else None),
            "credit_rejected_count": cd_rej,
            "field_verification_rejected_count": fv_rej,
            "credit_decision_withdrawn_count": cd_withdrawn,
        },
        "bottlenecks": {
            "lowest_conversion_stage": {
                "stage_name": str(rel_row["stage_name"]),
                "stage_conversion_rate": _clean_json_value(rel_row["stage_conversion_rate"]),
                "applications_lost": int(rel_row["mature_lost"]),
            },
            "highest_loss_volume_stage": {
                "stage_name": str(abs_row["stage_name"]),
                "applications_lost": int(abs_row["mature_lost"]),
                "share_of_total_loss": _clean_json_value(abs_row["share_of_total_loss"]),
            },
        },
        "channels": {
            "best_converting_channel": str(best_ch["channel_id"]),
            "best_converting_rate": _clean_json_value(best_ch["mature_disbursal_rate"]),
            "fastest_channel": str(fastest_ch["channel_id"]),
            "fastest_disbursed_median_tat_hours": _clean_json_value(fastest_ch["disbursed_median_tat_hours"]),
            "slowest_channel": str(slowest_ch["channel_id"]),
            "slowest_disbursed_median_tat_hours": _clean_json_value(slowest_ch["disbursed_median_tat_hours"]),
        },
        "top_reasons": [
            {
                "stage_name": str(r["stage_name"]),
                "outcome_type": str(r["outcome_type"]),
                "reason_code": str(r["reason_code"]),
                "reason_label": str(r["reason_label"]),
                "app_count": int(r["app_count"]),
                "pct_of_mature_apps": _clean_json_value(r["pct_of_mature_apps"]),
            }
            for _, r in top_reasons_df.iterrows()
        ],
    }

    (processed_dir / "analysis_summary.json").write_text(
        json.dumps(summary, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Run SQL marts and export processed outputs.")
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--marts-sql", type=Path, default=DEFAULT_MARTS_SQL)
    parser.add_argument("--processed-dir", type=Path, default=DEFAULT_PROCESSED_DIR)
    args = parser.parse_args()

    summary = analyze_and_export(args.db_path, args.marts_sql, args.processed_dir)
    kpis = summary["headline_kpis"]
    print(
        f"Exported {len(MART_TABLES)} marts to '{args.processed_dir}' | "
        f"Mature disbursal rate={kpis['mature_disbursal_rate']*100:.1f}% | "
        f"Disbursed median TAT={kpis['overall_disbursed_median_tat_hours']:.1f} hrs | "
        f"Biggest bottleneck={summary['bottlenecks']['highest_loss_volume_stage']['stage_name']}"
    )


if __name__ == "__main__":
    main()
