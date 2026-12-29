"""Evidence-gated product recommendations engine (Phase 4/5 MVP).

Evaluates business rules strictly against config/simulation_config.yaml thresholds
and minimum sample sizes. Each triggered recommendation reports:
  1. total_applications_lost  — all mature applications lost at that point.
  2. addressable_applications — only the mature applications whose reason
                                the proposed fix can realistically affect.
  3. addressable_pct_of_channel_mature (slow-channel rules only) — addressable
                                cases as a % of that channel's mature apps.

Triggered recommendations are ranked descending by `addressable_applications`.

IMPORTANT:
  - The same application can match more than one rule. NEVER sum counts across
    rows into a single combined total.
  - "Addressable" does NOT mean all of those applications will be recovered.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import yaml

DEFAULT_CONFIG_PATH = Path("config/simulation_config.yaml")
DEFAULT_DB_PATH = Path("data/nbfc_funnel.duckdb")
DEFAULT_PROCESSED_DIR = Path("data/processed")

OVERLAP_WARNING = (
    "Overlap warning: the same application can match more than one rule "
    "(for example, a KYC stall inside a slow channel). Do NOT add "
    "total applications lost or addressable applications across rows into one total."
)

ADDRESSABLE_DISCLAIMER = (
    "Addressable applications count only the specific reasons a proposed fix can "
    "realistically affect. Addressable does NOT mean all of these applications "
    "will be recovered — actual lift must be measured in a controlled pilot."
)

EARLY_DELINQUENCY_NOTE = (
    "Early delinquency (e.g., 30+ DPD within 90 days) — live-pilot guardrail "
    "only, not simulated in this v1 synthetic funnel."
)

# Internal reason codes mapped to exact fix scope (human labels loaded from DB).
KYC_DROPOFF_ADDRESSABLE_CODES = [
    "KYC_INVALID_DOCS",
    "KYC_MISSING_DOCS",
]
KYC_STALL_ADDRESSABLE_CODES = [
    "KYC_STALLED_VERIFICATION",
]
CD_WITHDRAWAL_ADDRESSABLE_CODES = [
    "CD_WITHDREW_WAIT",
]
APPROVED_NOT_DISB_ADDRESSABLE_CODES = [
    "APR_OFFER_DECLINED",
    "APR_CHOSE_OTHER_LENDER",
    "APR_DOC_PENDING_EXIT",
    "APR_STALLED_ACCEPTANCE",
]
SLOW_CHANNEL_ADDRESSABLE_CODES = [
    # Withdrawals while waiting / choosing another lender
    "APP_CUSTOMER_WITHDREW",
    "KYC_WITHDREW_WAIT",
    "CD_WITHDREW_WAIT",
    "APR_CHOSE_OTHER_LENDER",
    # Stalls (>= stall_threshold_days idle)
    "APP_STALLED_DOCS",
    "KYC_STALLED_VERIFICATION",
    "CD_STALLED_UNDERWRITING",
    "APR_STALLED_ACCEPTANCE",
    "DISB_STALLED_PAYOUT",
]


def _get_reason_labels(con: duckdb.DuckDBPyConnection, codes: list[str]) -> list[str]:
    """Return simple human-readable labels for the given reason codes."""
    if not codes:
        return []
    placeholders = ", ".join(["?"] * len(codes))
    rows = con.execute(
        f"SELECT reason_code, reason_label FROM stage_reasons WHERE reason_code IN ({placeholders})",
        codes,
    ).fetchall()
    lookup = dict(rows)
    return [lookup.get(c, c) for c in codes]


def _count_reason_codes(
    con: duckdb.DuckDBPyConnection,
    reason_codes: list[str],
    channel_id: str | None = None,
) -> int:
    """Count distinct mature applications whose terminal_reason_code is in `reason_codes`."""
    if not reason_codes:
        return 0
    placeholders = ", ".join(["?"] * len(reason_codes))
    params: list[Any] = list(reason_codes)
    where_ch = ""
    if channel_id is not None:
        where_ch = " AND channel_id = ?"
        params.append(channel_id)
    query = (
        f"SELECT COUNT(DISTINCT application_id) FROM applications "
        f"WHERE final_status NOT IN ('disbursed', 'in_progress') "
        f"AND terminal_reason_code IN ({placeholders}){where_ch}"
    )
    return int(con.execute(query, params).fetchone()[0])


def _two_proportion_sample_size_per_arm(
    p1: float,
    min_detectable_abs_drop: float = 0.05,
    alpha: float = 0.05,
    power: float = 0.80,
) -> int:
    """Approximate sample size per arm (two-sided z-test) to detect an absolute drop in rate."""
    p2 = max(0.001, p1 - min_detectable_abs_drop)
    # Normal quantiles for two-sided alpha=0.05 and power=0.80 (standard values).
    z_alpha = 1.959964 if abs(alpha - 0.05) < 1e-6 else 1.96
    z_beta = 0.841621 if abs(power - 0.80) < 1e-6 else 0.84
    p_bar = (p1 + p2) / 2.0
    num = (z_alpha * math.sqrt(2.0 * p_bar * (1.0 - p_bar)) + z_beta * math.sqrt(p1 * (1.0 - p1) + p2 * (1.0 - p2))) ** 2
    denom = (p1 - p2) ** 2
    return int(math.ceil(num / denom))


def _compute_kyc_pilot_sizing(con: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    """Calculate required KYC pilot sample size and duration from observed digital+dealer inflow."""
    # Baseline invalid/missing doc rate among mature KYC entrants in digital + dealer.
    row = con.execute(
        """
        SELECT
            COUNT(DISTINCT se.application_id) AS mature_kyc,
            COUNT(DISTINCT CASE
                WHEN se.reason_code IN ('KYC_INVALID_DOCS', 'KYC_MISSING_DOCS')
                THEN se.application_id
            END) AS doc_dropoffs
        FROM stage_events AS se
        INNER JOIN applications AS a ON se.application_id = a.application_id
        WHERE se.stage_name = 'kyc'
          AND se.stage_status != 'in_progress'
          AND a.channel_id IN ('digital', 'dealer')
        """
    ).fetchone()
    mature_kyc = int(row[0] or 0)
    doc_dropoffs = int(row[1] or 0)
    baseline_rate = (doc_dropoffs / mature_kyc) if mature_kyc > 0 else 0.15

    # Observed weekly KYC inflow in digital + dealer over the dataset date span.
    span_row = con.execute(
        """
        SELECT
            COUNT(DISTINCT se.application_id) AS total_kyc,
            GREATEST(1.0, DATE_DIFF('day', MIN(a.applied_at), MAX(a.applied_at)) / 7.0) AS weeks_span
        FROM stage_events AS se
        INNER JOIN applications AS a ON se.application_id = a.application_id
        WHERE se.stage_name = 'kyc'
          AND a.channel_id IN ('digital', 'dealer')
        """
    ).fetchone()
    total_kyc = int(span_row[0] or 0)
    weeks_span = float(span_row[1] or 1.0)
    weekly_inflow = total_kyc / weeks_span

    mde_pp = 0.05  # 5 percentage-point absolute reduction
    n_per_arm = _two_proportion_sample_size_per_arm(baseline_rate, min_detectable_abs_drop=mde_pp)
    total_needed = n_per_arm * 2
    weeks_needed = (total_needed / weekly_inflow) if weekly_inflow > 0 else 0.0

    return {
        "baseline_rate": baseline_rate,
        "mde_abs_drop": mde_pp,
        "sample_per_arm": n_per_arm,
        "total_sample_needed": total_needed,
        "weekly_inflow": weekly_inflow,
        "estimated_weeks": max(1, int(math.ceil(weeks_needed))),
        "exact_weeks": weeks_needed,
    }


def evaluate_recommendations(
    con: duckdb.DuckDBPyConnection,
    rec_cfg: dict[str, Any],
) -> list[dict[str, Any]]:
    """Evaluate all recommendation rules against DuckDB marts and return ranked triggers."""
    min_n = int(rec_cfg.get("min_sample_size", 30))
    kyc_drop_th = float(rec_cfg.get("kyc_dropoff_rate_threshold", 0.20))
    kyc_stall_th = float(rec_cfg.get("kyc_stall_share_threshold", 0.05))
    cd_wd_th = float(rec_cfg.get("credit_decision_withdrawal_rate_threshold", 0.05))
    ch_tat_th = float(rec_cfg.get("channel_overall_tat_threshold_hours", 72.0))
    ch_gap_th = float(rec_cfg.get("channel_tat_gap_ratio_threshold", 1.5))
    and_th = float(rec_cfg.get("approved_not_disbursed_rate_threshold", 0.15))

    funnel_df = con.execute("SELECT * FROM mart_funnel_summary ORDER BY stage_order").df()
    channels_df = con.execute("SELECT * FROM mart_channel_scorecard").df()

    top = funnel_df.iloc[0]
    mature_apps = int(top["mature_apps"])
    recommendations: list[dict[str, Any]] = []

    # 1. KYC Drop-off (addressable = invalid & missing docs only; pilot duration calculated)
    kyc = funnel_df[funnel_df["stage_name"] == "kyc"].iloc[0]
    kyc_mature = int(kyc["mature_entrants"])
    kyc_dropped = int(kyc["dropped_off"])
    kyc_drop_rate = kyc_dropped / kyc_mature if kyc_mature > 0 else 0.0
    if kyc_mature >= min_n and kyc_drop_rate >= kyc_drop_th:
        addr = _count_reason_codes(con, KYC_DROPOFF_ADDRESSABLE_CODES)
        labels = _get_reason_labels(con, KYC_DROPOFF_ADDRESSABLE_CODES)
        sizing = _compute_kyc_pilot_sizing(con)
        recommendations.append(
            {
                "rule_id": "KYC_DROPOFF",
                "problem": "High drop-off at KYC document verification",
                "evidence": (
                    f"{kyc_drop_rate * 100:.1f}% of mature KYC entrants dropped off "
                    f"({kyc_dropped:,} / {kyc_mature:,}; threshold: {kyc_drop_th * 100:.0f}%)."
                ),
                "total_applications_lost": kyc_dropped,
                "addressable_applications": addr,
                "addressable_pct_of_channel_mature": None,
                "addressable_reason_codes": KYC_DROPOFF_ADDRESSABLE_CODES,
                "addressable_reason_labels": labels,
                "addressable_explanation": (
                    "Counts ONLY invalid and missing document drop-offs "
                    "(excludes customer unavailable for field verification, co-applicant unavailable, "
                    "and KYC withdrawals while waiting)."
                ),
                "overlap_note": (
                    "No overlap with slow-channel rules (which count only withdrawals and stalls) "
                    "or with KYC stalls."
                ),
                "product_fix": "Guided document upload with real-time validation and pre-visit checklists.",
                "target_metric": "Invalid/missing document drop-off rate (lower) and KYC stage conversion (higher).",
                "guardrail": f"Credit rejection rate should stay stable (incl. field verification failed). {EARLY_DELINQUENCY_NOTE}",
                "pilot_plan": (
                    f"A/B test on digital and dealership apps (~{sizing['estimated_weeks']} weeks needed "
                    f"at ~{sizing['weekly_inflow']:.0f} KYC apps/week). "
                    f"Sample size: {sizing['sample_per_arm']:,} apps per group ({sizing['total_sample_needed']:,} total) "
                    f"to detect a {sizing['mde_abs_drop'] * 100:.0f} percentage-point drop from the "
                    f"{sizing['baseline_rate'] * 100:.1f}% baseline (80% power, 95% confidence). "
                    "Control group: 50% randomized apps using existing upload flow. "
                    "Treatment group: 50% using guided upload with real-time validation. "
                    "Success measure: statistically significant drop in invalid or missing document drop-offs "
                    "vs. control while keeping credit rejection rate stable."
                ),
                "pilot_sample_per_arm": sizing["sample_per_arm"],
                "pilot_estimated_weeks": sizing["estimated_weeks"],
                "status": "Candidate — requires real A/B test or pilot before launch",
            }
        )

    # 2. KYC Stalls (>= stall_threshold_days idle)
    kyc_stalled = int(kyc["stalled"])
    kyc_stall_share = kyc_stalled / mature_apps if mature_apps > 0 else 0.0
    if mature_apps >= min_n and kyc_stall_share >= kyc_stall_th:
        addr = _count_reason_codes(con, KYC_STALL_ADDRESSABLE_CODES)
        labels = _get_reason_labels(con, KYC_STALL_ADDRESSABLE_CODES)
        recommendations.append(
            {
                "rule_id": "KYC_STALL",
                "problem": "Applications stalling at KYC past the 7-day threshold",
                "evidence": (
                    f"{kyc_stall_share * 100:.1f}% of mature applications are stalled at KYC "
                    f"({kyc_stalled:,} / {mature_apps:,}; threshold: {kyc_stall_th * 100:.0f}%)."
                ),
                "total_applications_lost": kyc_stalled,
                "addressable_applications": addr,
                "addressable_pct_of_channel_mature": None,
                "addressable_reason_codes": KYC_STALL_ADDRESSABLE_CODES,
                "addressable_reason_labels": labels,
                "addressable_explanation": (
                    "Counts mature applications stalled >= 7 days awaiting KYC verification "
                    "(excludes in-progress applications still inside the 7-day window)."
                ),
                "overlap_note": (
                    "Overlaps with slow-channel rules (stalled KYC applications inside dealership or branch "
                    "are also counted there). Does not overlap with KYC drop-offs."
                ),
                "product_fix": "Automated document reminders, SLA queues, and escalation alerts for pending KYC.",
                "target_metric": "Share of mature applications stalled at KYC (lower).",
                "guardrail": f"Credit rejection rate should stay stable (incl. field verification failed). {EARLY_DELINQUENCY_NOTE}",
                "pilot_plan": (
                    "4-week cluster pilot. "
                    "Control group: matched high-volume branches and dealer clusters with manual follow-ups. "
                    "Treatment group: pilot clusters with automated 48-hour/5-day reminders and SLA escalation queues. "
                    "Success measure: reduction in share of mature apps stalled >= 7 days at KYC vs. control."
                ),
                "pilot_sample_per_arm": None,
                "pilot_estimated_weeks": 4,
                "status": "Candidate — requires real A/B test or pilot before launch",
            }
        )

    # 3. Credit Decision Withdrawals (dropped_off while waiting)
    cd = funnel_df[funnel_df["stage_name"] == "credit_decision"].iloc[0]
    cd_mature = int(cd["mature_entrants"])
    cd_withdrawn = int(cd["dropped_off"])
    cd_wd_rate = cd_withdrawn / cd_mature if cd_mature > 0 else 0.0
    if cd_mature >= min_n and cd_wd_rate >= cd_wd_th:
        addr = _count_reason_codes(con, CD_WITHDRAWAL_ADDRESSABLE_CODES)
        labels = _get_reason_labels(con, CD_WITHDRAWAL_ADDRESSABLE_CODES)
        recommendations.append(
            {
                "rule_id": "CREDIT_DECISION_WITHDRAWAL",
                "problem": "Verified applicants withdrawing while waiting during credit review",
                "evidence": (
                    f"{cd_wd_rate * 100:.1f}% of mature credit-decision entrants withdrew "
                    f"({cd_withdrawn:,} / {cd_mature:,}; threshold: {cd_wd_th * 100:.0f}%)."
                ),
                "total_applications_lost": cd_withdrawn,
                "addressable_applications": addr,
                "addressable_pct_of_channel_mature": None,
                "addressable_reason_codes": CD_WITHDRAWAL_ADDRESSABLE_CODES,
                "addressable_reason_labels": labels,
                "addressable_explanation": (
                    "Counts ONLY customers who withdrew or chose another lender while waiting "
                    "at credit decision (excludes credit rejections and stalls)."
                ),
                "overlap_note": (
                    "Overlaps with slow-channel rules (withdrawals during credit review inside dealership "
                    "or branch are also counted there). Separate from credit rejections."
                ),
                "product_fix": "Live status tracking, clear decision ETAs, and delay alerts for underwriters.",
                "target_metric": "Credit-decision withdrawal rate and median credit-decision turnaround time (lower).",
                "guardrail": f"Credit rejection rate should stay stable (incl. field verification failed). {EARLY_DELINQUENCY_NOTE}",
                "pilot_plan": (
                    "4-week randomized queue pilot on dealer and branch credit reviews. "
                    "Control group: 50% of cases processed with current no-ETA workflow. "
                    "Treatment group: 50% receiving live status updates and underwriter SLA alerts. "
                    "Success measure: lower withdrawal rate during credit review and lower median review time vs. control."
                ),
                "pilot_sample_per_arm": None,
                "pilot_estimated_weeks": 4,
                "status": "Candidate — requires real A/B test or pilot before launch",
            }
        )

    # 4. Approved but Not Disbursed (addressable = offer clarity, acceptance & follow-up exits)
    and_apps = int(top["approved_not_disbursed_apps"])
    and_rate = float(top["approved_not_disbursed_rate"]) if pd.notna(top["approved_not_disbursed_rate"]) else 0.0
    mature_credit_passed = int(
        con.execute(
            "SELECT COUNT(DISTINCT application_id) FROM applications "
            "WHERE passed_credit_decision AND final_status != 'in_progress'"
        ).fetchone()[0]
    )
    if mature_credit_passed >= min_n and and_rate >= and_th:
        addr = _count_reason_codes(con, APPROVED_NOT_DISB_ADDRESSABLE_CODES)
        labels = _get_reason_labels(con, APPROVED_NOT_DISB_ADDRESSABLE_CODES)
        recommendations.append(
            {
                "rule_id": "APPROVED_NOT_DISBURSED",
                "problem": "High leakage among approved applications before disbursement",
                "evidence": (
                    f"{and_rate * 100:.1f}% of credit-passed mature applications did not disburse "
                    f"({and_apps:,} / {mature_credit_passed:,}; threshold: {and_th * 100:.0f}%)."
                ),
                "total_applications_lost": and_apps,
                "addressable_applications": addr,
                "addressable_pct_of_channel_mature": None,
                "addressable_reason_codes": APPROVED_NOT_DISB_ADDRESSABLE_CODES,
                "addressable_reason_labels": labels,
                "addressable_explanation": (
                    "Counts ONLY offer-acceptance, competitor-switch, pending-formality, and "
                    "acceptance-stall cases (excludes down payment not arranged, EMI/rate too high, "
                    "loan amount too low, dealer delivery issues, bank mandate failures, and payout stalls)."
                ),
                "overlap_note": (
                    "Partially overlaps with slow-channel rules for customers who chose another lender "
                    "after approval or stalled awaiting offer acceptance."
                ),
                "product_fix": "Clearer offer breakdown, instant sanction summary, and 24-hour follow-up nudges.",
                "target_metric": "Target offer-acceptance leakage rate (lower) and disbursal rate (higher).",
                "guardrail": f"Credit rejection rate should stay stable (incl. field verification failed). {EARLY_DELINQUENCY_NOTE}",
                "pilot_plan": (
                    "4-week A/B test on approved applications. "
                    "Control group: 50% receiving standard sanction message/call. "
                    "Treatment group: 50% receiving simplified offer breakdown and 24-hour follow-up nudges. "
                    "Success measure: lower combined rate of the 4 targeted offer-acceptance reasons and higher disbursal rate vs. control."
                ),
                "pilot_sample_per_arm": None,
                "pilot_estimated_weeks": 4,
                "status": "Candidate — requires real A/B test or pilot before launch",
            }
        )

    # 5. Slow Channel Delay (addressable = customer withdrawals & stalls ONLY)
    valid_tat_ch = channels_df[channels_df["disbursed_median_tat_hours"].notna()].copy()
    if len(valid_tat_ch) >= 2:
        fastest_tat = float(valid_tat_ch["disbursed_median_tat_hours"].min())
        for _, row in valid_tat_ch.iterrows():
            ch_id = str(row["channel_id"])
            ch_name = str(row["channel_name"])
            ch_tat = float(row["disbursed_median_tat_hours"])
            ch_mature = int(row["mature_apps"])
            ch_disb = int(row["disbursed_apps"])
            ch_total_lost = ch_mature - ch_disb
            gap_ratio = ch_tat / fastest_tat if fastest_tat > 0 else 0.0

            if ch_mature >= min_n and ch_tat >= ch_tat_th and gap_ratio >= ch_gap_th:
                addr = _count_reason_codes(con, SLOW_CHANNEL_ADDRESSABLE_CODES, channel_id=ch_id)
                labels = _get_reason_labels(con, SLOW_CHANNEL_ADDRESSABLE_CODES)
                addr_pct = (addr / ch_mature) if ch_mature > 0 else None
                recommendations.append(
                    {
                        "rule_id": f"SLOW_CHANNEL_{ch_id.upper()}",
                        "problem": f"Slow end-to-end turnaround in the {ch_name} channel",
                        "evidence": (
                            f"{ch_name} disbursed-loan median TAT is {ch_tat:.1f} hrs "
                            f"({gap_ratio:.1f}x fastest channel {fastest_tat:.1f} hrs; "
                            f"thresholds: >= {ch_tat_th:.0f} hrs and >= {ch_gap_th:.1f}x). "
                            f"Addressable cases: {addr_pct * 100:.1f}% of {ch_name} mature applications."
                        ),
                        "total_applications_lost": ch_total_lost,
                        "addressable_applications": addr,
                        "addressable_pct_of_channel_mature": addr_pct,
                        "addressable_reason_codes": SLOW_CHANNEL_ADDRESSABLE_CODES,
                        "addressable_reason_labels": labels,
                        "addressable_explanation": (
                            f"Counts ONLY customer withdrawals and stalls (>= 7 days idle) inside {ch_name}. "
                            "Excludes credit rejections, form/document errors, affordability exits, "
                            "dealer delivery issues, and bank mandate failures."
                        ),
                        "overlap_note": (
                            "Overlaps with KYC stalls, credit-review withdrawals, and post-approval "
                            f"switches/acceptance stalls inside the {ch_name} channel."
                        ),
                        "product_fix": f"End-to-end application tracking, stage SLA alerts, and digital handoffs for {ch_name}.",
                        "target_metric": f"{ch_name} disbursed-loan median TAT (lower) and withdrawal + stall rate (lower).",
                        "guardrail": f"Credit rejection rate in {ch_name} should stay stable (incl. field verification failed). {EARLY_DELINQUENCY_NOTE}",
                        "pilot_plan": (
                            f"4–6 week location pilot inside {ch_name}. "
                            f"Control group: matched {ch_name} locations keeping the current manual workflow. "
                            f"Treatment group: pilot locations with stage SLA alerts, tracking, and digital handoffs. "
                            f"Success measure: lower {ch_name} disbursed median TAT and lower combined withdrawal + stall rate vs. control."
                        ),
                        "pilot_sample_per_arm": None,
                        "pilot_estimated_weeks": 6,
                        "status": "Candidate — requires real A/B test or pilot before launch",
                    }
                )

    # Sort descending by addressable_applications, tie-break deterministically by rule_id.
    recommendations.sort(key=lambda r: (-int(r["addressable_applications"]), str(r["rule_id"])))
    for rank, rec in enumerate(recommendations, start=1):
        rec["rank"] = rank
    return recommendations


def run_recommendations(
    config_path: Path = DEFAULT_CONFIG_PATH,
    db_path: Path = DEFAULT_DB_PATH,
    processed_dir: Path = DEFAULT_PROCESSED_DIR,
) -> dict[str, Any]:
    """Load config thresholds, evaluate rules against DuckDB, and export outputs."""
    cfg = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    rec_cfg = cfg.get("recommendations", {})
    disclaimer = str(cfg.get("synthetic_disclaimer", ""))

    con = duckdb.connect(str(db_path), read_only=True)
    try:
        items = evaluate_recommendations(con, rec_cfg)
        meta = con.execute(
            "SELECT snapshot_at, stall_threshold_days, seed FROM pipeline_metadata WHERE run_id = 1"
        ).fetchone()
    finally:
        con.close()

    processed_dir.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "rank_by": "addressable_applications",
        "overlap_warning": OVERLAP_WARNING,
        "addressable_disclaimer": ADDRESSABLE_DISCLAIMER,
        "early_delinquency_note": EARLY_DELINQUENCY_NOTE,
        "synthetic_disclaimer": disclaimer,
        "snapshot_at": str(meta[0]),
        "stall_threshold_days": float(meta[1]),
        "seed": int(meta[2]),
        "triggered_count": len(items),
        "empty_state_message": (
            None
            if items
            else "No configured bottleneck thresholds were breached in this synthetic run."
        ),
        "recommendations": items,
    }

    (processed_dir / "recommendations.json").write_text(
        json.dumps(payload, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    csv_rows = [
        {
            **{
                k: v
                for k, v in item.items()
                if k not in ("addressable_reason_codes", "addressable_reason_labels")
            },
            "addressable_reason_codes": ", ".join(item["addressable_reason_codes"]),
            "addressable_reason_labels": "; ".join(item["addressable_reason_labels"]),
        }
        for item in items
    ]
    cols = [
        "rank", "rule_id", "problem", "evidence",
        "total_applications_lost", "addressable_applications",
        "addressable_pct_of_channel_mature",
        "addressable_reason_codes", "addressable_reason_labels",
        "addressable_explanation", "overlap_note",
        "product_fix", "target_metric", "guardrail", "pilot_plan",
        "pilot_sample_per_arm", "pilot_estimated_weeks", "status",
    ]
    rec_df = pd.DataFrame(csv_rows, columns=cols)
    rec_df.to_csv(processed_dir / "recommendations.csv", index=False, encoding="utf-8")
    rec_df.to_parquet(processed_dir / "recommendations.parquet", index=False)
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate evidence-gated product recommendations.")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--processed-dir", type=Path, default=DEFAULT_PROCESSED_DIR)
    args = parser.parse_args()

    payload = run_recommendations(args.config, args.db_path, args.processed_dir)
    print(f"Triggered {payload['triggered_count']} recommendation(s) ranked by addressable_applications.")
    print(f"NOTE: {payload['overlap_warning']}")
    print(f"NOTE: {payload['addressable_disclaimer']}")


if __name__ == "__main__":
    main()
