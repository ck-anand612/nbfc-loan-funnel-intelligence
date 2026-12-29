-- 05_guardrails.sql
-- Answers: Is credit discipline holding steady across channels, vehicle types, and months?
-- Important: credit_rejection_rate INCLUDES "Field verification failed"
--            (CD_FIELD_VERIFICATION_FAILED), which is not purely credit-score based.
-- Important: Early delinquency (e.g., 30+ DPD within 90 days) is a LIVE-PILOT-ONLY
--            guardrail — it is NOT simulated in this v1 synthetic funnel dataset.

WITH cd_events AS (
    SELECT
        se.application_id,
        a.channel_id,
        a.vehicle_type,
        DATE_TRUNC('month', a.applied_at) AS cohort_month,
        se.stage_status,
        se.reason_code
    FROM stage_events AS se
    INNER JOIN applications AS a
        ON se.application_id = a.application_id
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
    -- Primary guardrail: all credit_decision rejections / mature credit_decision entrants.
    CAST(COUNT(DISTINCT CASE WHEN stage_status = 'rejected' THEN application_id END) AS DOUBLE)
        / NULLIF(COUNT(DISTINCT CASE WHEN stage_status != 'in_progress' THEN application_id END), 0) AS credit_rejection_rate,
    -- Reference rate among decided cases only (completed + rejected).
    CAST(COUNT(DISTINCT CASE WHEN stage_status = 'rejected' THEN application_id END) AS DOUBLE)
        / NULLIF(COUNT(DISTINCT CASE WHEN stage_status IN ('completed', 'rejected') THEN application_id END), 0) AS decided_only_credit_rejection_rate,
    'Live-pilot only (not simulated in v1 synthetic funnel)' AS early_delinquency_status
FROM cd_events
GROUP BY channel_id, vehicle_type, cohort_month
ORDER BY cohort_month ASC, channel_id ASC, vehicle_type ASC;
