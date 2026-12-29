"""End-to-end pipeline orchestrator for NBFC Loan Funnel Intelligence (Phase 4 MVP).

Runs:
  1. src/generate_data.py    (synthetic CSV generation)
  2. src/validate_data.py    (raw & invariant validation)
  3. src/load_db.py          (atomic DuckDB load)
  4. src/analyze_funnel.py   (SQL marts + Parquet/CSV/JSON exports)
  5. src/recommendations.py  (evidence-gated recommendations ranked by applications_lost)
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from src.analyze_funnel import analyze_and_export
from src.generate_data import compute_config_hash, generate_dataset, load_config
from src.load_db import load_database
from src.recommendations import run_recommendations
from src.validate_data import load_raw_tables, validate_raw_dataset

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = REPO_ROOT / "config" / "simulation_config.yaml"
RAW_DIR = REPO_ROOT / "data" / "raw"
SCHEMA_PATH = REPO_ROOT / "sql" / "00_schema.sql"
DB_PATH = REPO_ROOT / "data" / "nbfc_funnel.duckdb"
MARTS_SQL_PATH = REPO_ROOT / "sql" / "06_marts.sql"
PROCESSED_DIR = REPO_ROOT / "data" / "processed"


def run_pipeline() -> None:
    t_total = time.perf_counter()

    # Step 1: Generate synthetic raw CSVs
    t0 = time.perf_counter()
    cfg = load_config(CONFIG_PATH)
    cfg_hash = compute_config_hash(CONFIG_PATH)
    _, meta = generate_dataset(cfg, output_dir=RAW_DIR, config_hash=cfg_hash)
    print(
        f"[1/5] generate_data   | {meta['n_applications']:,} apps, "
        f"{meta['n_stage_events']:,} events | {time.perf_counter() - t0:.2f}s"
    )

    # Step 2: Validate raw CSVs
    t0 = time.perf_counter()
    tables, loaded_meta = load_raw_tables(RAW_DIR)
    errors = validate_raw_dataset(
        tables, loaded_meta, expected_apps=loaded_meta.get("n_applications"), require_full_coverage=True
    )
    if errors:
        print("VALIDATION FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        sys.exit(1)
    print(f"[2/5] validate_data   | PASSED (0 errors) | {time.perf_counter() - t0:.2f}s")

    # Step 3: Load DuckDB atomically
    t0 = time.perf_counter()
    counts = load_database(RAW_DIR, SCHEMA_PATH, DB_PATH)
    print(
        f"[3/5] load_db         | apps={counts['applications']['db_rows']:,}, "
        f"events={counts['stage_events']['db_rows']:,} | {time.perf_counter() - t0:.2f}s"
    )

    # Step 4: Run SQL marts & export processed artifacts
    t0 = time.perf_counter()
    summary = analyze_and_export(DB_PATH, MARTS_SQL_PATH, PROCESSED_DIR)
    ns_pct = summary["headline_kpis"]["mature_disbursal_rate"] * 100
    print(
        f"[4/5] analyze_funnel  | 8 marts exported, mature disbursal={ns_pct:.1f}% "
        f"| {time.perf_counter() - t0:.2f}s"
    )

    # Step 5: Generate evidence-gated recommendations
    t0 = time.perf_counter()
    rec_payload = run_recommendations(CONFIG_PATH, DB_PATH, PROCESSED_DIR)
    print(
        f"[5/5] recommendations | {rec_payload['triggered_count']} triggered "
        f"(ranked by addressable_applications) | {time.perf_counter() - t0:.2f}s"
    )

    elapsed = time.perf_counter() - t_total
    print(f"\nPIPELINE COMPLETE in {elapsed:.2f}s.")


if __name__ == "__main__":
    run_pipeline()
