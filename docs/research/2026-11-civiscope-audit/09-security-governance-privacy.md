# Security, governance, privacy and institutional feasibility

> **Edition note, 6 November:** the first-pass local-cell product recommendation is superseded by the [second-pass automation audit](14-second-pass-automation-audit.md) and [reconstructed report](../../project/civiscope-project-and-implementation-report.md). This chapter is retained as first-pass research; its scope choices are not current team decisions.

The MVP is a synthetic, access-restricted demonstration. This reduces exposure; it does not establish that the same design is safe or lawful for a real citizen network. Governance controls below are proposed, not implemented or validated.

## Assets, authority and adversaries

Protect contributor identity/context; evidence bytes and provenance; case/version integrity; independent review capacity; recipient understanding; credentials; and the network's ability to correct its own mistakes. Trust boundaries are drawn in [07](07-technical-architecture.md).

A contributor may submit data but cannot grant roles, determine case outcomes or see peers' reports. A coordinator can own the queue and request review, but cannot appoint reviewers or override the release gate. Reviewers can assess assigned evidence, not publish accusations unilaterally. Seeded roles represent prior organizational appointment. The host/database administrator remains a root trust assumption.

## Threat model

Each row identifies capability, likely consequence and residual risk; proposed test indicators are not automated accusations against users.

| Threat / objective and capability | Surface / consequence | Indicators worth reviewing | Technical and organizational mitigation | Residual failure / demo feasibility |
|---|---|---|---|---|
| Spam to exhaust attention; one account | Submission/form, large text; reviewer overload | Repeated payloads, rejected quota requests, queue growth | Size/rate limits, idempotency, grouped queue, clear scope and a human queue owner | Rate limits also reject legitimate bursts. Demonstrate repeated submission and bounded display. |
| Coordinated mass reporting to discredit a source; many accounts | Intake/priority/counts; manufactured apparent consensus | Repeated artifacts, burst patterns, high volume without new context | No vote/volume-to-outcome path; age/owned queue; no automated case creation from counts; review evidence independently | Diverse variants evade exact grouping; slow brigades evade burst limits. Show same accepted outcome before/after flood, not “brigade detected.” |
| Sybil identities to gain power; account creation or stolen invites | Membership/promotion; false independence | Shared invite provenance, suspicious approval concentration | No public registration or contribution-based promotion; scoped invitations; manual appointment with reason and renewal | No identity proof in demo; privacy-friendly aliases cannot prove one-person-one-account. Organizational control is essential. |
| Bad-faith political contributor; legitimate access | Selective reports/context; agenda distortion | Repeated omissions, sources that contradict a report, one-sided sampling | Narrow questions; contrary/context evidence; transparent scope; dissent; no ideology inference | Selection bias persists even with accurate reports. Show benign-control case retained as benign/inconclusive. |
| Fabricated evidence; forged excerpt/date/image | Artifact submission; unjustified assessments | Date conflicts, broken/mismatched source references, missing original | Store method and raw claim separately; hash submitted bytes; require corroboration/source inspection; allow unknown | Hashes preserve forgeries too. Offline fixture cannot prove real source authenticity. Demonstrate conflicting dates and rejection of unsupported inference. |
| Malicious reviewer to force an assessment; approved role | Draft/review/finalize; wrongful release | Unilateral release attempts, irrelevant evidence, omitted contrary evidence | Two eligible cell reviews of same frozen version; explicit COI; immutable reasons; no override | A second inattentive reviewer may approve. API gate can prevent unilateral action, not evaluate the truth of free text. High demo feasibility. |
| Colluding reviewers / gradual organizational capture; hidden affiliations and patience | Recruitment, grants, assignments, rules; controlled quorum | Same people always cross-review, exclusion of dissent, concentrated appointments/funding | Separate appointment stewardship, rotation, renewal, outside appeal, independent spot-audits, export/exit; no automatic role earning | Cell diversity is not social independence; both reviewers/stewards can collude. Only limited synthetic policy failures can be demonstrated. |
| Compromised partner account; stolen session | Assigned case/export access; leak or malicious review | Unexpected sessions, role-use anomalies, mass export attempts | Short sessions, revocation, least privilege; eventual MFA, secure invitations and incident process | Insider access can still photograph/copy content. Demo role revocation blocks new actions; past decisions require reassessment. |
| Contributor identification/intimidation; malicious peer or external recipient | URLs, place/time, exports; re-identification and harassment | Unnecessary personal details, attempts to enumerate receipts/cases | Own-only receipt, restricted assignments, no contact fields/identity in export; minimize location; threat-aware training | Context may identify a person; pseudonymization is not anonymity. Test object-level access and redacted export, not a guarantee of protection. |
| Weaponizing a dossier; recipient or public re-publisher | Export/screenshot; caveats stripped, obsolete version quoted | Out-of-context quotations, old revision reuse | Scope and uncertainty beside assessment; no actor verdict; revision/time/correction reference on each export; manual distribution | Copies cannot be recalled; no technical fix prevents selective quotation. Demonstrate correction reference and superseded status. |
| Prompt injection / poisoned text; contributor controls artifact | Optional generative pipeline; fabricated summary or tool access | Instructions embedded in source; unsupported generated statements | No generative model in core; content is escaped data; optional future model has no tool/write authority, strict schema, evidence IDs and human check | Grounding does not solve injection; embeddings can still be poisoned. Demonstrate inert text only, not universal model robustness. [A3](sources.md) |
| Software attacks; crafted URL/HTML/object IDs or concurrent requests | SSRF, XSS, authorization bypass, race conditions; data leak or false release | Invalid URLs, cross-scope reads, stale version conflicts | No URL dereference; text escaping; API object checks; CSRF/session checks; transaction locks and constraints; bounded inputs | Future scraping/uploads greatly expand surface. Test forbidden reads, HTML payload and simultaneous finalization. |
| Host administrator / root steward compromise | Database, backups, membership seed; silent alteration or capture | Event/state mismatch, unexpected grants; independent snapshots may help | Separate migration/runtime credentials, restricted backups, review of governance changes, external custody later | Administrator can rewrite the prototype database. Append-only runtime access is not tamper-proof storage. State this limitation explicitly. |

No single detector should label a participant politically infiltrated. Similarity, bursts and affiliation concerns are reasons for procedural review, with notice and appeal, not proof of motive.

## Governance as an operating organization

**Before a pilot:** choose an accountable host organization and controller; define its remit and excluded tasks; state recruitment criteria, funding, appointment authority, review expiry and complaint routes. A legitimate-looking organization can capture a network through appointments and resource dependence, even while obeying software rules.

Reviewer pathway proposal: basic source/provenance exercise, security/privacy orientation, observed practice cases, a conflict disclosure relevant to assigned work, probationary reviewed tasks, then a scoped term granted by multiple stewards. Renew based on careful work, corrections and availability, never sheer volume. Separate conduct discipline from disagreement on an assessment. An unpopular viewpoint is not evidence of misconduct. [E7–E10](sources.md)

Two approvers should not always be the same pair. A pilot may rotate or randomly choose an eligible external reviewer after conflict checks, with a manual exception recorded when capacity is low. Randomness cannot cure a captured reviewer pool. Sensitive proposed allegations require stronger editorial/legal review, or remain outside scope; the MVP excludes them.

Appeals identify the exact revision and disputed proposition. A different eligible reviewer handles the reassessment when possible; keep disagreement visible and tell contributors what changed. A steward can restrict access during a credible incident but should not erase inconvenient reasoning. Independent appeal, role-management UI and actual vetting are deployment work, not completed prototype claims.

## Two reproducible adversarial demonstrations

### 1. Malicious mass reporting

Prepare two ordinary cases with recorded queue order and one accepted narrow assessment. Replay 100 labelled duplicate submissions through distinct idempotency keys, first one account, then a bounded seeded multi-account fixture. Record accepted/rejected requests, grouped queue entries, latency and availability of the unrelated case.

Expected: limits reject excess; duplicate presentation collapses repeated workload; no new approval, evidence-strength field or change to accepted assessment appears. A malicious flood does **not** merely make the target “more suspicious.” Then replay different wording and a slow arrival schedule: disclose that grouping/rate limiting may miss them. A global throttle can also delay new legitimate reports; show Retry-After and preserve existing review access.

Pass conditions are in [10](10-evaluation-plan.md); no claim of identifying real brigades. The metric is constrained influence and continued workflow, not classifier accuracy.

### 2. Reviewer manipulation and attempted capture

Reviewer A proposes unsupported language and tries to finalize alone: 409 quorum failure. Reusing the same principal, a different membership in the same cell, or a same-cell accomplice must not satisfy cross-cell approval. Editing evidence after approval is disallowed; new evidence requires a new candidate. Reviewer B requests changes; candidate cannot release. Revoke a role and replay approval/finalization; it fails.

A separate simulated pair of compromised cross-cell reviewers can still jointly approve a misleading assessment if procedural fields are filled. **Demonstrate or explain this remaining attack**, rather than claiming two-party review prevents all capture. It motivates independent appointments, audits and appeals. A steward's seeded status is a demo assumption, not an anti-infiltration experiment.

## Privacy and legal applicability

This is an engineering/legal issue map based on primary sources, not a declaration of compliance. A real operator must resolve the fact-dependent questions. “Synthetic-only” refers to case contents; real accounts, network identifiers, logs or study participation can still be personal data.

| Concern | Applicability to proposed scope | Architectural consequence / unresolved question |
|---|---|---|
| GDPR ordinary personal data | **Definitely applicable if real accounts, participant records or identifying logs are processed.** Pure fictional case text is not real personal data; organized project activity is not automatically a household exemption. | Specify controller, purpose, Art. 6 basis, notices, access and retention before real use. Do not infer consent to source-subject processing from a contributor's agreement. [L1–L2](sources.md) |
| Political opinions and other Art. 9 data | **Potentially applicable** when reports directly reveal or infer such information. Public posts are not blanket permission. | Need an Art. 6 basis **and** an applicable Art. 9 condition. Do not propose legitimate interest alone as sufficient or collect party affiliations to vet neutrality. Keep real political profiling out of MVP. [L1, L3](sources.md) |
| Reuse of social observations / copyright / platform terms | **Potentially applicable** to stored posts, screenshots and metadata; publication adds exposure. | Manual excerpts still require purpose, rights and context review. Preserve source/collection distinctions; source availability, license and privacy are separate checks. Do not rely on a universal “OSINT exception.” [L3, D1–D9](sources.md) |
| Access, rectification, erasure, restriction and objection | **Applicable when real personal data is processed**, with exceptions depending on context. | Append-only history cannot mean indefinite public retention. Separate purgeable content/identity from minimal event metadata; update copies under operator control. Treat case correction and legal-data requests as related but distinct processes. [L2](sources.md) |
| Data security and retention | **Applicable to real personal data; important precaution now.** | Restrict identity, encrypt device/backups, redact logs, set expiry and perform restore/deletion drills. DPIA screening before large-scale sensitive monitoring or other likely high risk. No automatic requirement that every prototype completes a DPIA. [L2–L3](sources.md) |
| DSA | **Potentially applicable by deployed service type/operator.** A local restricted synthetic research demo is not automatically an online platform; a public hosting service requires classification. | Analyze Arts. 3 and 16–17 if hosting; 20–21 duties depend on platform class and Art. 19 exemptions. VLOP systemic-risk duties cannot simply be assigned to this project. Restricted cases do not grant immunity from all other law. [L4](sources.md) |
| AI Act scope | **Potentially applicable** as intended purpose/deployment changes; R&D provisions require fact-specific analysis. | Arts. 2(6)/(8) distinguish scientific-only systems and pre-market research/testing from real-world use. “Student prototype” is not a blanket exception. A private retrieval aid is not automatically high-risk because its topic is democracy. [L6](sources.md) |
| AI Act democratic-process / public output | **Deployment-dependent.** Intended influence on election outcome/voting can raise Annex III issues; generic documentary retrieval alone does not establish that purpose. | Exclude electoral targeting, political profiling and generated public persuasion. Ask CNIL mentors to confirm intended-purpose analysis and any transparency/AI-literacy duties. Current Commission timeline differs from original 2024 dates. [L6–L7](sources.md) |
| Defamation and reputational harm | **Material precaution now; potentially applicable to actual publication or identifiable allegations.** Internal distribution can also have consequences. | No real-person accusations in fixtures; no actor labels; limited, sourced assessments; redress and legal review before sensitive release. Pseudonymization may not prevent identification. [L8](sources.md) |
| Institutional monitoring powers | **Not inherited by Civiscope.** | VIGINUM's specific framework does not authorize private political monitoring. Public-interest purpose does not alone supply a legal mandate or Art. 9 exception. [L5](sources.md) |

### Time-sensitive AI Act finding

The Commission's current policy page says the July 2026 amendment is in force and gives **2 December 2027** for Annex III high-risk rules and **2 August 2028** for product-related rules. Its older FAQ retains original dates/proposal framing. The Service Desk identifies its text as based on the July 27 consolidation; direct EUR-Lex consolidated/OJ downloads were blocked. Use current official guidance provisionally and confirm with counsel; do not copy an old “all high-risk rules apply August 2026” statement. This does not settle classification of Civiscope. [L6–L7](sources.md)

### Proposed data schedule, not legal minima

For the synthetic demo, reset fixtures freely and retain only technical test results; no real contacts needed. For a later limited pilot, propose deletion of rejected raw reports within 30 days, reassessment of case content at 90 days, short security-log retention such as 7–30 days, and immediate account/session revocation on exit. These are starting assumptions for controller review, not statutory retention periods. Necessary retained material needs a purpose and review date; backups need expiry and a procedure preventing erased content from silently returning after restore.

Pseudonymous contributor aliases remain linkable to context. No public contributor graph, exact home location, device fingerprinting or civil-identity collection by default. Role vetting may occur through an established host rather than a new identity database. A real public appeal route must avoid forcing an affected person to disclose sensitive details in public; demo complaints are recorded by the coordinator without external communications.

## Competition rights and submission boundary

O5 distinguishes final deliverables, confidentiality and IP; it requires a technical repository in a shared Drive and says results/presentations become public. It preserves team ownership while giving the State a use right; a later sponsor-IP disclaimer creates ambiguity. The general non-infringement language also requires third-party rights and credits. [O5](sources.md)

**Recommendation:** prepare a sanitized source snapshot at a recorded commit, dependency/license notices, synthetic fixture manifest, build/run instructions, evaluation records and slides. Keep private PDFs, mentor contacts, CVs, credentials, real report contents and unrelated administrative history outside it. Do not add an open-source license or change GitHub visibility without a team decision. Ask whether a snapshot/archive satisfies “technical repository,” whether history/issues are required, who receives it, and the scope of State use. Neither this audit nor submission automatically open-sources all GitHub content.

No external handoff is authorized in this assignment. A future case can be manually prepared for a journalist/educator or jurisdiction-appropriate service; an advertised reporting contact is not an acceptance agreement. The demo recipient remains fictional.

## Questions for CNIL / institutional mentors

Resolve the controller and lawful purposes; when contextual/political data engages Art. 9; a workable notice/redress path; retention versus revision history; whether intended electoral deployment changes AI Act classification; service classification under DSA; and what can be safely exported. Resolve these before any real pilot, rather than treating a synthetic demonstration as compliance validation.
