# Civiscope — Project and implementation report

**Document date:** 6 November 2026

**Purpose:** explain the project and its recommended implementation in one standalone document.

**Status:** proposed product and implementation design for team review. The repository currently contains a development skeleton. This report does not approve the recommended scope, supersede an architectural decision or authorize product development.

This report consolidates the [November product and architecture audit](../research/2026-11-civiscope-audit/README.md). That audit uses November 5 as its research reference date and records actual access on November 6. Its [source register](../research/2026-11-civiscope-audit/sources.md) contains the original sources, dates, sections and access limitations. References such as O1 or E1 below identify entries in that register.

## 1. What Civiscope is

Civiscope is a proposed citizen-vigilance and collaborative evidence platform. It would help people document observations, help trained reviewers examine the supporting material, and preserve the reasoning and corrections that lead to a human assessment.

The recommended version is organized around **local vigilance cells**. A cell is a small group hosted by an existing association, media-literacy initiative, library partnership or similar organization. A coordinator manages the work; citizens contribute observations; reviewers examine cases; another cell provides an additional check before a dossier is released.

A citizen might encounter a notice, an image or a repeated claim whose date or context is uncertain. Instead of being asked to declare it disinformation, they would record what they saw and supply a trace that another person can inspect. Reviewers would turn that contribution into a narrowly scoped case, document what can and cannot be established, and return a useful explanation to the contributor.

The product's proposed value is a complete, accountable loop:

**Observe → document → connect related material → review → explain → correct → learn.**

Civiscope's central design requirement is that every accepted assessment remains understandable and revisable. More reports do not make a claim true. Similar wording does not prove coordination. A model suggestion does not become evidence because it appears prominently on a screen.

### The project in one paragraph

Civiscope would give small local groups a shared workspace for handling citizen observations responsibly. Contributors submit concise, source-linked observations; coordinators organize them into cases; trained reviewers inspect evidence and record a justified assessment. A second cell reviews the same assessment before it becomes eligible for a controlled handoff. Contributors can see the outcome and supply corrections. The system preserves evidence references, review decisions and revision history, while keeping observations, automated suggestions and human assessments visibly separate.

## 2. Context and objectives

The project was submitted for Challenge 4 of the Adopt AI 2026 Disinformation and Democratic Sovereignty Hackathon, scheduled for December 2–4 at the Grand Palais in Paris. The official challenge emphasizes a sustainable, year-round citizen network, resistance to political infiltration and usefulness across France. The original application also identified threat detection and characterization as a supporting angle. [O1 pp. 15–17, 27; I1]

That context changes what a convincing prototype must demonstrate. A similarity model or propagation graph may help an investigation, but it does not explain who recruits contributors, supervises reviewers, handles conflicts or keeps the network active.

The recommended objectives are therefore:

| Objective | Concrete meaning |
|---|---|
| Make citizen contributions useful | Ask for a small observable trace and relevant context, rather than an accusation or a truth vote. |
| Preserve inspectable evidence | Record the supplied excerpt, source, method and dates; distinguish unknown or claimed metadata. |
| Make review accountable | Record who acted in which role, which evidence they considered and why they reached an assessment. |
| Constrain unilateral influence | Prevent one reviewer or a large number of reports from determining a releasable outcome. |
| Support corrections | Allow an assessment to be disputed, reconsidered and replaced without hiding its history. |
| Return value to contributors | Provide a comprehensible outcome, requests for missing context and later correction information. |
| Support an operating network | Give a coordinator a manageable queue and a repeatable training/review routine. |

Demand for this particular product remains a hypothesis. No organization has committed to operate the proposed network or adopt its outputs. The prototype should make a future workflow comparison possible, not imply that adoption is already secured.

## 3. The problem Civiscope addresses

Citizen observations often arrive as disconnected messages, screenshots, URLs or informal reports. A recipient may need to reconstruct the source, date, context and previous discussion before deciding whether anything warrants investigation. When new information arrives, there may be no reliable way to identify which conclusion changed or who received the earlier version.

The operational difficulty has several parts:

- **Missing context:** an excerpt may omit its year, geographic scope or original source.
- **Repeated work:** different people may examine variants of the same material independently.
- **Unclear responsibility:** collecting a report does not establish who must review it or respond.
- **Mixed evidence types:** a citizen's account, a similarity score and an editor's conclusion can become indistinguishable in a conversation thread.
- **Correction debt:** a revised interpretation may never reach contributors or recipients of an earlier dossier.
- **Manipulation of the reporting process:** coordinated submissions can manufacture apparent urgency or consensus.

Existing operational references support the value of citizen tips and organized review, while showing the importance of staffing and editorial responsibility. Tiplines, volunteer investigation communities and reporting systems already provide useful precedents. Their success cannot be transferred to Civiscope merely by copying an interface. [E3–E6, E13, E20]

A form and spreadsheet may be sufficient for a small organization. Civiscope would need to earn its additional complexity by preventing a recurring failure, reducing lost context or making a necessary review/correction control easier to enforce.

## 4. Users and responsibilities

### 4.1 Local coordinator: the primary user

The coordinator owns the queue and the operating process. They define an answerable question, identify missing information, associate reports with cases, request review and ensure contributors receive an appropriate outcome.

They need visibility into work rather than a feed of alarming content: which case is waiting, which reviewer is assigned, which source is missing, and whether a correction is unresolved.

For the prototype, a coordinator can assign reviewers from a fixed eligible roster. They cannot appoint themselves to unrestricted authority, grant reviewer roles through an ordinary case action or bypass the release gate.

### 4.2 Citizen contributor

The contributor records an observation and its context. Useful contributions include an exact short excerpt, a permalink, an observed date, a fuller version of a notice or a primary source that resolves an ambiguity.

They should be able to say “I do not know.” They are not asked to identify a malicious operator, infer political motives or determine whether foreign interference occurred.

Their receipt should explain whether the observation was received, needs context, has been assessed or is affected by a correction. It should expose only information appropriate to that contributor.

### 4.3 Reviewer

The reviewer examines assigned evidence, records uncertainty and proposes or reviews an assessment. They distinguish relevant context from evidence that actually supports a proposition, and include contrary material when it matters.

A reviewer cannot approve a case based on their own citizen report. An assigned reviewer may collect a source while investigating, provided the collection method is recorded and the other cell independently checks it. This distinction permits normal investigation without allowing self-adjudication of a personal allegation.

### 4.4 Second-cell reviewer

A reviewer from another cell provides a separate check on the exact proposed assessment and evidence set. The software can require distinct accounts and cells. It cannot establish that two organizations are genuinely independent or that the reviewers are not colluding.

### 4.5 Dossier recipient and affected person

A journalist, educator, association or public service might receive a controlled, redacted dossier. The recipient remains responsible for its own investigation and use of the material. No integration, endorsement or acceptance agreement with a public institution is established.

A person affected by an assessment needs a route to contest a specific proposition or provide missing context. The prototype can demonstrate this route with fictional cases; a real operator would need an accessible private complaint and data-rights process.

## 5. Positioning and differentiation

Civiscope enters an existing landscape. Meedan Check supports community intake, content grouping and collaborative verification. Ushahidi provides crowdsourced reporting workflows. Uwazi supports evidence/document collections. Bellingcat and Wikipedia offer governance and participation references. [E1–E10, E21]

The recommended positioning is therefore specific: **an accessible operating kit for local vigilance cells, with controlled cross-cell review and a complete contributor correction loop.**

The potential differentiation is the combination of bounded citizen tasks, explicit case ownership, enforceable review authority, useful feedback and a versioned handoff. That combination is a product hypothesis. The audit does not establish that it is unavailable through configuration of existing tools.

The initial adoption test should compare two similar cases handled through Civiscope and through a host group's existing form, spreadsheet and shared documents. If the existing workflow achieves the same result with less burden, adapting that workflow is a credible outcome.

## 6. The recommended first version

The hackathon MVP would contain one installation, two simulated cells, seeded accounts and a small fictional text corpus. It would demonstrate the entire observation-to-correction loop through the real frontend, API and database.

| Essential capability | Purpose |
|---|---|
| Short observation form | Collect a trace and context without demanding a verdict. |
| Stored excerpt and provenance | Preserve what was submitted and how it entered the system. |
| Contributor receipt | Explain progress and provide a safe assessed outcome. |
| Coordinator queue | Assign responsibility and keep workload manageable. |
| Conservative duplicate presentation | Reduce repeated display while preserving distinct observations. |
| Related-material suggestions | Help reviewers navigate, with explicit method and limitations. |
| Evidence inspection | Make the source material behind an assessment accessible. |
| Frozen assessment versions | Ensure approvals refer to a stable question, rationale and evidence set. |
| Two-cell approval gate | Prevent unilateral release under the stated identity assumptions. |
| Dispute and correction path | Reconsider an assessment and show what changed. |
| Redacted handoff | Produce a useful file without exposing contributor identity. |
| Adversarial replay and offline mode | Demonstrate controls and recover from connectivity failures. |

Public registration, production identity management, task-authoring tools, email notifications and federation belong after the core workflow. Broad scraping, automated truth scores, actor attribution, public accusation feeds, custom model training and autonomous investigation are excluded from this MVP.

## 7. A complete example

The following scenario is fictional. Source pages would use reserved domains and local, clearly labelled fixtures.

A contributor sees a copied notice saying a library will be closed on Monday. The excerpt has no visible year. They submit its URL, wording, observation time and a note explaining the uncertainty. The system records the submission and returns a receipt saying that it is awaiting review.

The coordinator creates a case around a narrow question: **“Which period does this notice describe?”** Related reports are associated explicitly. Repeated copies are grouped in the queue without becoming additional evidence of truth.

Reviewer A inspects the excerpt and related source candidates. A near match from another year is visible, but similarity alone does not establish which notice the contributor saw. The reviewer proposes an assessment of **insufficient evidence**, explains the missing year and records a safe contributor summary.

An attempt to release the assessment with only that review fails. Reviewer B, assigned from the second cell, inspects the same version and records a reasoned review. Once both required approvals exist and all policy checks pass, the case becomes eligible for a controlled handoff.

A replay then submits many copies of the same observation. Some requests may be rate-limited; repeated items collapse in the queue. The accepted assessment does not change because of the count, and an unrelated existing case remains accessible.

The contributor later supplies a fuller notice showing that the material concerns an older exercise. A dispute identifies the earlier assessment. The case becomes contested and accepted export is blocked while it is reconsidered. Reviewers create and check a replacement version explaining the new context.

The contributor can read the correction on their receipt. The recipient's dossier identifies its version, evidence and limitations. The earlier version remains distinguishable as superseded. Current library opening arrangements remain unverified unless separately supported by evidence.

This example demonstrates documentation, constrained review and correction. It does not demonstrate detection of a hostile campaign.

## 8. System architecture

The existing development stack is appropriate for the recommended scope. Its main requirements are ordinary application concerns: validated forms, scoped permissions, transactional state changes, evidence references and reliable history.

```mermaid
flowchart TB
  C[Citizen and reviewer browsers] --> W[Next.js interface and server routes]
  W --> A[FastAPI authentication and scoped API]
  A --> P[Workflow and review policy]
  P --> D[(PostgreSQL)]
  A --> R[Lexical retrieval]
  R --> D
  R -. optional .-> E[Local multilingual encoder]
  A --> F[Read-only fictional source fixtures]
  P --> X[Versioned redacted handoff]
```

### 8.1 Frontend

Next.js and TypeScript would provide forms, role-appropriate pages, evidence views and correction history. The browser would use a same-origin boundary. Server routes would forward authenticated requests to FastAPI; they would not independently reimplement the review rules.

The interface must make state understandable. “Received” must not look like “verified.” A suggested match needs a different label and presentation from an accepted human assessment. Pending, contested and superseded versions should be visible in ordinary language.

### 8.2 Backend

FastAPI would validate requests, authenticate sessions, check role and object access, coordinate database transactions and return typed responses. Domain functions would handle report submission, case association, assessment proposals, reviews, finalization and disputes.

Every protected operation requires server-side authorization. A hidden button, opaque identifier or trusted-looking browser header is insufficient. Cross-cell reviewers receive access to an assigned dossier rather than a global view of all reports.

### 8.3 Persistence

PostgreSQL would store domain records and review history. The existing psycopg dependency is sufficient for parameterized queries and transactions; introducing a large ORM or a different database is not a prerequisite.

Versioned migrations are needed before product data is stored. Their tool or runner should be selected after the evidence/state contract is approved. The current repository has no product schema.

### 8.4 Evidence acquisition

The MVP would accept short pasted excerpts and curated fictional sources. It would not automatically visit a submitted URL. This keeps evidence scope and acquisition behavior simple and avoids making live websites part of the critical path.

A stored excerpt proves what was supplied to the application. Its hash can detect a byte change; it does not prove that the excerpt accurately represents the linked source. Reviewers must see that distinction.

## 9. Data model

The proposed model preserves three distinct categories:

| Category | Meaning | Example |
|---|---|---|
| Observation | Material recorded with its collection context | A supplied excerpt and claimed publication date. |
| Machine suggestion | Output of a specified computational method | A related-case candidate with a cosine similarity score. |
| Human assessment | A reasoned, revisable judgment | The notice's date cannot yet be established. |

These categories should occupy distinct database structures and response objects. No similarity score should populate an assessment field or directly change the review state.

| Entity | Important fields and relationships |
|---|---|
| `cells` | Identifier, name and operational status. |
| `principals` | Internal identity, display alias and disabled state. |
| `memberships` | Principal, cell, role, grant time and revocation time. |
| `sessions` | Token digest, principal, expiry and revocation. |
| `reports` | Owning cell, contributor, observation text, claimed observation time, server receipt time, intake state and idempotency key. |
| `artifacts` | Source URL, exact stored excerpt, digest, collection method/time, claimed publication time, collector and optional report reference. |
| `cases` | Owning cell, current working question, coordinator, workflow state, current accepted revision and concurrency version. |
| `case_reports` | Explicit association of a report with a case, who attached it and why. |
| `review_assignments` | Case, eligible reviewer membership and access-grant/revocation information. |
| `suggestions` | Input digests, readable candidate case, method/version, score type and limitations. |
| `case_revisions` | Frozen question, assessment, rationale, uncertainty, contributor summary, parent version and content digest. |
| `revision_evidence` | Exact artifact set supporting, contradicting or contextualizing a revision. |
| `review_decisions` | Revision, reviewer membership, position, reason and conflict declaration. |
| `disputes` | Contested revision, reason, author and reviewed resolution reference. |
| `audit_events` | Actor, object, action, time and minimal operational metadata. |

Use foreign keys for references, uniqueness constraints for repeated approvals and idempotency, and indexes for scoped queues and history. Cross-row rules such as approval quorum need transactional policy checks; they cannot be expressed as an ordinary row-level CHECK constraint alone.

Feedback must follow the evidence actually reviewed. Attaching a new report to an accepted case does not make the new report resolved. It remains unassessed until its relevant evidence is included in a reviewed assessment.

Sources can initially be described on artifacts. A separate source registry, actor graph or reputation table should be added only when an approved requirement justifies it.

## 10. Review state and consistency

A case and an assessment revision have different lifecycles. A case tracks work; a revision fixes a particular proposed interpretation.

```mermaid
stateDiagram-v2
  [*] --> Open
  Open --> AwaitingReview: Frozen assessment proposed
  AwaitingReview --> Accepted: Required reviews and checks pass
  AwaitingReview --> AwaitingReview: Changes require a new candidate
  Accepted --> Contested: Dispute recorded
  Contested --> Accepted: Reviewed replacement resolves disputes
  Accepted --> Archived: Work concluded
```

The release process would verify that:

1. The caller has appropriate access to the case.
2. The proposed revision has the expected parent and case version.
3. Its question, text and evidence set are frozen.
4. Two distinct eligible reviewers from different cells approved that exact version.
5. Their assignments and memberships remain active and their conflict declarations meet policy.
6. No blocking request for changes or unresolved dispute prevents release.
7. The accepted pointer, workflow state and event record are updated together.

Finalization should lock the necessary rows and run atomically. Stale requests return a conflict response rather than silently replacing a newer assessment. Revoked permissions must be rechecked at finalization, even if an earlier review was valid.

Changing a question or evidence set creates a new candidate. Export uses the frozen question and evidence references, rather than a mutable case title. An open dispute blocks presenting the case as currently accepted for export.

Ordinary application access should preserve history through new records. A real operator may still need privileged deletion or redaction to fulfill legal obligations. “Append-only” must not become a promise to retain personal information forever.

## 11. Preliminary API

The following endpoints describe proposed behavior. Only `/health` and `/ready` exist in the current backend.

| API area | Proposed endpoints | Responsibility |
|---|---|---|
| Session | `POST /sessions`, `DELETE /sessions/current`, `GET /me` | Establish and revoke a seeded/invited session; return server-derived identity and roles. |
| Task | `GET /cells/{id}/task` | Show the seeded contribution task and instructions. |
| Intake | `POST /reports`, `GET /reports` | Store an observation or return a scoped coordinator/reviewer queue. |
| Contributor feedback | `GET /reports/{id}/receipt` | Return the author's safe status, reviewed outcome and correction history. |
| Evidence | `POST /reports/{id}/artifacts`, `GET /artifacts/{id}` | Append context and inspect permitted evidence. |
| Candidate retrieval | `POST /reports/{id}/suggestions` | Record related-material candidates with method and limitations. |
| Cases | `POST /cases`, `GET /cases`, `GET /cases/{id}`, `POST /cases/{id}/reports` | Create, inspect and explicitly associate work. |
| Assignment | `POST /cases/{id}/assignments` | Assign an existing eligible reviewer without granting a new role. |
| Assessment | `POST /cases/{id}/revisions` | Freeze a proposed interpretation and its evidence. |
| Review | `POST /revisions/{id}/reviews` | Record a reasoned approval or request for changes. |
| Release gate | `POST /revisions/{id}/finalize` | Enforce the transactional acceptance policy. |
| Challenge | `POST /cases/{id}/disputes` | Contest a known revision; resolution occurs through reviewed replacement. |
| History and handoff | `GET /cases/{id}/history`, `GET /cases/{id}/export` | Show permitted revision history or produce the current eligible redacted dossier. |

Submission would use an idempotency key so a network retry does not create a second report. Reusing the same key with different content should fail. The backend supplies receipt times and provenance fields that a client must not be allowed to forge.

An illustrative response could separate the types explicitly:

```json
{
  "observation": {
    "excerpt": "The library is closed on Monday.",
    "published_at_claimed": null,
    "method": "citizen_excerpt"
  },
  "suggestion": {
    "kind": "related_material",
    "method": "lexical-v1",
    "limitation": "Similar wording does not establish the same year."
  },
  "assessment": {
    "status": "proposed",
    "outcome": "insufficient_evidence",
    "reason": "The supplied material does not establish the year."
  }
}
```

This is a documentation example, not an existing API response or evidence fixture.

## 12. Minimum interface

### Task and submission

The opening screen explains the specific contribution requested, the evidence/privacy boundary and what will happen after submission. It offers a short observation field, source URL, excerpt and optional claimed dates, with an explicit unknown option.

### Contributor receipt

The receipt shows the contribution's progress and any request for more context. When appropriate, it displays a safe reviewed summary and a correction banner. It does not expose other reports, contributor identities or private review notes.

### Coordinator queue

The queue shows ownership, age, next action and assigned reviewers. Repeated content can occupy one grouped entry with its observations still available. Counts describe workload; they do not communicate credibility. Manual urgency and age should keep quieter cases visible.

### Case and evidence inspection

The case screen places the question and workflow state first. Separate areas show submitted observations, suggested matches and human assessments. A reviewer can open the exact excerpt, source information and date uncertainty, then record supporting or contrary context.

### Review, history and handoff

A shared screen supports assessment drafting, conflict declaration, review and revision inspection. It explains why a case is awaiting another review or blocked by a dispute. A redacted export preview makes the recipient's actual information visible before handoff.

The contribution path should work at phone width and by keyboard. State must not be communicated through color alone. Labels, focus, errors and plain-language explanations matter more than a graph or a large component library.

## 13. Where retrieval and AI would help

The first useful computational task is **finding material a reviewer should inspect**, not deciding whether an allegation is true.

A staged retrieval approach is appropriate:

1. Identify exact repeated submissions and conservatively matching URLs.
2. Compare lexical retrieval methods on the same small corpus.
3. Evaluate one multilingual embedding model for paraphrases or cross-language candidates.
4. Keep the model only if its benefit justifies integration and operating cost.

PostgreSQL full-text search can provide a simple product baseline. A separate BM25 evaluation baseline can help test whether an encoder adds value; PostgreSQL's native ranking must not be called BM25. Candidate encoder options identified in the audit include multilingual E5-small and multilingual MiniLM, with no project-specific performance result yet. [A1, T1–T3]

Every suggestion should record its method, version, input references, score type and limitations. A cosine score is not a probability that a claim is false. Retrieval should search only material the current reviewer is authorized to access.

At demonstration scale, a simple embedding scan is sufficient to test the idea; a dedicated vector database is unnecessary. Encoder failure should fall back to lexical retrieval without breaking intake or review.

Generative summaries are optional future work. A human evidence template is sufficient for this MVP. If a generative component is later introduced, its output would require source references and human checking, and untrusted source text must never grant it authority to write decisions or execute actions.

## 14. Evidence and demonstration data

The recommended core corpus is team-authored and fictional. It should contain several independent event families, ordinary repeated messages, paraphrases, different dates/locations, contradictory wording and cases with no relevant match.

The audit proposes approximately 12 event families, 100 short items and 30 queries as a manageable target. These are preparation targets, not an acquired dataset or measured result. Separate whole event families before tuning; random splitting of paraphrase pairs would leak closely related material across development and test sets.

Each source item needs a manifest entry identifying its fictional status, source identifier, collection method, dates, content digest and expected role in the scenario. Another team member should check the labels and record ambiguous examples.

External datasets may help later, but access and rights must be resolved individually. The audit found useful candidates with restrictions, domain mismatch or unresolved underlying-content rights. The core demonstration should remain independent of platform APIs, publisher access and paid services. [D1–D9, T4]

## 15. Trust, governance and abuse resistance

The software and the organization must constrain influence together.

| Risk | Proposed MVP response | Remaining limitation |
|---|---|---|
| Duplicate flood | Submission limits, conservative grouping and no count-to-assessment path. | Varied or slow submissions can evade grouping; global limits can delay legitimate reports. |
| Malicious reviewer | Two-cell review, fixed evidence versions, scoped permissions and recorded reasons. | Two compromised reviewers can still collaborate. |
| Self-promotion | Fixed seeded roster; no authority earned through report volume. | Real appointment/vetting is an organizational requirement. |
| Fabricated evidence | Preserve method, supplied metadata, source references and discrepancies. | A hash preserves a forgery as faithfully as authentic material. |
| Identity exposure | Own-only receipts, assigned-case access and contributor-free export fields. | Local context may still identify someone in a real deployment. |
| Obsolete or weaponized dossier | Version, generation time, uncertainty and correction reference. | Copies cannot be recalled or protected against selective quotation. |
| Content injection | Escape displayed text; no remote fetch or generative tool authority in core. | Future acquisition/model features expand the attack surface. |

A real network also needs transparent appointments, relevant conflict disclosure, limited reviewer terms, oversight, appeal and a way to leave or export work. Organization names and reputation scores do not prove integrity. Political disagreement must not be treated as evidence of infiltration.

The prototype can demonstrate blocked unilateral actions and controlled report influence. It cannot prove resistance to every insider, covert affiliation or captured steward.

## 16. Privacy and deployment boundaries

The fictional corpus avoids exposing real subjects during the demonstration. Real accounts, logs or study records can still involve personal data, so synthetic evidence is not a blanket exemption from governance responsibilities.

Before a real pilot, an operator would need to define responsibility, purpose, lawful processing, data minimization, rights handling, retention and security. Reports revealing political opinions need particular analysis. Public accessibility does not automatically authorize collection, profiling or redistribution. The detailed legal issue map remains in the [security and privacy audit](../research/2026-11-civiscope-audit/09-security-governance-privacy.md). [L1–L8]

For the MVP, use seeded aliases and a fixed role roster in local demonstration mode. If a persona selector is used for presentation, label it explicitly and keep it loopback-only. It demonstrates authorization after identity selection, not identity vetting. Remote hosting would require private invitations, secure sessions, TLS and removal of local demo shortcuts.

Store session digests rather than raw session tokens. Avoid secrets, full report contents and unnecessary identifying metadata in logs. Use object-level access checks and origin/CSRF protection for mutations. A real deployment needs a deletion and backup-expiry process compatible with its evidence-history requirements.

## 17. Durability and network operation

A year-round network needs activity, ownership and a realistic capacity limit. The recommended operating hypothesis is an existing host organization with a coordinator, backup coverage and reviewers who have agreed to recurring hours.

A possible monthly cycle includes a short practice task, a joint review session, an outcome/correction digest and optional observation windows. Participants can pause or leave. Recognition should reward careful context and useful corrections without automatically increasing authority.

The host would track meaningful return, useful evidence per review-hour, unresolved cases and reasons for inactivity. Logins and report counts alone would not establish healthy participation. Recruitment and reviewer renewal should account for who can be supported safely, not growth for its own sake.

The main cost is likely to be human attention. The prototype can make that cost visible, but it cannot secure a host, independent reviewers, funding or maintenance commitments. Those remain conditions for a later pilot.

## 18. Development and demonstration environment

Preserve the current local workflow: PostgreSQL in Docker Compose, API and web application running on the host. This avoids a deployment migration during the core implementation period.

Before the event, cache dependencies, the database image and any optional model. Build the web application for rehearsal and keep fictional source pages available locally. No paid service or dedicated GPU is assumed.

The recovery plan should include:

- A versioned synthetic seed and a clearly identified demo database.
- A database dump, fixture manifest and application commit reference.
- A restore tested on a second prepared laptop.
- A model-disabled lexical mode.
- A local recording and exported dossier from an actual tested run.

Database volume persistence is not a backup. Reset commands must target only a recognized synthetic demonstration database. Playback must be described as playback if a live run fails.

## 19. Current implementation status

The existing repository supplies the foundation for development. It does not yet implement the proposed product workflow.

| Area | Present in inspected repository | Work still required |
|---|---|---|
| Backend | FastAPI application factory, validated settings, health/readiness checks. | Domain endpoints, sessions, object permissions and review rules. |
| Frontend | Next.js/TypeScript application and server-rendered stack-status page. | Submission, receipt, queue, evidence, review and history interfaces. |
| Database | PostgreSQL connection and Compose volume. | Product schema, migrations, seeds and transactional state handling. |
| Tooling | uv, pnpm, Makefile, lint/type/build/test and smoke workflow. | Product-specific checks and reproducible evaluation commands. |
| Evidence and governance | Documented principles and research proposals. | Enforcement in API/data model and real operating validation. |
| Retrieval | Candidate methods documented. | Corpus, baselines, optional model experiment and measured results. |
| Evaluation | Existing foundation checks and proposed evaluation methodology. | Workflow, attack, retrieval and human walkthrough results. |

The prior audit verification recorded nine passing backend tests, lint/type checks and a successful end-to-end smoke test including a production web build. Those results concern the foundation; they do not validate features proposed in this report.

## 20. Implementation sequence and ownership

The critical path is **scope agreement → evidence/state contract → persistence and permissions → complete workflow → adversarial evaluation → freeze**.

| Phase | Deliverable and acceptance condition |
|---|---|
| 1. Agree the contract | Choose primary user, fictional question, review authority, data boundary and essential/excluded features. |
| 2. Establish domain persistence | Migrate an empty database; seed cells/roles; enforce scope and session expiry. |
| 3. Complete first contribution path | Submit an observation, persist its excerpt and retrieve only the author's receipt. |
| 4. Add owned cases and review | Associate evidence explicitly; freeze a version; require eligible cross-cell approval; reject stale/unauthorized operations. |
| 5. Complete correction and handoff | Contest an assessment, block accepted export, approve a replacement and update safe feedback. |
| 6. Add measured assistance | Conservative duplicate presentation and lexical retrieval; optional encoder only after comparison. |
| 7. Evaluate and package | Replay attacks, test history/concurrency, run walkthroughs and demonstrate offline restoration. |

The audit proposes a **152-hour total preparation envelope**, including 24 hours of contingency, assuming roughly 8–12 focused hours per student per week over the preparation window. This is an estimate requiring actual availability confirmation.

Suggested workstream leads are Abdel Kader for backend/database/deployment, Salah Eddine for interface/retrieval, Ilias for scenarios/evaluation, and Anas for integration and experimental discipline. Responsibilities and workload should be confirmed together; overlapping frontend and retrieval work must not silently double-count one person's capacity.

| Milestone | Proposed completion evidence |
|---|---|
| November 13: scope agreed | Approved persona, workflow, review/data rules and corpus approach. |
| November 16: first integration | Authenticated submission, stored excerpt and own receipt. |
| November 20: complete working loop | Review, second-cell gate, dispute, correction, feedback and handoff through the real stack. |
| November 27: evaluated candidate | Recorded technical/adversarial results, workflow observations and offline recovery. |
| December 1: freeze | Sanitized deliverables, rehearsed English presentation and tested fallback. |

When behind schedule, cut optional encoder integration, hosting, visual polish and additional scenarios first. Preserve the evidence, permission, review and correction mechanisms that justify the product.

## 21. Testing and evaluation

Evaluation must distinguish four claims:

| Level | What can be tested |
|---|---|
| Mechanism | Whether specified permissions, approval gates and history transitions work. |
| Component quality | Whether retrieval returns useful candidates on the defined corpus. |
| Workflow utility | Whether a small sample understands and completes the tasks. |
| Long-term effectiveness | Whether a real network remains active and useful over time; outside the hackathon validation window. |

Important technical checks include idempotent submission, evidence-reference completeness, forbidden cross-scope reads, duplicate/same-cell/revoked approvals, stale-version rejection, concurrent finalization, dispute handling, export redaction and model-disabled operation.

The flood scenario should record accepted/rejected requests, grouped queue entries, unrelated-case accessibility and whether accepted evidence or outcomes changed. A slow or varied attack should also be tried so the demonstration exposes the limits of exact grouping and rate limits.

Retrieval evaluation should use the same readable corpus for each method, keep event families out of tuning, and report raw denominators and failure examples. Recall@5 and ranking measures describe retrieval, not truth or campaign discovery. Small synthetic results have substantial uncertainty.

An exploratory walkthrough could compare Civiscope with a form/spreadsheet workflow using matched fictional cases. Measure completion, assistance needed, evidence location, interpretation of suggestions, correction handling and recipient understanding. If only teammates are available, describe the exercise as internal simulation. No participant or effectiveness result should be invented.

Each evaluated run needs the application commit, input manifest, split, method/configuration, hardware, ordered request trace, raw results and limitations. The detailed [evaluation plan](../research/2026-11-civiscope-audit/10-evaluation-plan.md) defines proposed gates; those gates are not achieved results.

## 22. Expected deliverables and demonstration

The recommended prototype deliverable is a running observation-to-correction workflow with a reproducible fictional case, explicit review controls, a redacted dossier and recorded test results. The demonstration should let someone inspect both the successful path and a denied malicious action.

A 5–7-minute internal workstation rehearsal can show the contribution, evidence inspection, blocked unilateral release, second-cell review, duplicate flood, correction and contributor outcome. The exact official presentation timing must be checked against current organizer instructions.

The pitch should explain the operational problem, existing alternatives, what the prototype actually demonstrates, the proposed host/capacity model and the limitations. It should distinguish a tested mechanism from a year-round network that has not yet been operated.

The existing research package contains mentor questions and outreach drafts, but no contact or partnership is established. Institutional handoff remains manual and hypothetical until a recipient confirms the task and format.

## 23. Decisions needed before development

1. **Product and owner:** approve the local-cell direction and identify whose recurring coordination problem it is intended to solve.
2. **Scope:** approve one fictional evidence question and the complete report-to-correction acceptance contract.
3. **Authority:** agree reviewer eligibility, conflicts, cell-independence assumptions, release and dispute rules before schema work.
4. **Data and methods:** approve a synthetic-only core and lexical baseline, with a measured optional encoder.
5. **Capacity and submission:** confirm hours/ownership and clarify current judging, repository-submission and rights requirements.

The next engineering artifact should be an approved evidence/review contract followed by a small working contribution path. The next validation artifact should be a realistic comparison with an existing coordinator's workflow. Both are necessary to decide whether Civiscope merits continued development beyond the event.

## Further reading and source trace

| Topic | Detailed document |
|---|---|
| Evidence-supported problem and personas | [Problem and users](../research/2026-11-civiscope-audit/02-problem-and-users.md) |
| Existing products and adoption alternatives | [Landscape and prior art](../research/2026-11-civiscope-audit/03-landscape-and-prior-art.md) |
| Official requirements and documented conflicts | [Challenge 4 fit](../research/2026-11-civiscope-audit/04-challenge-4-fit.md) |
| Exact MVP journey and exclusions | [Recommended MVP](../research/2026-11-civiscope-audit/06-recommended-mvp.md) |
| Schema, APIs and trust boundaries | [Technical architecture](../research/2026-11-civiscope-audit/07-technical-architecture.md) |
| Models, costs, data access and experiment limits | [AI and data feasibility](../research/2026-11-civiscope-audit/08-ai-and-data-feasibility.md) |
| Threats, governance and legal applicability | [Security, governance and privacy](../research/2026-11-civiscope-audit/09-security-governance-privacy.md) |
| Tests and uncertainty | [Evaluation plan](../research/2026-11-civiscope-audit/10-evaluation-plan.md) |
| Dependencies and proposed issue changes | [Implementation roadmap](../research/2026-11-civiscope-audit/11-implementation-roadmap.md) |
| Mentor conversations and demo scripts | [Mentorship and demo](../research/2026-11-civiscope-audit/12-mentorship-and-demo.md) |
| Original source titles, URLs, dates, sections and caveats | [Research source register](../research/2026-11-civiscope-audit/sources.md) |
