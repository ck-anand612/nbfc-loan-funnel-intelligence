"""Atomic, idempotent loader from data/raw/ CSVs into DuckDB (Phase 2 MVP).

Builds into a temporary DuckDB file first, verifies row counts and null rules,
then atomically replaces data/nbfc_funnel.duckdb so re-runs never duplicate rows
or leave a partially loaded database.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

# pyrefly: ignore[missing-import]
import duckdb
import pandas as pd

DEFAULT_RAW_DIR = Path("data/raw")
DEFAULT_SCHEMA_PATH = Path("sql/00_schema.sql")
DEFAULT_DB_PATH = Path("data/nbfc_funnel.duckdb")

REQUIRED_RAW_FILES = [
    "channels.csv",
    "stage_reasons.csv",
    "applications.csv",
    "stage_events.csv",
    "generation_metadata.json",
]


def _check_raw_files(raw_dir: Path) -> dict[str, Path]:
    missing = [name for name in REQUIRED_RAW_FILES if not (raw_dir / name).exists()]
    if missing:
        raise FileNotFoundError(
            f"Missing raw files in '{raw_dir}': {missing}. "
            "Run 'python src/generate_data.py' first."
        )
    return {name: raw_dir / name for name in REQUIRED_RAW_FILES}


def _sql_path(path: Path) -> str:
    """Return a forward-slash, single-quote-escaped path literal for DuckDB SQL."""
    return str(path.resolve()).replace("\\", "/").replace("'", "''")


def load_database(
    raw_dir: Path = DEFAULT_RAW_DIR,
    schema_path: Path = DEFAULT_SCHEMA_PATH,
    db_path: Path = DEFAULT_DB_PATH,
) -> dict[str, dict[str, int]]:
    """Atomically rebuild DuckDB from raw CSVs and return CSV vs DB row counts."""
    files = _check_raw_files(raw_dir)
    if not schema_path.exists():
        raise FileNotFoundError(f"Schema file not found: '{schema_path}'.")

    meta: dict[str, Any] = json.loads(files["generation_metadata.json"].read_text(encoding="utf-8"))
    schema_sql = schema_path.read_text(encoding="utf-8")

    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_db_path = db_path.with_suffix(".duckdb.tmp")
    if tmp_db_path.exists():
        tmp_db_path.unlink()

    try:
        con = duckdb.connect(str(tmp_db_path))
        try:
            con.execute(schema_sql)

            # Insert single metadata row so SQL queries know snapshot_at & stall threshold.
            con.execute(
                """
                INSERT INTO pipeline_metadata (
                    run_id, seed, config_hash, snapshot_at, stall_threshold_days,
                    n_applications, n_stage_events, generated_at_utc, synthetic_disclaimer
                ) VALUES (1, ?, ?, CAST(? AS TIMESTAMP), ?, ?, ?, ?, ?)
                """,
                [
                    int(meta["seed"]),
                    meta.get("config_hash"),
                    meta["snapshot_at"],
                    float(meta["stall_threshold_days"]),
                    int(meta["n_applications"]),
                    int(meta["n_stage_events"]),
                    str(meta["generated_at_utc"]),
                    str(meta["synthetic_disclaimer"]),
                ],
            )

            # Load dimensions first (FK dependency order), explicit column lists & nullstr=''.
            con.execute(
                f"""
                INSERT INTO channels (channel_id, channel_name, acquisition_type)
                SELECT channel_id, channel_name, acquisition_type
                FROM read_csv('{_sql_path(files["channels.csv"])}', header=true, nullstr='', auto_detect=true)
                """
            )
            con.execute(
                f"""
                INSERT INTO stage_reasons (reason_code, stage_name, outcome_type, reason_category, reason_label)
                SELECT reason_code, stage_name, outcome_type, reason_category, reason_label
                FROM read_csv('{_sql_path(files["stage_reasons.csv"])}', header=true, nullstr='', auto_detect=true)
                """
            )
            con.execute(
                f"""
                INSERT INTO applications (
                    application_id, channel_id, vehicle_type, loan_amount_inr, applied_at,
                    final_stage, final_status, terminal_reason_code, closed_at, total_tat_hours,
                    passed_credit_decision, is_approved_not_disbursed
                )
                SELECT
                    application_id, channel_id, vehicle_type, CAST(loan_amount_inr AS DOUBLE),
                    CAST(applied_at AS TIMESTAMP), final_stage, final_status,
                    NULLIF(terminal_reason_code, ''), CAST(closed_at AS TIMESTAMP),
                    CAST(total_tat_hours AS DOUBLE),
                    CAST(passed_credit_decision AS BOOLEAN),
                    CAST(is_approved_not_disbursed AS BOOLEAN)
                FROM read_csv('{_sql_path(files["applications.csv"])}', header=true, nullstr='', auto_detect=true)
                """
            )
            con.execute(
                f"""
                INSERT INTO stage_events (
                    event_id, application_id, stage_order, stage_name,
                    entered_at, exited_at, stage_status, reason_code, stage_tat_hours
                )
                SELECT
                    event_id, application_id, CAST(stage_order AS INTEGER), stage_name,
                    CAST(entered_at AS TIMESTAMP), CAST(exited_at AS TIMESTAMP),
                    stage_status, NULLIF(reason_code, ''), CAST(stage_tat_hours AS DOUBLE)
                FROM read_csv('{_sql_path(files["stage_events.csv"])}', header=true, nullstr='', auto_detect=true)
                """
            )

            # Verify zero empty strings stored in nullable text columns (EC-DB-04)
            bad_app_rc = con.execute(
                "SELECT COUNT(*) FROM applications WHERE terminal_reason_code = ''"
            ).fetchone()[0]
            bad_evt_rc = con.execute(
                "SELECT COUNT(*) FROM stage_events WHERE reason_code = ''"
            ).fetchone()[0]
            if bad_app_rc > 0 or bad_evt_rc > 0:
                raise ValueError(f"Found empty-string reason codes in DuckDB (apps={bad_app_rc}, events={bad_evt_rc}).")

            # Compare CSV row counts vs DuckDB table row counts & metadata
            comparison: dict[str, dict[str, int]] = {}
            for table_name in ("channels", "stage_reasons", "applications", "stage_events"):
                csv_count = len(pd.read_csv(files[f"{table_name}.csv"], encoding="utf-8"))
                db_count = int(con.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0])
                comparison[table_name] = {"csv_rows": csv_count, "db_rows": db_count}
                if csv_count != db_count:
                    raise ValueError(
                        f"Row count mismatch for '{table_name}': CSV={csv_count}, DuckDB={db_count}."
                    )

            if comparison["applications"]["db_rows"] != int(meta["n_applications"]):
                raise ValueError("applications row count does not match generation_metadata.json.")
            if comparison["stage_events"]["db_rows"] != int(meta["n_stage_events"]):
                raise ValueError("stage_events row count does not match generation_metadata.json.")
        finally:
            con.close()

        # Atomic replace of target DB file (EC-DB-01, EC-DB-02, EC-DB-03)
        try:
            os.replace(tmp_db_path, db_path)
        except PermissionError as exc:
            raise RuntimeError(
                f"Cannot replace '{db_path}' because another process (e.g., Streamlit) has it open. "
                "Close any open dashboard or DB viewer and re-run 'python src/load_db.py'."
            ) from exc

    except duckdb.IOException as exc:
        if tmp_db_path.exists():
            tmp_db_path.unlink()
        raise RuntimeError(
            f"DuckDB file I/O/lock error on '{db_path}': {exc}. "
            "Close any running Streamlit dashboard or DB viewer and retry."
        ) from exc
    except Exception:
        if tmp_db_path.exists():
            tmp_db_path.unlink()
        raise

    return comparison


def main() -> None:
    parser = argparse.ArgumentParser(description="Load raw CSV files atomically into DuckDB.")
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA_PATH)
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    args = parser.parse_args()

    try:
        comparison = load_database(args.raw_dir, args.schema, args.db_path)
    except Exception as exc:
        print(f"LOAD FAILED: {exc}", file=sys.stderr)
        sys.exit(1)

    print(f"Loaded DuckDB database successfully: '{args.db_path}'")
    for table_name, counts in comparison.items():
        print(f"  {table_name:15s} | CSV={counts['csv_rows']:>6,} | DuckDB={counts['db_rows']:>6,} | MATCH")


if __name__ == "__main__":
    main()
