-- Live collection on the citizen database, read-only. On the VM, with B1's read-only session
-- (vm-release.sh psql_ro, default_transaction_read_only=on):
--
--   psql_ro < live-jobs.sql
--
-- Each query prints one block. The last two must print 0 rows and only www.gov.uk.

-- Collections in the last hour, by source profile and outcome.
SELECT 'last_hour' AS block,
       request -> 'source_policy' ->> 'policy_id' AS policy,
       kind, status, count(*) AS jobs, max(attempts) AS max_attempts,
       round(avg(extract(epoch FROM finished_at - created_at))::numeric, 1) AS avg_seconds
FROM investigation_jobs
WHERE created_at > now() - interval '1 hour'
GROUP BY 2, 3, 4
ORDER BY 2, 3, 4;

-- The queue: what is waiting, and for how long. The admission limits keep this small
-- (8 pending collections, 2 per investigation).
SELECT 'queue' AS block, kind, status, count(*) AS jobs,
       round(extract(epoch FROM now() - min(created_at))::numeric) AS oldest_seconds
FROM investigation_jobs
WHERE status IN ('queued', 'running')
GROUP BY 2, 3
ORDER BY 2, 3;

-- Why collections failed today. Reasons are codes, never page content.
SELECT 'failures_today' AS block,
       request -> 'source_policy' ->> 'policy_id' AS policy,
       failure_reason, count(*) AS jobs
FROM investigation_jobs
WHERE status = 'failed' AND created_at > now() - interval '24 hours'
GROUP BY 2, 3
ORDER BY 4 DESC;

-- Pages per finished live collection today, and what each fetch ended as.
SELECT 'fetches_today' AS block, a ->> 'fetch_status' AS fetch_status,
       a ->> 'extraction_status' AS extraction_status, count(*) AS pages
FROM investigation_jobs j, jsonb_array_elements(j.result -> 'acquisitions') a
WHERE j.kind = 'contribution' AND j.finished_at > now() - interval '24 hours'
  AND j.request -> 'source_policy' ->> 'policy_id' = 'govuk-news-hosted'
GROUP BY 2, 3
ORDER BY 4 DESC;

-- Rows only format 2 can hold: must be 0 while the rollback image reads format 1 only.
SELECT 'format_2_rows' AS block, count(*) AS rows
FROM investigation_jobs
WHERE result ? 'document_metadata'
   OR jsonb_path_exists(result, '$.acquisitions[*] ? (@.fetch_status == "access_check"
                                       || @.extraction_status == "partial")');

-- Every host a live page came from. Anything but www.gov.uk means the application policy
-- was bypassed: stop the worker (HANDOFF, rollback step 1).
SELECT 'hosts' AS block,
       lower(split_part(split_part(coalesce(a ->> 'final_url', a ->> 'requested_url'), '/', 3),
                        ':', 1)) AS host,
       count(*) AS pages
FROM investigation_jobs j, jsonb_array_elements(j.result -> 'acquisitions') a
WHERE j.kind = 'contribution'
  AND j.request -> 'source_policy' ->> 'policy_id' = 'govuk-news-hosted'
GROUP BY 2
ORDER BY 3 DESC;
