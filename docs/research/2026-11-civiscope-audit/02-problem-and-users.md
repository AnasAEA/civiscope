# Problem and users

> **Edition note, 6 November:** the first-pass local-cell product recommendation is superseded by the [second-pass automation audit](14-second-pass-automation-audit.md) and [reconstructed report](../../project/civiscope-project-and-implementation-report.md). This chapter is retained as first-pass research; its scope choices are not current team decisions.

## What the evidence supports

**Observation.** Citizen tips can reveal material worth examining. The 2019 Indian election tipline study found overlap with content in public messaging groups and other platforms. That is evidence for tipline usefulness in that setting, not for a representative French monitoring network. [E13](sources.md)

**Observation.** Operational networks divide work. Uchaguzi describes distinct structuring, verification, publication and escalation functions. Bellingcat documents selection, onboarding, security requirements, task-based collaboration and editorial oversight. Arcep gives practical advice following a report and uses aggregated alerts within its own regulatory remit. [E3–E5, E20](sources.md)

**Observation.** The institutional problem is broader than identifying false statements. DITP cautions that sharing is not a reliable measure of belief and that intervention effects depend on context. CNIL's civic-tech work links durable trust to explicit purposes, limited data collection and participation beyond a screen. [E18–E19](sources.md)

**Inference.** A report form becomes useful when someone owns triage, defines an answerable question, has time to review it and returns an appropriate outcome. Collecting more reports without this capacity can increase backlog, exposure and contributor disappointment.

**Unvalidated hypothesis.** A small French association or media-literacy partnership would benefit enough from a structured review/correction loop to change its current tools. No discovery interview was conducted for this audit. We have no evidence that a prefecture, newsroom or national service wants a new dashboard.

## Primary user: a local cell coordinator

Provisional persona: a staff member or recurring volunteer in an existing civic association, library-linked media-literacy group, or newsroom partnership. They have a small pool of contributors and access to two trained reviewers, including a counterpart outside their organization. These are recruitment requirements, not discovered customers.

Their task is to turn a small number of scoped observations into a bounded, inspectable answer and distribute corrections. They need to know which cases are awaiting evidence, who is responsible, why a case remains unresolved and what may safely be passed on.

A coordinator is the stronger starting point than a citizen because the coordinator faces the recurring coordination burden and can recruit participants into an existing social setting. A citizen-facing nationwide service would create response expectations the team cannot satisfy. The cost is gatekeeping: coordinators can exclude people or steer agendas. External review and governance must constrain their authority.

## Evidence-informed user stories

These stories are **design hypotheses grounded in analogous workflows**, not interview quotations or validated demand.

| Person | Concrete task and present difficulty | Proposed value and reason to return | Assumption to validate |
|---|---|---|---|
| Coordinator, primary | “We received several versions of a notice. I need one owned case, a reviewer and a record of what we told people.” A form/spreadsheet can hold entries but requires manual linking, permissions and correction distribution. | One queue; explicit unanswered questions; visible review capacity; latest accepted version and contributor feedback | Linking and correction really cause repeated work today; current tools lack an adequate audit trail |
| Contributor | “I saw this locally; I can preserve the wording and explain where I saw it.” An unstructured screenshot or forwarded message loses date/context and often receives no follow-up. | Short bounded task; useful acknowledgement; request for a missing source; later result and learning prompt | People can supply a trace without exposing a private conversation or identifying themselves to peers |
| Reviewer | “Which evidence supports this specific assessment, and what contradicts it?” A chat thread mixes claims, automated suggestions and decisions. | Evidence at decision time, provenance labels, dissent, and a second review before handoff | Reviewers have sufficient skill and time; added process saves more work than it creates |
| Receiving journalist/educator, secondary | “Give me a checkable account of the changed notice and what remains unknown.” A screenshot pile has no stable version or scope. | Readable dossier with source dates, methods, references, qualifications and correction reference | Recipient accepts a plain file; no integration or editorial endorsement assumed |
| Affected person | “This interpretation is mistaken; here is the relevant context.” Informal posts often lack a consistent correction route. | A specific disputed revision, acknowledgement, reasoned resolution and revised feedback | A real operator can offer redress without requiring sensitive public disclosure |

## Current operational patterns and their boundaries

1. **Tipline/newsroom:** citizens submit material; editorial staff choose what warrants investigation and publish responses. Check already provides this. Tooling should serve the editorial workflow, not replace responsibility. [E1–E2](sources.md)
2. **Volunteer investigation:** an organization defines a question, recruits skills, provides security/training, validates work and decides publication. The work is not distributed equally to every account. [E5–E6](sources.md)
3. **Public regulator:** reports inform an existing mandate and can lead to sectoral action. Arcep is a workflow reference, not evidence that a regulator will accept Civiscope dossiers. [E20](sources.md)
4. **Institutional interference monitoring:** public reports and awareness guidance establish scope and methods; authorized services have specific duties and legal frameworks. Civiscope cannot inherit those powers. [E15–E17, L5](sources.md)
5. **Education:** a fictional case can teach the distinction between observed traces and unsupported conclusions. It demonstrates learning tasks, not real threat detection or a durable operational network.

## Legitimate citizen contributions

Ask for a permalink, exact short excerpt, claimed publication date if known, observation date and a narrow contextual note. Offer tasks such as identifying a primary notice, comparing two versions, noting an explicitly cited source, finding an omitted date, or identifying missing evidence. Permit “I cannot establish this.” A contributor need not identify an operator, infer intent, judge political legitimacy or declare foreign interference.

Use a neutral intake question: **“What did you observe, and what would help someone check it?”** Avoid a request to identify “disinformation actors.” Common framing and simultaneous posting can reflect wire services, scheduled communication or legitimate civic mobilization. A statement can be false without organized manipulation; a coordinated campaign can use true material deceptively; disagreement can be entirely legitimate. Separate the evidence question from the political position.

## Retention, expertise and credibility

**Recommendation.** Offer a useful small task, learning feedback and a predictable schedule before asking for open-ended vigilance. A proposed monthly cycle is one practice case, one joint review session, a short correction digest and optional observation windows. Build skills through mentored source-checking and reassessment, not volume rankings. Show whether contributions supplied usable context, while avoiding an opaque public reputation score.

The coordinator tracks unresolved cases, review turnaround, voluntary return and reasons for stopping. Provide an explicit pause/exit route and alternate reviewer coverage. Rotate stewardship and recruit replacements through existing groups. Do not demand constant monitoring or exposure to graphic material. These are operating proposals informed by practice, not proven retention interventions. [E3, E5, E19](sources.md)

The financial constraint is human time. Assume one coordinator offers 2 hours/week and four reviewers 2 hours each: 10 hours total. At an illustrative 65 minutes/case including intake, two 20-minute reviews and feedback, six cases consume 6.5 hours; the remainder covers training, correction and administration. These are planning assumptions to measure. A public launch generating dozens of weekly cases would break that model.

## Discovery before expansion

By November 13, seek two short workflow walkthroughs, subject to the team's separate outreach. Ask for the last comparable incident, tools used, time spent, a safe example of an output, who decided, and how corrections traveled. Compare the proposed loop with their existing form/spreadsheet or Check instance. Do not collect real sensitive case contents during discovery.

Proceed if a coordinator identifies a repeated failure and a recipient can inspect the sample dossier without coaching. Change direction if the real task is education rather than operational review. Stop a deployment proposal if nobody will own review and redress. Even positive interviews would establish interest, not adoption, retention or nationwide coverage.
