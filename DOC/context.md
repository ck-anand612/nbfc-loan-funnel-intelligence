# NBFC Loan Funnel Intelligence — Project Context

> **Understanding where a vehicle-loan journey loses customers, and what the product should fix.**

---

## Context

A non-banking finance company (NBFC) offering car and commercial vehicle loans receives applications through three channels:
- **Vehicle dealerships**
- **Branches**
- **Digital**

Every application goes through the same five-stage journey:
1. **Application**
2. **KYC** (identity and document verification)
3. **Credit Decision**
4. **Approval**
5. **Disbursement**

---

## Problem Statement

Only a fraction of the customers who apply for a vehicle loan end up with a disbursed loan. The business can see the total number of applications and disbursements, but it can't see where customers leave, why they leave, or which channel loses the most. Without that view, improvement efforts are guesses: more marketing spend, more staff, or changes to the process with no evidence behind them.

**Problem in one line:** Management can't tell where in the loan journey applicants drop off, why, and which fixes would raise the disbursement rate.

---

## Who Is Affected

- **Applicants:** Lose time, repeat paperwork, and often get no clear reason for delays or rejection.
- **Dealers and branch staff:** Spend effort on applications that stall, and lose trust with customers.
- **Product and operations teams:** Can't prioritise fixes without stage-level data.
- **Business leadership:** Pays for acquisition, but a large share of leads never convert to disbursed loans.

---

## Why It Matters

Every drop-off is a lead that was already acquired, so a small gain in conversion is cheaper than finding new applicants. A long processing time also increases the chance that the customer chooses another lender.

---

## Key Questions to Answer

1. **Biggest funnel bottleneck:** Where do applicants drop off between application and disbursement?
2. **Failure reasons:** Why do applications fail? (incomplete applications, document or KYC issues, credit rejection, customer withdrawal while waiting, and **approved but not disbursed** — defined as passing credit decision without reaching disbursement across the Approval and Disbursement stages)
3. **Channel performance:** Which channel converts best, and which is slowest? (dealer, branch, digital)
4. **Turnaround time:** How long does each stage take, and where do delays build up?

---

## Key Definitions

- **Waiting-time drop-off:** In the synthetic dataset, the probability of an applicant dropping off at each stage **increases with waiting time** (configurable strength in `config/simulation_config.yaml`). This is an **illustrative assumption** reflecting that long delays drive customers to other lenders, not a measured causal effect.
- **Credit decision withdrawal & rejections:** At `credit_decision`, an applicant can **`dropped_off`** (withdrew or went to another lender while waiting) or be **`rejected`** — which includes both credit-score/policy rejections and **field verification failed** *(not purely credit-score based, included in the credit rejection rate guardrail)* — in addition to `completed`, `stalled`, or `in_progress`.
- **Approved but not disbursed:** Any application that **passed `credit_decision`** (`credit_decision` status = `completed`) and **did not reach `disbursed`** (terminal outcome in either the **Approval** or **Disbursement** stage). Open applications still `in_progress` in those stages are tracked separately rather than counted as lost.
- **Stalled:** An open application with **no movement for at least a configurable number of days** (default: **7 days**) relative to the dataset snapshot timestamp. Treated as **non-converted** in conversion denominators.
- **In progress:** An open application with no movement yet that is **still inside the stall window** (default: **< 7 days** relative to `snapshot_at`, set equal to `end_date` or within `< stall_threshold_days` so recent applications remain `in_progress`). Treated as **unresolved / right-censored** — **excluded** from mature conversion rate denominators at its current stage (while still counted as **completed** in all earlier stages it already finished), failure-reason breakdowns, and closed TAT medians, and always reported separately alongside headline metrics.
- **Snapshot cutoff rule:** **No timestamp** (`applied_at`, `entered_at`, `exited_at`, or `closed_at`) may be later than `snapshot_at`. Any stage that would finish after `snapshot_at` stays open (`in_progress` if idle `< 7` days, or `stalled` if idle `>= 7` days).
- **Overall median TAT:** Median elapsed time from **application to disbursement** (`closed_at - applied_at`), computed for **`disbursed` loans only**.

---

## Approach

1. Build a synthetic dataset of **10,000 vehicle loan applications** with stage, channel, reason, and timestamps (driven solely by `config/simulation_config.yaml`).
2. Analyse the funnel using **SQL** and **Python**.
3. Present the findings in an **interactive dashboard** (overview, drop-off reasons, channel, and speed).
4. Turn each finding into a **product recommendation** with a metric.

### Example Recommendations *(to be confirmed only if the data supports them)*

| Likely Problem | Possible Product Fix |
| :--- | :--- |
| Drop-off at document verification | Guided document upload with real-time validation |
| Slow processing in some channels | Application tracking and delay alerts |
| Approved but not disbursed | Clearer offer communication and follow-up reminders |

---

## Success Metrics

- **North Star:** Application-to-disbursement conversion rate *(mature cohort: excludes `in_progress` from denominator; includes `stalled` as non-converted; `in_progress` count and share shown alongside)*
- **Supporting:**
  - Stage-to-stage conversion *(mature: excludes `in_progress` at that stage; includes `stalled` as non-converted)*
  - Median turnaround time per stage *(closed events only)* and **overall median TAT** *(application to disbursement, `disbursed` loans only)*
  - Share of applications stalled at KYC *(≥ 7 days without movement, configurable)*
  - Share of applications `in_progress` *(< 7 days without movement, reported separately)*
- **Guardrail:** Credit rejection rate and early delinquency, so that a faster process doesn't approve poorer-quality loans

---

## Scope

- **In scope:** Funnel conversion, rejection and withdrawal reasons, channel comparison, turnaround time, stall vs. in-progress tracking.
- **Failure reasons note:** Customer-stated drop-off reasons include items such as `EMI or interest rate too high`, `loan amount offered too low`, `down payment not arranged`, `customer unavailable for field verification` (at KYC), and `co-applicant or guarantor unavailable`. `Field verification failed` is recorded as a `rejected` outcome at `credit_decision` (not purely credit-score based, and **included** in the credit rejection rate). Including `EMI or interest rate too high` as a **drop-off label** does not bring pricing or interest-rate modelling into scope.
- **Out of scope:** Repayment and collections performance, pricing and interest rates, fraud detection.

---

## Assumptions and Limitations

- The dataset is **synthetic**. The funnel rates, **waiting-time-dependent drop-off strength**, **vehicle-type adjustments** (`car` vs. `commercial_vehicle`), stall threshold (default **7 days**), and reasons are illustrative assumptions based on general lending knowledge, not real company data.
- The findings show how the analysis works, and they are **not facts about any real NBFC**.
- Recommendations would need a **real A/B test or pilot** before any launch.

---

## Related Documents

- Source problem statement: [Prob statement](Prob%20statement)
- System architecture: [architecture.md](architecture.md)
- Implementation plan: [implementation_plan.md](implementation_plan.md)
- Edge cases & handling: [edge-case.md](edge-case.md)
