# NBFC Loan Funnel Intelligence

> **Understanding where a vehicle-loan journey loses customers, and what the product should fix.**

**Live Dashboard:** https://nbfc-loan-funnel-intelligence-zqkwldrjh92cc24mfjjdjs.streamlit.app

> **Synthetic data notice:** This project uses a **synthetic** dataset of **10,000** vehicle-loan applications (`seed = 42`, snapshot date `2026-06-30`). The funnel rates, delays, vehicle-type adjustments, waiting-time drop-off strength, and 7-day stall threshold are illustrative assumptions — **not real NBFC data**. Findings show how the analysis works and are not facts about any real company.

---

## Problem

An NBFC offering car and commercial vehicle loans receives applications through three channels: **Vehicle Dealership**, **Branch**, and **Digital**. Every application moves through five stages:

1. **Application**
2. **KYC** (identity and document verification)
3. **Credit Decision**
4. **Approval**
5. **Disbursement**

Management can see total applications and total disbursements, but cannot see where customers leave, why they leave, or which channel loses the most. Without stage-level visibility, improvement efforts become guesswork.

---

## Why I built this

I have 8+ years of experience in auto loan business management. I built this project to show how a product manager can find where a loan funnel loses customers, prioritise fixes and test them. No employer or customer data is used.

---

## Key Findings *(synthetic illustrative data)*

- **Overall disbursal rate:** **23.5%** of decided applications (`2,304 / 9,816` decided; `184` still in progress; `23.0%` of all `10,000` applications).
- **Median time to disbursal:** **85.2 hours** (`3.6 days`) for disbursed loans only.
- **Biggest drop-off stage:** **KYC** — **55.9%** stage conversion (`4,556 / 8,148` decided KYC entrants) and **3,592** applications lost (**47.8%** of all lost applications).
- **Top 3 reasons overall:**
  1. Invalid or mismatched KYC documents (`856`)
  2. Incomplete application form (`855`)
  3. Missing required identity or income proof (`726`)
- **Approved, not disbursed:** **840** applications (**26.7%** of decided credit-passed applications).
- **Credit rejection rate (guardrail):** **17.3%** (`783 / 4,513` decided Credit Decision entrants), including **132** rejections for *Field verification failed*. Another **433** applicants withdrew while waiting during credit review.
- **By channel:**
  - **Vehicle Dealership (`dealer`):** **26.6%** disbursal rate | **91.8 hrs** (`3.8 days`)
  - **Digital (`digital`):** **23.9%** disbursal rate | **48.5 hrs** (`2.0 days`) — fastest
  - **Branch (`branch`):** **16.8%** disbursal rate | **118.1 hrs** (`4.9 days`) — slowest & lowest conversion
- **By vehicle type:**
  - **Car:** **26.7%** disbursal rate | **81.3 hrs** (`3.4 days`)
  - **Commercial Vehicle:** **17.6%** disbursal rate | **98.3 hrs** (`4.1 days`)

---

## Recommendations *(ranked by addressable applications)*

> **Overlap warning:** The same application can match more than one rule (for example, a KYC stall inside a slow channel). **Do NOT add counts across rows into one total.**
> **Addressable ≠ recovered:** Addressable applications count only the specific reasons a fix can realistically affect — it does **not** mean all of them will be recovered. Every item is a **candidate** requiring a real A/B test or pilot before launch.

| Rank | Problem | Addressable | Total Lost | % of Channel Decided | Candidate Fix |
| :---: | :--- | ---: | ---: | :---: | :--- |
| **1** | High drop-off at KYC document verification | **1,582** | 2,990 | — | Guided document upload with real-time validation *(~8-week A/B test, 845 apps/group to detect a 5 pp drop from 18.5% baseline)* |
| **2** | Slow end-to-end time in Vehicle Dealership | **1,226** | 3,622 | **24.8%** | End-to-end tracking, stage SLA alerts, and digital handoffs |
| **3** | Slow end-to-end time in Branch | **798** | 2,059 | **32.2%** | End-to-end tracking, stage SLA alerts, and digital handoffs |
| **4** | Applications stalling at KYC (≥ 7 days) | **602** | 602 | — | Automated document reminders, SLA queues, and escalation alerts |
| **5** | Verified applicants withdrawing during credit review | **433** | 433 | — | Live status tracking, clear decision ETAs, and underwriter delay alerts |
| **6** | Approved applications lost before disbursement | **291** | 840 | — | Clearer offer breakdown, instant sanction summary, and 24-hour nudges |

All pilots include a **control group**, a **success measure**, and the guardrail that **credit rejection rate should stay stable** (plus **early delinquency** tracked in live pilots only).

---

## Approach

1. **Single configuration file:** All assumptions live in [config/simulation_config.yaml](config/simulation_config.yaml) (no separate Python config file).
2. **Synthetic dataset generator:** [src/generate_data.py](src/generate_data.py) creates 10,000 reproducible applications and 28,476 stage events following the 5-stage journey, with:
   - Configurable **vehicle-type adjustments** (`car` vs. `commercial_vehicle`).
   - **Waiting-time-dependent drop-off** (longer waits increase the chance of dropping off).
   - **Customer withdrawal at Credit Decision** (separate from credit rejections).
   - **Hard snapshot cutoff:** No timestamp is later than `snapshot_at`; stages that would finish later stay open as **in progress** (`< 7` days idle) or **stalled** (`≥ 7` days idle).
3. **Validation & DuckDB storage:** [src/validate_data.py](src/validate_data.py) checks data quality rules; [src/load_db.py](src/load_db.py) loads the CSVs atomically into `data/nbfc_funnel.duckdb` using [sql/00_schema.sql](sql/00_schema.sql).
4. **SQL analytics & reconciliation:** Modular SQL scripts (`sql/01`–`06`) compute all funnel, reason, channel, speed, trend, and guardrail metrics (see [DOC/sql_explained.md](DOC/sql_explained.md)). [tests/test_reconciliation.py](tests/test_reconciliation.py) checks SQL outputs match independent pandas calculations within `1e-6`.
5. **Evidence-gated recommendations:** [src/recommendations.py](src/recommendations.py) triggers fixes only when metrics cross configured policy thresholds, separates **addressable applications** from **total applications lost**, and ranks recommendations by addressable applications.
6. **Interactive dashboard:** A 5-page Streamlit + Plotly app querying DuckDB in read-only mode so filtered medians stay exact.

### Key Metric Rules

- **Decided applications:** Excludes applications still `in_progress` (`< 7` days idle) at that stage; keeps `stalled` (`≥ 7` days idle) as non-converted. An application `in_progress` at a later stage still counts as completed in earlier stages it already finished.
- **Time to disbursal:** Median application-to-disbursement time (`closed_at - applied_at`) for **disbursed loans only**.
- **Approved, not disbursed:** Passed Credit Decision and ended non-disbursed (`dropped_off` or `stalled`) in either **Approval** or **Disbursement**.
- **Credit rejection rate:** Includes **Field verification failed** (not purely credit-score based).

---

## Dashboard Pages

1. **Overview** — Key metrics (decided applications, disbursal rate, in progress, median time to disbursal, biggest drop-off, KYC stalled, approved not disbursed, credit rejection rate), funnel chart with final **Disbursed** bar, stage table, and monthly/weekly trends (incomplete recent periods marked with hollow orange markers).
2. **Drop-off Reasons** — Horizontal bar chart ordered largest-to-smallest across all stages and full reason table using plain-English labels.
3. **Channel Performance** — Scorecard and grouped stage-conversion chart comparing Vehicle Dealership, Branch, and Digital.
4. **Time to Disbursal & Speed** — Disbursed-only overall median time, stage × channel heatmap, per-channel typical vs. slow-tail (90th percentile) chart, **stalled applications by age group** (`7–30`, `31–90`, `Over 90 days`), and open-application aging table.
5. **Recommendations** — Full-dataset view (filters hidden) with a compact summary table and one full-text card per recommendation.

---

## How to Run It

Tested with **Python 3.14.5** and the pinned versions in [requirements.txt](requirements.txt).

From the project folder (Windows PowerShell):

```powershell
# 1. Install dependencies
python -m pip install -r requirements.txt

# 2. Run the full end-to-end pipeline (~7 seconds)
python -m src.run_pipeline

# 3. Run all automated tests (24 tests)
python -m pytest -v

# 4. Launch the interactive dashboard
python -m streamlit run dashboard/app.py
```

To test different assumptions, edit [config/simulation_config.yaml](config/simulation_config.yaml) and re-run `python -m src.run_pipeline`.

---

## Limitations

- The patterns in the findings come from the assumptions used to generate the data. This project shows the method, not real lending behaviour.
- **Synthetic data only:** All applications, funnel rates, delays, vehicle-type adjustments, and waiting-time drop-off relationships are illustrative assumptions — not real company data.
- **Stalled files are never closed in this simulation:** Once an application enters a stalled state (`≥ 7` days idle), the simulation never expires or closes it, so older stalled files keep accumulating idle days up to the snapshot date. In the current run, **555 of 1,043 stalled applications (53.2%) are over 90 days old** (`131` are 7–30 days, `357` are 31–90 days, and `555` are over 90 days).
- **No repayment or early delinquency data:** Repayment/collections performance, pricing/interest-rate modelling, and fraud detection are **out of scope**. Early delinquency (e.g., 30+ DPD within 90 days) must be tracked during real-world pilots before scaling any launch.
- **Incomplete recent periods:** The latest month (`2026-06`) and latest 3 weeks (`2026-06-15`, `2026-06-22`, `2026-06-29`) still contain `in_progress` applications and are flagged as incomplete in trend charts.
- **Pilots required before launch:** Recommendations are candidate fixes derived from synthetic patterns and would require real A/B tests or controlled pilots before production rollout.
- **Customer-stated labels only:** Including *"EMI or interest rate too high"* as a drop-off reason label does not model pricing or interest rates.

---

## Project Documents

- [DOC/Prob statement](DOC/Prob%20statement) — Original problem statement
- [DOC/context.md](DOC/context.md) — Context, definitions, metrics, and scope
- [DOC/architecture.md](DOC/architecture.md) — System architecture & schema design
- [DOC/implementation_plan.md](DOC/implementation_plan.md) — Phase-wise plan (MVP & Full v1)
- [DOC/edge-case.md](DOC/edge-case.md) — Edge cases & handling rules
- [DOC/sql_explained.md](DOC/sql_explained.md) — Plain-language guide to every SQL file
