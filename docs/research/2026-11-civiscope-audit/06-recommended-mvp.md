# Recommended MVP: a case handled by two local cells

> **Edition note, 6 November:** the first-pass local-cell product recommendation is superseded by the [second-pass automation audit](14-second-pass-automation-audit.md) and [reconstructed report](../../project/civiscope-project-and-implementation-report.md). This chapter is retained as first-pass research; its scope choices are not current team decisions.

**Product promise:** help a small existing group turn an observation into a checkable, revisable answer, without letting report volume or one reviewer determine the outcome. This is a proposed prototype, not a launched public service.

## Scope and personas

One installation, two **simulated** cells, seeded contributor/coordinator/reviewer accounts, a small fictional corpus, text excerpts and links, one assigned cross-cell review. No live public submissions or institutional connection. The coordinator is the primary user; contributor, reviewer and dossier recipient are secondary participants. [02](02-problem-and-users.md) explains the evidence and unvalidated demand.

The contributor submits an observation, not a verdict. A reviewer can document source context, identify insufficient evidence, or mark the question outside scope. The system has no “hostile actor,” “foreign operation” or global source-trust score. A dossier is an explanation of what the evidence supports within a narrow question.

## Complete demonstration journey

All names, notices, dates and sites in this scenario are fictional. Use reserved domains such as `cell-a.example` and clearly labelled local fixture pages. Do not imitate an actual municipality or reuse a person's social account.

| Step | Person and action | System response / evidence | Acceptance criterion |
|---|---|---|---|
| 1. Assigned task | Cell A contributor opens “Help document the date and context of this service notice.” Reads three short instructions. | Plain scope: record what was seen; do not accuse; avoid personal messages. Static task card explains expected contribution. | Contributor can explain the task without being asked to classify truth. Task assignment is a seeded demonstration, not a task-management product. |
| 2. Observation | Enters notice URL, a short excerpt, observed time and why the date is uncertain. Publication time may be unknown. | Validated plain text; server records receipt time separately; read-only evidence snapshot; authenticated receipt. No remote page is fetched. | Report survives restart; unknown dates stay unknown; no raw HTML executes; no other contributor's report is exposed. |
| 3. Feedback | Contributor opens their receipt. | “Received; awaiting review,” what happens next and how to add context. Acknowledgement does not say the claim is false. | Receipt requires authorized session; no sequential-ID access to others. |
| 4. Triage | Coordinator sees a small queue and associates report with a case: “Which period does this notice describe?” | Same-URL/body matches collapse presentation, while independent observations remain inspectable. A fair queue keeps unrelated work visible. | Duplicate count is separate from evidence and assessment. New context can be inspected even if text matches. |
| 5. Retrieval | Reviewer asks for related material. | Top few candidate excerpts with method/version, score type and clear “suggested relation” label. Includes a near match from another year and a correction. | No automatic case merge; rejection/acceptance requires a reviewer action. Lexical fallback works with model disabled. |
| 6. First review | Reviewer A inspects fixture source, excerpt, method and date ambiguity; proposes **insufficient evidence** about the current notice. Writes rationale, limits and safe contributor summary. | Frozen candidate revision references exact artifacts; first review is recorded. | Proposed version is not releasable with one approval; contributor cannot act as a reviewer on their own evidence. |
| 7. Cross-cell check | Assigned reviewer B inspects the same revision and gives an independent reasoned approval or requests changes. | Two distinct eligible reviewers from distinct cells are required for release. Their affiliations are simulated, not proven independent. | Same account twice, same cell twice, stale revision and revoked role cannot satisfy the check. |
| 8. Abuse | An operator replays a labelled fixture containing 100 duplicate reports and then attempts unilateral release under one reviewer account. | Intake quota/deduplication bounds queue expansion; no change to accepted evidence or outcome. Release attempt returns a visible authorization/policy error. | Ordinary queued case remains reachable; no approval is manufactured; attack run is logged without identifying real people. |
| 9. Result | Coordinator releases the accepted, limited assessment to the fictional recipient and contributor. | Versioned plain HTML/JSON dossier: question, evidence references, caveats, review roles and correction reference. Contributor sees only a safe summary of their outcome. | No identities/contact details of contributors in export; no unreviewed candidate or open contested case can be exported as accepted. |
| 10. Correction | Contributor supplies the fuller notice showing an older exercise date. Coordinator records a dispute against revision 1. Reviewers reassess. | New artifact and candidate revision; case is contested while unresolved; new outcome **context documented** explains the old notice. New revision supersedes the first and updates contributor feedback. | Revision 1 remains distinguishable and marked superseded; original submitted date remains an unverified claim, not silently overwritten. Open dispute freezes accepted export until resolution. |

The final useful result is a documented source-context correction, not discovery of a foreign campaign. A recipient can verify exactly which notice was inspected and why the current service status remains outside the evidence. The first inconclusive decision and subsequent correction demonstrate that “uncertain” is a valid outcome.

## Capability boundary

| Essential for MVP | Valuable only after core is green | Post-hackathon | Explicitly excluded from this MVP |
|---|---|---|---|
| Seeded roles, scoped access, basic session handling | One measured multilingual encoder | Real partner onboarding and role appointments | Unrestricted public launch or anonymous accusation board |
| Observation form + immutable submitted-text snapshot | Improved lexical/character matching | Production identity provider/MFA | Automated truth/foreign-interference/actor attribution |
| Receipt, safe outcome and correction visible to contributor | Downloadable polished dossier/PDF styling | Notifications, accessible assisted intake | Cross-platform scraping, private-message ingestion |
| Owned queue, simple duplicate presentation, manual association | Short guided training checklist in UI | Task authoring and longitudinal retention analytics | Custom training, multi-agent investigation, deepfake detection |
| Evidence inspection and date/method labels | Additional source-context scenarios | Rich artifact capture after rights/security review | Propagation graph as headline feature; real-time infrastructure |
| Frozen revisions, two-cell approval, dissent and dispute | Coordinator capacity summary | Federated partner exchange | Public reputation/leaderboards or ideology classification |
| Text/JSON handoff with revision and limits | Optional hosted synthetic demo | Real institutional escalation agreement | Automatic publication or automatic institutional submission |
| Flood/reviewer manipulation replay and tests | More language coverage | Independent governance and external appeals | Paid API or GPU dependency |

A visible task card and explanation of monthly practice are essential to the narrative. A complete task scheduler, training platform, reviewer application portal and national federation are not essential and would exceed the time budget.

## MVP acceptance as a whole

1. Two seeded cells complete the entire journey through the real API/database; no browser-only fake decision state.
2. Every accepted assessment refers to frozen source artifacts, two eligible reviews and a revision; every displayed machine suggestion has a distinct type and method.
3. Unauthorized release, cross-cell browsing, self-promotion, one-person approval and stale-version approval fail server-side.
4. Flooding adds neither proof nor a verdict; unrelated cases remain accessible under the defined test load.
5. Dispute and correction update safe contributor feedback and prevent a disputed snapshot from being passed off as current accepted work.
6. Export is understandable to a nontechnical recipient and excludes contributor identity; old exports contain a warning to check current status because copies cannot be recalled.
7. Reset and run offline on the target laptop; retrieve fixture sources locally; no model/API/Internet requirement for the core flow.
8. Describe precisely what has been built and measured. No claim of validated retention, political independence, representative coverage or institutional adoption.

## Why this is a meaningful minimum

A form alone collects material. A case view alone organizes material. This loop makes ownership, evidence scope, review authority, correction and contributor benefit visible together. The additional controls have a cost: more time per case and dependence on a second reviewer. Compare that cost against a spreadsheet workflow before making adoption claims. If it cannot be justified, narrow the product to a training/demo kit or adapt existing software rather than add features.
