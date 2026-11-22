# Live-source experiment and controlled GOV.UK pilot

**Initial collector experiment: November 13, 2026 (PR #23). End-to-end controlled pilot validation:
November 21, 2026 against `main` baseline `afceec5`.**

Public URL submission remains disabled by default (`LIVE_PILOT_ENABLED=false`). The pilot proves
that Civiscope's intake, queue, bounded public collector, Atom feed and search-index discovery,
HTML extraction, isolated BM25 analysis process, `MachineInvestigationVersion` assembly, private
receipt endpoints and unmodified Next.js dossier/reader work end to end on real public pages under
strict source, network and retention controls. It does not establish multi-source corroboration or
automated fact-checking accuracy.

## Source review and pilot seed selection

| Item | Verified value |
|---|---|
| Source | GOV.UK news and speeches (`https://www.gov.uk/government/news`, `/government/speeches`) |
| Policy ID and version | `govuk-news`, version `2026-11-13` (`apps/api/src/civiscope_api/acquisition/govuk.py`) |
| Allowed origin and paths | `https://www.gov.uk` with prefixes `/government/news`, `/government/speeches`, `/search/news-and-communications.atom`, `/api/search.json` |
| Discovery endpoints | Atom feed `https://www.gov.uk/search/news-and-communications.atom` (20 most recent items); search API `https://www.gov.uk/api/search.json` with fixed filter `filter_content_purpose_supergroup=news_and_communications` and `count=10` |
| `robots.txt` | Re-verified on November 21, 2026. Generic agents (`User-agent: *`) are allowed on all pilot paths (`/*/print$` and `/search/all*` are disallowed and outside policy). Fetched and enforced on every run |
| Reuse conditions | Crown copyright licensed under the Open Government Licence (OGL) v3.0 unless otherwise stated. Requires source attribution, no implied official endorsement, no misrepresentation, and excludes departmental logos, third-party copyright and personal-data misuse |
| Selected pilot seed | `https://www.gov.uk/government/speeches/russia-prioritises-disinformation-over-energy-ceasefire-uk-statement-to-the-osce` (delivered February 4, 2026) |
| Why this seed fits a limited pilot | Official institutional communication on disinformation and energy-infrastructure strikes at the OSCE; Crown copyright text under OGL v3.0; contains no allegations against private citizens; older than the 20-item Atom feed window, so it exercises both the Atom feed and the restricted search-index planner reproducibly |
| Storage and retention | Separate collection `govuk-live-pilot`, stored in a disposable PostgreSQL schema (`govuk_live_pilot_<id>`). Deletion is owned by the operator: `provision_pilot_schema` creates and migrates the schema before the run, and `drop_pilot_schema` (`DROP SCHEMA ... CASCADE`, owner connection) deletes everything in it when the run ends. Nothing is purged automatically and no row is deleted at runtime, so a schema that is not dropped keeps its live records. The validation script does both steps and checks the schema is gone on exit. No article text or personal information is committed to Git |

## Architecture and separation of profiles

Synthetic and live acquisition profiles are kept separate from intake through storage:

1. **Synthetic profile (`collection_id: "checkpoint-fixture"`)**: accepts only registered `.example`
   fixture seeds (`checkpoint_corpus.py`), uses `FeedSource` against an ephemeral local loopback
   server through `fixture_boundary`, and sets `machine_version.fixture = true`.
2. **Controlled live profile (`collection_id: "govuk-live-pilot"`)**: disabled by default
   (`Settings.live_pilot_enabled = False`). When enabled in `development` or `test` mode, `POST /reports`
   and `checkpoint_store.submit` accept only `GOVUK_PILOT_SEED`, freeze `govuk_pilot_request` with
   `GOVUK_POLICY.ref` and `GOVUK_PILOT_BUDGET` (`max_page_fetches=8`, `max_discovery_requests=3`,
   `max_elapsed_seconds=18`, `max_response_bytes=1_000_000`, `max_concurrency=2`, `max_retries_per_url=1`,
   `min_request_interval_seconds=1.0`), and dispatch in `worker.py` to `collect_govuk_pilot`.
3. **Planner and boundary confinement**: `collect_govuk_pilot` re-verifies the frozen request
   against trusted server configuration, refuses non-public boundaries (`ConnectorKind.PUBLIC`
   required), and uses `PlannedSource(GOVUK_POLICY, GOVUK_INDEX, GapQueryPlanner())`. The planner's
   action space is validated by `PlannerAction` (`search_index(query)` with 2 to 120 printable
   characters, or `stop`), capped at `MAX_ROUNDS = 2`. The executor builds the URL against the
   fixed `GOVUK_INDEX` endpoint, so neither client input, page markup nor planner output can pick an
   origin, path, policy or budget.

### 18-second acquisition budget vs. the worker's 15-second collection timeout

On `main`, the worker's `LEASE_SECONDS = 30` is partitioned into `COLLECTION_TIMEOUT_SECONDS = 15.0`
(wrapping `collect_corpus`, whose synthetic budget is `max_elapsed_seconds = 10.0`),
`ANALYSIS_TIMEOUT_SECONDS = 10.0` and `FINISH_MARGIN_SECONDS = 5.0`.

For the live GOV.UK profile, `GOVUK_POLICY.min_request_interval_seconds = 1.0` spaces out up to 12
requests (`1` `robots.txt` + `3` discovery + `8` pages), which took `11.269 s` in our 8-page live
run, so `GOVUK_PILOT_BUDGET` sets `max_elapsed_seconds = 18.0`:

- **Failure behavior if capped by the 15-second worker timeout**: if an 18-second collector budget
  runs inside `asyncio.timeout(15.0)`, any run lasting between `15.0 s` and `18.0 s` is interrupted
  by the worker's outer `TimeoutError` before `collect()` reaches its own 18-second deadline.
  Instead of `collect()` returning a graceful `InvestigationRunResult` with `status="partial"` and
  `stop_reason="time_budget_exhausted"` preserving the pages already fetched, `worker.run_once`
  catches `TimeoutError` in `except Exception:`, discards all in-memory artifacts, and calls
  `checkpoint_store.retry_or_fail`. That re-queues the job up to `MAX_ATTEMPTS = 3` times (re-fetching
  the live URLs from `www.gov.uk` on each retry) and then terminates with `status="failed"` and
  `failure_reason="collector_execution_error"`.
- **Behavior with `LIVE_COLLECTION_TIMEOUT_SECONDS = 20.0`**: in `worker._collect_job`, jobs with
  `request.source_policy == GOVUK_POLICY.ref` use a 20.0-second outer timeout (`2.0 s` above
  `max_elapsed_seconds = 18.0`). When a slow run reaches `18.0 s`, `collect()`'s internal deadline
  fires first and returns a `partial` result (`stop_reason="time_budget_exhausted"`) that is
  analysed and saved in one attempt. Inside the fixed `30.0 s` database lease, a collection taking
  `18.0–20.0 s` leaves `10.0–12.0 s` on the lease, so `_run_investigation` reduces the retrieval
  timeout to `min(10.0, remaining_lease - 5.0) = 5.0–7.0 s` (and skips retrieval with
  `RETRIEVAL_SKIPPED_LIMITATION` if `< 5.0 s` remains). If a stalled socket exceeds the 20.0-second
  outer timeout, `asyncio.timeout(20.0)` still raises `TimeoutError` into `retry_or_fail` ->
  `collector_execution_error`.

### Integration conflicts with PR #57 (`feat/citizen-update-loop-integration`)

This branch is based on `main` (`afceec5`) and does not touch PRs #51, #52, #43 or #57. Merging
both this branch and PR #57 will require resolving four concrete integration points:

1. **`checkpoint_store.py` (`submit` vs `intake` and corpus family lookup)**:
   - Here, `submit(settings, report)` builds the job request with `_build_request` (dispatching
     `govuk-live-pilot` to `govuk_pilot_request` and `checkpoint-fixture` to `acquisition_request`)
     and inserts directly into `reports`, `investigation_jobs` and `receipts`.
   - In PR #57, `submit` delegates to `intake(conn, report, signing_key)`, which inserts into
     `reports`, `investigations`, `contributions`, `investigation_jobs` (both a `kind='contribution'`
     job and a coalesced `kind='reassemble'` job) and `receipts`, and `reassembly` / `contribute`
     resolve the policy through `family_for_policy(request.source_policy)`. Because `GOVUK_POLICY`
     is not a `FixtureFamily` in `checkpoint_corpus.py`, `family_for_policy(GOVUK_POLICY.ref)`
     returns `None` (so invited contributions would be refused, and `_build_request` would need to
     be wired into PR #57's `intake`).
2. **`worker.py` (`kind == 'reassemble'` vs `_collect_job`)**:
   - Here, `run_once` replaces `collect_corpus` with `_collect_job(request, settings)`.
   - In PR #57, `run_once` branches on `job.get("kind") == "reassemble"` (calling
     `checkpoint_store.union_for` and `_reassembled`) and only runs acquisition in the
     `kind == "contribution"` branch. `_collect_job` must be placed inside that `else:` branch,
     leaving `COLLECTION_TIMEOUT_SECONDS = 15.0` intact if tests monkeypatch `worker.collect_corpus`.
3. **`main.py` and `settings.py`**:
   - PR #57 adds `install_review_api(app, config, correction_integration)` in `create_app` and
     `development_identity_enabled: bool = False` in `Settings`, adjacent to our
     `_permitted_submission` helper in `main.py` and `live_pilot_enabled` /
     `live_pilot_retention_seconds` in `Settings`. The integration (#62) removed
     `live_pilot_retention_seconds` together with the purge (point 4).
4. **Database references, append-only triggers and live-data retention (`purge_live_pilot`)**:
   - On `main`'s 5-table schema (`0001`–`0004`), `_purge_expired_live_pilot_rows` deletes expired
     rows in FK order (`run_artifacts` -> `receipts` -> `investigation_jobs` -> `reports` ->
     unreferenced `govuk-news` `artifact_versions`).
   - PR #57's migrations `0005_investigation_records`, `0006_investigation_reassembly` and
     `0007_investigation_access` add restrictive foreign keys from `contributions.report_id`,
     `machine_versions (investigation_id, job_id)` and `investigations (current_version_record_id,
     applied_job_id)`, attach `BEFORE UPDATE OR DELETE` triggers (`refuse_history_change()`) that
     raise `RAISE EXCEPTION '% is append-only'` on `contributions` and `machine_versions`, and run
     the service under a `checkpoint_runtime` database role with `SELECT, INSERT, UPDATE` only (no
     `DELETE` grant).
   - Consequently, in-schema row `DELETE`s in `_purge_expired_live_pilot_rows` **will fail after
     migration `0005`–`0007`**. After PR #57 lands, live-pilot runs must either be isolated in a
     separate disposable PostgreSQL schema dropped by the operator/migration role (`DROP SCHEMA ... CASCADE`,
     as `experiments/live_govuk.py` does) or use an operator-executed redaction/purge procedure that
     accounts for the append-only triggers.
   - Resolution in the integration (#62): the first option. `purge_live_pilot`,
     `_purge_expired_live_pilot_rows` and `LIVE_PILOT_RETENTION_SECONDS` are gone. There is no
     time-based retention any more: the live records last until the operator drops the pilot
     schema with `drop_pilot_schema`.

## End-to-end live validation (November 21, 2026)

Executed from baseline `afceec5` on branch `feat/govuk-live-pilot` via
`apps/api/.venv/bin/python apps/api/experiments/live_govuk.py`. Three configurations were measured
on the same seed:

- **Feed-only baseline**: `FeedSource(GOVUK_POLICY)` without the search-index planner.
- **6-page budget-capped pilot run**: full `POST /reports` -> `worker.run_once` -> Postgres ->
  `GET /receipts/{id}` path with `max_page_fetches=6`.
- **8-page complete pilot run**: full `POST /reports` -> `worker.run_once` -> Postgres ->
  `GET /receipts/{id}` path with `max_page_fetches=8` (`GOVUK_PILOT_BUDGET`).

### Run summary and HTTP measurements

| Metric | Feed-only baseline | Pilot (6-page cap) | Pilot (8-page budget) |
|---|---|---|---|
| `robots.txt` requests | 1 | 1 | 1 |
| Discovery requests (Atom feed + search API) | 1 (1 feed) | 3 (1 feed, 2 index) | 3 (1 feed, 2 index) |
| Candidate URLs seen beyond seed | 26 | 47 | 50 |
| – enqueued | 1 (feed) | 7 (1 feed, 6 index) | 7 (1 feed, 6 index) |
| – skipped, outside policy | 9 (6 links, 3 feed) | 11 (8 links, 3 feed) | 14 (11 links, 3 feed) |
| – skipped, low lexical relevance (`< 0.20`) | 16 (feed) | 29 (16 feed, 13 index) | 29 (16 feed, 13 index) |
| – skipped, page budget exhausted | 0 | 2 (index) | 0 |
| Page fetch attempts | 2 | 6 | 8 |
| Successful page fetches (HTTP 200) | 2 | 6 | 8 |
| Failed, retried or blocked fetches | 0 | 0 | 0 |
| Total HTTP requests | 4 | 10 | 12 |
| Bytes received | 158,232 B | 462,506 B | 553,574 B |
| Collection elapsed time | 3.202 s | 9.646 s | 11.269 s |
| Total worker time (collection + BM25 + commit) | – | 10.431 s | 12.042 s |
| Collector status / receipt status | `complete` | `partial` / `partial` | `complete` / `succeeded` |
| Stop reason | `frontier_exhausted` | `page_budget_exhausted` | `frontier_exhausted` |
| Deterministic `machine_version_id` | – | `mv_ef3696b4ebc9a228319c9336a858544d` | `mv_a3a09770f393baefc2bce79a4a6fb3b3` |

### Planner trace

In both pilot runs, the Atom feed yielded only one candidate above the `0.20` discovery filter
(relevance `0.40`, below the `0.50` strong-overlap threshold), so `identify_gap` reported
`few_related_candidates`:

1. **Round 1**: `search_index(query="russia prioritises disinformation energy")` -> HTTP 200 from
   `/api/search.json`, 10 results (1 was the seed itself, 3 enqueued, 6 skipped below `0.20`).
2. **Round 2**: `search_index(query="ceasefire statement osce actions")` -> HTTP 200 from
   `/api/search.json`, 10 results (3 enqueued, 7 skipped below `0.20`).

### Extracted documents, dates and manual relevance labels

Every fetched document had HTTP status `200`, `language="en"`, extraction method
`civiscope-html-text:1`, and an exact ISO-8601 timestamp extracted from `json-ld:datePublished`
(normalized to UTC when the source declared a `+01:00` British Summer Time offset).

| Version ID | URL path on `https://www.gov.uk` | Discovery method | Discovery score | Declared date (`json-ld:datePublished`) | Chars / passages | BM25 score (rank) | Manual relevance label |
|---|---|---|---|---|---|---|---|
| `av_cf3f7ac8ca34fbc374777e7ff1b54a1e` | `/government/speeches/russia-prioritises-disinformation-over-energy-ceasefire-uk-statement-to-the-osce` | `seed` | – | `2026-02-04T11:36:00+00:00` | 4,595 / 21 | anchor | **Seed**: UK OSCE statement on Russian disinformation and energy-infrastructure strikes |
| `av_b9f4c04e04e648276b9c4258eeacd3e5` | `/government/speeches/russia-continues-to-purposefully-attack-ukrainian-infrastructure-uk-statement-to-the-osce` | `search_index` (q1) | 0.2273 | `2024-05-31T00:00:00+01:00` (`2024-05-30T23:00:00Z`) | 3,151 / 24 | 32.3302 (1/7) | **Relevant (on-topic)**: UK OSCE statement directly addressing Russian strikes on Ukrainian energy infrastructure |
| `av_1235158eb0eb4f3a6784a51f1b8aceb6` | `/government/speeches/a-just-and-lasting-peace-requires-continued-pressure-on-russia-uk-statement-to-the-osce` | `search_index` (q2) | 0.2963 | `2026-10-15T10:35:44+01:00` (`2026-10-15T09:35:44Z`) | 3,780 / 27 | 31.7923 (2/7) | **Same series / broader context**: UK OSCE statement on Russian war actions and peace conditions in Ukraine |
| `av_b6ee1ff950d05a556d994b30e508c9fb` | `/government/speeches/uk-stands-with-ukraine-as-russia-intensifies-attacks-uk-statement-to-the-osce` | `search_index` (q1) | 0.3438 | `2025-11-27T08:55:29+00:00` | 4,500 / 22 | 30.9240 (3/7) | **Relevant (on-topic)**: UK OSCE statement by the same speaker on intensified Russian strikes against Ukrainian infrastructure |
| `av_daf9838e6877fe458d94c3444cf6bd3c` | `/government/speeches/the-security-council-has-to-make-very-clear-where-it-stands-against-the-profoundly-dangerous-path-that-russia-is-pursuing-in-east-ukraine` | `search_index` (q2) | 0.2174 | `2015-01-26T21:10:00+00:00` | 6,249 / 31 | 29.0467 (4/7) | **Loosely connected / historical false positive**: 2015 UN Security Council statement matching `russia`, `ukraine`, `ceasefire`, `osce` |
| `av_0eed0b3ac14422ec04c5de12baeb3efe` | `/government/speeches/damage-to-diplomatic-premises-during-russian-attacks-on-ukraine-uk-statement-to-the-osce` | `feed` | 0.4000 | `2026-11-20T12:22:43+00:00` | 1,313 / 20 | 28.7626 (5/7) | **Same series / broader context**: recent UK OSCE statement on Russian strikes damaging diplomatic premises |
| `av_b08dfe712d2e7fe818e9d312592a383b` | `/government/speeches/russias-energy-attacks-deepen-humanitarian-and-nuclear-risks-in-ukraine-uk-statement-to-the-osce` | `search_index` (q1) | 0.2059 | `2026-11-19T10:57:20+00:00` | 4,702 / 31 | 28.3315 (6/7) | **Relevant (on-topic)**: recent UK OSCE statement specifically on Russian energy attacks in Ukraine (skipped in the 6-page run because its short search snippet scored `0.2059` vs the 2015 speech's `0.2174`) |
| `av_9416c6f7df46c9b2ea5b4d70a8a5505e` | `/government/news/nagorno-karabakh-uk-and-canada-joint-statement-in-response-to-continued-military-clashes` | `search_index` (q2) | 0.2000 | `2020-10-06T14:00:12+01:00` (`2020-10-06T13:00:12Z`) | 1,772 / 21 | 18.9881 (7/7) | **Off-topic**: 2020 Nagorno-Karabakh ceasefire statement matching `ceasefire`, `statement`, `osce`, `actions` right at the `0.20` cutoff |

Among the 29 skipped feed and search-index candidates:

- All 16 skipped feed items and 11 of the 13 skipped search-index items were genuinely off-topic
  (domestic UK news, ambassadorial appointments, Nagorno-Karabakh, Georgia, 2018/2024 defence
  lectures).
- Two skipped search-index candidates in query 1 were topically related to disinformation/hybrid
  threats (`/government/speeches/responsible-technology-and-resilience-against-hybrid-threats-uk-statement-to-the-32nd-osce-economic-and-environmental-forum`
  at `0.1842` and `/government/news/new-uk-sanctions-target-kremlin-war-chest-propagandists-and-torturers`
  at `0.1176`), illustrating that the `0.20` unigram filter misses documents that use adjacent
  terminology (`hybrid threats`, `propagandists`) instead of the seed's words.

### Relationships and evidence-span integrity

In the 8-page run, `MachineInvestigationVersion` (`mv_a3a09770f393baefc2bce79a4a6fb3b3`) assembled
`8` relationships containing `16` evidence spans (`12` spans across `6` relationships in the 6-page
run):

- **1 observed `shared_text` relationship** (`rel_f53824f824e75c309b65879655d9d454`, method
  `civiscope-exact-passage:1`): an identical 123-character passage at offsets `353..476` of the seed
  and `383..506` of `av_b6ee1ff950d05a556d994b30e508c9fb` (digest
  `650e7251392447ae07f889d247ebf2579b496c0220231a1ad4b3f381b56ea896`). As noted on November 13,
  this shared passage is the recurring speaker-attribution line for the UK Senior Military Advisor
  to the OSCE, not a copied factual claim.
- **0 observed `explicit_hyperlink` relationships**: the 8 fetched pages contained 40 outgoing
  hyperlinks in total, all pointing to `/government/organisations/...`, `/government/people/...`,
  `/government/topical-events/...`, `/guidance/...` or external share links (`facebook.com`,
  `x.com`), which are outside `GOVUK_POLICY` (`0` in-policy links).
- **7 machine-inferred `topical_similarity` relationships** (`bm25s-lucene:1.0-k1.2-b0.75-c1200-o200-tall`),
  connecting the seed's main body chunk (`1304..2500`, 1,196 characters) to the top-scoring passage
  chunk in each of the 7 discovered documents (scores `32.33` down to `18.99`, with the off-topic
  2020 Nagorno-Karabakh item ranked last at `18.99`).
- **Span verification**: all `16/16` spans satisfied `artifact.text[span.start:span.end] == span.quote`
  and `len(list(span.quote)) == span.end - span.start` when fetched back through
  `GET /receipts/{id}/artifacts/{version_id}`.

### Unmodified frontend compatibility (`apps/web`)

Passing the live `GET /receipts/{id}` and `GET /receipts/{id}/artifacts/{version_id}` JSON responses
directly into `apps/web/lib/receipt-parse.ts` and `apps/web/lib/investigation.ts` (with zero changes
to `apps/web/`) verified:

- `parseReceipt` and `parseArtifact` succeeded for the receipt and all 8 artifacts with
  `dropped_counts` equal to `0` across every category (`artifacts: 0`, `relationships: 0`,
  `chronology: 0`, `coverageLimitations: 0`, `analysisLimitations: 0`, `pages: 0`, `other: 0`).
- Because `machine_summary(result)` sets `fixture: false` when artifacts come from
  `ConnectorKind.PUBLIC`, the dossier automatically suppresses the `"Synthetic fixture data"` badge
  while keeping `"Machine-generated"` and `"Not reviewed or endorsed by a person"`.
- In the evidence reader, `artifact.provenance.connector === "public"` and non-`.example` `www.gov.uk`
  URLs suppress both the `"Synthetic fixture data"` badge and the `"Fictional address"` banner,
  render `"Found via search index"` / `"Found via feed"` / `"Submitted page (seed)"`, and highlight
  cited spans (`buildHighlightedPassages` returned `highlightApplied: true` with exact quote match).
- The home page report form (`apps/web/app/report-form.tsx`) intentionally remains bound to the two
  fictional demo seeds (`checkpoint-fixture`) so public URL submission stays disabled in the web UI.

### Intake, network boundary and retention verification

| Control | Test performed | Observed result |
|---|---|---|
| Default-disabled live pilot | `POST /reports` with `collection_id="govuk-live-pilot"` and `GOVUK_PILOT_SEED` when `live_pilot_enabled=False` | Refused with HTTP `422` before persistence |
| Cross-profile separation | `GOVUK_PILOT_SEED` submitted under `checkpoint-fixture`, and Town A synthetic seed submitted under `govuk-live-pilot` | Both refused with HTTP `422` |
| Single approved seed | Another in-policy URL (`https://www.gov.uk/government/news/unapproved-article`) and an external URL (`https://example.org/news/article`) submitted under `govuk-live-pilot` | Both refused with HTTP `422` |
| Hosted environment guard | `POST /reports` and `collect_govuk_pilot` with `checkpoint_environment="hosted"` and `live_pilot_enabled=True` | Refused with HTTP `503` / `ValueError` |
| Non-public DNS resolution | `collect_govuk_pilot` with `public_boundary` resolving `www.gov.uk` to `127.0.0.1`, `10.0.0.1`, `192.168.1.1`, `169.254.169.254`, `::1`, `::ffff:127.0.0.1`, `64:ff9b::127.0.0.1` | All blocked before opening a socket (`status="blocked"`, `stop_reason="seed_not_permitted"`, `page_fetch_attempts=0`, `bytes_received=0`) |
| Finite retention purge (superseded) | `checkpoint_store.purge_live_pilot(settings, max_age_seconds=0)` after completion, measured on `d1aeca7` before the integration | Purged report, job, receipt, `run_artifacts` and `govuk-news` `artifact_versions` (`0` rows left; `GET /receipts/{id}` and artifact URLs return HTTP `404`; synthetic fixture records in the same schema untouched). This function no longer exists after #62: cleanup is the operator dropping the pilot schema, covered offline by `test_govuk_pilot_isolated_schema_runtime_role_and_operator_cleanup` |

## Demonstrated mechanism functionality vs investigation capability

What this pilot demonstrates:

- **Mechanism functionality**: bounded HTTPS collection over `public_boundary()`, `robots.txt`
  enforcement, Atom feed and JSON search-index discovery, restricted rule-based gap planning, HTML
  text/passage/JSON-LD date extraction, deterministic artifact and machine version hashing, isolated
  BM25 passage retrieval, exact character-offset evidence citations, private bearer-token receipt
  storage, operator-owned cleanup of the disposable pilot schema and unmodified Next.js
  dossier/reader rendering all work
  together on live public web pages.

What this pilot does **not** demonstrate:

- **Not independent corroboration or fact-checking**: every document comes from a single publisher
  (`www.gov.uk`), in one language (`en`), representing the UK government's own official statements.
  Collecting related speeches from the same institution shows how statements connect over time; it
  cannot verify whether an external claim is true or false.
- **Lexical discovery and ranking blind spots**: unigram overlap (`MIN_DISCOVERY_RELEVANCE = 0.20`)
  admitted a 2015 UN speech and a 2020 Nagorno-Karabakh statement that shared diplomatic vocabulary
  (`ceasefire`, `statement`, `osce`), while skipping an OSCE speech on hybrid threats (`0.1842`).
  In the 6-page run, pre-fetch snippet scoring ranked the 2015 speech (`0.2174`) ahead of a November
  2026 OSCE speech on Russian energy attacks (`0.2059`).
- **Boilerplate and attribution matching**: `shared_text` matched a 123-character speaker
  attribution header across two speeches, and extracted text still includes GOV.UK page furniture
  (`Speech`, metadata lines) inside `<main>`.
- **Narrow path policy**: all 40 in-page hyperlinks pointed outside `/government/news` and
  `/government/speeches`, so hyperlink discovery contributed zero pages on this source.

## Hackathon suitability recommendation

**Recommendation: keep the controlled GOV.UK pilot available as an opt-in, single-seed technical
proof (`LIVE_PILOT_ENABLED=false` by default), and keep the primary interactive hackathon demo on
the authored multilingual synthetic corpora (`checkpoint-fixture`), while disallowing arbitrary
public URL submission.**

Reasons:

1. **Demonstrates real-world engineering without live-demo fragility**: the recorded run and opt-in
   `govuk-live-pilot` profile prove to judges that the collector, security boundary, search-index
   planner, BM25 pipeline and evidence reader are not hardwired to toy HTML. At the same time, live
   GOV.UK runs take ~11–12 seconds due to the 1 request/second rate limit and depend on venue Wi-Fi
   and an hourly changing Atom feed.
2. **Preserves Challenge 4 narrative clarity**: the authored synthetic families (`boue_bleue_toxique`
   and Town A) include multi-origin contradictions, official denials, date conflicts and French/English
   pages that exercise the citizen update and reviewer correction loop (#38/#18). A single-publisher
   GOV.UK speech collection has no opposing source or date manipulation to correct.
3. **Respects legal, privacy and safety boundaries**: locking the live path to one reviewed OGL v3.0
   institutional seed, stored only in a disposable schema the operator drops after the run, avoids
   unreviewed personal data, third-party copyright, bot challenges and public defamation risks
   during the event.

## Reproduce

```bash
cd apps/api
uv run python experiments/live_govuk.py
```

The script creates a temporary PostgreSQL schema, runs the full API + worker + frontend parser
validation, then drops the schema on exit, which deletes the live records (there is no separate
purge). If the process is killed before its `finally` block runs, the schema stays and the operator
has to drop it with `drop_pilot_schema`. CI remains completely offline.
