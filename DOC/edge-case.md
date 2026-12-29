# NBFC Loan Funnel Intelligence — Edge Cases & Handling Specification

> Comprehensive catalogue of data, schema, SQL, statistical, recommendation, dashboard, and governance edge cases derived from [context.md](context.md), [architecture.md](architecture.md), and [implementation_plan.md](implementation_plan.md).

---

## Severity & MVP Legend

| Priority | Meaning | MVP Required? |
| :--- | :--- | :---: |
| **P0** | Crash, corrupted output, silent wrong math, or broken invariant | **Yes — MVP blocker** |
| **P1** | Misleading metric, biased analysis, or unsupported recommendation | Full v1 *(core definitions built in MVP; extra polish in Full v1)* |
| **P2** | UX friction, display quirk, or platform portability issue | Full v1 *(post-MVP polish)* |

Every row explicitly notes **`MVP`** (required for the first working version) or **`Full v1`** (post-MVP polish).

---

## 1. Configuration & Simulation Assumptions (`config/simulation_config.yaml`)

> Only one config file is used across the project (`config/simulation_config.yaml`). No `config.py`.

| ID | Priority | Tier | Edge Case / Scenario | Risk if Unhandled | Expected Handling Strategy | Where Handled | Verification |
| :--- | :---: | :---: | :--- | :--- | :--- | :--- | :--- |
| `EC-CFG-01` | **P0** | **MVP** | Transition probability vector, channel mix, vehicle mix, or reason weights do not sum to `1.0` (or contain negative / `> 1.0` values) | Sampling errors or silently skewed distributions | Validate on load: every value in `[0, 1]` and sums within `1e-6` of `1.0`; fail fast naming the offending key | `src/generate_data.py` | `tests/test_generator.py` |
| `EC-CFG-02` | **P0** | **MVP** | Missing required key or unknown enum (`channel_id`, `vehicle_type`, `stage_name`, `outcome_type`) | `KeyError` mid-generation or unmapped DB values | Validate config schema strictly against allowed domain enums before generating rows | `src/generate_data.py` | `tests/test_generator.py` |
| `EC-CFG-03` | **P0** | **MVP** | Non-positive `n_applications`, non-integer `seed`, invalid `date_window` (`start_date > end_date` or `end_date > snapshot_at`), or `snapshot_at` set `>= stall_threshold_days` after `end_date` | Empty output, inverted dates, or near-zero `in_progress` apps | Require `n_applications >= 1`, integer `seed`, `start_date <= end_date <= snapshot_at`, and set default `snapshot_at = end_date` (assert `snapshot_at - end_date < stall_threshold_days` unless explicitly overridden for a fixture) | `src/generate_data.py` | `tests/test_generator.py` |
| `EC-CFG-04` | **P0** | **MVP** | Missing reason mapping for any reachable `(stage_name, outcome_type, channel_id)` with probability `> 0` (including `credit_decision` `dropped_off` and `stalled`) | Crash or `NULL` reason on non-completed/stalled event | Pre-check every non-zero failure/withdrawal/stall outcome has at least one matching reason code with positive weight | `src/generate_data.py` | `tests/test_generator.py` |
| `EC-CFG-05` | **P1** | Full v1 | Extreme log-normal TAT parameters (`sigma <= 0` or absurd tail draws producing multi-year TATs) | Unreadable charts, distorted `mean`/`p90` | Validate `sigma > 0`; apply configurable `max_stage_tat_hours` cap and log capping count | `config/simulation_config.yaml`, `src/generate_data.py` | `tests/test_generator.py` |
| `EC-CFG-06` | **P1** | Full v1 | Inverted `loan_amount_inr` bounds (`min > max` or `<= 0`) | Invalid loan values | Assert `0 < min <= max` per `vehicle_type` during config validation | `src/generate_data.py` | `tests/test_generator.py` |
| `EC-CFG-07` | **P0** | **MVP** | Invalid waiting-time drop-off settings (`strength < 0`, `ref_wait_hours <= 0`, `max_dropoff_prob` outside `[0, 1]`), or wait-adjusted `p_drop` pushing remaining outcomes negative | `NaN`, division by zero, or negative transition probabilities | Validate `strength >= 0`, `ref_wait_hours > 0`, `0 <= max_dropoff_prob <= 1`; clamp adjusted `p_drop` and re-normalize remaining probabilities proportionally so the vector sums strictly to `1.0` | `src/generate_data.py` | `tests/test_generator.py` |
| `EC-CFG-08` | **P0** | **MVP** | Non-positive or missing `stall_threshold_days` (default `7`) | Every open app falsely labelled `stalled` or `in_progress` | Validate `stall_threshold_days > 0` (numeric); store effective threshold in `generation_metadata.json` | `src/generate_data.py` | `tests/test_generator.py` |
| `EC-CFG-09` | **P0** | **MVP** | Invalid `vehicle_type_adjustments` (`tat_multiplier <= 0`, unknown outcome key, or `prob_deltas` making `completed` or any outcome negative) | Negative probabilities, `NaN` log-normal `mu`, or skipped vehicle differences | Validate `tat_multiplier > 0` and keys match stage outcomes; compute `completed = base - sum(deltas)`, clamp to `[0, 1]`, and fail fast if sum `<= 0` or invalid before re-normalizing | `src/generate_data.py` | `tests/test_generator.py` |

---

## 2. Synthetic Data Generation & State Machine (`src/generate_data.py`, `src/validate_data.py`)

| ID | Priority | Tier | Edge Case / Scenario | Risk if Unhandled | Expected Handling Strategy | Where Handled | Verification |
| :--- | :---: | :---: | :--- | :--- | :--- | :--- | :--- |
| `EC-GEN-01` | **P0** | **MVP** | Stage skipping (e.g., `application` -> `credit_decision` without `kyc`) | Invalid funnel math; `entrants(k+1) > completed(k)` | State machine advances strictly `k` -> `k + 1` only on `completed`; validator checks contiguous `1..m` | `src/generate_data.py`, `src/validate_data.py` | `tests/test_generator.py` |
| `EC-GEN-02` | **P0** | **MVP** | Non-monotonic timestamps (`exited_at < entered_at` or `exited_at(k) > entered_at(k+1)`) | Negative TATs; impossible history | Add non-negative sampled duration to `entered_at`; set next `entered_at >= previous exited_at`; assert monotonicity | `src/generate_data.py`, `src/validate_data.py` | `tests/test_generator.py` |
| `EC-GEN-03` | **P0** | **MVP** | Zero-duration event (`entered_at == exited_at`, e.g., instant digital check) | Rejected if validator requires strict `<` | Allow `stage_tat_hours == 0.0` (`entered_at <= exited_at`); reject negative values | `src/validate_data.py`, `sql/00_schema.sql` | `tests/test_generator.py` |
| `EC-GEN-04` | **P0** | **MVP** | Open terminal events (`stalled` and `in_progress`) leaving `exited_at`, `stage_tat_hours`, `closed_at`, `total_tat_hours` filled with `0` or `snapshot_at` | Biases median TAT downward | Explicitly keep all four columns `NULL` for both `stalled` and `in_progress` events/apps; compute aging separately against `snapshot_at` | `src/generate_data.py`, `sql/04_turnaround_time.sql` | `tests/test_generator.py`, `tests/test_sql_metrics.py` |
| `EC-GEN-05` | **P0** | **MVP** | Timestamp later than `snapshot_at`, exact boundary between `in_progress` and `stalled` (`idle_days == 7.0`), or empty `in_progress` pool | Future timestamps past snapshot, generator/SQL disagreement, negative stall age, or `in_progress` always 0 | Pin `snapshot_at = end_date` (within `< stall_threshold_days`); **no timestamp (`applied_at`, `entered_at`, `exited_at`, `closed_at`) may be later than `snapshot_at`** — any stage that would finish after `snapshot_at` must stay open (`in_progress` if `idle_days < stall_threshold_days`, `stalled` if `>= stall_threshold_days`); assert `in_progress` count `> 0` on default 10K run | `src/generate_data.py`, `src/validate_data.py` | `tests/test_generator.py` |
| `EC-GEN-06` | **P0** | **MVP** | Reason attribution mismatch (`completed`/`in_progress` with non-null `reason_code`, failure/withdrawal/`stalled` with `NULL`, or wrong-stage code) | Misleading Pareto charts & broken FK semantics | Enforce: `reason_code IS NULL` iff `stage_status IN ('completed', 'in_progress')`; otherwise non-null and matches event's `stage_name` and `outcome_type` | `src/generate_data.py`, `src/validate_data.py` | `tests/test_generator.py` |
| `EC-GEN-07` | **P0** | **MVP** | Duplicate `application_id`, `event_id`, or `(application_id, stage_order)` | Double-counted funnel rows | Deterministic unique IDs; PK and `UNIQUE (application_id, stage_order)` constraints in DB & validator | `src/generate_data.py`, `sql/00_schema.sql`, `src/validate_data.py` | `tests/test_generator.py` |
| `EC-GEN-08` | **P0** | **MVP** | `disbursement` (`stage_order = 5`) outcome confusion (`dropped_off`/`stalled`/`in_progress` vs `completed`) | Counting Stage 5 failures as disbursed | Set `final_status = 'disbursed'` strictly when Stage 5 `stage_status = 'completed'` | `src/generate_data.py`, `sql/01_funnel_overview.sql` | `tests/test_sql_metrics.py` |
| `EC-GEN-09` | **P1** | Full v1 | Missing slice coverage (e.g., `commercial_vehicle` x `digital` has 0 apps in tiny configs) | Empty facets in segmentation | Assert non-zero coverage across all 3 channels, both vehicle types, and all 5 stages on full 10K run (allow override in tiny test fixtures) | `src/validate_data.py` | `tests/test_generator.py` |
| `EC-GEN-10` | **P2** | Full v1 | Special chars/commas in `reason_label` or Windows paths with spaces/apostrophes (e.g., `User's Folder`) | CSV parse errors or encoding bugs | Always use `encoding="utf-8"` and `pathlib.Path` | All `src/*.py` | `tests/test_generator.py` |
| `EC-GEN-11` | **P0** | **MVP** | `applications` summary fields (`final_stage`, `final_status`, `terminal_reason_code`, `closed_at`, `passed_credit_decision`, `is_approved_not_disbursed`) out of sync with `stage_events` | Summary table contradicts event audit trail | Derive all terminal & flag columns directly from `stage_events`; cross-check 100% parity in validator | `src/generate_data.py`, `src/validate_data.py` | `tests/test_generator.py` |
| `EC-GEN-12` | **P1** | Full v1 | Extreme wait times cause `p_drop_adj` to hit `max_dropoff_prob` for almost all long-wait apps, leaving very few `completed` slow loans | Sparse tail for slow-channel TAT analysis | Keep `max_dropoff_prob < 1.0` (e.g., `0.85`) and log share of clamped draws; document wait-time drop-off strictly as an illustrative assumption | `config/simulation_config.yaml`, `src/generate_data.py` | `tests/test_generator.py` |
| `EC-GEN-13` | **P0** | **MVP** | `credit_decision` withdrawal (`dropped_off`) accidentally treated as `rejected` | Inflates credit rejection guardrail | Separate `dropped_off` (`customer_withdrawal`) from `rejected` (`credit_rejection`) in generator, schema, SQL, and validator | `src/generate_data.py`, `sql/05_guardrails.sql` | `tests/test_sql_metrics.py` |

---

## 3. Embedded Storage & Loading (`sql/00_schema.sql`, `src/load_db.py`)

| ID | Priority | Tier | Edge Case / Scenario | Risk if Unhandled | Expected Handling Strategy | Where Handled | Verification |
| :--- | :---: | :---: | :--- | :--- | :--- | :--- | :--- |
| `EC-DB-01` | **P0** | **MVP** | Re-running `src/load_db.py` multiple times | Duplicate rows across reloads | Atomic rebuild into temp DB file + swap so re-runs produce identical row counts | `src/load_db.py` | Phase 2 reload check |
| `EC-DB-02` | **P0** | **MVP** | Mid-load failure (missing CSV, corrupt row, constraint error) | Half-loaded/corrupt DB | Write to `.duckdb.tmp` first; swap into `data/nbfc_funnel.duckdb` only after all assertions pass | `src/load_db.py` | Phase 2 test |
| `EC-DB-03` | **P0** | **MVP** | DuckDB file lock on Windows while Streamlit dashboard is open | `IOException: Could not set lock on file` | Open DuckDB with `read_only=True` in dashboard; catch lock errors in `load_db.py` with actionable message | `src/load_db.py`, `dashboard/app.py` | Smoke test |
| `EC-DB-04` | **P0** | **MVP** | Empty strings `""` parsed as empty string instead of `NULL` | Broken FK checks or `IS NULL` filters | Pass `nullstr=''` on CSV load; verify zero rows with `reason_code = ''` | `src/load_db.py`, `src/validate_data.py` | Phase 2 check |
| `EC-DB-05` | **P1** | Full v1 | CSV column order drift or unexpected extra columns | Silent column misalignment | Use explicit column lists in `INSERT INTO ... SELECT ...` and verify required headers | `src/load_db.py` | Phase 2 check |
| `EC-DB-06` | **P1** | Full v1 | Timezone mismatch (naive vs UTC/IST) | Skewed TAT offsets | Keep timestamps consistently timezone-naive synthetic local timestamps (recorded in metadata) | `src/generate_data.py`, `sql/00_schema.sql` | `tests/test_generator.py` |
| `EC-DB-07` | **P1** | Full v1 | Missing `data/raw/` files or `generation_metadata.json` | Cryptic DuckDB error | Pre-check files exist before connecting; hint to run `python src/run_pipeline.py` | `src/load_db.py` | Manual check |
| `EC-DB-08` | **P2** | Full v1 | Malformed data bypassing Python layer | Polluted database | SQL `CHECK` constraints (`stage_order BETWEEN 1 AND 5`, `stage_tat_hours >= 0`, enum `IN (...)` incl. `in_progress`) | `sql/00_schema.sql` | Phase 2 test |

---

## 4. SQL Analytics & Metrics Math (`sql/01..06_*.sql`)

| ID | Priority | Tier | Edge Case / Scenario | Risk if Unhandled | Expected Handling Strategy | Where Handled | Verification |
| :--- | :---: | :---: | :--- | :--- | :--- | :--- | :--- |
| `EC-SQL-01` | **P0** | **MVP** | Zero-row cohort or zero denominator (including slice where 100% of apps are `in_progress`) | Division-by-zero or misleading `0.0%` | Use `NULLIF(denominator, 0)` everywhere; render `NULL` as `N/A` in dashboard | `sql/01..06_*.sql`, `dashboard/components/kpi_cards.py` | `tests/test_sql_metrics.py` |
| `EC-SQL-02` | **P0** | **MVP** | Integer division truncation (`1 / 2 == 0`) | Rates collapse to `0` | Cast numerators with `CAST(... AS DOUBLE)` | `sql/01..06_*.sql` | `tests/test_sql_metrics.py` |
| `EC-SQL-03` | **P0** | **MVP** | Double-counting applications across `stage_events` joins | Inflated funnel totals or conversion `> 100%` | Use `COUNT(DISTINCT application_id)` and assert `0 <= rate <= 1` | `sql/01..06_*.sql`, `tests/test_reconciliation.py` | `tests/test_sql_metrics.py` |
| `EC-SQL-04` | **P0** | **MVP** | Open events (`stalled` and `in_progress`) biasing stage TAT medians | Artificially fast TAT | Filter `WHERE exited_at IS NOT NULL` for closed TAT; report open aging separately via `GREATEST(0, DATE_DIFF('second', entered_at, snapshot_at) / 3600.0)` | `sql/04_turnaround_time.sql` | `tests/test_sql_metrics.py` |
| `EC-SQL-05` | **P1** | Full v1 | Mixing `completed` TAT with fast `dropped_off` / `rejected` TAT | Auto-rejects disguise slow approvals | Segment TAT by `(stage_name, channel_id, stage_status)`; highlight **completed** median TAT | `sql/04_turnaround_time.sql` | `tests/test_sql_metrics.py` |
| `EC-SQL-06` | **P1** | Full v1 | Tied bottlenecks (identical lowest conversion % or highest volume loss) | Unstable headline | Deterministic tie-breaking (`stage_order ASC`) and flag exact ties | `sql/01_funnel_overview.sql`, `src/analyze_funnel.py` | `tests/test_sql_metrics.py` |
| `EC-SQL-07` | **P1** | Full v1 | Partial boundary months in `date_window` (few days of data) | Artificial spikes/dips in trends | Add `is_partial_month` flag and display `app_count` in tooltips | `sql/06_marts.sql`, `dashboard/pages/1_Overview.py` | `tests/test_sql_metrics.py` |
| `EC-SQL-08` | **P1** | Full v1 | KYC stall share denominator ambiguity (mature all apps vs. mature KYC entrants) | Confusing exec vs. ops figures | Expose both `kyc_stalled_pct_of_mature_apps` and `kyc_stalled_pct_of_mature_kyc_entrants` plus `kyc_in_progress_count` | `sql/01_funnel_overview.sql`, `sql/03_channel_comparison.sql` | `tests/test_sql_metrics.py` |
| `EC-SQL-09` | **P2** | Full v1 | Cumulative Pareto share slightly exceeds `100.0%` from rounding | Awkward `100.1%` label | Accumulate unrounded ratios; round only at display layer | `sql/02_dropoff_reasons.sql` | `tests/test_sql_metrics.py` |
| `EC-SQL-10` | **P2** | Full v1 | DuckDB-specific syntax if ported to SQLite | Queries fail on SQLite | Isolate DuckDB-specific expressions (`MEDIAN`, `PERCENTILE_CONT`, `DATE_DIFF`) with comments | `sql/04_turnaround_time.sql` | Code review |
| `EC-SQL-11` | **P0** | **MVP** | `stalled` apps accidentally excluded from conversion denominator | Overstates conversion rate | Keep `stalled` (>= 7d idle) **IN** mature conversion denominator as non-converted | `sql/01_funnel_overview.sql` | `tests/test_sql_metrics.py` |
| `EC-SQL-12` | **P0** | **MVP** | `in_progress` apps (< 7d idle) included in current stage's mature conversion denominator, failure reasons, or `approved_not_disbursed` — OR accidentally dropped from earlier stages they already completed | Distorts recent conversion; mislabels active apps as failures; undercounts earlier stages | Keep every `in_progress` app counted as **`completed` in all earlier stages it already finished**; exclude it only from its current stage's mature denominator, overall mature North Star denominator, credit-rejection denominator, failure reasons, and `approved_not_disbursed`; always show `in_progress_count` and share separately | `sql/01..06_*.sql` | `tests/test_sql_metrics.py` |
| `EC-SQL-13` | **P0** | **MVP** | Overall median TAT includes rejected, dropped-off, `stalled`, or `in_progress` apps (or cohort has 0 disbursed loans) | Misleading end-to-end speed | Compute overall median TAT strictly as `MEDIAN(closed_at - applied_at)` where `final_stage = 'disbursement' AND final_status = 'disbursed'`; return `NULL` / `N/A` if 0 disbursed loans | `sql/03_channel_comparison.sql`, `sql/04_turnaround_time.sql` | `tests/test_sql_metrics.py` |
| `EC-SQL-14` | **P0** | **MVP** | "Approved but not disbursed" counts only `approval` stage and omits `disbursement` drop-offs/stalls | Understates post-credit loss | Define strictly as `passed_credit_decision = TRUE AND final_status NOT IN ('disbursed', 'in_progress')` (covers both Approval and Disbursement stages) | `sql/01_funnel_overview.sql`, `sql/02_dropoff_reasons.sql` | `tests/test_sql_metrics.py` |

---

## 5. Python Analysis, Reconciliation & Impact Sizing (`src/analyze_funnel.py`)

| ID | Priority | Tier | Edge Case / Scenario | Risk if Unhandled | Expected Handling Strategy | Where Handled | Verification |
| :--- | :---: | :---: | :--- | :--- | :--- | :--- | :--- |
| `EC-ANL-01` | **P0** | **MVP** | Floating-point mismatch between DuckDB `DOUBLE` and pandas `float64` | Flaky reconciliation tests | Compare within `1e-6` (and check `NULL`/`NaN` equality explicitly) | `tests/test_reconciliation.py` | `pytest` |
| `EC-ANL-02` | **P0** | **MVP** | `NaN` / `Infinity` serialized into JSON exports | Non-standard JSON breaks parsers | Convert `NaN`/`NaT`/`inf` to `None` and dump with `allow_nan=False` | `src/analyze_funnel.py` | `tests/test_reconciliation.py` |
| `EC-ANL-03` | **P1** | Full v1 | "What-if" lift pushes stage conversion above `100%` | Impossible projected disbursements | Clamp to `min(1.0, current_rate + lift)` | `src/analyze_funnel.py`, `dashboard/pages/5_Recommendations.py` | Unit test |
| `EC-ANL-04` | **P1** | Full v1 | Multi-stage "what-if" lift double-counting | Overstated ROI | Compute isolated single-stage lift holding downstream rates fixed; label as illustrative estimate | `src/analyze_funnel.py`, `dashboard/pages/5_Recommendations.py` | Unit test |
| `EC-ANL-05` | **P1** | Full v1 | Stale DB/marts out of sync with `data/raw/` | Mixed-seed outputs across layers | Copy `seed`, `config_hash`, `snapshot_at`, `stall_threshold_days` into `analysis_summary.json` and warn/fail on mismatch | `src/load_db.py`, `src/analyze_funnel.py` | `src/validate_data.py` |
| `EC-ANL-06` | **P2** | Full v1 | Fractional projected loans in "what-if" output | Awkward wording (`42.37 loans`) | Round to integer with `~` prefix in UI summaries | `dashboard/pages/5_Recommendations.py` | Visual check |

---

## 6. Evidence-Gated Recommendations (`src/recommendations.py` — `[MVP core]` / `[Full v1 polish]`)

| ID | Priority | Tier | Edge Case / Scenario | Risk if Unhandled | Expected Handling Strategy | Where Handled | Verification |
| :--- | :---: | :---: | :--- | :--- | :--- | :--- | :--- |
| `EC-REC-01` | **P1** | **MVP** *(basic msg)* | Zero triggers fire | Blank screen or fabricated issue | Emit explicit *"No configured threshold breached"* message *(Full v1: show closest-to-threshold stage)* | `src/recommendations.py`, `dashboard/pages/5_Recommendations.py` | Unit test |
| `EC-REC-02` | **P1** | **MVP** *(gating)* | Example recommendation from [context.md](context.md) contradicted by data | Violates *"to be confirmed only if the data supports them"* | Gate rules strictly on computed metrics *(Full v1: collapsed "Evaluated — not triggered" section)* | `src/recommendations.py` | Unit test |
| `EC-REC-03` | **P1** | **MVP** | Small-sample false alarm (`< 30` mature entrants) | Recommending fixes on noise | Enforce `min_sample_size` before firing a trigger | `config/simulation_config.yaml`, `src/recommendations.py` | Unit test |
| `EC-REC-04` | **P1** | **MVP** | Multiple triggers fire simultaneously | Unclear prioritization | Rank triggered recommendations descending by **`loans_lost`** (tie-break deterministically by `rule_id`) | `src/recommendations.py` | Unit test |
| `EC-REC-05` | **P1** | **MVP** | Conversion/speed fix compromises credit quality | Poorer real-world loan book | Require Credit Rejection Rate + **Early Delinquency *(live-pilot guardrail)*** + pilot plan & *Candidate — requires A/B test/pilot* label | `src/recommendations.py`, `dashboard/pages/5_Recommendations.py` | Unit test |
| `EC-REC-06` | **P1** | Full v1 | Slow channel trigger fires when channels have nearly equal TAT | Noise alert | Require slowest channel median TAT to exceed both absolute threshold and relative gap vs. fastest channel | `config/simulation_config.yaml`, `src/recommendations.py` | Unit test |

---

## 7. Interactive Dashboard & UX (`dashboard/`)

| ID | Priority | Tier | Edge Case / Scenario | Risk if Unhandled | Expected Handling Strategy | Where Handled | Verification |
| :--- | :---: | :---: | :--- | :--- | :--- | :--- | :--- |
| `EC-DASH-01` | **P0** | **MVP** | Empty filter state (0 matching apps or all channels deselected) | `KeyError`, empty-chart crash, or division by zero | Short-circuit with `st.info("No applications match the selected filters...")`, show `N/A` KPIs, offer Reset Filters | `dashboard/components/filters.py`, pages 1–5 | Smoke test |
| `EC-DASH-02` | **P0** | **MVP** | Streamlit `date_input` mid-selection returns 1-element tuple | `ValueError` unpacking | Guard `if len(selected_dates) == 2:` else keep prior valid range / prompt user | `dashboard/components/filters.py` | Smoke test |
| `EC-DASH-03` | **P0** | **MVP** | **Averaging pre-aggregated medians** under combined filters | Statistically wrong TAT (Simpson's Paradox) | Query read-only DuckDB `stage_events` directly for exact filtered medians/percentiles | `dashboard/app.py`, `dashboard/pages/4_Turnaround_Time.py` | Cross-check vs. SQL |
| `EC-DASH-04` | **P1** | Full v1 | Stale `@st.cache_data` after re-running `src/run_pipeline.py` | Shows old seed/data | Key cache on DB mtime / metadata hash | `dashboard/app.py` | Smoke test |
| `EC-DASH-05` | **P1** | Full v1 | Tiny filtered cohort (`n < 30` or `n < 5` for box/violin plots) | Misleading plots / noisy % | Show low-sample-size warning badge; fall back from violin to bar/strip if `n < 5` | `dashboard/components/charts.py` | Smoke test |
| `EC-DASH-06` | **P1** | Full v1 | Extreme TAT tail compressing axis | Median/IQR invisible | Optional *Clip axis at p95* / *Log scale* toggle; keep exact unclipped tooltips | `dashboard/pages/4_Turnaround_Time.py` | Smoke test |
| `EC-DASH-07` | **P0** | **MVP** | First-time launch before running pipeline (`nbfc_funnel.duckdb` missing) | Raw Python traceback | Check file existence at startup; show friendly `st.error` with command: `python src/run_pipeline.py` | `dashboard/app.py` | Smoke test |
| `EC-DASH-08` | **P2** | Full v1 | Reset Filters fails to clear Streamlit widget state | Frustrating UX | Use `st.session_state` keys and reset callback | `dashboard/components/filters.py` | Smoke test |
| `EC-DASH-09` | **P2** | Full v1 | Long `reason_label` overlaps bar labels | Unreadable chart | Horizontal bars with dynamic height & full hover tooltip | `dashboard/pages/2_Dropoff_Reasons.py` | Visual check |
| `EC-DASH-10` | **P2** | Full v1 | Single channel selected on Channel Performance page | Odd comparison visual | Render cleanly for 1 channel + note comparison needs 2+ channels | `dashboard/pages/3_Channel_Performance.py` | Smoke test |

---

## 8. Scope, Governance & Production-Adaptation Edge Cases

| ID | Priority | Tier | Edge Case / Scenario | Risk if Unhandled | Expected Handling Strategy | Where Handled |
| :--- | :---: | :---: | :--- | :--- | :--- | :--- |
| `EC-GOV-01` | **P1** | **MVP** *(banner)* | Stakeholders mistake synthetic charts (or assumed wait-time drop-off) for real NBFC facts | Bad business decisions | Persistent disclaimer banner on every dashboard page, metadata JSON, `analysis_summary.json`, and `README.md` | All outputs & UI |
| `EC-GOV-02` | **P1** | **MVP** *(note)* | Early delinquency guardrail missing or faked | Violates scope or metric spec | Show **Early Delinquency** as *"Required live-pilot guardrail (not simulated in v1 synthetic funnel)"* | `sql/05_guardrails.sql`, `dashboard/pages/5_Recommendations.py` |
| `EC-GOV-03` | **P1** | Full v1 | Scope creep into collections, pricing, or fraud detection | Bloats v1 | Reject out-of-scope columns/charts; log outside funnel scope | Design review |
| `EC-GOV-04` | **P2** | Full v1 | Windows PowerShell 5.1 quirks (no `&&`/`||`, spaces/apostrophes in path) | Copy-pasted commands fail | Document PowerShell-friendly commands and `python src/run_pipeline.py` in `README.md` | `README.md` |
| `EC-GOV-05` | **P2** | Future v2 | Live LOS/LMS migration: duplicate webhooks, stage retries, repeat customers, out-of-order events, cancellations | Breaks v1 state-machine assumptions | Out of v1 scope; see [architecture.md §12](architecture.md) | Future v2 ETL |

---

## 9. Edge-Case Verification Matrix

| Test / Check Location | MVP (`P0`) Cases Covered | Full v1 (`P1`/`P2`) Cases Covered |
| :--- | :--- | :--- |
| `tests/test_generator.py` | `EC-CFG-01`..`04`, `EC-CFG-07`..`09`, `EC-GEN-01`..`07`, `EC-GEN-11`, `EC-GEN-13` | `EC-CFG-05`, `EC-CFG-06`, `EC-GEN-09`, `EC-GEN-10`, `EC-GEN-12`, `EC-DB-06` |
| `tests/test_sql_metrics.py` | `EC-GEN-04`, `EC-GEN-08`, `EC-GEN-13`, `EC-SQL-01`..`04`, `EC-SQL-11`..`14` | `EC-SQL-05`..`09` |
| `tests/test_reconciliation.py` | `EC-SQL-03`, `EC-ANL-01`, `EC-ANL-02` | `EC-ANL-03`, `EC-ANL-04` |
| `src/validate_data.py` | `EC-GEN-01`..`07`, `EC-GEN-11`, `EC-GEN-13`, `EC-DB-04` | `EC-GEN-09`, `EC-ANL-05` |
| `src/load_db.py` & Phase 2 checks | `EC-DB-01`..`04` | `EC-DB-05`, `EC-DB-07`, `EC-DB-08` |
| `src/recommendations.py` checks | `EC-REC-01`..`05` *(core MVP)* | `EC-REC-06` |
| Dashboard smoke checks | `EC-DASH-01`..`03`, `EC-DASH-07`, `EC-GOV-01` | `EC-DASH-04`..`06`, `EC-DASH-08`..`10`, `EC-GOV-02`..`04` |
