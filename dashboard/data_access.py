"""Read-only, cached DuckDB data access layer for the Streamlit dashboard.

Queries DuckDB directly with `read_only=True` whenever filters narrow the slice
so medians and percentiles remain exact (never averages pre-aggregated medians).
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

# pyrefly: ignore[missing-import]
import duckdb
import pandas as pd
import streamlit as st

REPO_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = REPO_ROOT / "data" / "nbfc_funnel.duckdb"
PROCESSED_DIR = REPO_ROOT / "data" / "processed"

CHANNEL_LABELS = {
    "dealer": "Vehicle Dealership",
    "branch": "Branch",
    "digital": "Digital",
}
VEHICLE_LABELS = {
    "car": "Car",
    "commercial_vehicle": "Commercial Vehicle",
}
STAGE_LABELS = {
    "application": "Application",
    "kyc": "KYC",
    "credit_decision": "Credit Decision",
    "approval": "Approval",
    "disbursement": "Disbursement",
}
OUTCOME_LABELS = {
    "completed": "Completed",
    "dropped_off": "Dropped off",
    "rejected": "Rejected",
    "stalled": "Stalled (≥ 7 days)",
    "in_progress": "In progress (< 7 days)",
}


def db_cache_key() -> tuple[float, int]:
    """Return (mtime, size) so Streamlit caches auto-invalidate when DB rebuilds."""
    stat = DB_PATH.stat()
    return (stat.st_mtime, stat.st_size)


def data_ready() -> bool:
    """Return True if the DuckDB database and recommendations export exist."""
    return DB_PATH.exists() and (PROCESSED_DIR / "recommendations.json").exists()


def _connect_ro() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(DB_PATH), read_only=True)


@st.cache_data(show_spinner=False)
def load_metadata(_cache_key: tuple[float, int]) -> dict[str, Any]:
    con = _connect_ro()
    try:
        row = con.execute("SELECT * FROM pipeline_metadata WHERE run_id = 1").df().iloc[0]
        bounds = con.execute(
            "SELECT MIN(applied_at)::DATE, MAX(applied_at)::DATE FROM applications"
        ).fetchone()
    finally:
        con.close()
    return {
        "seed": int(row["seed"]),
        "snapshot_at": str(row["snapshot_at"]),
        "stall_threshold_days": float(row["stall_threshold_days"]),
        "n_applications": int(row["n_applications"]),
        "synthetic_disclaimer": str(row["synthetic_disclaimer"]),
        "min_date": bounds[0],
        "max_date": bounds[1],
    }


def _build_app_filter(
    channels: list[str],
    vehicle_types: list[str],
    start_date: date,
    end_date: date,
    alias: str = "a",
) -> tuple[str, list[Any]]:
    ch_ph = ", ".join(["?"] * len(channels))
    vt_ph = ", ".join(["?"] * len(vehicle_types))
    where = (
        f"{alias}.channel_id IN ({ch_ph}) "
        f"AND {alias}.vehicle_type IN ({vt_ph}) "
        f"AND {alias}.applied_at::DATE BETWEEN ? AND ?"
    )
    params: list[Any] = [*channels, *vehicle_types, start_date, end_date]
    return where, params


@st.cache_data(show_spinner=False)
def load_recommendations(_cache_key: tuple[float, int]) -> dict[str, Any]:
    return json.loads((PROCESSED_DIR / "recommendations.json").read_text(encoding="utf-8"))


@st.cache_data(show_spinner=False)
def query_filtered_bundle(
    _cache_key: tuple[float, int],
    channels: tuple[str, ...],
    vehicle_types: tuple[str, ...],
    start_date: date,
    end_date: date,
) -> dict[str, Any]:
    """Compute exact filtered KPIs, funnel, reasons, channels, TAT, aging, and trends."""
    if not channels or not vehicle_types:
        return {"empty": True}

    where_sql, params = _build_app_filter(list(channels), list(vehicle_types), start_date, end_date, alias="a")
    con = _connect_ro()
    try:
        # 1. Filtered headline counts & disbursed-only overall median TAT
        headline = con.execute(
            f"""
            SELECT
                COUNT(DISTINCT a.application_id) AS total_apps,
                COUNT(DISTINCT CASE WHEN a.final_status != 'in_progress' THEN a.application_id END) AS mature_apps,
                COUNT(DISTINCT CASE WHEN a.final_status = 'disbursed' THEN a.application_id END) AS disbursed_apps,
                COUNT(DISTINCT CASE WHEN a.final_status = 'in_progress' THEN a.application_id END) AS in_progress_apps,
                COUNT(DISTINCT CASE WHEN a.final_status = 'stalled' THEN a.application_id END) AS stalled_apps,
                COUNT(DISTINCT CASE WHEN a.final_stage = 'kyc' AND a.final_status = 'stalled' THEN a.application_id END) AS kyc_stalled_apps,
                COUNT(DISTINCT CASE WHEN a.is_approved_not_disbursed THEN a.application_id END) AS approved_not_disbursed_apps,
                COUNT(DISTINCT CASE WHEN a.passed_credit_decision AND a.final_status != 'in_progress' THEN a.application_id END) AS mature_credit_passed_apps,
                MEDIAN(CASE WHEN a.final_stage = 'disbursement' AND a.final_status = 'disbursed' THEN a.total_tat_hours END) AS disbursed_median_tat_hours
            FROM applications AS a
            WHERE {where_sql}
            """,
            params,
        ).df().iloc[0]

        if int(headline["total_apps"]) == 0:
            return {"empty": True}

        # Credit rejection KPI (includes Field verification failed)
        cd_kpi = con.execute(
            f"""
            SELECT
                COUNT(DISTINCT CASE WHEN se.stage_status != 'in_progress' THEN se.application_id END) AS mature_cd,
                COUNT(DISTINCT CASE WHEN se.stage_status = 'rejected' THEN se.application_id END) AS cd_rej
            FROM stage_events AS se
            INNER JOIN applications AS a ON se.application_id = a.application_id
            WHERE se.stage_name = 'credit_decision' AND {where_sql}
            """,
            params,
        ).df().iloc[0]

        # 2. Funnel summary
        funnel_df = con.execute(
            f"""
            WITH stats AS (
                SELECT
                    se.stage_order,
                    se.stage_name,
                    COUNT(DISTINCT se.application_id) AS entrants,
                    COUNT(DISTINCT CASE WHEN se.stage_status = 'completed' THEN se.application_id END) AS completed,
                    COUNT(DISTINCT CASE WHEN se.stage_status = 'dropped_off' THEN se.application_id END) AS dropped_off,
                    COUNT(DISTINCT CASE WHEN se.stage_status = 'rejected' THEN se.application_id END) AS rejected,
                    COUNT(DISTINCT CASE WHEN se.stage_status = 'stalled' THEN se.application_id END) AS stalled,
                    COUNT(DISTINCT CASE WHEN se.stage_status = 'in_progress' THEN se.application_id END) AS in_progress
                FROM stage_events AS se
                INNER JOIN applications AS a ON se.application_id = a.application_id
                WHERE {where_sql}
                GROUP BY se.stage_order, se.stage_name
            )
            SELECT
                stage_order,
                stage_name,
                entrants,
                (entrants - in_progress) AS mature_entrants,
                completed,
                dropped_off,
                rejected,
                stalled,
                in_progress,
                (dropped_off + rejected + stalled) AS mature_lost,
                CAST(completed AS DOUBLE) / NULLIF(entrants - in_progress, 0) AS stage_conversion_rate
            FROM stats
            ORDER BY stage_order ASC
            """,
            params,
        ).df()

        # 3. Drop-off, withdrawal, rejection & stall reasons (excludes in_progress)
        reasons_df = con.execute(
            f"""
            WITH counts AS (
                SELECT
                    se.stage_order,
                    se.stage_name,
                    se.stage_status AS outcome_type,
                    sr.reason_label,
                    COUNT(DISTINCT se.application_id) AS app_count
                FROM stage_events AS se
                INNER JOIN applications AS a ON se.application_id = a.application_id
                INNER JOIN stage_reasons AS sr ON se.reason_code = sr.reason_code
                WHERE se.stage_status IN ('dropped_off', 'rejected', 'stalled') AND {where_sql}
                GROUP BY se.stage_order, se.stage_name, se.stage_status, sr.reason_label
            ),
            totals AS (SELECT SUM(app_count) AS all_exits FROM counts)
            SELECT
                c.stage_order,
                c.stage_name,
                c.outcome_type,
                c.reason_label,
                c.app_count,
                CAST(c.app_count AS DOUBLE) / NULLIF(t.all_exits, 0) AS pct_of_all_exits,
                SUM(CAST(c.app_count AS DOUBLE) / NULLIF(t.all_exits, 0)) OVER (
                    ORDER BY c.app_count DESC, c.reason_label ASC
                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                ) AS cumulative_pareto_share
            FROM counts AS c
            CROSS JOIN totals AS t
            ORDER BY c.app_count DESC, c.reason_label ASC
            """,
            params,
        ).df()

        # 4. Channel scorecard (exact disbursed-only medians)
        channels_df = con.execute(
            f"""
            WITH app_s AS (
                SELECT
                    a.channel_id,
                    ch.channel_name,
                    COUNT(DISTINCT a.application_id) AS total_apps,
                    COUNT(DISTINCT CASE WHEN a.final_status != 'in_progress' THEN a.application_id END) AS mature_apps,
                    COUNT(DISTINCT CASE WHEN a.final_status = 'disbursed' THEN a.application_id END) AS disbursed_apps,
                    COUNT(DISTINCT CASE WHEN a.final_status = 'stalled' THEN a.application_id END) AS stalled_apps,
                    COUNT(DISTINCT CASE WHEN a.final_status = 'in_progress' THEN a.application_id END) AS in_progress_apps,
                    COUNT(DISTINCT CASE WHEN a.final_stage = 'kyc' AND a.final_status = 'stalled' THEN a.application_id END) AS kyc_stalled_apps,
                    COUNT(DISTINCT CASE WHEN a.is_approved_not_disbursed THEN a.application_id END) AS approved_not_disbursed_apps,
                    COUNT(DISTINCT CASE WHEN a.passed_credit_decision AND a.final_status != 'in_progress' THEN a.application_id END) AS mature_credit_passed_apps,
                    MEDIAN(CASE WHEN a.final_stage = 'disbursement' AND a.final_status = 'disbursed' THEN a.total_tat_hours END) AS disbursed_median_tat_hours
                FROM applications AS a
                INNER JOIN channels AS ch ON a.channel_id = ch.channel_id
                WHERE {where_sql}
                GROUP BY a.channel_id, ch.channel_name
            ),
            cd_s AS (
                SELECT
                    a.channel_id,
                    COUNT(DISTINCT CASE WHEN se.stage_status != 'in_progress' THEN se.application_id END) AS mature_cd,
                    COUNT(DISTINCT CASE WHEN se.stage_status = 'rejected' THEN se.application_id END) AS cd_rej
                FROM stage_events AS se
                INNER JOIN applications AS a ON se.application_id = a.application_id
                WHERE se.stage_name = 'credit_decision' AND {where_sql}
                GROUP BY a.channel_id
            )
            SELECT
                s.channel_id,
                s.channel_name,
                s.total_apps,
                s.mature_apps,
                s.disbursed_apps,
                s.stalled_apps,
                s.in_progress_apps,
                CAST(s.disbursed_apps AS DOUBLE) / NULLIF(s.mature_apps, 0) AS mature_disbursal_rate,
                CAST(s.kyc_stalled_apps AS DOUBLE) / NULLIF(s.mature_apps, 0) AS kyc_stall_share,
                CAST(s.approved_not_disbursed_apps AS DOUBLE) / NULLIF(s.mature_credit_passed_apps, 0) AS approved_not_disbursed_rate,
                CAST(cd.cd_rej AS DOUBLE) / NULLIF(cd.mature_cd, 0) AS credit_rejection_rate,
                s.disbursed_median_tat_hours
            FROM app_s AS s
            LEFT JOIN cd_s AS cd ON s.channel_id = cd.channel_id
            ORDER BY mature_disbursal_rate DESC NULLS LAST, s.channel_id ASC
            """,
            params + params,
        ).df()

        # Channel x stage conversion matrix
        ch_stage_df = con.execute(
            f"""
            SELECT
                a.channel_id,
                se.stage_order,
                se.stage_name,
                COUNT(DISTINCT CASE WHEN se.stage_status = 'completed' THEN se.application_id END) AS completed,
                COUNT(DISTINCT CASE WHEN se.stage_status != 'in_progress' THEN se.application_id END) AS mature_entrants,
                CAST(COUNT(DISTINCT CASE WHEN se.stage_status = 'completed' THEN se.application_id END) AS DOUBLE)
                    / NULLIF(COUNT(DISTINCT CASE WHEN se.stage_status != 'in_progress' THEN se.application_id END), 0) AS stage_conversion_rate
            FROM stage_events AS se
            INNER JOIN applications AS a ON se.application_id = a.application_id
            WHERE {where_sql}
            GROUP BY a.channel_id, se.stage_order, se.stage_name
            ORDER BY se.stage_order ASC, a.channel_id ASC
            """,
            params,
        ).df()

        # 5. Closed completed stage TAT (exact medians/p90)
        tat_df = con.execute(
            f"""
            SELECT
                se.stage_order,
                se.stage_name,
                a.channel_id,
                COUNT(*) AS event_count,
                MEDIAN(se.stage_tat_hours) AS median_tat_hours,
                PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY se.stage_tat_hours) AS p90_tat_hours
            FROM stage_events AS se
            INNER JOIN applications AS a ON se.application_id = a.application_id
            WHERE se.exited_at IS NOT NULL AND se.stage_status = 'completed' AND {where_sql}
            GROUP BY se.stage_order, se.stage_name, a.channel_id
            ORDER BY se.stage_order ASC, a.channel_id ASC
            """,
            params,
        ).df()

        # 6. Open-event aging (stalled & in_progress) + stalled age buckets
        aging_df = con.execute(
            f"""
            WITH meta AS (SELECT snapshot_at FROM pipeline_metadata WHERE run_id = 1)
            SELECT
                se.stage_order,
                se.stage_name,
                se.stage_status,
                COUNT(*) AS open_count,
                MEDIAN(GREATEST(0.0, DATE_DIFF('second', se.entered_at, m.snapshot_at) / 3600.0)) AS median_idle_hours,
                MAX(GREATEST(0.0, DATE_DIFF('second', se.entered_at, m.snapshot_at) / 3600.0)) AS max_idle_hours
            FROM stage_events AS se
            INNER JOIN applications AS a ON se.application_id = a.application_id
            CROSS JOIN meta AS m
            WHERE se.exited_at IS NULL AND {where_sql}
            GROUP BY se.stage_order, se.stage_name, se.stage_status
            ORDER BY se.stage_order ASC, se.stage_status ASC
            """,
            params,
        ).df()

        stalled_buckets_df = con.execute(
            f"""
            WITH meta AS (SELECT snapshot_at FROM pipeline_metadata WHERE run_id = 1),
            ages AS (
                SELECT
                    se.stage_name,
                    GREATEST(0.0, DATE_DIFF('second', se.entered_at, m.snapshot_at) / 86400.0) AS idle_days
                FROM stage_events AS se
                INNER JOIN applications AS a ON se.application_id = a.application_id
                CROSS JOIN meta AS m
                WHERE se.exited_at IS NULL AND se.stage_status = 'stalled' AND {where_sql}
            )
            SELECT
                CASE
                    WHEN idle_days <= 30.0 THEN '7–30 days'
                    WHEN idle_days <= 90.0 THEN '31–90 days'
                    ELSE 'Over 90 days'
                END AS age_group,
                CASE
                    WHEN idle_days <= 30.0 THEN 1
                    WHEN idle_days <= 90.0 THEN 2
                    ELSE 3
                END AS bucket_order,
                COUNT(*) AS stalled_count
            FROM ages
            GROUP BY age_group, bucket_order
            ORDER BY bucket_order ASC
            """,
            params,
        ).df()

        # 7. Monthly & weekly trends with is_incomplete flag
        monthly_df = con.execute(
            f"""
            WITH meta AS (SELECT snapshot_at, stall_threshold_days FROM pipeline_metadata WHERE run_id = 1)
            SELECT
                DATE_TRUNC('month', a.applied_at)::DATE AS period,
                COUNT(DISTINCT a.application_id) AS total_apps,
                COUNT(DISTINCT CASE WHEN a.final_status != 'in_progress' THEN a.application_id END) AS mature_apps,
                COUNT(DISTINCT CASE WHEN a.final_status = 'disbursed' THEN a.application_id END) AS disbursed_apps,
                COUNT(DISTINCT CASE WHEN a.final_status = 'in_progress' THEN a.application_id END) AS in_progress_apps,
                CAST(COUNT(DISTINCT CASE WHEN a.final_status = 'disbursed' THEN a.application_id END) AS DOUBLE)
                    / NULLIF(COUNT(DISTINCT CASE WHEN a.final_status != 'in_progress' THEN a.application_id END), 0) AS mature_disbursal_rate,
                BOOL_OR(
                    a.final_status = 'in_progress'
                    OR DATE_DIFF('second', a.applied_at, m.snapshot_at) / 86400.0 < m.stall_threshold_days
                ) AS is_incomplete
            FROM applications AS a
            CROSS JOIN meta AS m
            WHERE {where_sql}
            GROUP BY DATE_TRUNC('month', a.applied_at)::DATE
            ORDER BY period ASC
            """,
            params,
        ).df()

        weekly_df = con.execute(
            f"""
            WITH meta AS (SELECT snapshot_at, stall_threshold_days FROM pipeline_metadata WHERE run_id = 1)
            SELECT
                DATE_TRUNC('week', a.applied_at)::DATE AS period,
                COUNT(DISTINCT a.application_id) AS total_apps,
                COUNT(DISTINCT CASE WHEN a.final_status != 'in_progress' THEN a.application_id END) AS mature_apps,
                COUNT(DISTINCT CASE WHEN a.final_status = 'disbursed' THEN a.application_id END) AS disbursed_apps,
                COUNT(DISTINCT CASE WHEN a.final_status = 'in_progress' THEN a.application_id END) AS in_progress_apps,
                CAST(COUNT(DISTINCT CASE WHEN a.final_status = 'disbursed' THEN a.application_id END) AS DOUBLE)
                    / NULLIF(COUNT(DISTINCT CASE WHEN a.final_status != 'in_progress' THEN a.application_id END), 0) AS mature_disbursal_rate,
                BOOL_OR(
                    a.final_status = 'in_progress'
                    OR DATE_DIFF('second', a.applied_at, m.snapshot_at) / 86400.0 < m.stall_threshold_days
                ) AS is_incomplete
            FROM applications AS a
            CROSS JOIN meta AS m
            WHERE {where_sql}
            GROUP BY DATE_TRUNC('week', a.applied_at)::DATE
            ORDER BY period ASC
            """,
            params,
        ).df()
    finally:
        con.close()

    return {
        "empty": False,
        "headline": headline.to_dict(),
        "credit_kpi": cd_kpi.to_dict(),
        "funnel": funnel_df,
        "reasons": reasons_df,
        "channels": channels_df,
        "channel_stage": ch_stage_df,
        "tat": tat_df,
        "aging": aging_df,
        "stalled_buckets": stalled_buckets_df,
        "monthly": monthly_df,
        "weekly": weekly_df,
    }
