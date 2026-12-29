-- 06_marts.sql
-- Answers: Builds pre-aggregated analytical tables ("marts") for fast dashboard reads.
-- Note: Latest weeks and months containing in_progress apps (or within stall_threshold_days
--       before snapshot_at) are explicitly flagged as is_incomplete = TRUE for trend charts.

-- 1. Funnel summary mart
CREATE OR REPLACE TABLE mart_funnel_summary AS
WITH stage_stats AS (
    SELECT
        se.stage_order,
        se.stage_name,
        COUNT(DISTINCT se.application_id) AS entrants,
        COUNT(DISTINCT CASE WHEN se.stage_status = 'completed' THEN se.application_id END) AS completed,
        COUNT(DISTINCT CASE WHEN se.stage_status = 'dropped_off' THEN se.application_id END) AS dropped_off,
        COUNT(DISTINCT CASE WHEN se.stage_status = 'rejected' THEN se.application_id END) AS rejected,
        COUNT(DISTINCT CASE WHEN se.stage_status = 'stalled' THEN se.application_id END) AS stalled,
        COUNT(DISTINCT CASE WHEN se.stage_status = 'in_progress' THEN se.application_id END) AS in_progress
    FROM stage_events AS se
    GROUP BY se.stage_order, se.stage_name
),
totals AS (
    SELECT
        COUNT(DISTINCT application_id) AS total_apps,
        COUNT(DISTINCT CASE WHEN final_status != 'in_progress' THEN application_id END) AS mature_apps,
        COUNT(DISTINCT CASE WHEN final_status = 'disbursed' THEN application_id END) AS disbursed_apps,
        COUNT(DISTINCT CASE WHEN final_status NOT IN ('disbursed', 'in_progress') THEN application_id END) AS total_mature_lost,
        COUNT(DISTINCT CASE WHEN is_approved_not_disbursed THEN application_id END) AS approved_not_disbursed_apps,
        COUNT(DISTINCT CASE WHEN passed_credit_decision AND final_status != 'in_progress' THEN application_id END) AS mature_credit_passed_apps
    FROM applications
)
SELECT
    s.stage_order,
    s.stage_name,
    s.entrants,
    (s.entrants - s.in_progress) AS mature_entrants,
    s.completed,
    s.dropped_off,
    s.rejected,
    s.stalled,
    s.in_progress,
    (s.dropped_off + s.rejected + s.stalled) AS mature_lost,
    CAST(s.completed AS DOUBLE) / NULLIF(s.entrants - s.in_progress, 0) AS stage_conversion_rate,
    CAST(s.completed AS DOUBLE) / NULLIF(s.entrants, 0) AS raw_stage_conversion_rate,
    CAST(s.dropped_off + s.rejected + s.stalled AS DOUBLE) / NULLIF(s.entrants - s.in_progress, 0) AS stage_loss_rate,
    CAST(s.completed AS DOUBLE) / NULLIF(t.mature_apps, 0) AS cumulative_mature_conversion_rate,
    CAST(s.dropped_off + s.rejected + s.stalled AS DOUBLE) / NULLIF(t.total_mature_lost, 0) AS share_of_total_loss,
    t.total_apps,
    t.mature_apps,
    t.disbursed_apps,
    CAST(t.disbursed_apps AS DOUBLE) / NULLIF(t.mature_apps, 0) AS north_star_mature_conversion_rate,
    t.approved_not_disbursed_apps,
    CAST(t.approved_not_disbursed_apps AS DOUBLE) / NULLIF(t.mature_credit_passed_apps, 0) AS approved_not_disbursed_rate
FROM stage_stats AS s
CROSS JOIN totals AS t
ORDER BY s.stage_order ASC;

-- 2. Drop-off, withdrawal, rejection & stall reasons mart (excludes in_progress)
CREATE OR REPLACE TABLE mart_dropoff_reasons AS
WITH totals AS (
    SELECT COUNT(DISTINCT CASE WHEN final_status != 'in_progress' THEN application_id END) AS mature_apps
    FROM applications
),
stage_exits AS (
    SELECT stage_name, COUNT(DISTINCT application_id) AS stage_exit_count
    FROM stage_events
    WHERE stage_status IN ('dropped_off', 'rejected', 'stalled')
    GROUP BY stage_name
),
reason_counts AS (
    SELECT
        se.stage_order,
        se.stage_name,
        se.stage_status AS outcome_type,
        sr.reason_code,
        sr.reason_category,
        sr.reason_label,
        COUNT(DISTINCT se.application_id) AS app_count
    FROM stage_events AS se
    INNER JOIN stage_reasons AS sr ON se.reason_code = sr.reason_code
    WHERE se.stage_status IN ('dropped_off', 'rejected', 'stalled')
    GROUP BY se.stage_order, se.stage_name, se.stage_status, sr.reason_code, sr.reason_category, sr.reason_label
),
total_exits AS (
    SELECT SUM(app_count) AS all_exits FROM reason_counts
)
SELECT
    rc.stage_order,
    rc.stage_name,
    rc.outcome_type,
    rc.reason_code,
    rc.reason_category,
    rc.reason_label,
    rc.app_count,
    CAST(rc.app_count AS DOUBLE) / NULLIF(sx.stage_exit_count, 0) AS pct_of_stage_exits,
    CAST(rc.app_count AS DOUBLE) / NULLIF(t.mature_apps, 0) AS pct_of_mature_apps,
    CAST(rc.app_count AS DOUBLE) / NULLIF(te.all_exits, 0) AS pct_of_all_exits,
    SUM(CAST(rc.app_count AS DOUBLE) / NULLIF(te.all_exits, 0)) OVER (
        ORDER BY rc.app_count DESC, rc.reason_code ASC
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ) AS cumulative_pareto_share
FROM reason_counts AS rc
INNER JOIN stage_exits AS sx ON rc.stage_name = sx.stage_name
CROSS JOIN totals AS t
CROSS JOIN total_exits AS te
ORDER BY rc.app_count DESC, rc.reason_code ASC;

-- 3. Channel scorecard mart (disbursed-only overall median TAT)
CREATE OR REPLACE TABLE mart_channel_scorecard AS
WITH app_summary AS (
    SELECT
        a.channel_id,
        c.channel_name,
        c.acquisition_type,
        COUNT(DISTINCT a.application_id) AS total_apps,
        COUNT(DISTINCT CASE WHEN a.final_status != 'in_progress' THEN a.application_id END) AS mature_apps,
        COUNT(DISTINCT CASE WHEN a.final_status = 'disbursed' THEN a.application_id END) AS disbursed_apps,
        COUNT(DISTINCT CASE WHEN a.final_status = 'dropped_off' THEN a.application_id END) AS dropped_off_apps,
        COUNT(DISTINCT CASE WHEN a.final_status = 'rejected' THEN a.application_id END) AS rejected_apps,
        COUNT(DISTINCT CASE WHEN a.final_status = 'stalled' THEN a.application_id END) AS stalled_apps,
        COUNT(DISTINCT CASE WHEN a.final_status = 'in_progress' THEN a.application_id END) AS in_progress_apps,
        COUNT(DISTINCT CASE WHEN a.final_stage = 'kyc' AND a.final_status = 'stalled' THEN a.application_id END) AS kyc_stalled_apps,
        COUNT(DISTINCT CASE WHEN a.final_stage = 'kyc' AND a.final_status = 'in_progress' THEN a.application_id END) AS kyc_in_progress_apps,
        COUNT(DISTINCT CASE WHEN a.is_approved_not_disbursed THEN a.application_id END) AS approved_not_disbursed_apps,
        COUNT(DISTINCT CASE WHEN a.passed_credit_decision AND a.final_status != 'in_progress' THEN a.application_id END) AS mature_credit_passed_apps,
        MEDIAN(CASE WHEN a.final_stage = 'disbursement' AND a.final_status = 'disbursed' THEN a.total_tat_hours END) AS disbursed_median_tat_hours
    FROM applications AS a
    INNER JOIN channels AS c ON a.channel_id = c.channel_id
    GROUP BY a.channel_id, c.channel_name, c.acquisition_type
),
credit_stage AS (
    SELECT
        a.channel_id,
        COUNT(DISTINCT CASE WHEN se.stage_status != 'in_progress' THEN se.application_id END) AS mature_cd_entrants,
        COUNT(DISTINCT CASE WHEN se.stage_status = 'rejected' THEN se.application_id END) AS cd_rejected,
        COUNT(DISTINCT CASE WHEN se.stage_status = 'completed' THEN se.application_id END) AS cd_completed,
        COUNT(DISTINCT CASE WHEN se.stage_status = 'dropped_off' THEN se.application_id END) AS cd_withdrawn
    FROM stage_events AS se
    INNER JOIN applications AS a ON se.application_id = a.application_id
    WHERE se.stage_name = 'credit_decision'
    GROUP BY a.channel_id
),
kyc_stage AS (
    SELECT
        a.channel_id,
        COUNT(DISTINCT CASE WHEN se.stage_status != 'in_progress' THEN se.application_id END) AS mature_kyc_entrants
    FROM stage_events AS se
    INNER JOIN applications AS a ON se.application_id = a.application_id
    WHERE se.stage_name = 'kyc'
    GROUP BY a.channel_id
)
SELECT
    s.channel_id,
    s.channel_name,
    s.acquisition_type,
    s.total_apps,
    s.mature_apps,
    s.disbursed_apps,
    s.dropped_off_apps,
    s.rejected_apps,
    s.stalled_apps,
    s.in_progress_apps,
    CAST(s.disbursed_apps AS DOUBLE) / NULLIF(s.mature_apps, 0) AS mature_disbursal_rate,
    CAST(s.disbursed_apps AS DOUBLE) / NULLIF(s.total_apps, 0) AS raw_disbursal_rate,
    CAST(s.in_progress_apps AS DOUBLE) / NULLIF(s.total_apps, 0) AS in_progress_share,
    s.kyc_stalled_apps,
    s.kyc_in_progress_apps,
    CAST(s.kyc_stalled_apps AS DOUBLE) / NULLIF(s.mature_apps, 0) AS kyc_stalled_pct_of_mature_apps,
    CAST(s.kyc_stalled_apps AS DOUBLE) / NULLIF(k.mature_kyc_entrants, 0) AS kyc_stalled_pct_of_mature_kyc_entrants,
    s.approved_not_disbursed_apps,
    CAST(s.approved_not_disbursed_apps AS DOUBLE) / NULLIF(s.mature_credit_passed_apps, 0) AS approved_not_disbursed_rate,
    CAST(cd.cd_rejected AS DOUBLE) / NULLIF(cd.mature_cd_entrants, 0) AS credit_rejection_rate,
    CAST(cd.cd_rejected AS DOUBLE) / NULLIF(cd.cd_completed + cd.cd_rejected, 0) AS decided_only_credit_rejection_rate,
    CAST(cd.cd_withdrawn AS DOUBLE) / NULLIF(cd.mature_cd_entrants, 0) AS credit_withdrawal_rate,
    s.disbursed_median_tat_hours
FROM app_summary AS s
LEFT JOIN credit_stage AS cd ON s.channel_id = cd.channel_id
LEFT JOIN kyc_stage AS k ON s.channel_id = k.channel_id
ORDER BY mature_disbursal_rate DESC, s.channel_id ASC;

-- 4. Closed stage TAT mart (excludes open stalled/in_progress events)
CREATE OR REPLACE TABLE mart_stage_tat AS
SELECT
    se.stage_order,
    se.stage_name,
    a.channel_id,
    se.stage_status,
    COUNT(*) AS event_count,
    MEDIAN(se.stage_tat_hours) AS median_tat_hours,
    PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY se.stage_tat_hours) AS p75_tat_hours,
    PERCENTILE_CONT(0.90) WITHIN GROUP (ORDER BY se.stage_tat_hours) AS p90_tat_hours,
    AVG(se.stage_tat_hours) AS mean_tat_hours
FROM stage_events AS se
INNER JOIN applications AS a ON se.application_id = a.application_id
WHERE se.exited_at IS NOT NULL
GROUP BY se.stage_order, se.stage_name, a.channel_id, se.stage_status
ORDER BY se.stage_order ASC, a.channel_id ASC, se.stage_status ASC;

-- 5. Open-event aging mart (stalled & in_progress idle age measured at snapshot_at)
CREATE OR REPLACE TABLE mart_open_event_aging AS
WITH meta AS (
    SELECT snapshot_at FROM pipeline_metadata WHERE run_id = 1
)
SELECT
    se.stage_order,
    se.stage_name,
    a.channel_id,
    se.stage_status,
    COUNT(*) AS open_event_count,
    MEDIAN(GREATEST(0.0, DATE_DIFF('second', se.entered_at, m.snapshot_at) / 3600.0)) AS median_idle_hours,
    MAX(GREATEST(0.0, DATE_DIFF('second', se.entered_at, m.snapshot_at) / 3600.0)) AS max_idle_hours
FROM stage_events AS se
INNER JOIN applications AS a ON se.application_id = a.application_id
CROSS JOIN meta AS m
WHERE se.exited_at IS NULL
GROUP BY se.stage_order, se.stage_name, a.channel_id, se.stage_status
ORDER BY se.stage_order ASC, a.channel_id ASC, se.stage_status ASC;

-- 6. Monthly trend mart (flags latest months with open in_progress apps as incomplete)
CREATE OR REPLACE TABLE mart_monthly_trends AS
WITH meta AS (
    SELECT snapshot_at, stall_threshold_days FROM pipeline_metadata WHERE run_id = 1
)
SELECT
    DATE_TRUNC('month', a.applied_at) AS cohort_month,
    COUNT(DISTINCT a.application_id) AS total_apps,
    COUNT(DISTINCT CASE WHEN a.final_status != 'in_progress' THEN a.application_id END) AS mature_apps,
    COUNT(DISTINCT CASE WHEN a.final_status = 'disbursed' THEN a.application_id END) AS disbursed_apps,
    COUNT(DISTINCT CASE WHEN a.final_status = 'in_progress' THEN a.application_id END) AS in_progress_apps,
    COUNT(DISTINCT CASE WHEN a.final_status = 'stalled' THEN a.application_id END) AS stalled_apps,
    CAST(COUNT(DISTINCT CASE WHEN a.final_status = 'disbursed' THEN a.application_id END) AS DOUBLE)
        / NULLIF(COUNT(DISTINCT CASE WHEN a.final_status != 'in_progress' THEN a.application_id END), 0) AS mature_disbursal_rate,
    MEDIAN(CASE WHEN a.final_stage = 'disbursement' AND a.final_status = 'disbursed' THEN a.total_tat_hours END) AS disbursed_median_tat_hours,
    BOOL_OR(
        a.final_status = 'in_progress'
        OR DATE_DIFF('second', a.applied_at, m.snapshot_at) / 86400.0 < m.stall_threshold_days
    ) AS is_incomplete
FROM applications AS a
CROSS JOIN meta AS m
GROUP BY DATE_TRUNC('month', a.applied_at)
ORDER BY cohort_month ASC;

-- 7. Weekly trend mart (flags latest weeks with open in_progress apps as incomplete)
CREATE OR REPLACE TABLE mart_weekly_trends AS
WITH meta AS (
    SELECT snapshot_at, stall_threshold_days FROM pipeline_metadata WHERE run_id = 1
)
SELECT
    DATE_TRUNC('week', a.applied_at) AS cohort_week,
    COUNT(DISTINCT a.application_id) AS total_apps,
    COUNT(DISTINCT CASE WHEN a.final_status != 'in_progress' THEN a.application_id END) AS mature_apps,
    COUNT(DISTINCT CASE WHEN a.final_status = 'disbursed' THEN a.application_id END) AS disbursed_apps,
    COUNT(DISTINCT CASE WHEN a.final_status = 'in_progress' THEN a.application_id END) AS in_progress_apps,
    COUNT(DISTINCT CASE WHEN a.final_status = 'stalled' THEN a.application_id END) AS stalled_apps,
    CAST(COUNT(DISTINCT CASE WHEN a.final_status = 'disbursed' THEN a.application_id END) AS DOUBLE)
        / NULLIF(COUNT(DISTINCT CASE WHEN a.final_status != 'in_progress' THEN a.application_id END), 0) AS mature_disbursal_rate,
    MEDIAN(CASE WHEN a.final_stage = 'disbursement' AND a.final_status = 'disbursed' THEN a.total_tat_hours END) AS disbursed_median_tat_hours,
    BOOL_OR(
        a.final_status = 'in_progress'
        OR DATE_DIFF('second', a.applied_at, m.snapshot_at) / 86400.0 < m.stall_threshold_days
    ) AS is_incomplete
FROM applications AS a
CROSS JOIN meta AS m
GROUP BY DATE_TRUNC('week', a.applied_at)
ORDER BY cohort_week ASC;

-- 8. Guardrails mart
CREATE OR REPLACE TABLE mart_guardrails AS
WITH cd_events AS (
    SELECT
        se.application_id,
        a.channel_id,
        a.vehicle_type,
        DATE_TRUNC('month', a.applied_at) AS cohort_month,
        se.stage_status,
        se.reason_code
    FROM stage_events AS se
    INNER JOIN applications AS a ON se.application_id = a.application_id
    WHERE se.stage_name = 'credit_decision'
)
SELECT
    channel_id,
    vehicle_type,
    cohort_month,
    COUNT(DISTINCT application_id) AS total_cd_entrants,
    COUNT(DISTINCT CASE WHEN stage_status != 'in_progress' THEN application_id END) AS mature_cd_entrants,
    COUNT(DISTINCT CASE WHEN stage_status = 'completed' THEN application_id END) AS approved_count,
    COUNT(DISTINCT CASE WHEN stage_status = 'rejected' THEN application_id END) AS rejected_count,
    COUNT(DISTINCT CASE WHEN reason_code = 'CD_FIELD_VERIFICATION_FAILED' THEN application_id END) AS field_verif_rejected_count,
    COUNT(DISTINCT CASE WHEN stage_status = 'dropped_off' THEN application_id END) AS withdrawn_while_waiting_count,
    COUNT(DISTINCT CASE WHEN stage_status = 'stalled' THEN application_id END) AS stalled_count,
    COUNT(DISTINCT CASE WHEN stage_status = 'in_progress' THEN application_id END) AS in_progress_count,
    CAST(COUNT(DISTINCT CASE WHEN stage_status = 'rejected' THEN application_id END) AS DOUBLE)
        / NULLIF(COUNT(DISTINCT CASE WHEN stage_status != 'in_progress' THEN application_id END), 0) AS credit_rejection_rate,
    CAST(COUNT(DISTINCT CASE WHEN stage_status = 'rejected' THEN application_id END) AS DOUBLE)
        / NULLIF(COUNT(DISTINCT CASE WHEN stage_status IN ('completed', 'rejected') THEN application_id END), 0) AS decided_only_credit_rejection_rate,
    'Live-pilot only (not simulated in v1 synthetic funnel)' AS early_delinquency_status
FROM cd_events
GROUP BY channel_id, vehicle_type, cohort_month
ORDER BY cohort_month ASC, channel_id ASC, vehicle_type ASC;
