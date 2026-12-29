-- 04_turnaround_time.sql
-- Answers: How long does each stage take, and where do delays build up?
-- Rule: Closed stage TAT excludes open events (stalled / in_progress) so medians are not biased.
-- Rule: Results are split by stage_status so fast rejections do not hide slow completions.
-- Rule: Open-event aging is tracked separately relative to snapshot_at (see 06_marts.sql).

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
INNER JOIN applications AS a
    ON se.application_id = a.application_id
WHERE se.exited_at IS NOT NULL
GROUP BY se.stage_order, se.stage_name, a.channel_id, se.stage_status
ORDER BY se.stage_order ASC, a.channel_id ASC, se.stage_status ASC;
