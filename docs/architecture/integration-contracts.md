# Integration contracts

**Draft for team review, November 13, 2026 (issue #4). Not yet approved by Abdel Kader, Salah or
Ilias.** Contract version `0.1.0-draft`. The types are implemented and tested; the names, limits and
enum values are open to change until each of you has reviewed the part you depend on.

This page says what you can import today. Field-level semantics are in the docstrings, which are the
reference. The [workflow contract](investigation-workflow.md) explains the rules behind them.

## What to import

```python
from civiscope_api.contracts import (
    ReportSubmission, AcquisitionRequest, AcquisitionResult, ArtifactVersion,
    RelationshipCandidate, InvestigationRunResult, SourcePolicy,
)
from civiscope_api.contracts.examples import example_report, example_request, example_run_result
```

Import from `civiscope_api.contracts` only, not its submodules. All models are Pydantic v2, immutable
and reject unknown fields. `examples` builds valid synthetic payloads you can use in your own tests.
JSON Schema for any type: `InvestigationRunResult.model_json_schema()`.

| Type | Meaning | Produced by | Consumed by |
|---|---|---|---|
| `ReportSubmission` | One contributor observation: URL and/or excerpt, pseudonymous context, claimed time, idempotency key | API (Abdel) | Worker |
| `SourcePolicy` | Reviewed origins, path prefixes, feeds and limits; versioned | Trusted configuration | Collector, API pre-check |
| `AcquisitionRequest` | Seed URL, policy *reference*, depth and budgets, run ID | Worker (Abdel) | Collector |
| `AcquisitionResult` | One URL the run tried to collect, successful or not | Collector | Persistence, UI trace |
| `ArtifactVersion` | Immutable extracted text of one document, passages, digests, provenance | Collector | Retrieval (Salah), persistence, evaluation |
| `RelationshipCandidate` | `ObservedRelationship` or `InferredRelationship` with supporting spans | Collector (observed), analysis (inferred) | Dossier assembly, UI, evaluation (Ilias) |
| `InvestigationRunResult` | Artifacts, attempts, discovery trace, relationships, status, budget use, stop reason, coverage limits | Collector | Worker persistence, assembly |

## Rules encoded in the types

Validation fails if a payload breaks one of these, so nobody has to re-check them downstream.

1. **A report is an observation.** It has no truth or verdict field. `claimed_observed_at` is the
   contributor's claim.
2. **Fetched is not authentic.** `FetchStatus` has no "verified" value. Digests show byte identity
   only. Source dates are `DeclaredDate` (raw value, optional parsed value, where it was read) and
   are separate from `collected_at`, which is ours.
3. **Related is not agreement, agreement is not coordination, order is not origin.** The only
   relationship types are `explicit_hyperlink`, `shared_text`, `topical_similarity`,
   `same_assertion` and `opposing_stance`. The first two can only be `observed`; the others can
   only be `machine_inferred` and must carry a score, its `ScoreSemantics` and at least one
   limitation.
4. **Machine output is not a human assessment.** No contract type has an endorsement field.
5. **Duplicates add no strength.** Artifact identity is derived from the final URL and version
   identity from the text and extraction method, so re-collecting the same content gives the same
   IDs. Reports stay separate records.
6. **Failure is not absence.** A result that was not fetched must state a `failure` and cannot carry
   text. Every run result has at least one `coverage_limitations` entry.
7. **Every relationship cites real text.** An `EvidenceSpan` holds offsets and the quoted text; a run
   result is rejected if a quote does not match the cited artifact version.
8. **Requests cannot choose the network boundary.** `AcquisitionRequest` has no connector or
   private-address field, and extra fields are rejected. `connector` appears on results only.

## Examples

A report as the API would accept it:

```json
{
  "collection_id": "col-demo",
  "submitted_url": "https://town-a.example/news/water-notice",
  "excerpt": null,
  "contributor": {"session_ref": "sess-7f3a", "note": "Shared in a neighbourhood group this morning.", "language": "en"},
  "claimed_observed_at": "2026-11-13T08:05:00Z",
  "idempotency_key": "b7d1c9e2-report-0001"
}
```

The request the worker hands to the collector:

```json
{
  "run_id": "run-0001",
  "investigation_id": "case-0001",
  "seed_url": "https://town-a.example/news/water-notice",
  "source_policy": {"policy_id": "synthetic-town-a", "version": "2026-11-13"},
  "max_depth": 2,
  "budget": {"max_page_fetches": 20, "max_discovery_requests": 5, "max_elapsed_seconds": 120.0,
             "max_response_bytes": 2000000, "max_concurrency": 3, "max_retries_per_url": 1}
}
```

A failed attempt inside a partial run:

```json
{
  "requested_url": "https://town-a.example/news/removed-page",
  "fetch_status": "http_error",
  "discovery_method": "hyperlink",
  "discovery_parent_url": "https://town-a.example/news/water-notice",
  "depth": 1,
  "connector": "fixture",
  "source_policy": {"policy_id": "synthetic-town-a", "version": "2026-11-13"},
  "collected_at": "2026-11-13T09:30:00Z",
  "failure": {"stage": "fetch", "message": "HTTP 404"}
}
```

An inferred relationship, as retrieval or analysis would return it:

```json
{
  "basis": "machine_inferred",
  "source_version_id": "av_05f7f6d49be4179abd09c5cca1f217fa",
  "target_version_id": "av_b3fb6abd47fb1f028dca328514c87b25",
  "relationship_type": "topical_similarity",
  "supporting_spans": [
    {"artifact_version_id": "av_05f7f6d49be4179abd09c5cca1f217fa", "start": 0, "end": 55,
     "quote": "Synthetic notice: tap water in Town A is safe to drink."},
    {"artifact_version_id": "av_b3fb6abd47fb1f028dca328514c87b25", "start": 67, "end": 104,
     "quote": "Tap water in Town A is safe to drink."}
  ],
  "method": {"name": "example-lexical-baseline", "version": "0"},
  "score": 0.71,
  "score_semantics": "token_overlap",
  "limitations": ["Shared vocabulary only; says nothing about agreement or origin."]
}
```

`example_run_result().model_dump_json(indent=2)` prints a complete run result.

## Abdel Kader: persistence, API, worker

- **Report intake.** Validate the body as `ReportSubmission`. Uniqueness is
  `(collection_id, idempotency_key)`; store `payload_fingerprint()` beside it. Same key and same
  fingerprint returns the existing receipt; same key and a different fingerprint is a conflict.
- **Pre-check.** `policy.permits(url)` is a pure function you can call before queueing, to answer
  "outside the source boundary" without a fetch. It is a scope check, not the network guard.
- **Worker call.** Build an `AcquisitionRequest` and await `collect` (see [acquisition](acquisition.md)). It returns one
  `InvestigationRunResult` and does not raise for expected failures. The collector opens no database
  connection and has no queue; leases, retries of whole runs and transactions are yours.
- **Run status mapping.** `complete` → your `succeeded`; `partial`, `blocked`, `failed` map by name.
  `queued`, `running` and `cancelled` exist only in your lifecycle.
- **Idempotent writes.** `ArtifactVersion.version_id` and `artifact_id` are deterministic, so
  `INSERT ... ON CONFLICT (version_id) DO NOTHING` is safe after a retried job.
  `relationship.relationship_id` is stable per versions, type and method: it is the key a persistent
  correction should attach to. It does not change when spans or score change; compare
  `relationship.content_fingerprint` for that. `machine_version_id` is built from fingerprints.
  When a version is assembled against `previous`, `changes.other_changes` names every other part
  of the ID that changed, and validation guarantees `changes.is_empty` exactly when the ID is the
  same as the previous one. Decide whether to store a new version on the ID.
- **Suggested storage.** Typed columns for IDs, statuses, timestamps and digests; the rest of each
  model can be stored as `model_dump(mode="json")` in `jsonb` and re-validated on read. This is a
  suggestion; the schema is your decision.

## Salah: retrieval, analysis, interface

- **Input.** A list of `ArtifactVersion`. Index `passages`; `artifact.passage_text(p)` returns the
  text. Passage IDs are unique within a version; use `(version_id, passage_id)` as the document key.
- **Output.** `InferredRelationship` objects. Build spans with `artifact.span(start, end)` so the
  quote is always consistent. Set `method` to your model name and revision and choose the matching
  `ScoreSemantics`; ask for a new value rather than reusing one that does not fit.
- **Offsets** are Python string indices (Unicode code points). JavaScript strings index UTF-16
  units, so the interface should highlight using `quote`, or convert with `Array.from(text)`.
- **Display.** `basis` tells the interface whether to label something as observed or suggested.
  `text` is untrusted: render it as text, never as HTML.

## Ilias: corpus, labels, evaluation

- **Sources.** One `SourcePolicy` per fictional site, with reserved hosts such as `town-a.example`
  and the feed URLs in `discovery_endpoints`. The fixture connector maps those hosts to a local
  server from trusted test configuration; your manifest can provide that map.
- **Gold labels.** `RelationshipType` mirrors the label families in `data/synthetic/README.md`:
  explicit link, shared text, topical relevance, same assertion, opposing stance. Tell me if a
  family is missing or should be split.
- **Dates.** A page's stated date arrives as `declared_published_at`. Scenario availability time is
  not in the contracts yet; see the open points.
- **Scoring a run.** Compare `InvestigationRunResult.artifacts` (by `source_url`) and
  `relationships` with the manifest. `discovery_trace` and `coverage_limitations` show what was
  skipped and why.

## Orchestration boundary

Implemented in `civiscope_api.investigation` and tested with a test double in place of retrieval.
Provisional groundwork for #17: the brief, evidence requests and the interface are not built.

```python
from civiscope_api.investigation import (
    RetrievalProvider, acquire_evidence, analyze_evidence, assemble_investigation,
)

run = await acquire_evidence(request, sources=sources, boundary=boundary)   # InvestigationRunResult
analysis = analyze_evidence(run.artifacts, retrieval)                       # AnalysisResult
version = assemble_investigation(
    run, analysis, previous=last_version, rejected_relationship_ids=rejected,
)                                                                           # MachineInvestigationVersion
```

- **Salah.** `RetrievalProvider` is the only thing the orchestration needs from you: an object with
  a `method: MethodRef` and `related(artifacts) -> Sequence[InferredRelationship]`. Indexing, models
  and thresholds stay inside your component. `analyze_evidence` drops any candidate whose spans do
  not quote the collected text and counts it in `rejected_candidates`. If you would rather expose
  index/query calls, say so and the protocol changes. The worker picks the provider from
  `RETRIEVAL_MODE` through `provider_for_mode()` in `investigation/retrieval.py` (`bm25` by
  default, see [checkpoint.md](checkpoint.md)). Providers are pickled to the analysis process, so
  they must be small module-level objects that load models lazily, in an optional `prepare()`. An
  optional `limitations` tuple on the provider is copied into every version.
- **Abdel.** The three calls are independent steps a job can checkpoint between. Persist the run
  result, then the machine version; load `previous` (the investigation's latest machine version)
  and the rejected relationship IDs from the database and pass them in. `machine_version_id` is
  deterministic for the same evidence and findings (spans and scores included, times and run ID
  excluded), so a retried job writes the same row and a changed finding gets a new ID.
  Nothing here writes a human assessment, and `MachineInvestigationVersion` has no such field.
  The checkpoint worker does this through `investigate(run, retrieval)` and stores the version on
  the job row, see [checkpoint](checkpoint.md#investigation-step); `previous` and rejections are
  not loaded yet.
- **Ilias.** `MachineInvestigationVersion.relationships` and `chronology` are what evaluation should
  score. Chronology lists the declared date and the collection time separately, sorts by declared
  date only where it is an exact instant, and has no origin or "first" field.

## Expected evolution

| Change | When | Compatibility |
|---|---|---|
| Collector entry point `collect(request, sources=..., boundary=...) -> InvestigationRunResult`, see [acquisition](acquisition.md) | Collector PR (#14) | Adds `robots_requests` and `http_requests` to budget use, a `relevance_filter` limitation code, and refuses IP addresses as policy hosts |
| `AnalysisResult`, `MachineInvestigationVersion`, `RetrievalProvider` protocol | Orchestration PR (#17 groundwork), see above | Additive |
| Scenario clock for fixture replay | After Ilias's manifest format | Additive field on provenance |
| Correction, evidence request and assessment contracts | With #18 | New module; no change to these |
| `DiscoveryMethod.search_index` in use | Only if the planner experiment shows a benefit | Value already reserved |

Until approval, breaking changes are allowed and will bump `CONTRACT_VERSION`. After approval, a
breaking change needs a PR that names the affected owner as reviewer.

## Open points for review

1. Budget defaults (20 fetches, depth 2, 120 s, 2 MB) follow the workflow contract. Confirm or change.
2. Is the `session_ref` plus optional `note` and `language` enough contributor context for receipts?
3. Should symmetric relationships be stored once in a canonical order, or as produced?
4. Does version identity based on extracted text (not raw bytes) suit retrieval caching? Raw bytes
   change on most re-fetches of a real page; the raw digest is still recorded.
5. Where should the scenario clock live: on the fixture policy, the request, or the manifest only?
