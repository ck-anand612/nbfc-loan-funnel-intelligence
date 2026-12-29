-- 03_channel_comparison.sql
-- Answers: Which channel converts best, and which is slowest?
-- Rule: Mature disbursal rate excludes in_progress; includes stalled as non-converted.
-- Rule: Overall median TAT is application -> disbursement for DISBURSED loans ONLY.
-- Rule: Credit rejection rate includes field verification failed (CD_FIELD_VERIFICATION_FAILED).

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
        -- Overall median TAT strictly for disbursed loans only (NULL if 0 disbursed).
        MEDIAN(CASE WHEN a.final_stage = 'disbursement' AND a.final_status = 'disbursed' THEN a.total_tat_hours END) AS disbursed_median_tat_hours
    FROM applications AS a
    INNER JOIN channels AS c
        ON a.channel_id = c.channel_id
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
    INNER JOIN applications AS a
        ON se.application_id = a.application_id
    WHERE se.stage_name = 'credit_decision'
    GROUP BY a.channel_id
),
kyc_stage AS (
    SELECT
        a.channel_id,
        COUNT(DISTINCT CASE WHEN se.stage_status != 'in_progress' THEN se.application_id END) AS mature_kyc_entrants
    FROM stage_events AS se
    INNER JOIN applications AS a
        ON se.application_id = a.application_id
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
    -- Credit rejection rate includes field verification failed (not purely credit-score based).
    CAST(cd.cd_rejected AS DOUBLE) / NULLIF(cd.mature_cd_entrants, 0) AS credit_rejection_rate,
    CAST(cd.cd_rejected AS DOUBLE) / NULLIF(cd.cd_completed + cd.cd_rejected, 0) AS decided_only_credit_rejection_rate,
    CAST(cd.cd_withdrawn AS DOUBLE) / NULLIF(cd.mature_cd_entrants, 0) AS credit_withdrawal_rate,
    s.disbursed_median_tat_hours
FROM app_summary AS s
LEFT JOIN credit_stage AS cd
    ON s.channel_id = cd.channel_id
LEFT JOIN kyc_stage AS k
    ON s.channel_id = k.channel_id
ORDER BY mature_disbursal_rate DESC, s.channel_id ASC;
