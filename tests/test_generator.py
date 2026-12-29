"""Phase 1 tests for synthetic dataset generation and raw data invariants."""

from __future__ import annotations

import copy
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from src.generate_data import (
    apply_vehicle_type_adjustments,
    apply_waiting_time_dropoff,
    classify_open_status,
    generate_dataset,
    load_config,
    validate_config,
)
from src.validate_data import validate_raw_dataset

CONFIG_PATH = Path("config/simulation_config.yaml")


@pytest.fixture
def base_cfg() -> dict:
    return load_config(CONFIG_PATH)


def test_default_config_valid(base_cfg: dict) -> None:
    validate_config(base_cfg)


def test_config_rejects_bad_probability_sum(base_cfg: dict) -> None:
    bad = copy.deepcopy(base_cfg)
    bad["stage_transition_probs"]["dealer"]["kyc"]["dropped_off"] += 0.15
    with pytest.raises(ValueError, match="sum to"):
        validate_config(bad)


def test_config_rejects_negative_wait_strength(base_cfg: dict) -> None:
    bad = copy.deepcopy(base_cfg)
    bad["waiting_time_dropoff"]["strength"] = -0.1
    with pytest.raises(ValueError, match="strength"):
        validate_config(bad)


def test_config_rejects_invalid_stall_threshold(base_cfg: dict) -> None:
    bad = copy.deepcopy(base_cfg)
    bad["simulation"]["stall_threshold_days"] = 0
    with pytest.raises(ValueError, match="stall_threshold_days"):
        validate_config(bad)


def test_config_rejects_missing_reason_mapping(base_cfg: dict) -> None:
    bad = copy.deepcopy(base_cfg)
    bad["stage_reasons"] = [
        r for r in bad["stage_reasons"] if r["code"] != "CD_WITHDREW_WAIT"
    ]
    with pytest.raises(ValueError, match="Missing reason mapping"):
        validate_config(bad)


def test_config_rejects_bad_vehicle_adjustment(base_cfg: dict) -> None:
    bad = copy.deepcopy(base_cfg)
    bad["vehicle_type_adjustments"]["commercial_vehicle"]["kyc"]["tat_multiplier"] = 0
    with pytest.raises(ValueError, match="tat_multiplier"):
        validate_config(bad)


def test_config_rejects_inverted_dates(base_cfg: dict) -> None:
    bad = copy.deepcopy(base_cfg)
    bad["simulation"]["date_window"]["start_date"] = "2026-07-01T00:00:00"
    with pytest.raises(ValueError, match="start_date"):
        validate_config(bad)


def test_vehicle_type_adjustment_math() -> None:
    base = {"completed": 0.70, "dropped_off": 0.23, "open": 0.07}
    deltas = {"dropped_off": 0.04, "open": 0.03}
    adj = apply_vehicle_type_adjustments(base, deltas)
    assert adj["completed"] == pytest.approx(0.63)
    assert adj["dropped_off"] == pytest.approx(0.27)
    assert adj["open"] == pytest.approx(0.10)
    assert sum(adj.values()) == pytest.approx(1.0)


def test_waiting_time_dropoff_monotonic_and_zero_strength() -> None:
    probs = {"completed": 0.70, "dropped_off": 0.20, "open": 0.10}
    unchanged, clamped = apply_waiting_time_dropoff(
        probs, wait_hours=96.0, strength=0.0, ref_wait_hours=24.0, max_dropoff_prob=0.85
    )
    assert not clamped
    assert unchanged == pytest.approx(probs)

    short_p, _ = apply_waiting_time_dropoff(
        probs, wait_hours=12.0, strength=0.5, ref_wait_hours=24.0, max_dropoff_prob=0.85
    )
    long_p, _ = apply_waiting_time_dropoff(
        probs, wait_hours=72.0, strength=0.5, ref_wait_hours=24.0, max_dropoff_prob=0.85
    )
    assert short_p["dropped_off"] == pytest.approx(0.20)
    assert long_p["dropped_off"] > short_p["dropped_off"]
    assert sum(long_p.values()) == pytest.approx(1.0)


def test_open_status_exact_7_day_boundary() -> None:
    snap = datetime(2026, 6, 30, 23, 59, 59)
    assert classify_open_status(snap - timedelta(days=6, hours=23, minutes=59), snap, 7) == "in_progress"
    assert classify_open_status(snap - timedelta(days=7), snap, 7) == "stalled"
    assert classify_open_status(snap - timedelta(days=10), snap, 7) == "stalled"


def test_seed_determinism_and_variation(base_cfg: dict) -> None:
    cfg_small = copy.deepcopy(base_cfg)
    cfg_small["simulation"]["n_applications"] = 200

    tables_a, _ = generate_dataset(cfg_small, output_dir=None)
    tables_b, _ = generate_dataset(cfg_small, output_dir=None)
    for name in ("applications", "stage_events", "channels", "stage_reasons"):
        pd.testing.assert_frame_equal(tables_a[name], tables_b[name])

    cfg_other = copy.deepcopy(cfg_small)
    cfg_other["simulation"]["seed"] = 99
    tables_c, _ = generate_dataset(cfg_other, output_dir=None)
    assert not tables_a["applications"].equals(tables_c["applications"])


def test_snapshot_cutoff_forces_late_stages_open(base_cfg: dict) -> None:
    # Start all applications 1 hour before snapshot_at with no "open" base prob:
    # any stage lasting > 1 hour MUST stay open (in_progress), never > snapshot_at.
    cfg_cutoff = copy.deepcopy(base_cfg)
    cfg_cutoff["simulation"]["n_applications"] = 100
    cfg_cutoff["simulation"]["date_window"]["start_date"] = "2026-06-30T22:59:59"
    cfg_cutoff["simulation"]["date_window"]["end_date"] = "2026-06-30T23:59:59"
    cfg_cutoff["simulation"]["snapshot_at"] = "2026-06-30T23:59:59"

    tables, meta = generate_dataset(cfg_cutoff, output_dir=None)
    snap = pd.Timestamp(meta["snapshot_at"])
    apps = tables["applications"]
    events = tables["stage_events"]

    assert (apps["applied_at"] <= snap).all()
    assert (apps["closed_at"].dropna() <= snap).all()
    assert (events["entered_at"] <= snap).all()
    assert (events["exited_at"].dropna() <= snap).all()
    assert meta["cutoff_forced_open_events"] > 0
    assert (apps["final_status"] == "in_progress").sum() > 0

    errors = validate_raw_dataset(tables, meta, expected_apps=100, require_full_coverage=False)
    assert errors == []


def test_full_10k_run_invariants_and_new_outcomes(base_cfg: dict) -> None:
    tables, meta = generate_dataset(base_cfg, output_dir=None)
    errors = validate_raw_dataset(tables, meta, expected_apps=10000, require_full_coverage=True)
    assert errors == [], f"Validation errors: {errors}"

    apps = tables["applications"]
    events = tables["stage_events"]

    # Confirm in_progress and stalled are both populated (snapshot_at == end_date)
    assert (apps["final_status"] == "in_progress").sum() > 0
    assert (apps["final_status"] == "stalled").sum() > 0

    # Confirm credit_decision has both withdrawn (dropped_off) and field-verification rejection
    cd_events = events[events["stage_name"] == "credit_decision"]
    assert (cd_events["stage_status"] == "dropped_off").sum() > 0
    assert (cd_events["reason_code"] == "CD_FIELD_VERIFICATION_FAILED").sum() > 0

    # Confirm KYC has customer unavailable for field verification and no old KYC_FIELD_VERIFICATION_FAILED
    kyc_events = events[events["stage_name"] == "kyc"]
    assert (kyc_events["reason_code"] == "KYC_CUST_UNAVAILABLE_FIELD_VERIF").sum() > 0
    assert (events["reason_code"] == "KYC_FIELD_VERIFICATION_FAILED").sum() == 0

    # Confirm new approval drop-off reasons appear
    apr_reasons = set(events.loc[events["stage_name"] == "approval", "reason_code"].dropna())
    assert {
        "APR_DOWN_PAYMENT_NOT_ARRANGED",
        "APR_EMI_OR_RATE_TOO_HIGH",
        "APR_LOAN_AMOUNT_TOO_LOW",
    }.issubset(apr_reasons)
