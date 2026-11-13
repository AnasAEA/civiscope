# Civiscope: product, research and architecture audit

> **Edition note, 6 November:** the first-pass local-cell product recommendation is superseded by the [second-pass automation audit](14-second-pass-automation-audit.md) and [reconstructed report](../../project/civiscope-project-and-implementation-report.md). This chapter is retained as first-pass research; its scope choices are not current team decisions.

**Current recommendation:** build a bounded automated investigation engine, extended by citizen observations, source monitoring and targeted evidence requests. Start with the [reconstructed standalone report](../../project/civiscope-project-and-implementation-report.md), [second-pass audit](14-second-pass-automation-audit.md) and [second-pass register](sources-second-pass.md). The first-pass chapters below remain historical research; their local-cell scope recommendation is superseded.

For the first-pass reasoning, read [the historical executive assessment](01-executive-assessment.md), then review [the competing directions](05-product-alternatives.md) and [the concrete MVP](06-recommended-mvp.md). All architecture below is **proposed**. This package authorizes no product implementation, changes no application behavior and does not supersede an ADR.

Research reference: **5 November 2026**. Inspection/access: **6 November 2026**. Baseline: `d71ac4b` on `main`. Branch: `research/challenge4-product-architecture-audit`. Dates, criteria and platform conditions should be rechecked before submission. The event starts December 2: 27 calendar days from the reference date, 26 from inspection.

## Reading map

| Document | Decision it supports |
|---|---|
| [01 Executive assessment](01-executive-assessment.md) | Whether and how to proceed |
| [02 Problem and users](02-problem-and-users.md) | Coordinator, citizen tasks, recipient demand |
| [03 Landscape and prior art](03-landscape-and-prior-art.md) | Why build anything beyond existing tools? |
| [04 Challenge 4 fit](04-challenge-4-fit.md) | Official requirements, actual gaps, operating model |
| [05 Product alternatives](05-product-alternatives.md) | Three distinct viable scopes and weighted judgment |
| [06 Recommended MVP](06-recommended-mvp.md) | Complete journey, exclusions and acceptance |
| [07 Technical architecture](07-technical-architecture.md) | Boundaries, schema, APIs, screens, deployment |
| [08 AI and data feasibility](08-ai-and-data-feasibility.md) | Baselines, model costs, dataset access and acquisition |
| [09 Security, governance, privacy](09-security-governance-privacy.md) | Organizational and software attacks; legal scope |
| [10 Evaluation plan](10-evaluation-plan.md) | What can be demonstrated or falsified by November 27 |
| [11 Implementation roadmap](11-implementation-roadmap.md) | Capacity, dependencies, issue changes, cut gates |
| [12 Mentorship and demo](12-mentorship-and-demo.md) | Three conversations, outreach drafts, demonstrations |
| [13 Open questions](13-open-questions.md) | Five immediate decisions and remaining blockers |
| [Sources](sources.md) | Titles, links, dates, sections, access limits |

## Evidence vocabulary

- **Observation:** supported by inspected implementation or an identified source. An organization's statement is evidence of its stated practice, not independent evidence that it works.
- **Inference:** interpretation of observations, with assumptions and alternatives stated.
- **Speculation / hypothesis:** a possibility requiring validation, including demand for this product and future network effects.
- **Recommendation:** proposed action; its cost, failure modes and reversal conditions are described in the relevant chapter.

Organizer requirements (O), application statements (I1), existing repository/backlog (I2–I3), external findings (E/T/D/L/A), and this audit's recommendations remain separate. “Already documented” never means “implemented” or “validated.”

## Repository audit

Inspected the requested project, research, evaluation, mentor and decision documents; the two-page application in full; all application source/tests; development scripts; CI, issue/PR templates, safety rules, environment examples and dependency manifests. Reviewed bodies of GitHub issues #1–#10. Original PDFs and intermediate downloads remain outside Git.

| Area | Observed baseline | Consequence |
|---|---|---|
| API | Factory; `/health` liveness; `/ready` PostgreSQL check; validated settings; 9 parameterized test cases | Preserve it. No report, role, evidence, review or case endpoints exist. |
| Web | Server-rendered status page; backend calls from server code; no citizen workflow | Extend existing navigation after scope approval. |
| Persistence | PostgreSQL 17 through Compose, named volume, loopback binding | No schema or migrations. Evidence/review contract precedes migrations. |
| Tooling | uv, pinned pnpm, Makefile, Ruff/ESLint/type checking/build/smoke CI; repo safety script | Foundation is appropriate; no new runtime dependency is justified by this research assignment. |
| Permissions | No application authentication/authorization | Anti-infiltration is wholly unimplemented at application level. Repository access controls are unrelated to review governance. |
| Evidence/evaluation | Careful principles and negative-control proposals | No source corpus, model choice, measured component results or user study. |
| Decisions | ADR 0001 is Proposed | Current implementation is real; stack approval remains pending. |
| Team roles | Local team document records backend and evaluation assignments on Nov 6 | Later local observation; do not backdate as a Nov 5 approved division. Remaining ownership suggestions remain proposals. |

The source register's blanket rule that an official source wins is insufficient when two official documents conflict. [04](04-challenge-4-fit.md) records the actual language/IP/date conflicts rather than silently choosing a document.

## What was and was not established

Official Drive metadata/readable retrieval succeeded; public Agorize pages were independently read through HTTPS after the web reader failed. Some SGDSN and EUR-Lex materials remain partially inaccessible. Private Agorize notices, Discord announcements, mentor assignment details, actual reviewer availability and partner demand were not independently verified. See the register for source-specific limitations.

Feasibility work was limited to configuration inspection, arithmetic on model memory and a small reproducible lexical counterexample. No model was trained, deployed or benchmarked; no sensitive social data was collected. Evaluation thresholds in [10](10-evaluation-plan.md) are proposed gates, not results.

Verification of the research-only changes is recorded in [11](11-implementation-roadmap.md#research-package-verification). No mentors or organizers were contacted; no issues were edited, no product features were implemented, and no repository publication or license decision was made.
