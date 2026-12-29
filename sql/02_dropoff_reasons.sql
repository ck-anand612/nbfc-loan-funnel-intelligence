-- 02_dropoff_reasons.sql
-- Answers: Why do applications fail, withdraw, or stall at each stage?
-- Rule: Includes dropped_off (including credit_decision withdrawals), rejected
--       (including field verification failed), and stalled (>= 7 days idle).
-- Rule: Excludes in_progress (< 7 days idle) because those applications have not failed yet.

WITH totals AS (
    SELECT
        COUNT(DISTINCT CASE WHEN final_status != 'in_progress' THEN application_id END) AS mature_apps
    FROM applications
),
stage_exits AS (
    SELECT
        stage_name,
        COUNT(DISTINCT application_id) AS stage_exit_count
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
    INNER JOIN stage_reasons AS sr
        ON se.reason_code = sr.reason_code
    WHERE se.stage_status IN ('dropped_off', 'rejected', 'stalled')
    GROUP BY
        se.stage_order,
        se.stage_name,
        se.stage_status,
        sr.reason_code,
        sr.reason_category,
        sr.reason_label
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
    -- Share among all exits at this same stage.
    CAST(rc.app_count AS DOUBLE) / NULLIF(sx.stage_exit_count, 0) AS pct_of_stage_exits,
    -- Share of all mature applications in the funnel.
    CAST(rc.app_count AS DOUBLE) / NULLIF(t.mature_apps, 0) AS pct_of_mature_apps,
    -- Share of all failed/withdrawn/stalled applications overall.
    CAST(rc.app_count AS DOUBLE) / NULLIF(te.all_exits, 0) AS pct_of_all_exits,
    -- Running Pareto share (unrounded ratio so cumulative ends at 1.00).
    SUM(CAST(rc.app_count AS DOUBLE) / NULLIF(te.all_exits, 0)) OVER (
        ORDER BY rc.app_count DESC, rc.reason_code ASC
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ) AS cumulative_pareto_share
FROM reason_counts AS rc
INNER JOIN stage_exits AS sx
    ON rc.stage_name = sx.stage_name
CROSS JOIN totals AS t
CROSS JOIN total_exits AS te
ORDER BY rc.app_count DESC, rc.reason_code ASC;
