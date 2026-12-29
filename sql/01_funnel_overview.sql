-- 01_funnel_overview.sql
-- Answers: Where do loan applicants drop off across the 5 stages?
-- Rule: stalled (>= 7 days idle) stays IN mature conversion denominators as non-converted.
-- Rule: in_progress (< 7 days idle) is EXCLUDED from its current stage's mature denominator
--       (but STILL counted as completed in earlier stages it already finished).
-- Rule: "approved but not disbursed" = passed credit_decision and ended non-disbursed
--       (dropped_off or stalled) in either approval or disbursement.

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
    -- Mature entrants exclude only applications currently in_progress at this stage.
    (s.entrants - s.in_progress) AS mature_entrants,
    s.completed,
    s.dropped_off,
    s.rejected,
    s.stalled,
    s.in_progress,
    (s.dropped_off + s.rejected + s.stalled) AS mature_lost,
    -- Mature stage-to-stage conversion (uses NULLIF to avoid division by zero).
    CAST(s.completed AS DOUBLE) / NULLIF(s.entrants - s.in_progress, 0) AS stage_conversion_rate,
    -- Raw conversion includes in_progress in the denominator for transparency.
    CAST(s.completed AS DOUBLE) / NULLIF(s.entrants, 0) AS raw_stage_conversion_rate,
    -- Drop-off share of this stage's mature entrants.
    CAST(s.dropped_off + s.rejected + s.stalled AS DOUBLE) / NULLIF(s.entrants - s.in_progress, 0) AS stage_loss_rate,
    -- Cumulative conversion from total mature applications at Stage 1.
    CAST(s.completed AS DOUBLE) / NULLIF(t.mature_apps, 0) AS cumulative_mature_conversion_rate,
    -- Share of all lost mature loans that exited at this stage.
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
