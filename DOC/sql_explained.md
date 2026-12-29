# SQL Queries Explained (Plain-Language Guide)

> Plain-language walkthrough of every SQL file in `sql/` (`00` through `06`).
> **Reminder:** All numbers below come from our **synthetic** 10,000-application dataset (`seed=42`, `snapshot_at=2026-06-30T23:59:59`, `stall_threshold_days=7`). They demonstrate how the analysis works, not real NBFC performance.

---

## Key Rules Used Across All SQL Files

- **`stalled` (`>= 7` days idle):** Counted as **lost / non-converted** inside mature conversion denominators.
- **`in_progress` (`< 7` days idle):** Still active — **excluded** from its current stage's mature denominator, failure reasons, and approved-but-not-disbursed counts, **while still counted as `completed`** in all earlier stages it already finished.
- **Overall median TAT:** Application-to-disbursement time (`closed_at - applied_at`) for **`disbursed` loans only**.
- **Approved but not disbursed:** Passed `credit_decision` (`completed`) and ended non-disbursed (`dropped_off` or `stalled`) in either **Approval** or **Disbursement**.
- **Credit rejection rate:** Includes **`Field verification failed`** (`CD_FIELD_VERIFICATION_FAILED`), which is not purely credit-score based.

---

## `sql/00_schema.sql` — Database Tables & Guardrails

- **Business question:** How do we store applications, stage steps, and failure reasons cleanly so no bad or duplicate data can sneak in?
- **How it works:** Creates five tables (`pipeline_metadata`, `channels`, `stage_reasons`, `applications`, `stage_events`) with rules that block invalid channels/statuses, negative loan amounts, negative wait times, and duplicate `(application_id, stage_order)` rows. Adds indexes so queries stay fast.
- **Worked example:** If a broken file tries to insert two `kyc` rows for `APP-000001`, the `UNIQUE (application_id, stage_order)` rule rejects the second row automatically.
- **Main result:** Cleanly stores **3** channels, **25** standardized reason codes, **10,000** applications, and **28,476** stage events in `data/nbfc_funnel.duckdb`.

---

## `sql/01_funnel_overview.sql` — Where Applicants Drop Off

- **Business question:** Where in the 5-stage journey do we lose the most customers, and what is our overall conversion rate?
- **How the number is calculated:**
  - `mature_entrants = entrants - in_progress` (at that stage).
  - `stage_conversion_rate = completed / mature_entrants`.
  - `north_star_mature_conversion_rate = disbursed_apps / mature_apps`.
  - `share_of_total_loss = stage mature_lost / total mature lost across all 5 stages`.
- **Worked example (KYC stage):**
  - `8,239` applications entered KYC; `91` are still `in_progress`, leaving `8,148` mature KYC entrants.
  - `4,556` completed KYC → `4,556 / 8,148 = 55.9%` stage conversion.
  - `2,990` dropped off + `602` stalled = `3,592` mature losses (`3,592 / 7,512 total lost = 47.8%` of all lost loans).
- **Main result:**
  - Overall **mature disbursal rate:** **`23.5%`** (`2,304 / 9,816`).
  - **Biggest bottleneck:** **`kyc`** (`55.9%` conversion; `3,592` loans lost = `47.8%` of total loss).
  - **Approved but not disbursed:** **`840` loans** (`26.7%` of mature credit-passed apps).

---

## `sql/02_dropoff_reasons.sql` — Why Applications Fail, Withdraw, or Stall

- **Business question:** What specific reasons explain why applicants leave, get rejected, or stall?
- **How the number is calculated:**
  - Joins `stage_events` to `stage_reasons` keeping only `dropped_off`, `rejected`, and `stalled` (excludes `in_progress`).
  - Counts distinct applications per reason, divides by stage exits (`pct_of_stage_exits`) and all mature apps (`pct_of_mature_apps`), and computes a running Pareto cumulative share (`cumulative_pareto_share`).
- **Worked example (`KYC_INVALID_DOCS`):**
  - `856` applicants dropped off due to invalid/mismatched KYC documents.
  - `856 / 3,592 KYC exits = 23.8%` of KYC losses.
  - `856 / 9,816 mature apps = 8.7%` of all mature applications.
  - Being #1 overall, it accounts for `856 / 7,512 total exits = 11.4%` cumulative Pareto share.
- **Main result:** Top 3 reasons are **Invalid or mismatched KYC documents** (`856`), **Incomplete application form** (`855`), and **Missing required identity or income proof** (`726`). The top 10 reasons explain **`78.3%`** of all lost loans.

---

## `sql/03_channel_comparison.sql` — Which Channel Converts Best and Fastest

- **Business question:** How do `dealer`, `digital`, and `branch` compare on conversion, speed, stalls, and credit rejections?
- **How the number is calculated:**
  - Groups `applications` by `channel_id` and joins `credit_decision` and `kyc` stage counts.
  - `mature_disbursal_rate = disbursed_apps / mature_apps`.
  - `disbursed_median_tat_hours = MEDIAN(total_tat_hours)` for **`disbursed` loans only**.
- **Worked example (`dealer` channel):**
  - `5,015` total applications, `81` `in_progress` → `4,934` mature applications.
  - `1,312` disbursed → `1,312 / 4,934 = 26.6%` mature disbursal rate.
  - Median application-to-disbursement time across those `1,312` disbursed loans = **`91.8 hrs` (3.8 days)**.
- **Main result:**
  - **Best conversion:** `dealer` (**`26.6%`**).
  - **Fastest:** `digital` (**`48.5 hrs` / 2.0 days**, `23.9%` conversion).
  - **Slowest & lowest conversion:** `branch` (**`118.1 hrs` / 4.9 days**, **`16.8%`** conversion).

---

## `sql/04_turnaround_time.sql` — How Long Each Stage Takes

- **Business question:** Where do processing delays build up by stage and channel?
- **How the number is calculated:**
  - Filters to closed events (`WHERE exited_at IS NOT NULL`) so open `stalled` / `in_progress` applications do not pull medians downward.
  - Groups by `(stage_name, channel_id, stage_status)` and calculates `MEDIAN` (p50), `p75`, `p90`, and `AVG`.
- **Worked example (`branch` KYC completed):**
  - Across `1,025` completed KYC events in `branch`, the typical (median) time is **`26.9 hrs`**, while the slowest 10% (`p90`) take **`54.9 hrs` or more**.
- **Main result:** Longest median stage delays are in **`kyc`** and **`credit_decision`** for `branch` (`26.9 h` and `26.2 h`) and `dealer` (`23.2 h` and `21.7 h`). Overall median TAT (disbursed loans only) is **`85.2 hrs` (3.6 days)**.

---

## `sql/05_guardrails.sql` — Credit Quality Guardrail

- **Business question:** Is credit rejection discipline holding steady across channels, vehicle types, and months?
- **How the number is calculated:**
  - Filters `stage_events` to `credit_decision`.
  - `credit_rejection_rate = rejected_count / mature_cd_entrants` (includes `CD_FIELD_VERIFICATION_FAILED`; keeps `dropped_off` withdrawals and `stalled` in the mature denominator).
  - Also computes `decided_only_credit_rejection_rate = rejected / (approved + rejected)` for reference.
  - Flags **early delinquency** explicitly as *"Live-pilot only (not simulated in v1 synthetic funnel)"*.
- **Worked example (overall across all months/segments):**
  - `4,513` mature applicants entered `credit_decision`.
  - `783` were rejected (including `132` for `Field verification failed`).
  - `783 / 4,513 = 17.3%` overall credit rejection rate.
- **Main result:** Credit rejection rate sits near **`16.5%–19.5%`** across channels (`branch 16.5%`, `dealer 16.8%`, `digital 19.5%`), with `132` rejections caused by field verification failure.

---

## `sql/06_marts.sql` — Pre-Built Tables for the Dashboard

- **Business question:** How do we power fast, consistent dashboard pages and warn viewers when recent weeks/months are still incomplete?
- **How the number is calculated:**
  - Builds 8 materialized tables (`mart_funnel_summary`, `mart_dropoff_reasons`, `mart_channel_scorecard`, `mart_stage_tat`, `mart_open_event_aging`, `mart_monthly_trends`, `mart_weekly_trends`, `mart_guardrails`).
  - Adds `is_incomplete = TRUE` on any week or month that still has `in_progress` applications or falls within `stall_threshold_days` (7 days) of `snapshot_at`.
- **Worked example (latest week `2026-06-29`):**
  - `115` applications arrived, `87` are still `in_progress`, `28` are mature, and `0` have disbursed yet → `mature_disbursal_rate = 0.0%` only because the week just started!
  - `is_incomplete = TRUE` flags it so trend charts do not mislead readers into thinking conversions collapsed.
- **Main result:** All 8 dashboard marts build cleanly. Month `2026-06-01` and the latest 3 weeks (`2026-06-15`, `2026-06-22`, `2026-06-29`) are flagged `is_incomplete = TRUE`; earlier months and weeks are complete.
