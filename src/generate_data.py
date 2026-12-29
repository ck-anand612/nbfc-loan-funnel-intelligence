"""Synthetic vehicle-loan funnel data generator for NBFC Loan Funnel Intelligence.

Reads all assumptions exclusively from config/simulation_config.yaml and writes
reproducible raw CSVs plus generation_metadata.json to data/raw/.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

ALLOWED_STAGES = ["application", "kyc", "credit_decision", "approval", "disbursement"]
ALLOWED_CHANNELS = {"dealer", "branch", "digital"}
ALLOWED_VEHICLE_TYPES = {"car", "commercial_vehicle"}
ALLOWED_OUTCOMES = {"completed", "dropped_off", "rejected", "open"}
ALLOWED_REASON_OUTCOMES = {"dropped_off", "rejected", "stalled"}

DEFAULT_CONFIG_PATH = Path("config/simulation_config.yaml")
DEFAULT_OUTPUT_DIR = Path("data/raw")
PROB_TOL = 1e-6


def load_config(config_path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    """Load YAML configuration using explicit UTF-8 encoding."""
    raw_text = config_path.read_text(encoding="utf-8")
    cfg = yaml.safe_load(raw_text)
    if not isinstance(cfg, dict):
        raise ValueError("Configuration file must parse to a YAML mapping.")
    return cfg


def compute_config_hash(config_path: Path = DEFAULT_CONFIG_PATH) -> str:
    """Compute SHA-256 hash of the configuration file contents."""
    return hashlib.sha256(config_path.read_bytes()).hexdigest()


def validate_config(cfg: dict[str, Any]) -> None:
    """Validate all P0 configuration invariants (EC-CFG-01..04, 07..09)."""
    required_top_keys = {
        "synthetic_disclaimer",
        "simulation",
        "channels",
        "vehicle_types",
        "stages",
        "waiting_time_dropoff",
        "stage_tat_lognormal",
        "stage_transition_probs",
        "vehicle_type_adjustments",
        "stage_reasons",
    }
    missing = required_top_keys - set(cfg.keys())
    if missing:
        raise ValueError(f"Missing required config keys: {sorted(missing)}")

    sim = cfg["simulation"]
    n_apps = sim.get("n_applications")
    seed = sim.get("seed")
    stall_days = sim.get("stall_threshold_days")
    max_tat_hours = sim.get("max_stage_tat_hours", 720.0)
    handoff_gap_max = sim.get("handoff_gap_minutes_max", 0)

    if not isinstance(n_apps, int) or isinstance(n_apps, bool) or n_apps < 1:
        raise ValueError(f"simulation.n_applications must be an integer >= 1, got {n_apps!r}")
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise ValueError(f"simulation.seed must be an integer, got {seed!r}")
    if not isinstance(stall_days, (int, float)) or isinstance(stall_days, bool) or stall_days <= 0:
        raise ValueError(f"simulation.stall_threshold_days must be > 0, got {stall_days!r}")
    if not isinstance(max_tat_hours, (int, float)) or max_tat_hours <= 0:
        raise ValueError(f"simulation.max_stage_tat_hours must be > 0, got {max_tat_hours!r}")
    if not isinstance(handoff_gap_max, (int, float)) or handoff_gap_max < 0:
        raise ValueError(f"simulation.handoff_gap_minutes_max must be >= 0, got {handoff_gap_max!r}")

    start_dt = datetime.fromisoformat(sim["date_window"]["start_date"])
    end_dt = datetime.fromisoformat(sim["date_window"]["end_date"])
    snapshot_dt = datetime.fromisoformat(sim["snapshot_at"])
    if not (start_dt <= end_dt <= snapshot_dt):
        raise ValueError("Require start_date <= end_date <= snapshot_at.")

    # Validate channels
    channels = cfg["channels"]
    if not channels or set(channels.keys()) != ALLOWED_CHANNELS:
        raise ValueError(f"channels must be exactly {sorted(ALLOWED_CHANNELS)}, got {sorted(channels.keys())}")
    ch_shares = [v["share"] for v in channels.values()]
    if any(not (0.0 <= s <= 1.0) for s in ch_shares) or abs(sum(ch_shares) - 1.0) > PROB_TOL:
        raise ValueError(f"Channel shares must be in [0, 1] and sum to 1.0, got sum={sum(ch_shares)}")

    # Validate vehicle types
    vehicle_types = cfg["vehicle_types"]
    if not vehicle_types or set(vehicle_types.keys()) != ALLOWED_VEHICLE_TYPES:
        raise ValueError(
            f"vehicle_types must be exactly {sorted(ALLOWED_VEHICLE_TYPES)}, got {sorted(vehicle_types.keys())}"
        )
    vt_shares = [v["share"] for v in vehicle_types.values()]
    if any(not (0.0 <= s <= 1.0) for s in vt_shares) or abs(sum(vt_shares) - 1.0) > PROB_TOL:
        raise ValueError(f"Vehicle type shares must be in [0, 1] and sum to 1.0, got sum={sum(vt_shares)}")
    for vt, info in vehicle_types.items():
        lo = info["loan_amount_inr"]["min"]
        hi = info["loan_amount_inr"]["max"]
        if not (0 < lo <= hi):
            raise ValueError(f"Invalid loan_amount_inr bounds for {vt}: min={lo}, max={hi}")

    # Validate stages
    stages = cfg["stages"]
    stage_names = [s["name"] for s in stages]
    stage_orders = [s["order"] for s in stages]
    if stage_names != ALLOWED_STAGES or stage_orders != [1, 2, 3, 4, 5]:
        raise ValueError(f"stages must follow exact order {ALLOWED_STAGES} (1..5).")

    # Validate waiting-time drop-off config (EC-CFG-07)
    wtd = cfg["waiting_time_dropoff"]
    strength = wtd.get("strength", 0.0)
    max_drop = wtd.get("max_dropoff_prob", 0.85)
    if strength < 0:
        raise ValueError(f"waiting_time_dropoff.strength must be >= 0, got {strength}")
    if not (0.0 <= max_drop <= 1.0):
        raise ValueError(f"waiting_time_dropoff.max_dropoff_prob must be in [0, 1], got {max_drop}")
    overrides = wtd.get("stage_strength_overrides", {})
    for st, val in overrides.items():
        if st not in ALLOWED_STAGES:
            raise ValueError(f"Unknown stage in stage_strength_overrides: {st}")
        if val < 0:
            raise ValueError(f"stage_strength_overrides.{st} must be >= 0, got {val}")
    for st in ALLOWED_STAGES:
        ref = wtd["ref_wait_hours"].get(st)
        if ref is None or ref <= 0:
            raise ValueError(f"waiting_time_dropoff.ref_wait_hours.{st} must be > 0, got {ref}")

    # Validate TAT log-normal parameters
    for st in ALLOWED_STAGES:
        for ch in channels:
            params = cfg["stage_tat_lognormal"][st][ch]
            if params["sigma"] <= 0:
                raise ValueError(f"stage_tat_lognormal.{st}.{ch}.sigma must be > 0")

    # Validate reason taxonomy & weights
    reason_groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    seen_codes: set[str] = set()
    for r in cfg["stage_reasons"]:
        code = r["code"]
        st = r["stage_name"]
        ot = r["outcome_type"]
        weight = r["weight"]
        if code in seen_codes:
            raise ValueError(f"Duplicate reason code: {code}")
        seen_codes.add(code)
        if st not in ALLOWED_STAGES:
            raise ValueError(f"Invalid stage_name {st!r} in reason {code}")
        if ot not in ALLOWED_REASON_OUTCOMES:
            raise ValueError(f"Invalid outcome_type {ot!r} in reason {code}")
        if not (0.0 < weight <= 1.0):
            raise ValueError(f"Reason weight for {code} must be in (0, 1], got {weight}")
        reason_groups.setdefault((st, ot), []).append(r)

    for key, items in reason_groups.items():
        w_sum = sum(x["weight"] for x in items)
        if abs(w_sum - 1.0) > PROB_TOL:
            raise ValueError(f"Reason weights for {key} must sum to 1.0, got {w_sum}")

    # Validate channel baseline transition probs & reason coverage
    probs_cfg = cfg["stage_transition_probs"]
    if set(probs_cfg.keys()) != ALLOWED_CHANNELS:
        raise ValueError("stage_transition_probs must cover exactly dealer, branch, digital.")
    for ch, st_map in probs_cfg.items():
        for st in ALLOWED_STAGES:
            p_vec = st_map[st]
            unknown_outcomes = set(p_vec.keys()) - ALLOWED_OUTCOMES
            if unknown_outcomes:
                raise ValueError(f"Unknown outcomes in {ch}.{st}: {sorted(unknown_outcomes)}")
            if "completed" not in p_vec:
                raise ValueError(f"Missing 'completed' outcome in {ch}.{st}")
            if any(not (0.0 <= p <= 1.0) for p in p_vec.values()):
                raise ValueError(f"Probabilities out of [0, 1] in {ch}.{st}: {p_vec}")
            if abs(sum(p_vec.values()) - 1.0) > PROB_TOL:
                raise ValueError(f"Probabilities in {ch}.{st} sum to {sum(p_vec.values())}, expected 1.0")
            for outcome, p in p_vec.items():
                if outcome in ("dropped_off", "rejected") and p > 0:
                    if (st, outcome) not in reason_groups:
                        raise ValueError(f"Missing reason mapping for reachable outcome ({st}, {outcome})")
                if outcome == "open" and p > 0:
                    if (st, "stalled") not in reason_groups:
                        raise ValueError(f"Missing stalled reason mapping for stage {st}")

    # Validate vehicle_type_adjustments (EC-CFG-09)
    vta = cfg["vehicle_type_adjustments"]
    if set(vta.keys()) != ALLOWED_VEHICLE_TYPES:
        raise ValueError("vehicle_type_adjustments must cover exactly car and commercial_vehicle.")
    for vt, st_map in vta.items():
        for st in ALLOWED_STAGES:
            adj = st_map[st]
            mult = adj.get("tat_multiplier")
            if not isinstance(mult, (int, float)) or mult <= 0:
                raise ValueError(f"vehicle_type_adjustments.{vt}.{st}.tat_multiplier must be > 0")
            deltas = adj.get("prob_deltas", {})
            for ch in channels:
                base = probs_cfg[ch][st]
                expected_keys = set(base.keys()) - {"completed"}
                if set(deltas.keys()) != expected_keys:
                    raise ValueError(
                        f"vehicle_type_adjustments.{vt}.{st}.prob_deltas keys {sorted(deltas.keys())} "
                        f"must match {sorted(expected_keys)}"
                    )
                adjusted = apply_vehicle_type_adjustments(base, deltas)
                if any(not (0.0 <= p <= 1.0) for p in adjusted.values()):
                    raise ValueError(f"Adjusted probs out of [0, 1] for {vt}.{ch}.{st}: {adjusted}")
                if abs(sum(adjusted.values()) - 1.0) > PROB_TOL:
                    raise ValueError(f"Adjusted probs sum != 1.0 for {vt}.{ch}.{st}: {adjusted}")


def apply_vehicle_type_adjustments(
    base_probs: dict[str, float],
    prob_deltas: dict[str, float],
) -> dict[str, float]:
    """Apply additive vehicle-type probability deltas on top of channel baseline.

    `completed` absorbs `-sum(prob_deltas)` so the vector remains valid.
    Raises ValueError if any resulting probability falls outside [0, 1].
    """
    adjusted: dict[str, float] = {}
    delta_sum = 0.0
    for outcome, base_p in base_probs.items():
        if outcome == "completed":
            continue
        delta = prob_deltas.get(outcome, 0.0)
        new_p = base_p + delta
        if new_p < -PROB_TOL or new_p > 1.0 + PROB_TOL:
            raise ValueError(
                f"Outcome '{outcome}' adjusted probability {new_p:.6f} is outside [0, 1]."
            )
        adjusted[outcome] = max(0.0, min(1.0, new_p))
        delta_sum += delta

    comp_p = base_probs["completed"] - delta_sum
    if comp_p < -PROB_TOL or comp_p > 1.0 + PROB_TOL:
        raise ValueError(
            f"Adjusted 'completed' probability {comp_p:.6f} is outside [0, 1]."
        )
    adjusted["completed"] = max(0.0, min(1.0, comp_p))
    return adjusted


def apply_waiting_time_dropoff(
    probs: dict[str, float],
    wait_hours: float,
    strength: float,
    ref_wait_hours: float,
    max_dropoff_prob: float,
) -> tuple[dict[str, float], bool]:
    """Increase `dropped_off` probability as wait time exceeds `ref_wait_hours`.

    Returns (adjusted_probs_summing_to_1, was_clamped).
    """
    if strength <= 0.0 or probs.get("dropped_off", 0.0) <= 0.0:
        return dict(probs), False

    excess_ratio = max(0.0, wait_hours - ref_wait_hours) / ref_wait_hours
    base_drop = probs["dropped_off"]
    # Cap exponent to guard against float overflow on extreme inputs.
    raw_drop = base_drop * math.exp(min(strength * excess_ratio, 50.0))
    clamped = raw_drop > max_dropoff_prob
    new_drop = min(raw_drop, max_dropoff_prob)

    other_keys = [k for k in probs if k != "dropped_off"]
    other_sum = sum(probs[k] for k in other_keys)
    remaining = max(0.0, 1.0 - new_drop)

    adjusted: dict[str, float] = {"dropped_off": new_drop}
    if other_sum > 0.0:
        scale = remaining / other_sum
        for k in other_keys:
            adjusted[k] = probs[k] * scale
    else:
        # Degenerate case where base vector was 100% dropped_off.
        adjusted["dropped_off"] = 1.0
        for k in other_keys:
            adjusted[k] = 0.0
    return adjusted, clamped


def classify_open_status(
    entered_at: datetime,
    snapshot_at: datetime,
    stall_threshold_days: float,
) -> str:
    """Classify an open stage event as `stalled` (>= threshold) or `in_progress` (< threshold)."""
    idle_days = (snapshot_at - entered_at).total_seconds() / 86400.0
    if idle_days >= stall_threshold_days:
        return "stalled"
    return "in_progress"


def generate_dataset(
    cfg: dict[str, Any],
    output_dir: Path | None = DEFAULT_OUTPUT_DIR,
    config_hash: str | None = None,
) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    """Generate synthetic tables in memory and optionally write CSV/JSON exports."""
    validate_config(cfg)

    sim = cfg["simulation"]
    n_apps: int = sim["n_applications"]
    seed: int = sim["seed"]
    stall_days: float = float(sim["stall_threshold_days"])
    max_tat_hours: float = float(sim.get("max_stage_tat_hours", 720.0))
    handoff_gap_max_min: float = float(sim.get("handoff_gap_minutes_max", 0.0))

    start_dt = datetime.fromisoformat(sim["date_window"]["start_date"])
    end_dt = datetime.fromisoformat(sim["date_window"]["end_date"])
    snapshot_dt = datetime.fromisoformat(sim["snapshot_at"])
    window_seconds = max(0, int((end_dt - start_dt).total_seconds()))

    rng = np.random.default_rng(seed)

    # Dimension tables
    channel_rows = [
        {
            "channel_id": ch_id,
            "channel_name": info["channel_name"],
            "acquisition_type": info["acquisition_type"],
        }
        for ch_id, info in cfg["channels"].items()
    ]
    channels_df = pd.DataFrame(channel_rows)

    reason_rows = [
        {
            "reason_code": r["code"],
            "stage_name": r["stage_name"],
            "outcome_type": r["outcome_type"],
            "reason_category": r["category"],
            "reason_label": r["label"],
        }
        for r in cfg["stage_reasons"]
    ]
    reasons_df = pd.DataFrame(reason_rows)

    # Pre-index reason samplers
    reason_samplers: dict[tuple[str, str], tuple[list[str], np.ndarray]] = {}
    grouped_reasons: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in cfg["stage_reasons"]:
        grouped_reasons.setdefault((r["stage_name"], r["outcome_type"]), []).append(r)
    for key, items in grouped_reasons.items():
        codes = [x["code"] for x in items]
        weights = np.array([x["weight"] for x in items], dtype=float)
        weights /= weights.sum()
        reason_samplers[key] = (codes, weights)

    channel_ids = list(cfg["channels"].keys())
    channel_probs = np.array([cfg["channels"][c]["share"] for c in channel_ids], dtype=float)
    channel_probs /= channel_probs.sum()

    vt_ids = list(cfg["vehicle_types"].keys())
    vt_probs = np.array([cfg["vehicle_types"][v]["share"] for v in vt_ids], dtype=float)
    vt_probs /= vt_probs.sum()

    wtd = cfg["waiting_time_dropoff"]
    wtd_enabled: bool = bool(wtd.get("enabled", True))
    default_strength: float = float(wtd.get("strength", 0.0)) if wtd_enabled else 0.0
    strength_overrides: dict[str, float] = wtd.get("stage_strength_overrides", {})
    ref_waits: dict[str, float] = wtd["ref_wait_hours"]
    max_drop_prob: float = float(wtd.get("max_dropoff_prob", 0.85))

    stages = cfg["stages"]
    app_rows: list[dict[str, Any]] = []
    event_rows: list[dict[str, Any]] = []
    event_counter = 0
    clamped_tat_count = 0
    clamped_drop_count = 0
    cutoff_open_count = 0

    # Sample top-level application attributes vectorized
    sampled_channels = rng.choice(channel_ids, size=n_apps, p=channel_probs)
    sampled_vts = rng.choice(vt_ids, size=n_apps, p=vt_probs)
    sampled_offsets = (
        rng.integers(0, window_seconds + 1, size=n_apps)
        if window_seconds > 0
        else np.zeros(n_apps, dtype=np.int64)
    )

    for idx in range(n_apps):
        app_id = f"APP-{idx + 1:06d}"
        ch = str(sampled_channels[idx])
        vt = str(sampled_vts[idx])
        applied_at = start_dt + timedelta(seconds=int(sampled_offsets[idx]))

        lo_amt = cfg["vehicle_types"][vt]["loan_amount_inr"]["min"]
        hi_amt = cfg["vehicle_types"][vt]["loan_amount_inr"]["max"]
        # Round to nearest 1,000 INR for realistic loan amounts
        raw_amt = float(rng.uniform(lo_amt, hi_amt))
        loan_amount_inr = round(raw_amt / 1000.0) * 1000.0

        current_entered_at = applied_at
        passed_credit_decision = False
        final_stage = "application"
        final_status = "in_progress"
        terminal_reason_code: str | None = None
        closed_at: datetime | None = None

        for stage_info in stages:
            stage_order = int(stage_info["order"])
            stage_name = stage_info["name"]
            event_counter += 1
            event_id = f"EVT-{event_counter:07d}"

            # 1. Sample latent processing / waiting duration (hours)
            tat_cfg = cfg["stage_tat_lognormal"][stage_name][ch]
            vt_adj = cfg["vehicle_type_adjustments"][vt][stage_name]
            tat_mult = float(vt_adj["tat_multiplier"])
            mu_eff = float(tat_cfg["mu"]) + math.log(tat_mult)
            sigma = float(tat_cfg["sigma"])
            wait_hours = float(rng.lognormal(mean=mu_eff, sigma=sigma))
            if wait_hours > max_tat_hours:
                wait_hours = max_tat_hours
                clamped_tat_count += 1
            wait_hours = max(0.0, round(wait_hours, 4))

            # 2. Compute effective outcome probabilities
            base_probs = cfg["stage_transition_probs"][ch][stage_name]
            adj_probs = apply_vehicle_type_adjustments(base_probs, vt_adj["prob_deltas"])
            stage_strength = (
                float(strength_overrides.get(stage_name, default_strength))
                if wtd_enabled
                else 0.0
            )
            eff_probs, was_drop_clamped = apply_waiting_time_dropoff(
                adj_probs,
                wait_hours=wait_hours,
                strength=stage_strength,
                ref_wait_hours=float(ref_waits[stage_name]),
                max_dropoff_prob=max_drop_prob,
            )
            if was_drop_clamped:
                clamped_drop_count += 1

            outcomes = list(eff_probs.keys())
            p_vec = np.array([eff_probs[o] for o in outcomes], dtype=float)
            p_vec /= p_vec.sum()
            sampled_outcome = str(rng.choice(outcomes, p=p_vec))

            # 3. Apply snapshot_at cutoff rule: NO timestamp > snapshot_at.
            # Any stage that would finish after snapshot_at stays open.
            candidate_exit = current_entered_at + timedelta(hours=wait_hours)
            if sampled_outcome == "open" or candidate_exit > snapshot_dt:
                if sampled_outcome != "open" and candidate_exit > snapshot_dt:
                    cutoff_open_count += 1
                open_status = classify_open_status(current_entered_at, snapshot_dt, stall_days)
                reason_code: str | None = None
                if open_status == "stalled":
                    codes, weights = reason_samplers[(stage_name, "stalled")]
                    reason_code = str(rng.choice(codes, p=weights))

                event_rows.append(
                    {
                        "event_id": event_id,
                        "application_id": app_id,
                        "stage_order": stage_order,
                        "stage_name": stage_name,
                        "entered_at": current_entered_at,
                        "exited_at": None,
                        "stage_status": open_status,
                        "reason_code": reason_code,
                        "stage_tat_hours": None,
                    }
                )
                final_stage = stage_name
                final_status = open_status
                terminal_reason_code = reason_code
                closed_at = None
                break

            # Closed stage event (completed, dropped_off, or rejected)
            exited_at = candidate_exit
            stage_tat_hours = round((exited_at - current_entered_at).total_seconds() / 3600.0, 4)

            if sampled_outcome == "completed":
                event_rows.append(
                    {
                        "event_id": event_id,
                        "application_id": app_id,
                        "stage_order": stage_order,
                        "stage_name": stage_name,
                        "entered_at": current_entered_at,
                        "exited_at": exited_at,
                        "stage_status": "completed",
                        "reason_code": None,
                        "stage_tat_hours": stage_tat_hours,
                    }
                )
                if stage_name == "credit_decision":
                    passed_credit_decision = True
                if stage_order == 5:
                    final_stage = stage_name
                    final_status = "disbursed"
                    terminal_reason_code = None
                    closed_at = exited_at
                    break
                # Advance to next stage with non-negative handoff gap capped at snapshot_at
                gap_minutes = float(rng.uniform(0.0, handoff_gap_max_min)) if handoff_gap_max_min > 0 else 0.0
                next_entered = exited_at + timedelta(minutes=gap_minutes)
                if next_entered > snapshot_dt:
                    next_entered = snapshot_dt
                current_entered_at = next_entered
            else:
                codes, weights = reason_samplers[(stage_name, sampled_outcome)]
                reason_code = str(rng.choice(codes, p=weights))
                event_rows.append(
                    {
                        "event_id": event_id,
                        "application_id": app_id,
                        "stage_order": stage_order,
                        "stage_name": stage_name,
                        "entered_at": current_entered_at,
                        "exited_at": exited_at,
                        "stage_status": sampled_outcome,
                        "reason_code": reason_code,
                        "stage_tat_hours": stage_tat_hours,
                    }
                )
                final_stage = stage_name
                final_status = sampled_outcome
                terminal_reason_code = reason_code
                closed_at = exited_at
                break

        total_tat_hours = (
            round((closed_at - applied_at).total_seconds() / 3600.0, 4)
            if closed_at is not None
            else None
        )
        is_approved_not_disbursed = bool(
            passed_credit_decision and final_status not in ("disbursed", "in_progress")
        )

        app_rows.append(
            {
                "application_id": app_id,
                "channel_id": ch,
                "vehicle_type": vt,
                "loan_amount_inr": loan_amount_inr,
                "applied_at": applied_at,
                "final_stage": final_stage,
                "final_status": final_status,
                "terminal_reason_code": terminal_reason_code,
                "closed_at": closed_at,
                "total_tat_hours": total_tat_hours,
                "passed_credit_decision": passed_credit_decision,
                "is_approved_not_disbursed": is_approved_not_disbursed,
            }
        )

    applications_df = pd.DataFrame(app_rows)
    stage_events_df = pd.DataFrame(event_rows)

    metadata: dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "seed": seed,
        "config_hash": config_hash,
        "n_applications": int(len(applications_df)),
        "n_stage_events": int(len(stage_events_df)),
        "n_channels": int(len(channels_df)),
        "n_stage_reasons": int(len(reasons_df)),
        "date_window": sim["date_window"],
        "snapshot_at": sim["snapshot_at"],
        "stall_threshold_days": stall_days,
        "waiting_time_dropoff": wtd,
        "clamped_tat_draws": clamped_tat_count,
        "clamped_dropoff_prob_draws": clamped_drop_count,
        "cutoff_forced_open_events": cutoff_open_count,
        "synthetic_disclaimer": cfg["synthetic_disclaimer"],
    }

    tables = {
        "channels": channels_df,
        "stage_reasons": reasons_df,
        "applications": applications_df,
        "stage_events": stage_events_df,
    }

    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        for name, df in tables.items():
            df.to_csv(
                output_dir / f"{name}.csv",
                index=False,
                encoding="utf-8",
                date_format="%Y-%m-%dT%H:%M:%S.%f",
            )
        (output_dir / "generation_metadata.json").write_text(
            json.dumps(metadata, indent=2, allow_nan=False),
            encoding="utf-8",
        )

    return tables, metadata


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic NBFC vehicle-loan funnel data.")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH, help="Path to YAML config.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="Output directory for CSVs.")
    args = parser.parse_args()

    cfg = load_config(args.config)
    cfg_hash = compute_config_hash(args.config)
    tables, meta = generate_dataset(cfg, output_dir=args.output_dir, config_hash=cfg_hash)
    print(
        f"Generated {meta['n_applications']:,} applications and "
        f"{meta['n_stage_events']:,} stage events in '{args.output_dir}' "
        f"(seed={meta['seed']}, snapshot_at={meta['snapshot_at']})."
    )
    status_counts = tables["applications"]["final_status"].value_counts().to_dict()
    print("Final status counts:", status_counts)


if __name__ == "__main__":
    main()
