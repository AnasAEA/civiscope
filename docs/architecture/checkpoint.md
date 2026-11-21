# 16 November fixture checkpoint

This development-only path implements the frozen closing decisions on
[issue #2](https://github.com/AnasAEA/civiscope/issues/2#issuecomment-6855159628) and
[issue #4](https://github.com/AnasAEA/civiscope/issues/4#issuecomment-6855160222), for
[#5](https://github.com/AnasAEA/civiscope/issues/5) and
[#15](https://github.com/AnasAEA/civiscope/issues/15). It depends on the bounded collector in #22,
whose link and feed discovery ([#14](https://github.com/AnasAEA/civiscope/issues/14)) it now runs
over a small authored corpus.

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
receipt read fails, and polls the private receipt until its machine summary arrives. It then requires
several stored pages, at least one of them not submitted, found through both a hyperlink and the
feed. It prints only the outcome. The API's `/docs` also exposes both endpoints for manual use.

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
ID, artifact version IDs, titles, stop reason, coverage limitations and one `pages` entry per stored
page (requested and final URL, the document or feed it was discovered from, discovery method, depth,
fetch time and content digest). Next to it, `investigation` holds the full
`MachineInvestigationVersion` assembled from the run, or null when nothing was collected. It does not
return contributor
context, raw exception messages or an assessment. Successful responses have `Cache-Control: no-store`.
Missing tokens receive 401; a wrong token and an unknown receipt both receive 404.
`GET /receipts/{id}/artifacts/{version_id}` returns the text and passages of one version this
receipt's run collected, with the same token rules, so a client can show quoted spans in context.
The frontend contract is in [api-integration.md](api-integration.md).

## Persistence and execution decisions

Alembic is the migration tool. Revision `0001_checkpoint` creates four product tables,
`0002_run_artifacts` adds a fifth and `0003_machine_investigation` adds two columns to
`investigation_jobs`, next to Alembic's own revision table. `0004_content_version_ids` changes no
schema; it recomputes stored version IDs (see the investigation step):

| Table | Stored information |
|---|---|
| `reports` | Original `ReportSubmission` JSONB, fingerprint, collection/key uniqueness and timestamps |
| `investigation_jobs` | Queue and run lifecycle, lease/attempts, frozen `AcquisitionRequest`, completed `InvestigationRunResult` JSONB, the `MachineInvestigationVersion` JSONB with its `machine_version_id`, and safe failure reason |
| `artifact_versions` | Deterministic artifact/version IDs, content digest and complete `ArtifactVersion` JSONB |
| `receipts` | Report/job links and a digest of the private bearer token |
| `run_artifacts` | One row per page a run fetched and extracted: job, artifact version, requested and final URL, discovered-from URL, discovery method, depth, fetch time and content digest |

`run_artifacts` goes beyond the four tables frozen on issue #4. It exists because an artifact
version is shared by every run that sees the same content, so its embedded provenance is that of the
first run only; the link table keeps each run's own discovery path queryable without reading the
result JSONB. Dropping it again loses no information that the run result does not also hold.

The completed run result keeps its manifest, provenance, dates, budget, stop reason, limitations
and observed relationships together. The machine investigation version assembled from it is stored
on the same job row (see the investigation step below); `machine_version.version_id` in the receipt
is still the run ID, while `investigation.machine_version_id` identifies the version itself. There
is no separate machine-version, case, endorsement, correction or assessment table. A terminal job is never claimed again. Artifact insertion and run
completion commit in one transaction. JSONB is revalidated with the shared contracts on receipt reads.
Repeated artifact content reuses its deterministic version row; each run retains its own collection
provenance in its result and in `run_artifacts`. A rerun over unchanged pages therefore adds no
artifact version. Separate reports do not strengthen findings.

Intake writes report, job and receipt in one transaction. Concurrent equal submissions under
`(collection_id, idempotency_key)` return the same receipt and token; conflicting payloads return 409.
`make setup` creates a random receipt signing key in the ignored, mode-600 `.env`, and only when no
`RECEIPT_SIGNING_KEY` is assigned yet (including `export KEY=value` and spaces around `=`). Keep that key stable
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

## Investigation step

After acquisition the worker calls `civiscope_api.investigation.investigate(run, retrieval)`, the
orchestration from #24: `analyze_evidence` asks the retrieval provider for candidate relationships
and drops any that do not quote the collected text, then `assemble_investigation` builds an
immutable `MachineInvestigationVersion` (artifact manifest, relationships, chronology with declared
and collected times kept apart, methods, coverage and analysis limitations). It is pure computation
on what the run collected: no network. `finish` writes the version and the run in the same
lease-fenced transaction, so a stale worker stores neither and a retried job stores one. A run that
collected nothing has no version.

Analysis runs in a separate process (`investigation/isolation.py`), not a thread. The worker sends
the run and the provider to one long-lived child and waits at most
`min(10 s, lease left - 5 s)`. If the child does not answer, it is terminated (then killed), the
version is built from observed relationships only with a limitation saying retrieval was stopped,
and the next job starts a fresh child. A crashed child is handled the same way. Before, a timeout
only cancelled the asyncio wait: the thread kept running in a one-thread executor and every later
job timed out behind it. The child only returns the `AnalysisResult`, as JSON (the parent never
unpickles anything from it). The parent checks that every suggested relationship is inferred,
connects two versions of the run it sent and quotes their exact text, then assembles the version
itself, so the child cannot change the manifest, the observed relationships or the coverage
limitations. The provider is pickled to the child, so it has to be importable there.

`machine_version_id` covers everything the version claims: artifact versions, each relationship's
`content_fingerprint` (endpoints, type, method, spans with their quotes, score, limitations),
methods, run status and stop reason, coverage and analysis limitations, corrections applied, and
the chronology (each version's title and declared date, which the artifact version ID does not
cover). It leaves out the run ID, `created_at` and collection times, so an unchanged rerun keeps the
same ID. Scores are fingerprinted in one spelling (`repr` of the float, with `-0.0` as `0.0`)
because JSONB gives `-0.0` back as `0` and large floats as integers. Scores must be finite.
`relationship_id` stays the logical identity (versions, type, method) that corrections attach to;
when its content changes between versions, `changes.changed_relationships` lists it. Migration
`0004_content_version_ids` recomputes the IDs already stored in a local database from their stored
content (and back on downgrade), so older receipts still pass the integrity check on read.

Retrieval ([#16](https://github.com/AnasAEA/civiscope/issues/16)) uses Salah's components through
the `RetrievalProvider` protocol (`method`, `related(artifacts)`, optional `limitations` and
`prepare()`). The mode is server configuration only, `RETRIEVAL_MODE` in `.env`; a report cannot
choose it:

| Mode | Provider | State |
|---|---|---|
| `bm25` (default) | `SeedAnchoredBM25`: `BM25Baseline` (bm25s Lucene, k1 1.2, b 0.75), ranking every collected page against the seed found from provenance, not list order | Tested end to end (unit, Postgres, smoke, live run) |
| `disabled` | `NoRetrieval`: no suggestion, and a limitation saying so | Tested |
| `e5` | multilingual-e5-small at the pinned revision, local cache only | Ran through the live worker and Postgres on the training family (3 jobs): model load 6.4 s in `prepare`, analysis 0.13 to 0.72 s. Not covered by CI |
| `verified` | e5 plus the mDeBERTa XNLI classifier, local cache only | Ran the same way (3 jobs): load 7.9 s, analysis 1.19 to 1.55 s. Not covered by CI. The XNLI loader pins no revision yet |

`e5` and `verified` need `sentence-transformers` and `torch`, which are not project dependencies, so
`make dev` cannot start them. To try one locally, after the weights are in the cache:
`RETRIEVAL_MODE=e5 uv run --locked --with sentence-transformers --with torch python -m
civiscope_api.worker` from `apps/api`. In `verified` mode the `score` of an `opposing_stance` or
`same_assertion` suggestion is still the e5 cosine similarity, not the classifier's confidence.

BM25 relationships are always `topical_similarity` with `lexical_bm25` scores: unnormalised, only
comparable inside one run, never support or contradiction. The version carries a limitation that
says so. Before claiming a job, the worker starts the analysis process and calls the provider's
`prepare()` (model loading for e5/verified, nothing for BM25), so loading never uses lease time.
At start, `check_mode_available` refuses to run `e5` or `verified` when the packages or the pinned
weights are missing from the local cache ("Checkpoint worker not started: ..."), instead of quietly
switching to another mode. A provider that raises, times out or crashes during a job does not fail
the run: the version keeps the observed relationships and says retrieval failed, timed out or
stopped. Each finished job logs one line without URLs or text: pages, discovery methods, observed
and inferred counts, acquisition, analysis and total time, lease left and fallback.

Each report is its own investigation (`investigation_id` is the report ID), so no previous version
or reviewer rejection is passed in yet, and `changes` is always null. Two reports on the same seed
give two versions with different IDs over the same artifact versions.

## Fixed source boundary

`CHECKPOINT_ENABLED=true` and `CHECKPOINT_ENVIRONMENT=development` (or `test`) are required. The
default is disabled/hosted. Hosted mode refuses the checkpoint and the fixture collector. No request
field can choose a connector, host map, source policy or budget.

Only the collection above and a seed URL listed in the corpus manifest are accepted by default; other
collections, live/private URLs, corpus pages that are not seeds and excerpt-only reports receive 422
before persistence or fetching. The worker checks the persisted acquisition request against trusted
configuration again: seed, policy reference, depth and budget must all match.

A separate, opt-in live acquisition profile (`collection_id: "govuk-live-pilot"`) exists for the
controlled GOV.UK pilot (`acquisition/govuk.py`). It is disabled by default (`LIVE_PILOT_ENABLED=false`).
When explicitly enabled in `development` or `test` mode, it accepts only the single server-approved
GOV.UK seed URL, runs over `public_boundary()` with `PlannedSource(GOVUK_POLICY, GOVUK_INDEX, GapQueryPlanner())`,
marks the receipt summary `fixture: false`, and enforces finite retention (`LIVE_PILOT_RETENTION_SECONDS`,
default 3600 seconds) by purging expired live-pilot reports, jobs, receipts, `run_artifacts` and
unreferenced `govuk-news` artifact versions. Synthetic and live collections never accept each
other's seeds.

**Timeout and lease budget interaction.** Synthetic fixture jobs (`max_elapsed_seconds=10`) run
under `COLLECTION_TIMEOUT_SECONDS = 15.0` (`15 s` collection + `10 s` analysis + `5 s` finish margin
inside the `30 s` database lease). Because `GOVUK_POLICY` enforces a `1.0 s` minimum interval
between requests to `www.gov.uk`, an 8-page live collection makes up to 12 HTTP requests (~11–12 s)
and uses `GOVUK_PILOT_BUDGET.max_elapsed_seconds = 18.0`. If a live run were wrapped in the
15-second synthetic worker timeout, any run lasting between 15 s and 18 s would be cancelled by the
worker's outer `asyncio.timeout(15.0)` before the collector's 18-second deadline could return a
`partial` result (`stop_reason="time_budget_exhausted"`). That outer `TimeoutError` is caught by
`worker.run_once`, which discards the in-memory pages and calls `checkpoint_store.retry_or_fail`
(re-queueing up to `MAX_ATTEMPTS = 3` times and repeating the live HTTP requests before failing
terminally with `status="failed"` and `failure_reason="collector_execution_error"`). To let the
collector's own 18-second deadline fire first and persist partial evidence in a single attempt,
`_collect_job` uses `LIVE_COLLECTION_TIMEOUT_SECONDS = 20.0` for `govuk-news` jobs. Within the
30-second job lease, a collection taking 18–20 s leaves 10–12 s of lease, so `_run_investigation`
tightens the retrieval timeout to `min(10.0, remaining_lease - 5.0) = 5.0–7.0 s` (and if an
unresponsive socket hits the 20-second outer cutoff, it still falls back to `retry_or_fail` ->
`collector_execution_error`).

**Integration note for PR #57 (citizen update loop).** The in-schema row deletion in
`purge_live_pilot` works on `main`'s five-table checkpoint schema (`0001`–`0004`), but conflicts
with PR #57's migrations `0005`–`0007`, which add restrictive foreign keys from `contributions`,
`machine_versions` and `investigations`, install `BEFORE UPDATE OR DELETE` append-only triggers on
`contributions` and `machine_versions`, and run the application under a `checkpoint_runtime` database
role without `DELETE` privileges. See the [live-source experiment and pilot report](../research/2026-11-13-live-source-experiment.md)
for the full conflict matrix across `checkpoint_store.py`, `worker.py`, `main.py` and retention.

## Discovery over the authored corpus

`apps/api/src/civiscope_api/fixtures/corpus/` holds the corpus: `synthetic-manifest.json`, six
fictional HTML pages and one RSS feed about an invented Town A water notice. Every file name starts
with `synthetic-`, every page carries a visible notice and a metadata marker, and all hosts are
reserved `.example` names. The manifest is the only interface:

| Field | Meaning |
|---|---|
| `synthetic`, `corpus_id`, `version`, `family_id`, `split`, `description`, `reuse` | Identity and reuse terms; `corpus_id`/`version` become the source policy reference |
| `allowed_origins` | The reviewed scope, as `OriginRule` objects. Only these hosts are mapped to loopback |
| `seed_urls` | URLs a report may submit |
| `feed_urls` | The policy's discovery endpoints |
| `robots_txt` | Served at `/robots.txt` |
| `documents[]` | `id`, fictional `url`, local `file`, `content_type`, `role`, `declared_published_at`, `sha256` of the file and `expected_links` |

Loading refuses a manifest that is not marked synthetic, a seed outside `allowed_origins`, a file
whose digest differs from the manifest, a repeated document ID or URL, a document URL that is not a
plain `http://host/path` (no port, query, `%`-escape or upper case, since the fixture server answers
by host and decoded path only), two documents served at the same address, an `out-of-policy-control`
document that `allowed_origins` would permit, and a fixture path that leaves its family directory
(absolute, `..`, another family's folder, or a symlink out). When an evaluation manifest gives no
`allowed_origins`, the adapter derives one exact path per listed document, never a whole host, so an
excluded control on the same host stays unreachable.

Corpus families are registered in `FIXTURE_FAMILIES` (`checkpoint_corpus.py`): the internal Town A
corpus above, kept as the regression, and `boue_bleue_toxique` from `data/synthetic/`, a `train`
family authored by Ilias for [#3](https://github.com/AnasAEA/civiscope/issues/3). The registry is
trusted code: the family for a job comes from the seed the report submitted (only registered seeds
are accepted), and the worker checks the persisted request against it again. A report never names a
path, host mapping or policy. Held-out and test families are refused at registration, as are two
families sharing a seed or policy ID. Evaluation roles map to `seed`, `feed`, `document` or
`out-of-policy-control` before anything reaches the collector, and gold relations are never loaded.

`make corpus` (or `make corpus FAMILY=boue_bleue_toxique`) checks every `data/synthetic` manifest
against its files with the collector's own extractor and feed parser: JSON validity, required
fields, split, reserved hosts, contained fixture paths, ISO dates, the synthetic marker, links on
each page against `expected_explicit_links`, page and feed dates against the manifest, the feed the
seed advertises, guids, gold label references and reachability. Each problem names the family,
document and field. It reports and never repairs.

For each job the worker starts an ephemeral loopback HTTP server for the corpus, maps only the
allowlisted hosts through #22's fixture boundary and calls the real bounded collector with its
`FeedSource` adapter. Nothing in the collector, the boundary or the allowlist logic changed. The
request is depth 2 with at most 8 page attempts, 2 discovery requests, 2 concurrent requests, no
retry, a 10-second budget and a 100 KB response cap. On the current corpus one run:

1. fetches the submitted seed, `/news/water-notice`;
2. follows its in-scope hyperlink to `/news/water-sampling-results` (depth 1) and from there to
   `/news/water-lab-method` (depth 2);
3. reads `/news/feed.xml` and fetches `/news/water-supply-denial`, which no page links to;
4. skips the feed's market-day item as lexically unrelated to the seed;
5. records, without requesting them, the seed's links to `/internal/water-notice-draft` (same host,
   outside the `/news` prefix, and really served by the corpus) and to `rumour-board.example` (a
   host that is not allowlisted and not mapped).

It ends `complete` with four artifact versions, the hyperlinks between them as observed
relationships, and coverage limitations naming the out-of-scope links and the relevance filter. No
live DNS or internet is needed. Publication dates are synthetic; collection timestamps are the
actual run time.

## Verification and remaining work

`make test` runs unit tests; Postgres integration tests skip unless `CIVISCOPE_TEST_DATABASE_URL` is
set. `make smoke` requires them against Compose Postgres, applies the normal migration, then starts
real API/worker processes (worker in `bm25` mode) and exercises POST -> worker -> GET for Town A and
for the training family, where it requires BM25 suggestions and resolves every quoted span through
the evidence endpoint, before checking the existing web app.
The integration suite creates a unique temporary schema, tests migration upgrade/downgrade/reapply,
concurrent intake idempotency, discovery of pages that were not submitted, per-run provenance rows,
artifact reuse across reruns, private receipts, crash recovery, lease fencing and bounded failures, the stored machine investigation version, then drops only that schema. It never truncates development tables.

To run the full test suite against the already-running Compose database directly:

```bash
set -a
. ./.env
set +a
(cd apps/api && CIVISCOPE_TEST_DATABASE_URL="$DATABASE_URL" uv run --locked pytest)
```

Unit tests also assert that off-allowlist links are never requested, by recording every URL the
corpus server receives.

The rest of the corpus from #3 (see `make corpus` for what blocks each family), compatible work reuse
before fetching, excerpt/out-of-scope contributions, session authentication, retention/deletion
operations, measured neural retrieval in the worker, investigation UI, linking reports into one
investigation with a previous version, updates, corrections and endorsement remain future work. The
persistence those need is described in [update-loop.md](update-loop.md). This is a local fixture checkpoint, not a hosted
intake service. #23 is an independent draft and is not used here.
