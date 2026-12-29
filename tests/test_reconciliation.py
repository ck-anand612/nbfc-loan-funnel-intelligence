"""Phase 4 tests: SQL-vs-pandas reconciliation and recommendation rule checks."""

from __future__ import annotations

import json
from pathlib import Path

# pyrefly: ignore[missing-import]
import duckdb
import pandas as pd
import pytest

from src.recommendations import evaluate_recommendations
from src.validate_data import load_raw_tables

TOL = 1e-6
DB_PATH = Path("data/nbfc_funnel.duckdb")
PROCESSED_DIR = Path("data/processed")


def test_sql_vs_pandas_reconciliation() -> None:
    tables, _ = load_raw_tables(Path("data/raw"))
    apps = tables["applications"]
    events = tables["stage_events"]

    # Independent pandas calculations
    mature_apps_df = apps[apps["final_status"] != "in_progress"]
    pd_ns = (mature_apps_df["final_status"] == "disbursed").sum() / len(mature_apps_df)
    pd_overall_tat = apps.loc[
        (apps["final_stage"] == "disbursement") & (apps["final_status"] == "disbursed"),
        "total_tat_hours",
    ].median()
    pd_and_count = int(mature_apps_df["is_approved_not_disbursed"].sum())

    # Compare against exported SQL Parquet marts
    funnel_sql = pd.read_parquet(PROCESSED_DIR / "mart_funnel_summary.parquet")
    ch_sql = pd.read_parquet(PROCESSED_DIR / "mart_channel_scorecard.parquet")
    summary_json = json.loads((PROCESSED_DIR / "analysis_summary.json").read_text(encoding="utf-8"))

    assert abs(float(funnel_sql.loc[0, "north_star_mature_conversion_rate"]) - pd_ns) <= TOL
    assert abs(float(summary_json["headline_kpis"]["mature_disbursal_rate"]) - pd_ns) <= TOL
    assert abs(float(summary_json["headline_kpis"]["overall_disbursed_median_tat_hours"]) - pd_overall_tat) <= TOL
    assert int(funnel_sql.loc[0, "approved_not_disbursed_apps"]) == pd_and_count

    # Stage-level reconciliation
    for _, row in funnel_sql.iterrows():
        st = row["stage_name"]
        ev_st = events[events["stage_name"] == st]
        pd_entrants = ev_st["application_id"].nunique()
        pd_completed = ev_st.loc[ev_st["stage_status"] == "completed", "application_id"].nunique()
        pd_in_prog = ev_st.loc[ev_st["stage_status"] == "in_progress", "application_id"].nunique()
        pd_conv = pd_completed / (pd_entrants - pd_in_prog)
        assert int(row["entrants"]) == pd_entrants
        assert int(row["completed"]) == pd_completed
        assert int(row["in_progress"]) == pd_in_prog
        assert abs(float(row["stage_conversion_rate"]) - pd_conv) <= TOL

    # Channel-level reconciliation
    for _, row in ch_sql.iterrows():
        ch = row["channel_id"]
        g = apps[apps["channel_id"] == ch]
        gm = g[g["final_status"] != "in_progress"]
        pd_rate = (gm["final_status"] == "disbursed").sum() / len(gm)
        pd_tat = g.loc[
            (g["final_stage"] == "disbursement") & (g["final_status"] == "disbursed"),
            "total_tat_hours",
        ].median()
        assert abs(float(row["mature_disbursal_rate"]) - pd_rate) <= TOL
        assert abs(float(row["disbursed_median_tat_hours"]) - pd_tat) <= TOL


def test_recommendations_sorted_and_overlap_documented() -> None:
    payload = json.loads((PROCESSED_DIR / "recommendations.json").read_text(encoding="utf-8"))
    assert payload["rank_by"] == "addressable_applications"
    assert "do not add" in payload["overlap_warning"].lower()
    assert "does not mean all" in payload["addressable_disclaimer"].lower()
    recs = payload["recommendations"]
    assert len(recs) > 0

    addr_counts = [r["addressable_applications"] for r in recs]
    assert addr_counts == sorted(addr_counts, reverse=True)

    by_id = {r["rule_id"]: r for r in recs}
    # KYC guided upload counts ONLY invalid & missing docs
    assert by_id["KYC_DROPOFF"]["addressable_reason_codes"] == [
        "KYC_INVALID_DOCS",
        "KYC_MISSING_DOCS",
    ]
    assert by_id["KYC_DROPOFF"]["addressable_applications"] < by_id["KYC_DROPOFF"]["total_applications_lost"]

    # Slow channels count ONLY withdrawals & stalls (no rejections)
    for ch_rule in ("SLOW_CHANNEL_DEALER", "SLOW_CHANNEL_BRANCH"):
        assert ch_rule in by_id
        codes = by_id[ch_rule]["addressable_reason_codes"]
        assert not any(c.startswith("CD_LOW") or c.startswith("CD_HIGH") or c == "CD_FIELD_VERIFICATION_FAILED" for c in codes)
        assert by_id[ch_rule]["addressable_applications"] < by_id[ch_rule]["total_applications_lost"]

    for r in recs:
        assert 0 < r["addressable_applications"] <= r["total_applications_lost"]
        assert r["addressable_explanation"]
        assert r["addressable_reason_labels"]
        assert r["overlap_note"]
        assert "early delinquency" in r["guardrail"].lower()
        assert "stay stable" in r["guardrail"].lower()
        assert "control group" in r["pilot_plan"].lower()
        assert "success measure" in r["pilot_plan"].lower()
        assert "loans lost" not in r["problem"].lower()
        assert "loans lost" not in r["addressable_explanation"].lower()

    # Slow channels carry addressable_pct_of_channel_mature in (0, 1]
    assert 0.0 < by_id["SLOW_CHANNEL_DEALER"]["addressable_pct_of_channel_mature"] < 1.0
    assert 0.0 < by_id["SLOW_CHANNEL_BRANCH"]["addressable_pct_of_channel_mature"] < 1.0

    # KYC pilot calculates sample size and duration instead of hardcoding 4 weeks
    assert by_id["KYC_DROPOFF"]["pilot_sample_per_arm"] is not None
    assert by_id["KYC_DROPOFF"]["pilot_sample_per_arm"] > 0
    assert by_id["KYC_DROPOFF"]["pilot_estimated_weeks"] >= 1
    assert "sample size:" in by_id["KYC_DROPOFF"]["pilot_plan"].lower()


def test_recommendations_addressable_counts_match_pandas() -> None:
    tables, _ = load_raw_tables(Path("data/raw"))
    apps = tables["applications"]
    mature_lost = apps[~apps["final_status"].isin({"disbursed", "in_progress"})]
    payload = json.loads((PROCESSED_DIR / "recommendations.json").read_text(encoding="utf-8"))

    for r in payload["recommendations"]:
        codes = set(r["addressable_reason_codes"])
        subset = mature_lost
        if r["rule_id"] == "SLOW_CHANNEL_DEALER":
            subset = subset[subset["channel_id"] == "dealer"]
        elif r["rule_id"] == "SLOW_CHANNEL_BRANCH":
            subset = subset[subset["channel_id"] == "branch"]
        expected = int(subset["terminal_reason_code"].isin(codes).sum())
        assert r["addressable_applications"] == expected


def test_recommendations_zero_trigger_when_thresholds_high() -> None:
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        high_cfg = {
            "min_sample_size": 30,
            "kyc_dropoff_rate_threshold": 0.99,
            "kyc_stall_share_threshold": 0.99,
            "credit_decision_withdrawal_rate_threshold": 0.99,
            "channel_overall_tat_threshold_hours": 9999.0,
            "channel_tat_gap_ratio_threshold": 99.0,
            "approved_not_disbursed_rate_threshold": 0.99,
        }
        assert evaluate_recommendations(con, high_cfg) == []
    finally:
        con.close()


def test_recommendations_respects_min_sample_size() -> None:
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        huge_min = {
            "min_sample_size": 999999,
            "kyc_dropoff_rate_threshold": 0.01,
            "kyc_stall_share_threshold": 0.01,
            "credit_decision_withdrawal_rate_threshold": 0.01,
            "channel_overall_tat_threshold_hours": 1.0,
            "channel_tat_gap_ratio_threshold": 1.0,
            "approved_not_disbursed_rate_threshold": 0.01,
        }
        assert evaluate_recommendations(con, huge_min) == []
    finally:
        con.close()
