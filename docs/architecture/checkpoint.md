# 16 November fixture checkpoint

This development-only path implements the frozen closing decisions on
[issue #2](https://github.com/AnasAEA/civiscope/issues/2#issuecomment-6855159628) and
[issue #4](https://github.com/AnasAEA/civiscope/issues/4#issuecomment-6855160222), for
[#5](https://github.com/AnasAEA/civiscope/issues/5) and
[#15](https://github.com/AnasAEA/civiscope/issues/15). It depends on the bounded collector in #22.

## Run the demo

```bash
make setup
make dev
```

Docker must be running. Startup waits for Compose Postgres 17, applies `alembic upgrade head`,
then starts the API, one polling worker and the existing web status page. Ctrl-C stops all three
processes; Postgres and its records remain. The worker needs restarting after code changes.

In a second terminal at the repository root:

```bash
apps/api/.venv/bin/python scripts/checkpoint-smoke.py --api-url http://127.0.0.1:8000
```

This posts a fresh synthetic report, repeats it to verify idempotency, checks that an unauthenticated
receipt read fails, and polls the private receipt until its machine summary arrives. It prints only
the outcome. The API's `/docs` also exposes both endpoints for manual use.

An accepted request body is:

```json
{
  "collection_id": "checkpoint-fixture",
  "submitted_url": "http://checkpoint.example/news/water-notice",
  "contributor": {"session_ref": "synthetic-demo-session", "note": "Synthetic observation."},
  "idempotency_key": "synthetic-demo-report-0001"
}
```

`POST /reports` validates `ReportSubmission` from the shared contracts and returns HTTP 202 with
`receipt_id` and `private_token`, plus `Location: /receipts/{id}`. Supply the private token in
`Authorization: Bearer <private_token>` to `GET /receipts/{id}`. Tokens are never query parameters.
The GET returns `queued`/`running`, or the terminal run status and safe machine summary: version/run
ID, artifact version IDs, titles, stop reason and coverage limitations. It does not return contributor
context, raw exception messages or an assessment. Successful responses have `Cache-Control: no-store`.
Missing tokens receive 401; a wrong token and an unknown receipt both receive 404.

## Persistence and execution decisions

Alembic is the migration tool. Revision `0001_checkpoint` creates exactly four product tables, plus
Alembic's own revision table:

| Table | Stored information |
|---|---|
| `reports` | Original `ReportSubmission` JSONB, fingerprint, collection/key uniqueness and timestamps |
| `investigation_jobs` | Queue and run lifecycle, lease/attempts, frozen `AcquisitionRequest`, completed `InvestigationRunResult` JSONB and safe failure reason |
| `artifact_versions` | Deterministic artifact/version IDs, content digest and complete `ArtifactVersion` JSONB |
| `receipts` | Report/job links and a digest of the private bearer token |

The completed run result is the machine investigation version for this checkpoint; its version ID
is the run ID. Its manifest, provenance, dates, budget, stop reason, limitations and observed
relationships are retained together. There is no separate machine-version, case, endorsement,
correction or assessment table. A terminal job is never claimed again. Artifact insertion and run
completion commit in one transaction. JSONB is revalidated with the shared contracts on receipt reads.
Repeated artifact content reuses its deterministic version row; each run retains its own collection
provenance in its result. Separate reports do not strengthen findings.

Intake writes report, job and receipt in one transaction. Concurrent equal submissions under
`(collection_id, idempotency_key)` return the same receipt and token; conflicting payloads return 409.
`make setup` creates a random receipt signing key in the ignored, mode-600 `.env`. Keep that key stable
across restarts so retries recover the same bearer token; only the token's SHA-256 digest is in the
database. Key rotation/recovery is not implemented. Treat idempotency keys as private request IDs.

The worker claims with `FOR UPDATE SKIP LOCKED` and commits before collecting. A 30-second lease
covers a collector with a 10-second work budget and a 15-second outer deadline. A fresh lease token
fences completion and error writes after recovery. Expired leases are reclaimable, up to three
attempts. Execution exceptions use bounded 1/2-second backoff and the fixed reason
`collector_execution_error`; the third expired lease becomes `worker_lease_expired`.
Expected collector failures retain their typed result and stop reason. `complete` maps to
`succeeded`; `partial`, `blocked`, `failed` keep their contract meanings. Work completion says nothing
about truth. At-least-once execution and deterministic inserts provide deduplication, not exactly-once
collection. For a single polling iteration: `cd apps/api && uv run python -m civiscope_api.worker --once`.

## Fixed source boundary

`CHECKPOINT_ENABLED=true` and `CHECKPOINT_ENVIRONMENT=development` (or `test`) are required. The
default is disabled/hosted. Hosted mode refuses the checkpoint and the fixture collector. No request
field can choose a connector, host map, source policy or budget.

Only the collection and URL above are accepted; other collections, live/private URLs and excerpt-only
reports receive 422 before persistence or fetching. The worker checks the persisted acquisition
request against trusted configuration again. It starts an ephemeral loopback HTTP server serving
`apps/api/src/civiscope_api/fixtures/water-notice.html` and `robots.txt`, maps only
`checkpoint.example` through #22's fixture boundary, and calls the real bounded collector. There is
one page attempt, depth zero, no discovery requests, one concurrent request, no retry and a 100 KB
response cap. No live DNS or internet is needed. The fixture's publication date is synthetic;
collection timestamps are the actual run time.

## Verification and remaining work

`make test` runs unit tests; Postgres integration tests skip unless `CIVISCOPE_TEST_DATABASE_URL` is
set. `make smoke` requires them against Compose Postgres, applies the normal migration, then starts
real API/worker processes and exercises POST -> worker -> GET before checking the existing web app.
The integration suite creates a unique temporary schema, tests migration upgrade/downgrade/reapply,
concurrent intake idempotency, artifact reuse, private receipts, crash recovery, lease fencing and
bounded failures, then drops only that schema. It never truncates development tables.

To run the full test suite against the already-running Compose database directly:

```bash
set -a
. ./.env
set +a
(cd apps/api && CIVISCOPE_TEST_DATABASE_URL="$DATABASE_URL" uv run --locked pytest)
```

The authored corpus, source discovery, compatible work reuse before fetching, excerpt/out-of-scope
contributions, session authentication, retention/deletion operations, retrieval, model calls,
investigation UI, updates, corrections and endorsement remain future work. This is a local fixture
checkpoint, not a hosted intake service. #23 and #24 are independent drafts and are not used here.
