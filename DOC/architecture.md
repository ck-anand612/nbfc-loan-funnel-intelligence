# NBFC Loan Funnel Intelligence — System Architecture

> Architectural blueprint derived from [context.md](context.md) for analysing a 10,000-application synthetic vehicle-loan funnel across **vehicle dealerships**, **branches**, and **digital** channels.

---

## 1. Architectural Goals & Constraints

### Primary Objectives
- Provide **stage-level visibility** across the five-stage loan journey: `Application -> KYC -> Credit Decision -> Approval -> Disbursement`.
- Answer the four core business questions defined in [context.md](context.md):
  1. **Biggest funnel bottleneck:** Where do applicants drop off?
  2. **Failure reasons:** Why do applications fail, withdraw, or stall (including **approved but not disbursed** across both Approval and Disbursement)?
  3. **Channel performance:** Which channel converts best, and which is slowest?
  4. **Turnaround time (TAT):** How long does each stage take, what is the overall **application-to-disbursement median TAT (disbursed loans only)**, and where do delays accumulate?
- Translate validated analytical findings into **evidence-backed product recommendations** paired with target metrics, guardrails, and A/B test validation plans.

### Scope Boundaries
| In Scope (v1 Architecture) | Out of Scope (v1 Architecture) |
| :--- | :--- |
| Synthetic generation of 10,000 vehicle loan applications | Repayment and collections performance |
| Funnel conversion & stage-to-stage drop-off analysis (`stalled` vs `in_progress` handled explicitly) | Pricing, underwriting scorecards, and interest rate modelling |
| Rejection, drop-off (incl. credit-decision withdrawal), and stall reason analysis | Fraud detection engines |
| Channel comparison (`dealer`, `branch`, `digital`) | Real-time LOS/LMS production integration |
| Stage- and channel-level TAT + disbursed-only overall TAT analysis | Live customer PII handling |
| Interactive dashboard & recommendation tracking | Automated loan decisioning |

### Delivery Tiers: MVP vs. Full v1
| Tier | Included Scope |
| :--- | :--- |
| **MVP (First Working Version)** | Single config (`config/simulation_config.yaml`), 10K generator with waiting-time drop-off & 7-day stall/`in_progress` rules (`snapshot_at = end_date`), `src/run_pipeline.py`, raw validator, DuckDB load, core SQL (`00`–`06`), SQL-vs-pandas reconciliation, core `src/recommendations.py`, all **`P0` edge cases**, and a **basic 5-page Streamlit dashboard** (Overview, Drop-off Reasons, Channel Performance, Turnaround Time, and a basic Recommendations table showing problem, evidence, product fix, target metric, guardrail, and pilot plan) with synthetic disclaimer and working filters. |
| **Full v1 (Post-MVP Polish)** | `P1`/`P2` edge-case polish, rich visual toggles (log-scale/p95 zoom, violin plots, partial-month markers), low-sample-size badges, interactive **"what-if" lift slider**, and un-triggered rule diagnostics on the Recommendations page. |

### Core Design Principles
1. **Reproducibility:** Seeded synthetic generation and deterministic SQL/Python transformations produce identical outputs on every run.
2. **Single Source of Truth:** All assumptions live exclusively in `config/simulation_config.yaml`; all metrics are defined once in the SQL analytical layer and reconciled against Python outputs before rendering in the dashboard.
3. **Config-Driven Assumptions:** Illustrative funnel rates, **waiting-time drop-off sensitivity**, **stall threshold (default 7 days)**, TAT distributions, and reason weights live in `config/simulation_config.yaml`.
4. **Honest Labelling:** Every generated dataset, report, and dashboard screen surfaces a clear disclaimer that the data and behavioural assumptions are synthetic and illustrative.
5. **Local-First Simplicity:** Zero cloud infrastructure required; the full pipeline runs locally via `python src/run_pipeline.py` with standard Python and an embedded analytical database.

---

## 2. High-Level System Architecture

```mermaid
flowchart LR
    subgraph L1["1. Data Generation Layer"]
        CFG["config/simulation_config.yaml (Rates, Wait Sensitivity, Stall Days, TAT, Reasons, Seed)"]
        GEN["src/generate_data.py (10,000 Applications)"]
        CFG --> GEN
    end

    subgraph L2["2. Raw & Storage Layer"]
        RAW["data/raw/ (CSV Exports + Metadata)"]
        DB["Embedded Analytical DB (DuckDB)"]
        GEN --> RAW
        RAW --> DB
    end

    subgraph L3["3. SQL Analytics Layer"]
        DDL["sql/00_schema.sql (Tables & Indexes)"]
        FUN["sql/01_funnel_overview.sql"]
        RSN["sql/02_dropoff_reasons.sql"]
        CHN["sql/03_channel_comparison.sql"]
        TAT["sql/04_turnaround_time.sql"]
        GRD["sql/05_guardrails.sql"]
        MRT["sql/06_marts.sql"]
        DB --> DDL
        DDL --> FUN & RSN & CHN & TAT & GRD
        FUN & RSN & CHN & TAT & GRD --> MRT
    end

    subgraph L4["4. Python Analysis & QA Layer"]
        VAL["src/validate_data.py (Invariants & Reconciliation)"]
        ANL["src/analyze_funnel.py (Segmentation & Bottlenecks)"]
        OUT["data/processed/ (Curated Analytical Marts)"]
        RAW --> VAL
        MRT --> ANL
        DB --> VAL
        ANL --> OUT
    end

    subgraph L5["5. Presentation & Decision Layer"]
        DASH["Interactive Dashboard (Streamlit + Plotly)"]
        REC["src/recommendations.py (Core MVP)"]
        OUT --> DASH
        OUT --> REC
        REC --> DASH
    end
```

### Data Flow Summary
1. **Generate:** `src/generate_data.py` reads all illustrative assumptions exclusively from `config/simulation_config.yaml` and creates 10,000 applications plus chronological stage-event logs.
2. **Validate & Store:** Raw CSV files are checked for structural integrity and loaded atomically into DuckDB (`data/nbfc_funnel.duckdb`).
3. **Transform:** Modular SQL queries compute mature/raw funnel counts, conversion rates, drop-off/rejection/withdrawal breakdowns, channel comparisons, stage & disbursed-only overall TAT percentiles, `stalled` vs. `in_progress` splits, and guardrail metrics.
4. **Analyse:** Python scripts run statistical summaries, reconcile SQL outputs against pandas, rank bottlenecks, and write curated analytical tables to `data/processed/`.
5. **Present:** The Streamlit dashboard consumes the curated marts (and queries DuckDB read-only for exact cross-filtered medians) across all five core views (MVP), with richer visuals and the what-if lift slider added in Full v1.
6. **Orchestrate:** `src/run_pipeline.py` runs Steps 1–4 sequentially with per-step timing logs.

---

## 3. Proposed Repository Structure

```text
NBFC Loan Funnel Intelligence/
├── DOC/
│   └── Prob statement                 # Original problem statement
├── context.md                         # Project context & definitions
├── architecture.md                    # This architecture document
├── implementation_plan.md             # Phase-wise execution plan (MVP & Full v1)
├── edge-case.md                       # Edge cases & handling specification
├── config/
│   └── simulation_config.yaml         # Single config: seed, rates, wait-time drop-off, stall days, TAT, reasons
├── data/
│   ├── raw/                           # Generated synthetic CSV files + generation_metadata.json
│   ├── processed/                     # Curated analytical mart outputs (Parquet + CSV)
│   └── nbfc_funnel.duckdb             # Embedded analytical database
├── sql/
│   ├── 00_schema.sql                  # Normalized tables, constraints, and indexes
│   ├── 01_funnel_overview.sql         # Stage volumes, mature/raw conversion, approved-not-disbursed
│   ├── 02_dropoff_reasons.sql         # Failure, withdrawal & stall reasons by stage/channel/vehicle
│   ├── 03_channel_comparison.sql      # Dealer vs Branch vs Digital scorecard
│   ├── 04_turnaround_time.sql         # Stage median/p75/p90, disbursed-only overall TAT, stall/in-progress age
│   ├── 05_guardrails.sql              # Credit rejection rate & live-pilot early delinquency note
│   └── 06_marts.sql                   # Materialized analytical views for dashboard consumption
├── src/
│   ├── __init__.py
│   ├── run_pipeline.py                # End-to-end orchestrator (generate -> validate -> load -> analyze)
│   ├── generate_data.py               # Synthetic dataset generator (10,000 apps)
│   ├── load_db.py                     # Atomic raw-to-DuckDB loader & schema runner
│   ├── validate_data.py               # Data quality & SQL-vs-Python reconciliation checks
│   ├── analyze_funnel.py              # Deep-dive stats, bottleneck ranking & mart export
│   └── recommendations.py             # [MVP] Core evidence-gated mapping to candidate fixes
├── dashboard/
│   ├── app.py                         # Main Streamlit app entrypoint & disclaimer banner
│   ├── components/
│   │   ├── filters.py                 # Channel, vehicle type, date range sidebar filters
│   │   ├── kpi_cards.py               # North Star, supporting, in_progress & guardrail KPI strip
│   │   └── charts.py                  # Reusable Plotly chart builders
│   └── pages/
│       ├── 1_Overview.py              # [MVP] Funnel overview, biggest bottleneck & approved-not-disbursed
│       ├── 2_Dropoff_Reasons.py       # [MVP] Why applications fail, withdraw, or stall
│       ├── 3_Channel_Performance.py   # [MVP] Dealer vs Branch vs Digital comparison
│       ├── 4_Turnaround_Time.py       # [MVP] Stage TAT, disbursed-only overall TAT, stall aging
│       └── 5_Recommendations.py       # [MVP] Basic table (problem, evidence, fix, metric, guardrail, pilot); [Full v1] what-if slider
├── tests/
│   ├── test_generator.py              # Determinism, waiting-time sensitivity & state-machine tests
│   ├── test_sql_metrics.py            # Funnel math, stall vs in_progress & SQL query tests
│   └── test_reconciliation.py         # Cross-check Python vs SQL KPI parity
├── requirements.txt
└── README.md                          # Setup & end-to-end execution guide
```

---

## 4. Data Architecture & Schema Design

### 4.1 Entity-Relationship Diagram

```mermaid
erDiagram
    APPLICATIONS ||--o{ STAGE_EVENTS : "progresses through"
    STAGE_REASONS ||--o{ STAGE_EVENTS : "explains outcome"
    CHANNELS ||--o{ APPLICATIONS : "originates"

    CHANNELS {
        string channel_id PK "dealer | branch | digital"
        string channel_name
        string acquisition_type "assisted | self_serve"
    }

    APPLICATIONS {
        string application_id PK "APP-000001..APP-010000"
        string channel_id FK "dealer | branch | digital"
        string vehicle_type "car | commercial_vehicle"
        decimal loan_amount_inr "Synthetic requested amount"
        timestamp applied_at "Entry timestamp into Stage 1"
        string final_stage "Last stage reached"
        string final_status "disbursed | dropped_off | rejected | stalled | in_progress"
        string terminal_reason_code FK "Nullable for disbursed or in_progress"
        timestamp closed_at "Nullable if stalled or in_progress"
        decimal total_tat_hours "closed_at - applied_at (nullable if open)"
        boolean passed_credit_decision "True if credit_decision completed"
        boolean is_approved_not_disbursed "True if passed credit & closed/stalled non-disbursed"
    }

    STAGE_EVENTS {
        string event_id PK
        string application_id FK
        int stage_order "1 to 5"
        string stage_name "application | kyc | credit_decision | approval | disbursement"
        timestamp entered_at "Stage entry timestamp"
        timestamp exited_at "Nullable if stalled or in_progress"
        string stage_status "completed | dropped_off | rejected | stalled | in_progress"
        string reason_code FK "Nullable for completed or in_progress"
        decimal stage_tat_hours "exited_at - entered_at (nullable if open)"
    }

    STAGE_REASONS {
        string reason_code PK
        string stage_name "Valid stage for this reason"
        string outcome_type "dropped_off | rejected | stalled"
        string reason_category "e.g., incomplete_application | kyc_docs | customer_withdrawal | credit_risk"
        string reason_label "Human-readable dashboard label"
    }
```

### 4.2 Design Rationale
- **One Row Per Application (`applications`):** Supports fast top-line KPI counts, channel filtering, cohort slicing by `applied_at`, disbursed-only overall TAT aggregation, and explicit flags (`passed_credit_decision`, `is_approved_not_disbursed`) without double-counting.
- **One Row Per Stage Transition (`stage_events`):** Captures the full chronological audit trail (expected ~30,000–45,000 rows for 10,000 applications), enabling exact stage-to-stage conversion, stage TAT distributions, and open-event aging (`stalled` vs. `in_progress`).
- **Controlled Reason Taxonomy (`stage_reasons`):** Prevents inconsistent free-text reasons and guarantees each failure/withdrawal/stall code belongs to exactly one stage and outcome type.
- **Star-Schema Readiness:** Dimensions (`channels`, `stage_reasons`) separate descriptive metadata from event facts, enabling future migration to BI tools or cloud warehouses.

### 4.3 Domain Enumerations

| Field | Allowed Values | Notes |
| :--- | :--- | :--- |
| `channel_id` | `dealer`, `branch`, `digital` | Directly matches the three channels in [context.md](context.md). |
| `vehicle_type` | `car`, `commercial_vehicle` | Reflects the NBFC's two product lines; supports segmentation. |
| `stage_name` (`stage_order`) | `application` (1), `kyc` (2), `credit_decision` (3), `approval` (4), `disbursement` (5) | Strict sequential order; no stage skipping permitted. |
| `stage_status` | `completed`, `dropped_off`, `rejected`, `stalled`, `in_progress` | `completed` advances to next stage (or completes funnel at Stage 5); `in_progress` is open and `< stall_threshold_days`; `stalled` is open and `>= stall_threshold_days`. |
| `final_status` | `disbursed`, `dropped_off`, `rejected`, `stalled`, `in_progress` | `disbursed` strictly requires Stage 5 `stage_status = 'completed'`. |
| `reason_category` *(illustrative)* | `incomplete_application`, `document_or_kyc_issue`, `customer_withdrawal`, `credit_rejection`, `approved_not_disbursed`, `processing_delay_stall` | `customer_withdrawal` covers applicants who withdraw or pick another lender while waiting (including at `credit_decision`). |

> **Note on Early Delinquency Guardrail:** [context.md](context.md) defines *repayment and collections performance* as out of scope while listing *early delinquency* as a guardrail alongside *credit rejection rate*. In v1, the database models **credit rejection rate** directly from `stage_events`. Early delinquency is surfaced as a **required live-pilot guardrail** (placeholder note — never fabricated synthetic repayment rows).

---

## 5. Funnel State Machine & Transition Rules

Every synthetic application follows this strict directed state machine:

```mermaid
stateDiagram-v2
    [*] --> Application : applied_at
    Application --> KYC : completed
    Application --> Dropped_App : dropped_off (incomplete / withdrawal)
    Application --> Open_App : stalled (>=7d) / in_progress (<7d)

    KYC --> Credit_Decision : completed
    KYC --> Dropped_KYC : dropped_off (docs / withdrawal)
    KYC --> Open_KYC : stalled (>=7d) / in_progress (<7d)

    Credit_Decision --> Approval : completed
    Credit_Decision --> Rejected_Credit : rejected (credit_rejection)
    Credit_Decision --> Dropped_Credit : dropped_off (withdrew while waiting)
    Credit_Decision --> Open_Credit : stalled (>=7d) / in_progress (<7d)

    Approval --> Disbursement : completed
    Approval --> Dropped_Approval : dropped_off (approved_not_disbursed)
    Approval --> Open_Approval : stalled (>=7d) / in_progress (<7d)

    Disbursement --> Disbursed : completed
    Disbursement --> Dropped_Disb : dropped_off (approved_not_disbursed)
    Disbursement --> Open_Disb : stalled (>=7d) / in_progress (<7d)

    Disbursed --> [*]
    Dropped_App --> [*]
    Open_App --> [*]
    Dropped_KYC --> [*]
    Open_KYC --> [*]
    Rejected_Credit --> [*]
    Dropped_Credit --> [*]
    Open_Credit --> [*]
    Dropped_Approval --> [*]
    Open_Approval --> [*]
    Dropped_Disb --> [*]
    Open_Disb --> [*]
```

### Key State Machine Invariants
- **Single Entry:** All 10,000 applications enter `application` (`stage_order = 1`).
- **No Skipping:** Reaching stage `k` requires a `completed` event in stage `k - 1`.
- **Single Terminal Outcome:** Every application ends in exactly one `final_status` (`disbursed`, `dropped_off`, `rejected`, `stalled`, or `in_progress`).
- **Stall vs. In-Progress Classification:** For any open event (`exited_at IS NULL`), let `idle_days = (snapshot_at - entered_at) / 86400s`.
  - If `idle_days >= stall_threshold_days` (default **`7` days**, configurable): `stage_status = 'stalled'`, `reason_code IS NOT NULL`.
  - If `idle_days < stall_threshold_days`: `stage_status = 'in_progress'`, `reason_code IS NULL`.
- **Monotonic Timestamps & Snapshot Cutoff:** For every closed transition `k -> k+1`, `entered_at(k) <= exited_at(k) <= entered_at(k+1)`. **No timestamp may be later than `snapshot_at`** (`applied_at`, `entered_at`, `exited_at`, `closed_at <= snapshot_at`); any stage whose simulated completion/exit time would exceed `snapshot_at` must stay open (`exited_at = NULL`, classified as `in_progress` or `stalled` by the 7-day rule).
- **Reason Attribution:** `reason_code` is `NULL` iff `stage_status IN ('completed', 'in_progress')`; otherwise (`dropped_off`, `rejected`, `stalled`) it is `NOT NULL` and must match the event's `stage_name` and `outcome_type`.
- **Approved but Not Disbursed Definition:** Passed `credit_decision` (`stage_name = 'credit_decision' AND stage_status = 'completed'`) AND final outcome is **not** `disbursed` and **not** `in_progress` (i.e., `dropped_off` or `stalled` in either `approval` or `disbursement`).

---

## 6. Layer-by-Layer Component Specification

### 6.1 Layer 1 — Synthetic Data Generator (`src/generate_data.py`)
- **Single Input Config:** `config/simulation_config.yaml` containing:
  - Total applications (`n_applications = 10000`), `seed`, `date_window` (`start_date`, `end_date`), and `snapshot_at` reference timestamp set **equal to `end_date`** (or within `0`–`2` days, strictly `< stall_threshold_days`) so recent open applications naturally fall inside the `in_progress` window while older open applications become `stalled`.
  - `stall_threshold_days` (default **`7`**).
  - Channel mix (`dealer`, `branch`, `digital`) and vehicle-type mix (`car`, `commercial_vehicle`).
  - Baseline stage outcome probabilities conditioned on `channel_id`, plus configurable **`vehicle_type_adjustments`** (`tat_multiplier` and additive `prob_deltas` per `(vehicle_type, stage_name)`, clamped and re-normalized so `car` and `commercial_vehicle` can differ transparently).
  - **Waiting-time-dependent drop-off configuration *(illustrative assumption)*:**
    - `waiting_time_dropoff.strength` (global default `>= 0`, with optional per-stage overrides; `0` disables the effect).
    - `waiting_time_dropoff.ref_wait_hours` per stage (baseline expected waiting duration).
    - `waiting_time_dropoff.max_dropoff_prob` ceiling in `[0, 1]` to prevent degenerate saturation.
    - Illustrative formula: sample latent wait time `t` from the stage's log-normal distribution; scale baseline `p_drop` upward as wait time exceeds baseline:
      `p_drop_adj = clamp(p_drop_base * exp(strength * max(0, t - ref_wait_hours) / ref_wait_hours), 0, max_dropoff_prob)`
      then re-normalize remaining probabilities (`completed`, `rejected`, open/`stalled`) proportionally so the vector sums strictly to `1.0`.
  - Stage TAT log-normal parameters per `(stage_name, channel_id)` and optional `max_stage_tat_hours` cap.
  - Controlled `stage_reasons` taxonomy and weights per `(stage_name, outcome_type, channel_id)` — including `customer_withdrawal` (`dropped_off`) at `credit_decision`.
  - Recommendation trigger thresholds (for Full v1) and `synthetic_disclaimer` text.
- **Outputs:**
  - `data/raw/applications.csv`
  - `data/raw/stage_events.csv`
  - `data/raw/stage_reasons.csv`
  - `data/raw/channels.csv`
  - `data/raw/generation_metadata.json` (run timestamp, `seed`, `snapshot_at`, `stall_threshold_days`, `waiting_time_dropoff`, row counts, config hash, synthetic disclaimer).

### 6.2 Layer 2 — Embedded Storage Layer (`src/load_db.py`)
- **Engine:** **DuckDB** (`data/nbfc_funnel.duckdb`) for fast OLAP queries, native `MEDIAN()` / `PERCENTILE_CONT`, window functions, and direct Parquet/CSV interoperability.
- **Constraints & Indexes:** Primary keys, `UNIQUE (application_id, stage_order)`, enum `CHECK` constraints, and indexes on `(application_id, stage_order)`, `(channel_id, applied_at)`, and `(stage_name, stage_status)`.
- **Idempotency & Safety:** Loads into a temporary DuckDB file and atomically swaps into `data/nbfc_funnel.duckdb` so re-runs never duplicate rows or corrupt the DB on error.

### 6.3 Layer 3 — SQL Analytics Layer (`sql/`)

| Script | Responsibility | Key Outputs |
| :--- | :--- | :--- |
| `00_schema.sql` | Creates normalized tables and integrity constraints | `channels`, `stage_reasons`, `applications`, `stage_events` |
| `01_funnel_overview.sql` | Stage volumes, `stalled` vs `in_progress` splits, mature & raw conversion, **approved-but-not-disbursed** summary | Funnel table + North Star rate |
| `02_dropoff_reasons.sql` | Aggregates `dropped_off` (incl. credit-decision withdrawal), `rejected`, and `stalled` outcomes (excludes `in_progress`) | Ranked Pareto breakdown |
| `03_channel_comparison.sql` | Volume, mature conversion, credit rejection, KYC stall share, `in_progress` share, and **disbursed-only overall median TAT** by channel | Channel scorecard |
| `04_turnaround_time.sql` | Stage `median`/`p75`/`p90`/`mean` TAT (closed events by outcome), **overall median TAT (disbursed loans only)**, and `stalled`/`in_progress` aging | Delay bottleneck matrix |
| `05_guardrails.sql` | Credit rejection rate (mature denominator) by channel, vehicle type, and month; live-pilot early delinquency note | Guardrail monitoring dataset |
| `06_marts.sql` | Materializes pre-aggregated views/tables for fast dashboard reads (flagging latest weeks/months with open `in_progress` apps as **incomplete** for trend charts) | `mart_funnel_summary`, `mart_dropoff_reasons`, `mart_channel_scorecard`, `mart_stage_tat`, `mart_monthly_trends`, `mart_guardrails` |

### 6.4 Layer 4 — Python Analysis, Orchestration & QA (`src/`)
- **`src/run_pipeline.py`:** Single cross-platform orchestrator executing `generate_data` → `validate_data` → `load_db` → `analyze_funnel` → `recommendations` with per-step timing logs.
- **`src/validate_data.py`:** Automated assertions covering schema/FK integrity, state-machine invariants, `stalled` vs `in_progress` threshold consistency, non-zero `in_progress` count (default 10K run), `approved_not_disbursed` flag parity, config/metadata hash consistency, and non-zero exit on failure.
- **`src/analyze_funnel.py`:** Runs `sql/01..06`, identifies relative & absolute bottleneck stages, computes single-stage "what-if" lift estimates *(Full v1)*, and exports Parquet + CSV marts plus `data/processed/analysis_summary.json`.
- **`src/recommendations.py` *(MVP core)*:** Evaluates evidence-gated trigger rules against `config/simulation_config.yaml` thresholds, **ranks triggered recommendations descending by number of loans lost**, and emits candidate product fixes only when data confirms them, paired with problem, evidence, product fix, target metric, guardrails (including live-pilot early delinquency), and pilot plan.

### 6.5 Layer 5 — Interactive Dashboard Layer (`dashboard/`)
Stack: **Streamlit + Plotly** (reads DuckDB with `read_only=True` for exact filtered medians/percentiles, cached with `@st.cache_data` keyed by DB mtime / metadata hash).

#### Global Persistent Elements
- **Header Banner:** Explicit disclaimer — *"Synthetic illustrative dataset (10,000 applications) — funnel rates, waiting-time drop-off, and 7-day stall rule are illustrative assumptions only."*
- **Sidebar Filters:** Channel (`dealer`, `branch`, `digital`), Vehicle Type (`car`, `commercial_vehicle`), Application Date Range (`applied_at`), Reset Filters.

#### Dashboard Views

| Page | Tier | Core Question Answered | Primary Visuals & KPIs |
| :--- | :---: | :--- | :--- |
| **1. Overview** | **MVP** | Where do applicants drop off overall? | KPI Strip (Total Apps, **North Star: Mature App-to-Disbursement %**, `in_progress` Count/Share, Biggest Bottleneck, **Overall Median TAT — disbursed only**, KYC Stall Share, Credit Rejection Rate, Approved-but-not-disbursed); 5-stage funnel chart; monthly trend *(Full v1: partial-month flags)*. |
| **2. Drop-off Reasons** | **MVP** | Why do applications fail, withdraw, or stall? | Pareto horizontal bar chart (incl. `credit_decision` withdrawals & `approved_not_disbursed` across Approval+Disbursement); stacked stage breakdown; drill-down table (excludes `in_progress`). |
| **3. Channel Performance** | **MVP** | Which channel converts best, and which is slowest? | Channel scorecard (`dealer`, `branch`, `digital`); stage conversion comparison chart; credit rejection, KYC stall & disbursed-only median TAT bars *(Full v1: volume-vs-conversion bubble plot)*. |
| **4. Turnaround Time (Speed)** | **MVP** | How long does each stage take, and where do delays build up? | Stage × Channel **median TAT (hours)** heatmap; **disbursed-only overall median TAT** callout; p50 vs p90 bars; KYC stall & `in_progress` aging summary *(Full v1: box/violin plots + log/p95 zoom toggle)*. |
| **5. Recommendations** | **MVP** *(basic table)* / Full v1 *(what-if slider)* | What should the product fix, and how do we measure it? | **[MVP]** Basic data-confirmed table **ranked by number of loans lost** with columns: **Problem, Evidence, Product Fix, Target Metric, Guardrail** *(incl. live-pilot early-delinquency note)*, **Pilot Plan**. **[Full v1]** Interactive "what-if" lift slider & collapsed un-triggered rule diagnostics. | |

---

## 7. Metrics Computation Specification

All formulas operate over the currently filtered cohort `C` of applications relative to `snapshot_at`.

**Treatment of `stalled` vs. `in_progress`:**
- **`stalled` (`idle_days >= stall_threshold_days`, default 7 days):** Treated as **non-converted** — included **IN** mature conversion denominators and excluded from numerator.
- **`in_progress` (`idle_days < stall_threshold_days`, default < 7 days):** Treated as **unresolved / right-censored** — **still counted as `completed` in every earlier stage it already finished**, and **excluded** only from its current stage's mature conversion denominator, overall mature North Star denominator, credit rejection rate denominator, approved-but-not-disbursed counts, failure-reason charts, and closed TAT medians; **always displayed separately** (`in_progress_count` and `% of total apps`).

| Metric Type | Metric Name | Formula / Definition | Edge-Case Handling |
| :--- | :--- | :--- | :--- |
| **North Star** | Mature Application-to-Disbursement Conversion Rate | `COUNT(DISTINCT disbursed apps) / NULLIF(COUNT(DISTINCT apps WHERE final_status != 'in_progress'), 0)` | Returns `NULL` / `N/A` if mature cohort = 0. Optional secondary *raw* all-apps rate (`disbursed / total_apps`) may be shown in tooltip with clear label. |
| **Supporting** | Mature Stage-to-Stage Conversion Rate (stage `k`) | `COUNT(DISTINCT apps completing stage k) / NULLIF(COUNT(DISTINCT apps entering stage k WHERE stage_status != 'in_progress'), 0)` | `stalled` apps remain in denominator as non-converted; `in_progress` apps at stage `k` are excluded and reported separately. |
| **Supporting** | Approved but Not Disbursed | Count & `%` of mature credit-passed apps where `credit_decision` = `completed` AND `final_status NOT IN ('disbursed', 'in_progress')` (covers Approval + Disbursement exits/stalls) | Separate `in_progress` count for credit-passed apps still `< 7` days idle. |
| **Supporting** | Overall Median Turnaround Time (hours) | `MEDIAN(closed_at - applied_at)` strictly for **`final_status = 'disbursed'` loans only** | Returns `NULL` / `N/A` if 0 disbursed loans in filtered cohort. Never mixes rejected/dropped/stalled/in-progress apps. |
| **Supporting** | Stage Median Turnaround Time (hours) | `MEDIAN(exited_at - entered_at)` for closed events at stage `k` (also `p75`, `p90`, `mean`), segmented by outcome (`completed` primary) | Excludes open events (`stalled` and `in_progress`); open aging reported separately via `GREATEST(0, snapshot_at - entered_at)`. |
| **Supporting** | Share of Applications Stalled at KYC | `COUNT(DISTINCT apps WHERE final_stage = 'kyc' AND final_status = 'stalled') / NULLIF(COUNT(DISTINCT mature apps), 0)` | Also expose `kyc_stalled_pct_of_kyc_entrants` (mature KYC entrants) and `kyc_in_progress_count` separately. |
| **Supporting** | In-Progress Share | `COUNT(DISTINCT apps WHERE final_status = 'in_progress') / NULLIF(COUNT(DISTINCT total apps), 0)` | Always visible alongside headline conversion KPIs so right-censoring is transparent. |
| **Guardrail** | Credit Rejection Rate | `COUNT(DISTINCT apps WHERE stage_name = 'credit_decision' AND stage_status = 'rejected') / NULLIF(COUNT(DISTINCT apps entering credit_decision WHERE stage_status != 'in_progress'), 0)` | Includes **`field verification failed`** (`CD_FIELD_VERIFICATION_FAILED`, not purely credit-score based). Note: `dropped_off` (withdrew while waiting) and `stalled` at `credit_decision` remain in the mature denominator; also expose decided-only rate (`rejected / (completed + rejected)`) in SQL for credit-team clarity. |
| **Guardrail** | Early Delinquency Rate | *Live-pilot-only downstream metric* (e.g., 30+ DPD within 90 days of disbursement) | Out of scope for synthetic funnel dataset; explicitly flagged as required before scaling any launch. |

---

## 8. Data Quality, Validation & Testing Strategy

### 8.1 Pipeline Validation Checks (`src/validate_data.py`)
1. **Volume Check:** Exactly `10,000` unique `application_id` rows (for default config run).
2. **Referential Integrity:** Every FK (`channel_id`, `application_id`, non-null `reason_code`) resolves cleanly; non-null `reason_code` matches event's `stage_name` and `outcome_type`.
3. **Sequential Integrity:** `stage_order` strictly contiguous from `1` with unique `(application_id, stage_order)`.
4. **Timestamp & Open-Event Integrity:** **No timestamp may exceed `snapshot_at`** (`applied_at`, `entered_at`, `exited_at`, `closed_at <= snapshot_at`); any stage that would finish after `snapshot_at` must remain open (`in_progress` or `stalled`); for closed events `entered_at <= exited_at`; monotonic transitions across consecutive stages; for open events (`stalled`, `in_progress`), `exited_at` / `stage_tat_hours` / `closed_at` / `total_tat_hours` are `NULL` and status matches `idle_days >= stall_threshold_days`.
5. **Funnel Monotonicity:** `entrants(k+1) <= completed(k) <= entrants(k)`.
6. **Reason & Flag Completeness:** `reason_code IS NULL` iff `stage_status IN ('completed', 'in_progress')`; `passed_credit_decision` and `is_approved_not_disbursed` agree 100% with `stage_events`.
7. **Distribution Sanity:** Non-zero coverage across all 3 channels, both vehicle types, and all 5 stages (default 10K run).

### 8.2 Automated Tests (`tests/`)
- **`test_generator.py`:** Seed determinism, config validation, waiting-time drop-off monotonicity (higher wait → higher empirical drop-off rate when `strength > 0`; flat when `strength = 0`), **no timestamp later than `snapshot_at` and stages finishing after `snapshot_at` stay open**, `stalled` vs `in_progress` 7-day boundary, **`in_progress` count `> 0`** on the default run (`snapshot_at = end_date`), and state-machine invariants.
- **`test_sql_metrics.py`:** Hand-crafted fixture covering `disbursed`, `credit_decision` withdrawal (`dropped_off`), `rejected`, Approval+Disbursement `approved_not_disbursed`, `stalled` (≥ 7d), and `in_progress` (< 7d) verifying exact mature/raw conversion, disbursed-only overall TAT, stall aging, and zero-denominator `NULL`s.
- **`test_reconciliation.py`:** Verifies SQL mart outputs match independent pandas calculations within `1e-6`.

---

## 9. Technology Stack & Architectural Decisions (ADRs)

| Decision Area | Chosen Option | Rationale | Alternative Considered |
| :--- | :--- | :--- | :--- |
| **Configuration** | Single `config/simulation_config.yaml` | One human-readable source of truth for seed, rates, wait-time sensitivity, stall days, TAT, and reasons. | Splitting across Python constants (`config.py`) + YAML (risk of drift). |
| **Synthetic Data & Analysis** | Python 3.11+ (`pandas`, `numpy`, `pyyaml`) | Standard ecosystem for reproducible simulation, QA, and statistical analysis. | Pure SQL generation (harder to model wait-time-dependent drop-off & right-skewed TAT). |
| **Analytical Database** | DuckDB (embedded) | Fast OLAP queries, native `MEDIAN()` / `PERCENTILE_CONT`, zero server setup, direct Parquet/CSV support. | SQLite (built-in, but lacks native median/percentile functions). |
| **Query Layer** | Modular `.sql` files | Cleanly satisfies SQL analysis requirement; easy to review, test, and port. | Inline SQL inside dashboard code. |
| **Interactive Dashboard** | Streamlit + Plotly | Rapid interactive multi-page dashboard in a single Python repo. | Power BI / Tableau (desktop license & poor git diffing). |
| **Intermediate Format** | Parquet (+ CSV raw exports) | CSV keeps raw outputs inspectable; Parquet preserves strict dtypes and loads fast. | CSV-only (loses strict dtypes/timestamps). |
| **Testing** | `pytest` | Automated verification of invariants, SQL math, and reconciliation. | Manual notebook checks. |

---

## 10. Non-Functional Requirements & Governance

- **Performance:** End-to-end `python src/run_pipeline.py` (10,000 applications, ~30K–45K stage events) completes in **< 10 seconds** locally; dashboard filter updates respond in **< 1 second**.
- **Privacy & Security:** Zero real customer PII; sequential non-identifying keys (`APP-000001`).
- **Transparency:** Illustrative assumptions (synthetic funnel rates, waiting-time drop-off strength, 7-day stall rule) are documented in `config/simulation_config.yaml`, metadata JSON, dashboard banners, and [README.md](README.md).
- **Decision Discipline:** All product recommendations carry status *Candidate — requires real-world A/B test or pilot before launch*.

---

## 11. End-to-End Execution Pipeline

```mermaid
flowchart TD
    R["src/run_pipeline.py"] --> A["1. src/generate_data.py (reads config/simulation_config.yaml)"]
    A --> B["2. src/validate_data.py (Raw & Invariant Checks)"]
    B --> C["3. src/load_db.py (Atomic Load into DuckDB)"]
    C --> D["4. Execute sql/00..06 scripts"]
    D --> E["5. src/analyze_funnel.py + Export Marts"]
    E --> F["6. src/recommendations.py (MVP core)"]
    E --> G["7. pytest (Generator, SQL & Reconciliation Suite)"]
    G --> H["8. Launch dashboard/app.py (read_only DuckDB)"]
```

---

## 12. Production Evolution Path *(Beyond v1 Synthetic Scope)*

If adapted later to a live NBFC environment, the core analytical layer (`sql/01..06`, metrics spec, and dashboard views) stays reusable while ingestion, governance, and experimentation evolve:

1. **Data Ingestion:** Replace `src/generate_data.py` with incremental ETL/ELT connectors ingesting real LOS, eKYC webhook, and LMS events (adding deduplication, retry-attempt handling, and `customer_id` vs `application_id` separation).
2. **Warehouse & Orchestration:** Migrate DuckDB to a cloud warehouse (BigQuery, Snowflake, or Postgres) orchestrated with dbt/Airflow.
3. **Security & Compliance:** Add PII tokenization/masking, RBAC, audit logging, and data-residency controls.
4. **Live Guardrail Feedback Loop:** Join disbursed loans to a delayed repayment cohort table (scoped to 30+/60+ DPD early delinquency) to evaluate speed/conversion gains against credit quality.
5. **Experimentation Tracking:** Add `experiment_id` / `variant` dimensions to evaluate fixes via controlled A/B tests or channel pilots.
