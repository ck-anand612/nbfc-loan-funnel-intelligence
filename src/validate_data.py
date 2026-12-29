"""Raw data & state-machine invariant validator for NBFC Loan Funnel Intelligence.

Checks all MVP P0 invariants documented in DOC/edge-case.md and exits with
non-zero status if any check fails.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd

DEFAULT_RAW_DIR = Path("data/raw")
ALLOWED_STAGES = ["application", "kyc", "credit_decision", "approval", "disbursement"]
STAGE_ORDER_MAP = {name: i + 1 for i, name in enumerate(ALLOWED_STAGES)}
ALLOWED_CHANNELS = {"dealer", "branch", "digital"}
ALLOWED_VEHICLE_TYPES = {"car", "commercial_vehicle"}
ALLOWED_STAGE_STATUSES = {"completed", "dropped_off", "rejected", "stalled", "in_progress"}
ALLOWED_FINAL_STATUSES = {"disbursed", "dropped_off", "rejected", "stalled", "in_progress"}


def load_raw_tables(raw_dir: Path = DEFAULT_RAW_DIR) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    """Load generated raw CSV tables and metadata from disk."""
    required = [
        "channels.csv",
        "stage_reasons.csv",
        "applications.csv",
        "stage_events.csv",
        "generation_metadata.json",
    ]
    missing = [name for name in required if not (raw_dir / name).exists()]
    if missing:
        raise FileNotFoundError(
            f"Missing raw files in '{raw_dir}': {missing}. Run 'python src/generate_data.py' first."
        )

    channels = pd.read_csv(raw_dir / "channels.csv", encoding="utf-8")
    reasons = pd.read_csv(raw_dir / "stage_reasons.csv", encoding="utf-8")
    apps = pd.read_csv(
        raw_dir / "applications.csv",
        encoding="utf-8",
        keep_default_na=True,
        parse_dates=["applied_at", "closed_at"],
    )
    events = pd.read_csv(
        raw_dir / "stage_events.csv",
        encoding="utf-8",
        keep_default_na=True,
        parse_dates=["entered_at", "exited_at"],
    )
    meta = json.loads((raw_dir / "generation_metadata.json").read_text(encoding="utf-8"))

    tables = {
        "channels": channels,
        "stage_reasons": reasons,
        "applications": apps,
        "stage_events": events,
    }
    return tables, meta


def validate_raw_dataset(
    tables: dict[str, pd.DataFrame],
    meta: dict[str, Any],
    expected_apps: int | None = None,
    require_full_coverage: bool = True,
) -> list[str]:
    """Validate all MVP P0 invariants. Returns a list of error strings (empty = valid)."""
    errors: list[str] = []

    channels = tables["channels"]
    reasons = tables["stage_reasons"]
    apps = tables["applications"].copy()
    events = tables["stage_events"].copy()

    # Ensure datetime columns are parsed even when passed directly in memory.
    for col in ("applied_at", "closed_at"):
        apps[col] = pd.to_datetime(apps[col], errors="coerce")
    for col in ("entered_at", "exited_at"):
        events[col] = pd.to_datetime(events[col], errors="coerce")

    snapshot_at = pd.Timestamp(meta["snapshot_at"])
    stall_threshold_days = float(meta["stall_threshold_days"])

    # 1. Volume & uniqueness checks
    if expected_apps is not None and len(apps) != expected_apps:
        errors.append(f"Expected {expected_apps} applications, found {len(apps)}.")
    if apps["application_id"].isna().any() or apps["application_id"].duplicated().any():
        errors.append("application_id contains nulls or duplicates.")
    if events["event_id"].isna().any() or events["event_id"].duplicated().any():
        errors.append("event_id contains nulls or duplicates.")
    if events.duplicated(subset=["application_id", "stage_order"]).any():
        errors.append("Duplicate (application_id, stage_order) found in stage_events.")

    # 2. Empty-string check on nullable string columns (EC-DB-04)
    for col in ("terminal_reason_code",):
        if (apps[col].dropna().astype(str) == "").any():
            errors.append(f"applications.{col} contains empty string '' instead of NULL.")
    for col in ("reason_code",):
        if (events[col].dropna().astype(str) == "").any():
            errors.append(f"stage_events.{col} contains empty string '' instead of NULL.")

    # 3. Domain enum checks
    if not set(apps["channel_id"].unique()).issubset(ALLOWED_CHANNELS):
        errors.append(f"Invalid channel_id values: {set(apps['channel_id'].unique()) - ALLOWED_CHANNELS}")
    if not set(apps["vehicle_type"].unique()).issubset(ALLOWED_VEHICLE_TYPES):
        errors.append(f"Invalid vehicle_type values: {set(apps['vehicle_type'].unique()) - ALLOWED_VEHICLE_TYPES}")
    if not set(apps["final_status"].unique()).issubset(ALLOWED_FINAL_STATUSES):
        errors.append(f"Invalid final_status values: {set(apps['final_status'].unique()) - ALLOWED_FINAL_STATUSES}")
    if not set(events["stage_name"].unique()).issubset(set(ALLOWED_STAGES)):
        errors.append(f"Invalid stage_name values in stage_events.")
    if not set(events["stage_status"].unique()).issubset(ALLOWED_STAGE_STATUSES):
        errors.append(f"Invalid stage_status values in stage_events.")
    if (apps["loan_amount_inr"] <= 0).any():
        errors.append("Found non-positive loan_amount_inr.")

    # 4. Referential integrity
    app_id_set = set(apps["application_id"])
    ch_id_set = set(channels["channel_id"])
    if not set(apps["channel_id"]).issubset(ch_id_set):
        errors.append("applications.channel_id references unknown channel.")
    if not set(events["application_id"]).issubset(app_id_set):
        errors.append("stage_events.application_id references unknown application.")
    if len(set(events["application_id"])) != len(app_id_set):
        errors.append("Some applications have zero stage_events.")

    reason_lookup = reasons.set_index("reason_code")[["stage_name", "outcome_type"]].to_dict("index")
    non_null_reasons = events[events["reason_code"].notna()]
    invalid_reason_codes = set(non_null_reasons["reason_code"]) - set(reason_lookup.keys())
    if invalid_reason_codes:
        errors.append(f"Unknown reason_code values: {sorted(invalid_reason_codes)}")
    else:
        bad_reason_map = non_null_reasons.apply(
            lambda r: (
                reason_lookup[r["reason_code"]]["stage_name"] != r["stage_name"]
                or reason_lookup[r["reason_code"]]["outcome_type"] != r["stage_status"]
            ),
            axis=1,
        )
        if bad_reason_map.any():
            errors.append(f"{int(bad_reason_map.sum())} stage_events have mismatched reason_code stage/outcome.")

    # 5. Reason completeness (EC-GEN-06)
    no_reason_statuses = {"completed", "in_progress"}
    should_be_null = events["stage_status"].isin(no_reason_statuses)
    if events.loc[should_be_null, "reason_code"].notna().any():
        errors.append("completed or in_progress events must have NULL reason_code.")
    if events.loc[~should_be_null, "reason_code"].isna().any():
        errors.append("dropped_off, rejected, and stalled events must have non-null reason_code.")

    # 6. Hard snapshot_at cutoff rule: NO timestamp > snapshot_at (EC-GEN-05)
    if (apps["applied_at"].isna()).any():
        errors.append("applications.applied_at contains NULL values.")
    if (apps["applied_at"] > snapshot_at).any():
        errors.append("Found applications.applied_at > snapshot_at.")
    if (apps["closed_at"].dropna() > snapshot_at).any():
        errors.append("Found applications.closed_at > snapshot_at.")
    if (events["entered_at"].isna()).any():
        errors.append("stage_events.entered_at contains NULL values.")
    if (events["entered_at"] > snapshot_at).any():
        errors.append("Found stage_events.entered_at > snapshot_at.")
    if (events["exited_at"].dropna() > snapshot_at).any():
        errors.append("Found stage_events.exited_at > snapshot_at.")

    # 7. Open vs closed event null integrity & 7-day boundary parity (EC-GEN-04, EC-GEN-05)
    open_mask = events["stage_status"].isin({"stalled", "in_progress"})
    closed_events = events[~open_mask]
    open_events = events[open_mask]

    if open_events["exited_at"].notna().any() or open_events["stage_tat_hours"].notna().any():
        errors.append("Open (stalled/in_progress) events must have NULL exited_at and stage_tat_hours.")
    if closed_events["exited_at"].isna().any() or closed_events["stage_tat_hours"].isna().any():
        errors.append("Closed events must have non-null exited_at and stage_tat_hours.")
    if (closed_events["exited_at"] < closed_events["entered_at"]).any():
        errors.append("Found closed event with exited_at < entered_at.")
    if (closed_events["stage_tat_hours"] < 0).any():
        errors.append("Found negative stage_tat_hours.")

    if len(open_events) > 0:
        idle_days = (snapshot_at - open_events["entered_at"]).dt.total_seconds() / 86400.0
        expected_status = idle_days.apply(lambda d: "stalled" if d >= stall_threshold_days else "in_progress")
        if (open_events["stage_status"] != expected_status).any():
            n_bad = int((open_events["stage_status"] != expected_status).sum())
            errors.append(f"{n_bad} open events violate the {stall_threshold_days}-day stalled/in_progress boundary.")

    app_open_mask = apps["final_status"].isin({"stalled", "in_progress"})
    if apps.loc[app_open_mask, "closed_at"].notna().any() or apps.loc[app_open_mask, "total_tat_hours"].notna().any():
        errors.append("Open applications must have NULL closed_at and total_tat_hours.")
    if apps.loc[~app_open_mask, "closed_at"].isna().any() or apps.loc[~app_open_mask, "total_tat_hours"].isna().any():
        errors.append("Closed applications must have non-null closed_at and total_tat_hours.")
    if (apps.loc[~app_open_mask, "total_tat_hours"] < 0).any():
        errors.append("Found negative total_tat_hours.")

    # 8. Stage name/order match & sequential integrity (EC-GEN-01, EC-GEN-02)
    expected_orders = events["stage_name"].map(STAGE_ORDER_MAP)
    if (events["stage_order"] != expected_orders).any():
        errors.append("stage_order does not match stage_name.")

    events_sorted = events.sort_values(["application_id", "stage_order"]).reset_index(drop=True)
    # Check sequential stage numbers and no stage skipping
    prev_app = events_sorted["application_id"].shift(1)
    prev_order = events_sorted["stage_order"].shift(1)
    prev_status = events_sorted["stage_status"].shift(1)
    prev_exit = events_sorted["exited_at"].shift(1)

    same_app = events_sorted["application_id"] == prev_app
    first_of_app = ~same_app
    if (events_sorted.loc[first_of_app, "stage_order"] != 1).any():
        errors.append("Some applications do not start at stage_order = 1.")
    if (events_sorted.loc[same_app, "stage_order"] != (prev_order.loc[same_app] + 1)).any():
        errors.append("Detected stage skipping or non-contiguous stage_order.")
    if (prev_status.loc[same_app] != "completed").any():
        errors.append("Detected transition following a non-completed stage event.")
    if (events_sorted.loc[same_app, "entered_at"] < prev_exit.loc[same_app]).any():
        errors.append("Detected non-monotonic handoff timestamp (entered_at < previous exited_at).")

    # 9. applications summary parity with last stage_event (EC-GEN-08, EC-GEN-11)
    last_events = events_sorted.groupby("application_id", as_index=False).last()
    merged = apps.merge(last_events, on="application_id", suffixes=("_app", "_evt"))
    if (merged["final_stage"] != merged["stage_name"]).any():
        errors.append("applications.final_stage does not match last stage_event.stage_name.")

    expected_final_status = merged.apply(
        lambda r: "disbursed" if (r["stage_order"] == 5 and r["stage_status"] == "completed") else r["stage_status"],
        axis=1,
    )
    if (merged["final_status"] != expected_final_status).any():
        errors.append("applications.final_status does not match last stage_event outcome.")

    # Reason parity
    rc_mismatch = merged["terminal_reason_code"].fillna("__NULL__") != merged["reason_code"].fillna("__NULL__")
    if rc_mismatch.any():
        errors.append("applications.terminal_reason_code does not match last stage_event.reason_code.")

    # passed_credit_decision & is_approved_not_disbursed parity
    passed_cd_ids = set(
        events.loc[(events["stage_name"] == "credit_decision") & (events["stage_status"] == "completed"), "application_id"]
    )
    expected_passed_cd = apps["application_id"].isin(passed_cd_ids)
    if (apps["passed_credit_decision"].astype(bool) != expected_passed_cd).any():
        errors.append("applications.passed_credit_decision does not match credit_decision completed events.")

    expected_and = expected_passed_cd & ~apps["final_status"].isin({"disbursed", "in_progress"})
    if (apps["is_approved_not_disbursed"].astype(bool) != expected_and).any():
        errors.append("applications.is_approved_not_disbursed does not match definition.")

    # 10. Funnel monotonicity
    for k in range(1, 5):
        entrants_k = events.loc[events["stage_order"] == k, "application_id"].nunique()
        completed_k = events.loc[
            (events["stage_order"] == k) & (events["stage_status"] == "completed"), "application_id"
        ].nunique()
        entrants_next = events.loc[events["stage_order"] == k + 1, "application_id"].nunique()
        if not (entrants_next <= completed_k <= entrants_k):
            errors.append(
                f"Funnel monotonicity violated at stage {k}: "
                f"entrants={entrants_k}, completed={completed_k}, next_entrants={entrants_next}"
            )

    # 11. Full-run coverage & open-status checks
    if require_full_coverage:
        if set(apps["channel_id"].unique()) != ALLOWED_CHANNELS:
            errors.append("Not all 3 channels have applications.")
        if set(apps["vehicle_type"].unique()) != ALLOWED_VEHICLE_TYPES:
            errors.append("Not all vehicle types have applications.")
        if set(events["stage_name"].unique()) != set(ALLOWED_STAGES):
            errors.append("Not all 5 stages have events.")
        if (apps["final_status"] == "in_progress").sum() == 0:
            errors.append("Expected > 0 in_progress applications on full run with snapshot_at = end_date.")
        if (apps["final_status"] == "stalled").sum() == 0:
            errors.append("Expected > 0 stalled applications on full run.")

    return errors


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate raw synthetic NBFC loan funnel dataset.")
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR, help="Directory with raw CSVs.")
    args = parser.parse_args()

    tables, meta = load_raw_tables(args.raw_dir)
    errors = validate_raw_dataset(
        tables,
        meta,
        expected_apps=meta.get("n_applications"),
        require_full_coverage=True,
    )
    if errors:
        print("VALIDATION FAILED:")
        for err in errors:
            print(f"  - {err}")
        sys.exit(1)

    apps = tables["applications"]
    events = tables["stage_events"]
    print(f"VALIDATION PASSED: {len(apps):,} applications, {len(events):,} stage events.")
    print(
        f"  snapshot_at={meta['snapshot_at']} | stall_threshold_days={meta['stall_threshold_days']} "
        f"| in_progress={(apps['final_status'] == 'in_progress').sum():,} "
        f"| stalled={(apps['final_status'] == 'stalled').sum():,}"
    )


if __name__ == "__main__":
    main()
