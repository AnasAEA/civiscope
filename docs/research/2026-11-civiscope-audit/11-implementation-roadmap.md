# Implementation blueprint and capacity plan

> **Edition note, 6 November:** the first-pass local-cell product recommendation is superseded by the [second-pass automation audit](14-second-pass-automation-audit.md) and [reconstructed report](../../project/civiscope-project-and-implementation-report.md). This chapter is retained as first-pass research; its scope choices are not current team decisions.

This is a proposed plan **after team approval**. No product code, issue state, milestone or existing ADR is changed by this research package. Current backlog issue bodies were inspected; changes below are ready for team review. [I2–I3](sources.md)

## Capacity, ownership and realism

Assume four students can average roughly **8–12 focused hours/week each** over about 3.5 weeks, with uneven availability. That gives roughly 112–168 total hours. Plan against **152 hours**, including 24 hours of contingency; confirm availability before committing. If the team can supply only 112 hours, cut optional retrieval/hosting and reduce interface scope before starting.

| Workstream | Suggested lead / review partner | Budget | Scope/dependencies |
|---|---|---:|---|
| API, schema, sessions and policy | Abdel Kader / Anas | 42h | Existing assigned backend direction in Nov 6 local notes is compatible; reconfirm availability. State/evidence contract first. |
| Contributor/reviewer interface | Salah Eddine / Abdel Kader | 32h | Contract and typed examples, then real API. Minimal shared case page; avoid graph/polish detour. |
| Corpus, lexical baseline and optional encoder | Salah Eddine with Anas / Ilias | 18h | 8h mandatory synthetic/data/lexical contribution; about 10h optional dense experiment. No external-data dependency. |
| Scenarios, policy/evaluation and error analysis | Ilias / Anas | 20h | Independent labels and attacks start early; transaction/permission tests shared with backend. |
| Integration, offline packaging and rehearsal | Anas / whole team | 16h | Continuous checkpoints, not a final-week assembly. |
| Contingency / rework | Unassigned reserve | 24h | Absences, auth/state defects, confusing workflow. Not advance permission for extra features. |
| **Total** | Workstream leads are suggestions | **152h** | Actual assignments/availability require team agreement. |

Hours are rough engineering estimates, not a statement that every teammate has accepted this workload. Retrieval and frontend cannot silently consume the same person's full budget twice; redistribute after availability review. Keep at least a second person able to run and review each critical component.

## Dependency-ordered phases

```mermaid
flowchart LR
  D[Approve persona / scope / data / review rules] --> C[Contract and states]
  C --> B[Schema + sessions + report/receipt]
  C --> U[UI against typed contract]
  C --> S[Synthetic scenarios and labels]
  B --> V[Real API vertical slice]
  U --> V
  V --> R[Two-cell review + frozen revisions]
  R --> X[Dispute + correction + safe export]
  S --> T[Policy / flood / workflow evaluation]
  X --> T
  S --> M[Lexical vs optional encoder]
  M -.->|Only after core gates pass| T
  T --> F[Offline restore + freeze + rehearsal]
```

Do not implement the schema before the evidence/review contract. Do not wait for models to integrate the UI. Do not make corpus permission wait states block the synthetic path. No dependency on mentor replies, institution integration, external approval or cloud credits.

## Calendar and integration checkpoints

| Window | Total planning hours | Required result / evidence | Cut or correction if late |
|---|---:|---|---|
| Nov 6–13 | 32h | Team scope/availability approved; evidence/role/release contract; fictional scenario and typed API examples; mentor requests prepared by team; public rules questions assigned | Existing M1 Nov 13 remains realistic, but obtain a provisional working decision by Nov 10. No broad landscape expansion after scope freeze. |
| Nov 14–20 | 44h | **Nov 16:** authenticated report → stored excerpt → own receipt. **Nov 18:** real case → two approvals → limited outcome. **Nov 20:** dispute → corrected revision → safe feedback/export | M2 must include correction and permissions, not just intake. If report/receipt misses Nov 16, stop dense ML and hosting immediately. If review fails Nov 18, combine screens and reduce cosmetic work. |
| Nov 21–27 | 44h | Corpus/method frozen; attack and history matrix; independent walkthrough if available; ten repeatable runs; recorded failures; optional encoder decision by Nov 23; offline restore by Nov 26 | M3 realistic only for bounded synthetic mechanism/workflow evaluation. Cancel optional model if core unstable Nov 22; never replace evaluation with a feature claim. |
| Nov 28–Dec 1 | 32h | Fix critical defects, sanitize submission, rehearsal/video, second-laptop test and freeze | M4 Dec 1 remains appropriate. No schema/auth/model changes after Nov 28 unless blocking defect. Narrow or remove a broken optional capability. |
| Dec 2–4 | Not counted as preparation capacity | Apply confirmed instructions; mentor feedback; controlled fixes, workstation and finalist presentation | Do not plan the event as time to create the missing review/correction loop. Keep known-good offline candidate. |

The timing is feasible conditionally, not assured. A national network, real partner onboarding and generative investigation pipeline do not fit this budget. Lack of available independent reviewers or a real owner can invalidate the product even if the code fits.

## Proposed edits to existing GitHub issues

These are **draft issue changes**, not posted changes or fabricated new issue numbers.

| Existing issue / proposed final title | Concrete acceptance / deliverable | Depends on / lead |
|---|---|---|
| [#1](https://github.com/AnasAEA/civiscope/issues/1) **Choose local-cell coordinator and bounded evidence question** | Team records A/B/C decision; primary persona, host hypothesis, manual handoff, no national/partner claim; actual hours and official rubric request owner agreed. Record accepted ADR only after review. | Team; suggested Anas |
| [#2](https://github.com/AnasAEA/civiscope/issues/2) **Freeze observation-to-correction demo contract** | One-page journey from 06; essential/excluded scope; real versus simulated behavior; seed identities; offline requirements; shared API/error examples. All four agree. | #1; Anas/Salah Eddine |
| [#3](https://github.com/AnasAEA/civiscope/issues/3) **Create reproducible synthetic case and negative-control pack** | Reserved-domain fixtures, source/date/method fields; 12 event families/100 short items/30 queries as adjustable target; family split fixed; second-member label check; no sensitive external data. License/publication decision remains separate. | #1–#2; Ilias with data lead |
| [#4](https://github.com/AnasAEA/civiscope/issues/4) **Specify frozen evidence, review eligibility and correction transitions** | Schema contract from 07 reviewed; unknown dates; exact evidence set; no review of one's own citizen report; documented reviewer source collection cross-checked by the other cell; different principals/cells; stale writes; disputes/export blocking; privacy/retention distinction. API authorization matrix agreed. | #2; Abdel Kader/Ilias |
| [#5](https://github.com/AnasAEA/civiscope/issues/5) **Deliver transactional report-to-corrected-case API** | Split into small PRs below; real PostgreSQL tests; seeded sessions and scoped permissions; no one-person release; rollback; safe receipt/export; no generic scraper. | #4; Abdel Kader |
| [#6](https://github.com/AnasAEA/civiscope/issues/6) **Connect task, receipt and shared review/history screens** | Real API; observation/inference/decision labels; keyboard/phone task path; pending/contested/superseded states; error and quorum explanations; no role switch outside local demo. | #2 contract, #5 integration; Salah Eddine |
| [#7](https://github.com/AnasAEA/civiscope/issues/7) **Evaluate mechanism, retrieval and workflow separately** | Plan 10; lock split and methods; raw results including negatives; flood + manipulated reviewer + concurrent correction; timing; small user sample described honestly. No unrecorded pitch number. | #3–#6; Ilias/Anas |
| [#8](https://github.com/AnasAEA/civiscope/issues/8) **Resolve host task, handoff and privacy uncertainties with focused mentors** | Three proposed conversations from 12; actual notes/limits; team decides consequences. Do not imply contact already occurred or assigned mentor role confirmed. | Can start with research; team outreach owner |
| [#9](https://github.com/AnasAEA/civiscope/issues/9) **Keep logistics separate** | Existing travel/absence plan remains team-owned; no private records in research or source bundle. | No product dependency |
| [#10](https://github.com/AnasAEA/civiscope/issues/10) **Rehearse two-cell demo and prepare sanitized submission** | Timed English core; labelled recording; offline restoration; evidence-backed claims; confirm duration/rubric/repository/IP scope; team decides publication/license. | #7 plus organizer clarification; Anas/all |

Suggested child issues / PR units for #5–#7:

| Proposed title | Size estimate | Acceptance and meaningful test |
|---|---:|---|
| Add migrations, demo memberships and scoped sessions | 8–10h | Empty DB migration/re-run behavior; expiry/revocation; contributor cannot access another receipt; no role from client. |
| Add observation, artifact and own receipt transaction | 6–8h | New report/byte hash/unknown date; idempotent retry; different-body key conflict; rollback/validation/escaping. |
| Add owned cases and explicit review assignments | 6–8h | Manual association; unrelated-cell access denied; assigned reviewer sees only dossier; no roster grant endpoint. |
| Freeze revisions and enforce two-cell review | 10–12h | Exact evidence/digest; self/same-cell/duplicate/revoked approval failures; real concurrent transaction test. |
| Add dispute, replacement assessment and redacted handoff | 8–10h | Contest blocks export; reviewed replacement resolves named dispute; stale candidates fail; contributor gets safe correction; no identity in export. |
| Add conservative duplicate presentation and lexical candidates | 4–8h | Distinct context survives matching; no automatic association; method/input/version recorded; benign controls. |
| Compare optional multilingual encoder | 8–12h, cuttable | Same held-out corpus and strong lexical baselines; cost/latency/error record; disable cleanly if no practical benefit. |
| Add deterministic attack replay and offline reset/restore | 8–12h shared | Marked synthetic target only; 100-request replay; role attack; known-good restore on second laptop; no hidden service dependency. |

Child estimates overlap workstream testing/integration; they are not a second budget to add to 152h. Backend total range is already tight; reserve must cover overruns rather than expanding scope.

## Testing strategy and definition of done

Preserve existing health/settings tests. Add policy tests for the state/permission matrix and integration tests against PostgreSQL for FK/uniqueness, atomic finalization, stale versions and dispute races. UI automation should cover one successful path and meaningful denied/correction paths, not mirror every implementation detail. Test model-free mode as a supported product path.

Every significant PR: code review by another member, appropriate tests, existing lint/type checks/build/smoke, no private data, clear real-versus-simulated behavior. Shared invariants belong in API tests, not only UI text. Tests involving evidence/privacy/review need real peer review per CONTRIBUTING.

Product candidate done: full journey, attacks and errors reproducible; raw evaluation record; known limitations; backup restore and offline rehearsal; source/third-party notices; no planned feature presented as built. [10](10-evaluation-plan.md) defines gates.

## Biggest expansion risks and explicit cuts

- **Authentication/appointments:** keep seeded demo accounts and fixed roster; public signup, password reset, MFA and real vetting are post-event.
- **Evidence acquisition:** text and read-only fixtures; remote URL fetch, browser capture, uploads/OCR and scraping cut.
- **Model evaluation:** one optional encoder; no training/reranker/model tournament. If lexical performs equally well, ship lexical.
- **Cross-cell independence:** one database and explicit assignment; federation, organizational verification and complex assignment optimizer cut.
- **Notifications:** own receipt polling; email/push infrastructure cut. Do not claim users were actively notified.
- **Visuals:** case list/evidence/history; graph exploration cut even if easy to draw.
- **Behind by Nov 20:** preserve authorization, provenance, correction and safe feedback; reduce scenario count and frontend variants. Never replace these with mocked UI while saying the mechanism works.
- **Behind by Nov 27:** freeze working synthetic loop; show recorded attacks/results with clear mode if live replay is unstable. No overnight external-data integration.

## Research-package verification

Executed on November 6, 2026 against the unchanged application baseline:

| Check | Observed result |
|---|---|
| `make test` | 9 tests passed; Python 3.13.12 / pytest 9.2.0 in existing environment. |
| `make lint` | Ruff check/format, ESLint, Next.js route type generation, TypeScript and repository safety passed. |
| `make smoke` | PostgreSQL readiness, API liveness/readiness, production web build, rendered page and web-to-API-to-database checks passed. Script used spare ports and its existing cleanup behavior. |
| Research inventory and links | All 15 requested Markdown files present; relative file targets resolve; code fences balanced; no trailing whitespace; final newlines present. |
| Evidence/source review | Both application pages and official challenge page visually inspected; requested repository documents and issue bodies reviewed; source register distinguishes live reads, indexed excerpts and blocked originals. |
| Scope and publication hygiene | Changes confined to this research directory; no application, lockfile, dependency, existing decision, issue or private-original change. Repository safety and attribution-marker scans passed before staging/submission. |
| Diagrams and claims | Five Mermaid source diagrams reviewed for consistency with proposed schema/workflow. No dedicated Mermaid renderer was available; rendered diagram layout is not independently verified. No product/model/human effectiveness result claimed. |

Application behavior and dependencies are outside the change scope. Repository checks establish that the existing foundation still passes its checks; they do not validate the proposed product. Permission/history/flood/user-study gates remain future implementation work.
