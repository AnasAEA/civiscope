# Proposed technical architecture

> **Edition note, 6 November:** the first-pass local-cell product recommendation is superseded by the [second-pass automation audit](14-second-pass-automation-audit.md) and [reconstructed report](../../project/civiscope-project-and-implementation-report.md). This chapter is retained as first-pass research; its scope choices are not current team decisions.

**Status: design for review. No schema, endpoint, permission or product behavior in this document has been implemented by this assignment.** Preserve baseline `d71ac4b`; see [README](README.md) for observed functionality.

## Keep the existing stack

| Component | Judgment | Smallest justified addition after approval |
|---|---|---|
| FastAPI / Python / uv | Appropriate for validation, transactional workflow and optional retrieval | Domain service functions, Pydantic contracts and parameterized psycopg queries; no framework rewrite |
| Next.js / TypeScript / pnpm | Appropriate; current server-side API boundary is useful | Forms, scoped pages and narrowly defined route handlers; avoid duplicating review policy in JavaScript |
| PostgreSQL 17 | Adequate for relationships, history, queue and lexical search | Versioned SQL migrations and test database. Use existing psycopg; choose a small migration runner or established tool via ADR, not an ORM migration by default |
| Docker Compose | Appropriate for database and repeatable local setup | Preserve database-only development setup. Application containers only if packaging the final demo needs them |
| GitHub Actions | Existing lint/test/build/smoke is adequate foundation | Add meaningful transactional/workflow tests to existing jobs; no new service fleet |
| Retrieval runtime | Optional, isolated dependency | Lexical method first; one encoder behind a switch only if evaluated |

PostgreSQL supports full-text retrieval, constraints and row locking. Its native `ts_rank` is **not BM25**: compare a separately implemented small BM25 baseline in evaluation rather than calling them equivalent. Existing frameworks provide primitives, not completed authorization. [A1–A2](sources.md)

## Context and trust boundaries

```mermaid
flowchart LR
  C[Citizen contributor] -->|Observation / own feedback| P[Civiscope single installation]
  K[Local coordinator] -->|Queue / assignment| P
  RA[Cell A reviewer] -->|Evidence / assessment| P
  RB[Assigned Cell B reviewer] -->|Cross-review| P
  P -->|Versioned redacted file, manual transfer| R[Recipient: journalist / educator / service]
  R -.->|No API or acceptance agreement established| I[Institutional workflow]
  S[Source material: untrusted] -->|Pasted excerpt or curated fixture| P
```

```mermaid
flowchart TB
  subgraph U[Untrusted browser and submitted content]
    UI[Next.js pages and forms]
  end
  subgraph H[Local trusted host; TLS required if remotely hosted]
    BFF[Next.js route handlers / server rendering]
    API[FastAPI authentication and authorization]
    WF[Workflow service / evidence policy]
    RET[Lexical retrieval; optional encoder]
    DB[(PostgreSQL: scoped data and history)]
    FIX[Read-only synthetic fixture sources]
    UI -->|Same-origin session and CSRF checks| BFF
    BFF -->|Opaque session validated by API| API
    API --> WF
    WF -->|Atomic transactions| DB
    API --> RET
    RET -->|Readable corpus only| DB
    API --> FIX
  end
  API -.->|Disabled in MVP| NET[Internet fetch / external model / institution]
```

The API authenticates every operation and authorizes every row/object. A hidden button, Next.js route, UUID or loopback binding is not authorization. Cross-cell reviewers see assigned cases and their evidence, not a global corpus. The database operator remains trusted; the prototype offers no protection against a malicious host administrator.

## End-to-end sequence

```mermaid
sequenceDiagram
  actor C as Contributor
  participant W as Web
  participant A as API / policy
  participant D as PostgreSQL
  actor R1 as Cell A reviewer
  actor R2 as Cell B reviewer
  C->>W: Submit observation + excerpt
  W->>A: Authenticated write, idempotency key
  A->>D: Quota check + report + artifact + event transaction
  A-->>C: Own receipt, received state
  R1->>A: Request related candidates
  A-->>R1: Method-labelled suggestions; no links asserted
  R1->>A: Associate report and propose frozen revision
  A->>D: Revision + exact evidence set + review 1
  R1->>A: Finalize with one approval
  A-->>R1: 409 review quorum unmet
  R2->>A: Inspect and approve same revision
  A->>D: Store independent review
  R2->>A: Finalize expected case version
  A->>D: Lock; recheck roles/quorum/COI/evidence; accept + event
  A-->>C: Safe accepted summary available on receipt
  C->>A: Dispute revision, add contextual artifact
  A->>D: Mark contested; preserve old snapshot; block accepted export
  R1->>A: Propose replacement revision
  R2->>A: Cross-review replacement
  A->>D: Accept replacement + resolve dispute atomically
  A-->>C: Correction summary and version history
```

Feedback is read on the receipt page. Email/push dispatch is post-MVP, so no notification service or background delivery reliability is assumed.

## Concrete data model

UUID primary keys and UTC `timestamptz` unless otherwise indicated. `created_at`/`received_at` are server times; client-supplied times are separately named. All tables containing scoped content have an owning case/cell relationship. The following is a contract proposal, not migration SQL.

| Table | Required fields and relationships | Why it exists / constraints |
|---|---|---|
| `cells` | `id`, `name`, `status` | Two seeded scopes. Not a national organizational registry. |
| `principals` | `id`, `display_alias`, `disabled_at` | Internal identity; no mandatory legal name, email or political profile. Alias not exported for contributors. |
| `memberships` | `id`, `principal_id → principals`, `cell_id → cells`, `role`, `granted_at`, `revoked_at` | Roles contributor/coordinator/reviewer. Unique active principal/cell/role; no automatic promotion. Reviewer is a role, not a second identity table. |
| `sessions` | `token_digest`, `principal_id`, `expires_at`, `revoked_at` | Random opaque sessions; store digest, never log raw token. Role rechecked against active membership, not trusted from cookie. |
| `reports` | `id`, `cell_id`, `submitted_by`, `observation_text`, `observed_at_claimed?`, `received_at`, `intake_state`, `idempotency_key` | Raw citizen observation, not truth label. Unique principal/idempotency key; replay returns existing receipt. New evidence does not silently rewrite observation. |
| `artifacts` | `id`, `report_id?`, `cell_id`, `submitted_by`, `original_url`, `excerpt_text`, `sha256`, `collected_at`, `published_at_claimed?`, `method`, `source_label`, `supersedes_artifact_id?` | Observed/submitted material with provenance. Require report or authorized reviewer collection context. Hash exact stored UTF-8 bytes. Unknown source dates allowed; method includes `citizen_excerpt` / `curated_fixture`. No fetch-origin authenticity inferred. |
| `cases` | `id`, `owning_cell_id`, `question`, `coordinator_id`, `created_at`, `state`, `current_revision_id?`, `row_version` | Workflow ownership; states open/awaiting_review/accepted/contested/archived. Accepted pointer must refer to same case. |
| `case_reports` | `case_id`, `report_id`, `attached_by`, `attached_at`, `basis`, `suggestion_id?` | Explicit human association; unique pair. `basis` distinguishes manual topic association from observed citation. Same URL is not automatic merging. |
| `review_assignments` | `case_id`, `reviewer_membership_id`, `assigned_by`, `assigned_at`, `revoked_at` | Narrow cross-cell access grant; validates active reviewer membership. Coordinator may assign only seeded eligible roster, not appoint reviewers. |
| `suggestions` | `id`, `report_id`, `candidate_case_id`, `input_digests`, `method`, `version`, `score`, `score_kind`, `created_at`, `limitations` | Machine inference only. `score_kind` is lexical rank/cosine, never probability of falsity. Only readable candidate cases; input changes invalidate a suggestion. |
| `case_revisions` | `id`, `case_id`, `sequence`, `parent_revision_id?`, `created_by`, `question_snapshot`, `assessment`, `rationale`, `limitations`, `contributor_summary`, `content_digest`, `created_at` | Frozen proposed human assessment. Outcomes context_documented/insufficient_evidence/outside_scope/withdrawn. Unique case/sequence; question and fixed evidence references included in digest. No edit endpoint. |
| `revision_evidence` | `revision_id`, `artifact_id`, `use_type`, `relevance_note` | Exact evidence set at assessment time; `use_type` supporting/contrary/context. FKs; no dangling references. Cross-cell use requires explicit shared-case access. |
| `review_decisions` | `id`, `revision_id`, `reviewer_membership_id`, `position`, `reason`, `coi_declared`, `coi_note?`, `created_at` | Append-only reasoned approve/request_changes. One decision per reviewer per candidate; changed judgment requires a new candidate. Approval relates to the exact revision digest. |
| `disputes` | `id`, `case_id`, `revision_id`, `submitted_by`, `reason`, `created_at`, `resolution_revision_id?`, `resolved_at?` | Explicit contest against delivered version. Resolution references accepted replacement; case remains contested until all open disputes are resolved or reasonedly dismissed in a reviewed revision. |
| `audit_events` | `id`, `cell_id`, `case_id?`, `actor_id`, `event_type`, `object_id`, `request_id`, `occurred_at`, `minimal_metadata` | Append-only application event log for grants/links/reviews/finalization/corrections/rejections. Avoid copying full sensitive text, session secrets or raw IPs. Not a public forensic log. |

Feedback is derived from an accepted revision's reviewed `contributor_summary` only for reports whose artifacts occur in that frozen revision. A newly associated or omitted report remains “associated, not yet assessed”; adding it to a case cannot retrospectively resolve it. No notification table is needed for polling. Coordinator assignments, case links and audit operations still require permissions. Source descriptors live on artifacts; add a normalized `sources` table only if repeated-source management actually appears. No generic actor graph, claim-extraction table, institution directory, reputation score or separate reviewer/contributor person tables.

```mermaid
erDiagram
  CELLS ||--o{ MEMBERSHIPS : scopes
  PRINCIPALS ||--o{ MEMBERSHIPS : holds
  PRINCIPALS ||--o{ REPORTS : submits
  PRINCIPALS ||--o{ SESSIONS : opens
  CELLS ||--o{ CASES : owns
  REPORTS ||--o{ ARTIFACTS : supplies
  CASES ||--o{ CASE_REPORTS : groups
  REPORTS ||--o{ CASE_REPORTS : joins
  CASES ||--o{ REVIEW_ASSIGNMENTS : grants
  MEMBERSHIPS ||--o{ REVIEW_ASSIGNMENTS : receives
  CASES ||--o{ CASE_REVISIONS : versions
  CASE_REVISIONS ||--o{ REVISION_EVIDENCE : cites
  ARTIFACTS ||--o{ REVISION_EVIDENCE : referenced
  CASE_REVISIONS ||--o{ REVIEW_DECISIONS : assessed
  MEMBERSHIPS ||--o{ REVIEW_DECISIONS : performs
  CASE_REVISIONS ||--o{ DISPUTES : contested
  REPORTS ||--o{ SUGGESTIONS : input
  CASES ||--o{ SUGGESTIONS : candidate
  CASES ||--o{ AUDIT_EVENTS : traces
```

### Invariants and enforcement

1. **No type promotion:** observation text, machine suggestion and human revision occupy different tables and response objects. A suggestion cannot set `assessment` or change a case state. Clients cannot submit server provenance fields.
2. **Frozen assessment:** construct proposal text and evidence links in one transaction; compute digest after canonical serialization. Export the frozen `question_snapshot`, not a mutable queue title. Changing the question requires a replacement candidate. Disallow subsequent updates/deletes of proposal/evidence/review rows under runtime database role; modifications create a new revision. This is access control, not cryptographic nonrepudiation.
3. **Approval quorum:** two distinct principals with active assigned reviewer memberships in different cells; explicit no-conflict declarations; a reviewer whose own citizen report or citizen-submitted artifact is used cannot approve. An assigned reviewer may collect a source in reviewer capacity, with method/collector recorded; the other cell must independently inspect that source. This permits ordinary investigation without requiring a third reviewer for every collected source, and does not permit adjudicating one's own citizen allegation. Both approve the exact candidate; any request_changes blocks it. Proposer may give the first approval but cannot finalize alone. Independent reasoning is still organizational, not proved by different cell IDs.
4. **Atomic finalization:** lock case and relevant membership/assignment rows, check expected `row_version`, current parent, all eligibility, evidence and dispute rules; write pointer/state/audit together. Return 409 for stale version/quorum failure, 403 for unauthorized action. Cross-row quorum is transactional policy, **not** an ordinary SQL CHECK constraint. [A1](sources.md)
5. **Corrections:** an open dispute blocks accepted export. A replacement candidate names the accepted parent, explains changes and dispute resolution. Finalization swaps current pointer and resolution fields atomically. Historical exports remain copies: include revision, generation time and current-status reference, and state that readers must check for corrections.
6. **Concurrent changes:** accepting a new candidate invalidates candidates with an old parent. Revoking a role prevents future finalization but does not silently erase historical decisions; suspected compromised decisions trigger a contested case and reassessment.
7. **Append-only scope:** history is append-only for ordinary application access. Privileged administrative correction/deletion may be required by real-world rights/retention rules. Preserve a minimal tombstone without retained personal content; never promise permanent undeletability. MVP contains synthetic evidence only.

Use composite foreign keys where a reference must stay within a case: `(current_revision_id, cases.id)` targets a unique `(case_revisions.id, case_id)` pair; parent/dispute revision references likewise preserve case identity. Evidence eligibility and reviewer scope still require transactional policy, not cross-table CHECK expressions.

Indexes: reports `(cell_id, received_at, id)` and `(submitted_by, received_at)`; artifacts on hash and conservative URL-match key (non-unique); cases `(owning_cell_id, state, created_at, id)` using server `created_at`; assignment and FK lookup indexes; revisions unique `(case_id, sequence)`; decisions unique `(revision_id, reviewer_membership_id)`; disputes partial index for unresolved case disputes; session digest unique/expiry index. Use keyset pagination and bounded response sizes. A GIN text-search index is optional for the tiny corpus. Never use a global hash index to reveal cross-cell matches.

## API contract: essential workflow

API paths below are behind a same-origin web boundary. Every endpoint checks the authenticated principal, active role and object scope. JSON uses opaque identifiers; examples use symbolic fixture IDs for readability, not validated UUID samples. Error body: `{ "error": { "code": "quorum_unmet", "message": "A second eligible cell review is required" }, "request_id": "..." }`.

| Method/path | Authorized purpose | Required behavior |
|---|---|---|
| `POST /sessions`, `DELETE /sessions/current`, `GET /me` | Seeded demo identity/session | Local-only demo entry or one-use invitation code; server issues/revokes random session. No client-supplied role. Public sign-up excluded. |
| `GET /cells/{id}/task` | Member reads seeded task | Static task instructions, no scheduler claim. |
| `POST /reports` | Contributor submits to own cell | Quota, validation, idempotency, report/artifact/event transaction; 201 or replayed receipt. |
| `GET /reports/{id}/receipt` | Author only | Intake state and safe accepted/current/contested summary; excludes others' submissions and reviewer private notes. |
| `POST /reports/{id}/artifacts` | Author adds context or scoped reviewer collects | New immutable artifact; old data not overwritten. |
| `GET /reports?cell_id=...&cursor=...` | Coordinator/reviewer intake queue | Group duplicate presentation, paginate; no vote-based truth/priority. |
| `POST /reports/{id}/suggestions` | Scoped reviewer requests candidates | Computes and records method-labelled candidates from readable corpus; encoder optional. |
| `POST /cases`, `POST /cases/{id}/reports` | Coordinator creates/associates | Explicit question, ownership and association reason. No machine auto-merge. |
| `GET /cases`, `GET /cases/{id}` | Own-cell authorized roles or assigned external reviewer | Queue/detail with typed observation/suggestion/decision sections. |
| `POST /cases/{id}/assignments` | Coordinator requests eligible cross-review | Only existing active reviewer roster; no role grants. |
| `GET /artifacts/{id}` | Scoped authorized reviewer | Plain text and provenance; no external HTML execution or URL fetch. |
| `POST /cases/{id}/revisions` | Assigned reviewer proposes | Freeze rationale/limits/summary/evidence; parent/version checks. |
| `POST /revisions/{id}/reviews` | Eligible assigned reviewer | Reasoned approve/request_changes, COI; cannot count twice. |
| `POST /revisions/{id}/finalize` | Assigned reviewer/coordinator with appropriate case scope | Transactional policy gate; caller alone has no override privilege. |
| `POST /cases/{id}/disputes` | Contributor with delivered summary, or scoped reviewer/coordinator | Contest known revision; no case-guessing access. A coordinator can record an external complaint in demo. |
| `GET /cases/{id}/history` | Scoped reviewer/coordinator | Revision/dissent/correction chronology; contributor receives narrower receipt history. |
| `GET /cases/{id}/export?revision_id=...` | Scoped coordinator/reviewer | Current accepted, uncontested snapshot only; JSON/printable HTML, no personal contributor fields. |

Essential request/response examples:

```json
{
  "submit_report": {
    "cell_id": "cell-a", "observation": "The copied notice has no visible year.",
    "source_url": "https://cell-a.example/library-notice",
    "excerpt": "Library closed on Monday for maintenance.",
    "observed_at_claimed": "2026-11-05T17:00:00Z",
    "published_at_claimed": null
  },
  "report_created": {
    "report_id": "report-1", "artifact_id": "artifact-1",
    "intake_state": "received", "received_at": "2026-11-06T09:00:00Z",
    "receipt_path": "/reports/report-1/receipt"
  },
  "related_candidate": {
    "kind": "machine_suggestion", "candidate_case_id": "case-2",
    "method": "lexical-v1", "score_kind": "lexical_rank", "score": 0.62,
    "limitations": ["Related wording does not establish the same date or event."]
  },
  "propose_revision": {
    "parent_revision_id": null, "expected_case_version": 1,
    "assessment": "insufficient_evidence",
    "rationale": "The submitted excerpt does not establish the year.",
    "limitations": "Current opening arrangements have not been checked.",
    "contributor_summary": "We could not establish when this notice applies.",
    "evidence": [{"artifact_id": "artifact-1", "use_type": "context", "relevance_note": "Date absent"}]
  },
  "review": {
    "position": "approve", "coi_declared": false,
    "reason": "The limited assessment matches the supplied evidence."
  },
  "finalize": {"expected_case_version": 2},
  "dispute": {
    "revision_id": "revision-1", "reason": "A fuller notice provides the missing year.",
    "new_artifact_ids": ["artifact-2"]
  },
  "corrected_receipt": {
    "intake_state": "resolved", "case_state": "accepted",
    "current_revision_id": "revision-2", "supersedes": "revision-1",
    "summary": "The fuller notice concerns an older exercise; current service status remains unverified."
  }
}
```

Idempotency key is a header, scoped to principal and request digest; reuse with different body returns 409. Dispute resolution is part of a reviewed replacement proposal with `resolves_dispute_ids`, not a coordinator-only “dismiss” endpoint. Report receipt identifiers do not bypass authentication.

Speculative endpoints intentionally absent: live scraper, actor search, graph inference, public accusations, reputation/promotions, public institution submission, cross-installation federation and model-generated verdicts.

## Minimum frontend and navigation

1. **Cell/task landing → submit:** small task card, privacy boundary, short form, explicit unknown-date option. No map required. Phone width and keyboard support.
2. **Own receipt:** status in ordinary language; request for context; accepted safe outcome; correction banner; add-context/contest actions. Never exposes another reporter.
3. **Coordinator queue:** unreviewed groups and owned cases, age, next task and assigned reviewers. Counts labelled as workload only. Manual urgency plus age; volume cannot indefinitely outrank quiet cases.
4. **Case/evidence inspection:** question and current state at top; separate “Submitted observations,” “Suggested matches,” and “Human assessment.” Evidence panel opens exact excerpt/provenance and local fixture; date uncertainty and missing source visible. Desktop side-by-side, stacked on phone.
5. **Review/history/export:** propose assessment with evidence and contrary/context links, declare conflict, approve/request changes; show required second cell. Timeline displays versions and rationale, plus contested/superseded banners. Export preview is redacted by construction.

No separate graph page, social feed or administrative design system. The same case page hosts review/history to reduce integration work. Accessibility checks must cover focus, labels, error messages, contrast, non-color status and absence of drag-only actions; do not claim formal accessibility conformance from a quick manual check.

## Authentication, intake and acquisition

Local demo: seeded aliases with a conspicuous synthetic-demo persona selector or one-use codes, enabled **only** in loopback demo mode. Demonstrates scoped permissions after login, not real identity vetting. If any remote demo is hosted, disable selector, require private invitations, TLS and expiry; do not expose the prototype if these cannot be completed.

Session cookie: HttpOnly, SameSite, short expiry; Secure when HTTPS; localhost-only exception explicit. API validates opaque session and scopes; Next.js never accepts trusted role headers from the browser. Mutations require origin/CSRF checks. Escape all submitted content; disable shared caching of case/receipt responses.

Proposed initial controls: bounded text (e.g. 4,000 characters), HTTP(S) URL syntax, 5 submissions/minute/principal and 60/minute/installation, with Retry-After. These are test settings, not production recommendations. Enforce quota atomically, for example through a short PostgreSQL advisory-lock transaction and recent-report counts. Do not add Redis for one demo process. A global limit can exclude legitimate new submissions during an attack; test and disclose this residual denial-of-service risk.

No automatic URL dereferencing. Evidence is a user-supplied short excerpt or an explicitly curated synthetic source; retain original submitted URL and matching key separately. Conservative URL matching may normalize host case/default ports but must not discard meaningful query parameters, fragments or path case. A URL match is a navigation hint. Remote fetch later needs SSRF/DNS/redirect/size/time controls. [A3](sources.md)

## Deployment and recovery

**Recommended:** existing host-run API/web and Compose PostgreSQL on a prepared laptop. Cache dependencies, DB image and optional model before travel; use a production web build for rehearsal. Fixture source pages work locally. No paid hosting or GPU assumed; incremental demo service spend is zero on existing hardware.

**Optional:** private synthetic hosted demo on already available infrastructure, only after core authorization/TLS/backups work. Free services can sleep, change limits or require payment cards; none is selected or required here. Hosting eligibility, regional storage and terms must be verified before choosing an operator.

Back up a synthetic `pg_dump` plus fixture manifest and app commit. Restore into a separate empty database on a second laptop and rehearse; volume persistence alone is not a backup. Retain a reset seed and separately an evaluated run's results. Never run destructive reset against an unrecognized target; require explicit demo database name/synthetic marker. Record checksum and offline restore instructions. A local recording and static dossier demonstrate prior behavior if code fails, clearly labelled as fallback evidence rather than a live run.

Optional analysis worker: initially no queue infrastructure; precompute fixture embeddings or invoke a bounded job explicitly. Timeout/disable encoder failures without making `/ready` fail when lexical operation remains available. Persist method/input/version so precomputed outputs are never represented as fresh online inference.
