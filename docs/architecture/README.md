# Architecture and implementation status

Updated November 6, 2026. The existing stack supports the automated investigation direction without
replacement. This page distinguishes running code from the planned product; it does not report a
collector, model, role system or worker as implemented. Stack ADR 0001 remains Proposed.

## Present foundation

```text
Browser -> Next.js server -> FastAPI -> PostgreSQL 17
           :3000             :8000    :55432 (Compose, loopback)
```

The status page calls the API from server code. PostgreSQL has no product schema. Web/API run on the
host for development; only PostgreSQL runs in Compose. uv, pnpm, lockfiles and CI remain unchanged.

| Endpoint | Meaning | Dependency |
|---|---|---|
| GET /health | API process is alive | No database query |
| GET /ready | API can reach PostgreSQL | 503 if database unavailable |

Readiness is not a product evaluation result. When a worker exists, show its heartbeat/run freshness
separately; optional model/provider failures should degrade the affected capability rather than be
silently hidden or make the API's database readiness claim misleading.

## Target components - not yet implemented

```mermaid
flowchart TB
    Browser[Contributor / investigator] --> Web[Next.js workspace]
    Web --> API[FastAPI: sessions, permissions, contracts]
    API --> DB[(PostgreSQL: jobs, evidence, versions)]
    Worker[Bounded acquisition / analysis worker] --> DB
    Worker --> Gate[Source and network policy]
    Gate --> Sources[Approved feeds / pages]
    Worker --> Retrieval[Lexical and multilingual retrieval]
    Retrieval --> DB
    Worker -. conditional .-> Planner[Typed model proposals]
    API --> Dossier[Versioned redacted dossier]
```

| Boundary | Responsibility |
|---|---|
| Web | Contribution, receipt, investigation inbox, evidence inspection, changes and review |
| API | Validate input; authorize objects/actions; queue work; expose evidence, machine versions and assessments separately |
| Worker | Lease jobs, acquire unseen material, extract, retrieve, assemble findings and update versions within budgets |
| Fetch executor | Enforce source scope, public-network destinations, redirects, response limits and rate budgets independently of a model |
| Retrieval/model | Rank related passages; optional extraction/planning returns typed outputs with no publication or policy authority |
| PostgreSQL | Keep acquisition trace, artifacts, jobs, correction events and frozen assessment references |

Use one backend package and a separate worker process initially. Jobs are durable database records,
not long-running tasks tied to the web request or API process lifetime. Lease/retry/idempotency rules
are in the [workflow contract](investigation-workflow.md). No new broker, graph database or vector
service is justified at demo scale.

## Data and API implementation entry points

The [MVP](../project/mvp.md) is the acceptance contract. Report sections
[12-15](../project/civiscope-project-and-implementation-report.md#12-architecture-and-trust-boundaries)
describe proposed components, entities, API shapes and screens. Issue #4 must settle evidence/run
contracts before migrations; issue #5 owns the first persistence/API path. Choose a migration runner
when that work starts, not by installing a dependency in this alignment pass.

Keep artifacts, machine findings and human assessments in distinct typed structures. An endorsed
assessment references a frozen evidence version; a new automatic run must not rewrite it. The graph
is a view over typed relationships in PostgreSQL, not proof of transmission or a separate database.

## Operational boundaries

No acquisition endpoint exists today. Before adding one, enforce the source and network boundary;
loopback binding of the development API does not prevent SSRF. The fictional-source connector must
be developer-only, isolated from public submitted URLs and disabled in a hosted deployment.

Cache fixtures, dependencies and any evaluated model revision for offline replay. Keep database
restore instructions and a second prepared laptop. Hosted access, real-data collection and production
identity/security operations require separate decisions.

## Compatibility verification - November 6, 2026

The existing foundation passed nine backend tests, lint/format/type checks, a production web build
and the end-to-end smoke test connecting web -> API -> PostgreSQL. The development page now names
the automated investigation direction while explicitly stating the engine is not implemented.

This verifies the foundation and integration boundary, not collector safety, model feasibility,
job recovery or investigation quality. Those remain acceptance work in the linked backlog. No
runtime dependency, framework, database, CI permission or source-collection capability was added
by repository alignment. Extend the current code; do not recreate the skeleton.
