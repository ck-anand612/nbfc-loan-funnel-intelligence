# NBFC Loan Funnel Intelligence — Phase-Wise Implementation Plan

> Step-by-step execution roadmap translating [context.md](context.md) and [architecture.md](architecture.md) into a tested, reproducible, locally runnable analytics pipeline and interactive dashboard.

---

## 1. Delivery Tiers: MVP vs. Full v1

To reach a working end-to-end version quickly without sacrificing analytical correctness:

- **MVP (First Working Version):**
  - Single config (`config/simulation_config.yaml`), reproducible 10K-app generator (with waiting-time-dependent drop-off, `credit_decision` withdrawal, configurable 7-day `stalled` / `in_progress` rules, and `snapshot_at` set equal to `end_date` so recent applications remain `in_progress`).
  - Orchestrator `src/run_pipeline.py`, raw/invariant validator, atomic DuckDB load, modular SQL (`00`–`06`), pandas-vs-SQL reconciliation, core `src/recommendations.py`, and **all `P0` edge cases** from [edge-case.md](edge-case.md).
  - **Basic 5-page Streamlit dashboard** (`1_Overview.py`, `2_Dropoff_Reasons.py`, `3_Channel_Performance.py`, `4_Turnaround_Time.py`, and basic **`5_Recommendations.py`** table with problem, evidence, product fix, target metric, guardrail, and pilot plan) with persistent synthetic-data disclaimer, sidebar filters, and safe empty/missing-file handling.
- **Full v1 (Post-MVP Enhancements):**
  - Remaining `P1`/`P2` polish from [edge-case.md](edge-case.md).
  - Richer visual polish (partial-month flags, volume-vs-conversion bubble plot, violin/box plots, log/p95 axis zoom toggle, low-sample-size badges).
  - Interactive **"what-if" lift slider** and collapsed un-triggered rule diagnostics on `5_Recommendations.py`.
  - Complete `README.md` handoff and runtime benchmarking polish.

Tasks below are tagged **`[MVP]`** or **`[Full v1]`**.

---

## 2. Execution Roadmap & Dependencies

```mermaid
flowchart LR
    P0["Phase 0: Setup & Config [MVP]"] --> P1["Phase 1: Synthetic Data & QA [MVP]"]
    P1 --> P2["Phase 2: DuckDB Schema & Load [MVP]"]
    P2 --> P3["Phase 3: SQL Analytics & Marts [MVP]"]
    P3 --> P4["Phase 4: Python Analysis, Recon & Core Recs [MVP]"]
    P4 --> P5["Phase 5: Basic 5-Page Dashboard [MVP] / Polish [Full v1]"]
    P5 --> P6["Phase 6: E2E Verification & Docs [MVP/Full v1]"]
```

| Phase | Goal | Tier | Primary Deliverables | Exit Gate |
| :--- | :--- | :---: | :--- | :--- |
| **Phase 0** | Scaffold repo & single YAML config | **MVP** | Folder layout, `requirements.txt`, `config/simulation_config.yaml` | Env installs cleanly; config validates |
| **Phase 1** | Generate 10K-app synthetic dataset | **MVP** | `src/generate_data.py`, `src/validate_data.py`, `data/raw/*`, `tests/test_generator.py` | Raw checks, wait-time & stall rules pass |
| **Phase 2** | Build embedded DuckDB database | **MVP** | `sql/00_schema.sql`, `src/load_db.py`, `data/nbfc_funnel.duckdb` | Atomic idempotent load succeeds |
| **Phase 3** | Implement modular SQL analytics & marts | **MVP** | `sql/01..06_*.sql`, `tests/test_sql_metrics.py` | Fixture math exact (incl. `in_progress` & disbursed-only TAT) |
| **Phase 4** | Python analysis, reconciliation & core recs | **MVP** + Full v1 | `src/analyze_funnel.py`, `src/run_pipeline.py`, `src/recommendations.py`, `tests/test_reconciliation.py` *(Full v1: what-if lift table)* | SQL-vs-pandas parity ≤ `1e-6`; marts & recs exported |
| **Phase 5** | Build interactive Streamlit dashboard | **MVP** + Full v1 | `dashboard/app.py`, `components/*`, `pages/1..5_*.py` *(Full v1: chart polish & what-if slider)* | All 5 core views interactive; disclaimer visible |
| **Phase 6** | E2E verification, polish & docs | **MVP** + Full v1 | Full clean-room run, runtime check, `README.md` | Pipeline `< 10 s`; all tests green; `context.md` checklist met |

---

## 3. Phase-by-Phase Plan

### Phase 0 — Project Setup & Configuration `[MVP]`
**Objective:** Establish the repository structure, Python environment, and single configuration file before writing pipeline logic.

**Tasks:**
1. **`[MVP]`** Create the directory layout defined in [architecture.md §3](architecture.md):
   - `config/`, `data/raw/`, `data/processed/`, `sql/`, `src/` (with `__init__.py`), `dashboard/components/`, `dashboard/pages/`, `tests/`.
2. **`[MVP]`** Create `requirements.txt` (`pandas`, `numpy`, `pyyaml`, `duckdb`, `pyarrow`, `plotly`, `streamlit`, `pytest`).
3. **`[MVP]`** Author **`config/simulation_config.yaml`** *(the only config file — no `config.py`)* containing:
   - `n_applications: 10000`, `seed`, `date_window` (`start_date`, `end_date`), and `snapshot_at` set **equal to `end_date`** (strictly `< stall_threshold_days` after `end_date`) so recent open applications naturally fall inside the `in_progress` window.
   - `stall_threshold_days: 7` (configurable default defining `in_progress` vs. `stalled`).
   - Channel mix (`dealer`, `branch`, `digital`) and vehicle-type mix (`car`, `commercial_vehicle`).
   - Illustrative loan amount bounds (`loan_amount_inr`) per vehicle type.
   - Baseline stage transition probabilities conditioned on `channel_id`, plus configurable **`vehicle_type_adjustments`** (`tat_multiplier` and additive `prob_deltas` per `(vehicle_type, stage_name)`) across all 5 stages — **including `dropped_off` at `credit_decision`** (withdrew or went to another lender while waiting).
   - **Waiting-time-dependent drop-off settings** *(documented as an illustrative assumption)*: `waiting_time_dropoff.strength` (global default + optional per-stage overrides), `ref_wait_hours` per stage, and `max_dropoff_prob` cap.
   - Log-normal TAT parameters per `(stage_name, channel_id)` and `max_stage_tat_hours` cap.
   - Controlled `stage_reasons` taxonomy (25 codes, weights summing to `1.0`) per `(stage_name, outcome_type)` — including `customer unavailable for field verification` (KYC drop-off), `field verification failed` (`credit_decision` rejection — not purely credit-score based, included in credit rejection rate), `co-applicant or guarantor unavailable`, `down payment not arranged`, `loan amount offered too low`, and `EMI or interest rate too high`.
   - Recommendation trigger thresholds (`rank_by: "loans_lost"`, `min_sample_size`, stage drop-off %, channel TAT SLA & gap ratio, approved-not-disbursed %, credit-decision withdrawal %) inside `config/simulation_config.yaml` *(needed for MVP `src/recommendations.py`; business policy values, not tuned to force outputs)*.
   - `synthetic_disclaimer` string reused across metadata, exports, and UI.
4. **`[MVP]`** Set up `.venv` and install `requirements.txt`.

**Acceptance Criteria:**
- Folder layout matches [architecture.md §3](architecture.md).
- Required Python packages import cleanly.
- `config/simulation_config.yaml` validates cleanly (`strength >= 0`, `stall_threshold_days > 0`, probability vectors sum to `1.0`, all failure/withdrawal/stall outcomes map to valid reasons).

---

### Phase 1 — Synthetic Data Generation & Raw Validation `[MVP]`
**Objective:** Produce a realistic, reproducible 10,000-application synthetic dataset strictly adhering to the 5-stage state machine, waiting-time drop-off assumption, and 7-day `stalled`/`in_progress` classification.

**Tasks:**
1. **`[MVP]`** Implement `src/generate_data.py`:
   - Read exclusively from `config/simulation_config.yaml`.
   - Generate deterministic IDs (`APP-000001`..`APP-010000`, unique `event_id`).
   - Sample latent stage wait time first; adjust `dropped_off` probability upward using `waiting_time_dropoff.strength` and `ref_wait_hours`, clamp to `max_dropoff_prob`, and re-normalize remaining probabilities to `1.0`.
   - Support `dropped_off` at **`credit_decision`** (`customer_withdrawal` — customer withdrew or chose another lender while waiting).
   - **Snapshot cutoff rule:** No timestamp (`applied_at`, `entered_at`, `exited_at`, `closed_at`) may be later than `snapshot_at`. Any stage whose simulated exit would fall after `snapshot_at` must stay open (`exited_at = NULL`, classified as `in_progress` or `stalled` using the 7-day rule).
   - For open events (`exited_at = NULL`), classify strictly using `snapshot_at`:
     - `idle_days >= stall_threshold_days` → **`stalled`** (with non-null `reason_code`)
     - `idle_days < stall_threshold_days` → **`in_progress`** (`reason_code = NULL`)
   - Enforce monotonic timestamps (`entered_at <= exited_at <= next entered_at`) and derive `applications` terminal columns plus `passed_credit_decision` and `is_approved_not_disbursed` directly from `stage_events`.
   - Export `data/raw/{channels,stage_reasons,applications,stage_events}.csv` and `data/raw/generation_metadata.json` (seed, `snapshot_at`, `stall_threshold_days`, `waiting_time_dropoff`, row counts, config hash, synthetic disclaimer).
2. **`[MVP]`** Implement raw & invariant checks in `src/validate_data.py`:
   - All `P0` checks from [edge-case.md](edge-case.md): row count, FK/referential integrity, sequential `stage_order`, monotonic timestamps, open-event null & 7-day boundary parity, `reason_code` completeness (`NULL` iff `completed` or `in_progress`), `disbursed` strict Stage 5 check, `passed_credit_decision` / `is_approved_not_disbursed` parity, and funnel monotonicity.
3. **`[MVP]`** Write `tests/test_generator.py`:
   - Determinism by seed; different seeds differ.
   - Config validation (`P0` cases `EC-CFG-01`..`04`).
   - Waiting-time drop-off sanity: empirically higher wait → higher drop-off when `strength > 0`; flat when `strength = 0`.
   - **No timestamp later than `snapshot_at`:** assert `applied_at`, `entered_at`, `exited_at`, `closed_at <= snapshot_at` and verify stages that would finish after `snapshot_at` remain open (`in_progress` or `stalled`).
   - Exact boundary test for `stalled` (`idle_days == stall_threshold_days`) vs `in_progress` (`idle_days < stall_threshold_days`).
   - **Confirm `in_progress` count `> 0`** on the default 10,000-application run with `snapshot_at = end_date` (and verify `stalled` count `> 0` as well).
   - All state-machine invariants pass.

**Acceptance Criteria:**
- `python src/generate_data.py` writes all 5 files in `data/raw/`.
- `python src/validate_data.py` exits with code `0`.
- `pytest tests/test_generator.py` passes.

---

### Phase 2 — Embedded Storage Layer (DuckDB) `[MVP]`
**Objective:** Materialize the validated raw dataset inside DuckDB with strict schema constraints and atomic, idempotent loading.

**Tasks:**
1. **`[MVP]`** Write `sql/00_schema.sql` matching [architecture.md §4.1](architecture.md):
   - Tables: `channels`, `stage_reasons`, `applications`, `stage_events`.
   - Primary keys, `UNIQUE (application_id, stage_order)`, `CHECK` constraints (enums incl. `in_progress`, `stage_order BETWEEN 1 AND 5`, non-negative TAT, positive `loan_amount_inr`), and analytical indexes.
2. **`[MVP]`** Implement `src/load_db.py`:
   - Pre-check required `data/raw/` files exist.
   - Build inside a temporary `.duckdb.tmp` file with explicit column lists and `nullstr=''`, verify row counts against `generation_metadata.json`, then atomically swap into `data/nbfc_funnel.duckdb`.
   - Catch Windows DuckDB file-lock errors gracefully with clear user guidance.

**Acceptance Criteria:**
- Running `python src/load_db.py` twice consecutively yields identical row counts with zero duplicates.
- Schema rejects invalid enums, negative TATs, and duplicate `(application_id, stage_order)`.

---

### Phase 3 — SQL Analytics Layer & Materialized Marts `[MVP]`
**Objective:** Implement modular SQL as the single source of truth for all funnel KPIs, reasons, channel scorecards, TAT metrics, and guardrails.

**Tasks:**
1. **`[MVP]`** Implement `sql/01_funnel_overview.sql` – `06_marts.sql`:
   - `01_funnel_overview.sql`: Stage entrants, completed, dropped/rejected/`stalled`, **`in_progress` counts & shares**, mature & raw conversion rates (`NULLIF`, `CAST AS DOUBLE`, `COUNT(DISTINCT application_id)`), and **approved-but-not-disbursed** summary (passed `credit_decision`, closed/stalled non-disbursed across Approval + Disbursement).
   - `02_dropoff_reasons.sql`: Pareto breakdown of `dropped_off` (incl. `credit_decision` withdrawal), `rejected`, and `stalled` outcomes (excludes `in_progress`).
   - `03_channel_comparison.sql`: Scorecard across `dealer`, `branch`, `digital` (volume, mature conversion, credit rejection, KYC stall share, `in_progress` share, **disbursed-only overall median TAT**).
   - `04_turnaround_time.sql`: Closed stage `median`/`p75`/`p90`/`mean` TAT segmented by outcome (`completed` primary), **overall median TAT (`closed_at - applied_at`, `disbursed` loans only)**, and separate aging stats for `stalled` and `in_progress` open events relative to `snapshot_at`.
   - `05_guardrails.sql`: Credit rejection rate (mature `credit_decision` denominator + decided-only reference column) by channel, vehicle type, and month; SQL note documenting live-pilot-only early delinquency.
   - `06_marts.sql`: Materialize `mart_funnel_summary`, `mart_dropoff_reasons`, `mart_channel_scorecard`, `mart_stage_tat`, `mart_monthly_trends`, `mart_guardrails`. **Mark the latest weeks/months** (cohorts still containing `in_progress` applications or within the stall window before `snapshot_at`) as **incomplete** so trend charts clearly flag right-censored periods.
2. **`[MVP]`** Write `tests/test_sql_metrics.py`:
   - Hand-crafted fixture covering: `disbursed`, `credit_decision` withdrawal (`dropped_off`), `rejected`, Approval-stage drop-off, Disbursement-stage drop-off (`approved_not_disbursed`), `stalled` (≥ 7d), and `in_progress` (< 7d).
   - Verify exact mature conversion (excluding `in_progress`, including `stalled`), raw conversion, **disbursed-only overall median TAT**, stage TAT excluding open events, stall aging, and zero-denominator `NULL`s.

**Acceptance Criteria:**
- All SQL scripts (`00`–`06`) execute cleanly against `data/nbfc_funnel.duckdb`.
- `pytest tests/test_sql_metrics.py` passes with exact numeric agreement.

---

### Phase 4 — Python Analysis, Orchestration, Reconciliation & Recommendations
**Objective:** Orchestrate the pipeline end-to-end, verify SQL-vs-pandas parity, export marts, and build evidence-gated recommendations.

**Tasks:**
1. **`[MVP]`** Implement `src/run_pipeline.py`:
   - Single cross-platform entrypoint executing `generate_data` → `validate_data` → `load_db` → `analyze_funnel` → `recommendations` with per-step timing logs.
2. **`[MVP]`** Implement `src/analyze_funnel.py`:
   - Execute `sql/01..06`, rank biggest bottleneck (relative % drop-off and absolute volume lost with deterministic tie-breaking).
   - Export Parquet + CSV marts to `data/processed/` and strict JSON (`allow_nan=False`) `data/processed/analysis_summary.json` including `seed`, `config_hash`, `snapshot_at`, `stall_threshold_days`, and disclaimer.
3. **`[MVP]`** Implement core `src/recommendations.py`:
   - Trigger-based rules gated on `config/simulation_config.yaml` thresholds + `min_sample_size`, **ranked descending by `loans_lost`** (suppress unsupported example recommendations; attach **problem, evidence, product fix, target metric, guardrail** incl. credit rejection rate + live-pilot **early delinquency** note, and **pilot plan**).
   - Export `data/processed/recommendations.json` (and CSV/Parquet if needed by UI).
4. **`[MVP]`** Extend `src/validate_data.py` & write `tests/test_reconciliation.py`:
   - Cross-check SQL mart outputs against independent pandas calculations from `data/raw/` within `1e-6` (incl. `NULL`/`NaN` parity, `in_progress` exclusion, `approved_not_disbursed`, and disbursed-only overall median TAT).
5. **`[Full v1]`** Add isolated single-stage "what-if" lift table (`clamp(rate + lift, 0, 1)`) in `src/analyze_funnel.py`, plus unit tests for zero-trigger, contradicted-example, small-sample, and conflicting-trigger cases in `src/recommendations.py`.

**Acceptance Criteria:**
- **`[MVP]`** `python src/run_pipeline.py` runs cleanly end-to-end in `< 10 s`; `pytest tests/test_reconciliation.py` passes; `recommendations.json` emits verifiable evidence, guardrails, and pilot plans for every triggered row.
- **`[Full v1]`** What-if lift calculations and edge-case unit tests pass cleanly.

---

### Phase 5 — Interactive Dashboard (Streamlit + Plotly)
**Objective:** Deliver a working basic dashboard first (**MVP**), then enrich visuals and add the recommendations page (**Full v1**).

**Tasks:**
1. **`[MVP]`** Shared shell & components:
   - `dashboard/app.py` — Disclaimer banner (synthetic data, waiting-time drop-off & 7-day stall assumptions), startup check for missing DB/marts with friendly setup command, cached **read-only** DuckDB loader keyed by DB mtime / metadata hash.
   - `dashboard/components/filters.py` — Sidebar filters (`Channel`, `Vehicle Type`, `Date Range` with 1-tuple `date_input` guard, `Reset Filters`).
   - `dashboard/components/kpi_cards.py` — Total Apps, **North Star: Mature App-to-Disbursement %**, `in_progress` Count/Share, Biggest Bottleneck, **Overall Median TAT (disbursed only)**, KYC Stall Share, Approved-but-not-disbursed, Credit Rejection Rate (`N/A` on zero denominator).
   - `dashboard/components/charts.py` — Clean Plotly helpers for funnel, Pareto bars, grouped bars, and heatmap.
2. **`[MVP]`** Basic 5 core analytical pages:
   - `1_Overview.py` — KPI strip, 5-stage horizontal funnel chart, biggest bottleneck callout, monthly trend.
   - `2_Dropoff_Reasons.py` — Pareto horizontal bar chart (incl. `credit_decision` withdrawals & `approved_not_disbursed` across Approval + Disbursement), stacked stage breakdown, drill-down table (excludes `in_progress`).
   - `3_Channel_Performance.py` — Scorecard (`dealer`, `branch`, `digital`), stage conversion comparison, credit rejection & disbursed-only median TAT comparison.
   - `4_Turnaround_Time.py` — Stage × Channel median TAT heatmap, p50 vs p90 bars, **disbursed-only overall median TAT** callout, `stalled` vs `in_progress` aging table.
   - `5_Recommendations.py` — Basic table displaying **Problem, Evidence, Product Fix, Target Metric, Guardrail** *(incl. live-pilot early-delinquency note)*, and **Pilot Plan** from `recommendations.json` (plus empty-state message if no thresholds breached).
3. **`[Full v1]`** Visual polish & what-if slider:
   - Partial-month flags (`1_Overview.py`), volume-vs-conversion bubble plot (`3_Channel_Performance.py`), box/violin distributions + p95/log-scale toggle (`4_Turnaround_Time.py`), low-sample-size (`n < 30`) badges.
   - Interactive **"what-if" lift slider** and collapsed un-triggered rule diagnostics on `5_Recommendations.py`.

**Acceptance Criteria:**
- **`[MVP]`** `streamlit run dashboard/app.py` renders all 5 pages (basic Recommendations table) with zero errors, persistent synthetic disclaimer, exact cross-filtered medians from DuckDB (`read_only=True`), and safe empty-filter handling.
- **`[Full v1]`** Interactive polish controls and what-if slider pass smoke tests in `< 1 s` per filter update.

---

### Phase 6 — End-to-End Verification, Documentation & Handoff
**Objective:** Validate the complete clean-room build, document reproduction steps, and confirm 100% alignment with [context.md](context.md).

**Tasks:**
1. **`[MVP]`** Clean-room smoke test: run `python src/run_pipeline.py` and `pytest`; confirm exit code `0`, runtime `< 10 s`, and dashboard smoke check.
2. **`[MVP]`** Write concise `README.md` (Windows PowerShell-friendly commands, project overview, single config note, disclaimer, how to run pipeline/tests/dashboard).
3. **`[Full v1]`** Expand `README.md` with assumptions/limitations deep dive (waiting-time drop-off, 7-day stall/`in_progress` rules, disbursed-only overall TAT, out-of-scope items) and final `context.md` traceability verification.

**Acceptance Criteria:**
- Clean-room run of `python src/run_pipeline.py` finishes in `< 10 s`.
- `pytest` reports 100% pass rate.
- Dashboard and README accurately reflect every definition in [context.md](context.md) and [architecture.md](architecture.md).

---

## 4. Risks & Mitigations

| Risk | Impact | Mitigation |
| :--- | :--- | :--- |
| Open `in_progress` apps drag down conversion rates | Artificial drop in recent cohorts | Exclude `in_progress` (< 7d) from mature denominators and display count/share separately (`EC-SQL-12`). |
| Open `stalled`/`in_progress` events bias median TAT downward | Misleading speed metrics | Filter `exited_at IS NOT NULL` for closed TAT; report open aging separately (`EC-SQL-04`). |
| Mixing non-disbursed exits into overall median TAT | Misleading end-to-end speed | Define overall median TAT strictly on `disbursed` loans only (`EC-SQL-13`). |
| Wait-time drop-off formula pushes probabilities past `[0, 1]` | Crashes or negative probabilities | Clamp to `max_dropoff_prob` and re-normalize remaining outcomes to `1.0` (`EC-CFG-07`). |
| Double-counting across `stage_events` joins | Inflated counts / >100% conversion | Enforce `COUNT(DISTINCT application_id)` and SQL-vs-pandas reconciliation (`EC-SQL-03`). |
| Averaging pre-aggregated medians under combined filters | Statistically wrong TAT | Query read-only DuckDB `stage_events` directly for filtered slices (`EC-DASH-03`). |
| Hardcoded conclusions contradicting synthetic data | Breaks analytical integrity | Gate `src/recommendations.py` strictly on data triggers + `min_sample_size` (`EC-REC-01`..`03`). |

---

## 5. Definition of Done

### MVP (First Working Version)
- [ ] Single config `config/simulation_config.yaml` (with `snapshot_at = end_date`) and repo layout matching [architecture.md §3](architecture.md).
- [ ] Deterministic 10,000-app generator with waiting-time drop-off, `credit_decision` withdrawal, configurable 7-day `stalled`/`in_progress` rules, and verified `in_progress` count `> 0`.
- [ ] All `P0` edge cases from [edge-case.md](edge-case.md) implemented and tested.
- [ ] `python src/run_pipeline.py` runs clean end-to-end in `< 10 s`; DuckDB loads atomically.
- [ ] SQL metrics (`00`–`06`) reconcile with pandas within `1e-6`.
- [ ] Core `src/recommendations.py` outputs evidence-gated rows (problem, evidence, fix, target metric, guardrail, pilot plan).
- [ ] Basic 5-page dashboard runs cleanly with disclaimer banner, filters, exact filtered medians, and basic Recommendations table.

### Full v1
- [ ] All `P1`/`P2` polish items and rich chart toggles implemented.
- [ ] Interactive **what-if lift slider** and collapsed un-triggered rule diagnostics live on `5_Recommendations.py`.
- [ ] Complete `README.md` with PowerShell-compatible commands and documented assumptions/limitations.

---

## 6. Next Action

Await user approval of the updated docs, then begin **Phase 0 `[MVP]`** (scaffold folders, `requirements.txt`, `config/simulation_config.yaml`, and Python environment verification). *(For future live LOS/LMS migration, see [architecture.md §12](architecture.md).)*
