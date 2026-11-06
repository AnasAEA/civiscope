# Three competing product directions

> **Edition note, 6 November:** the first-pass local-cell product recommendation is superseded by the [second-pass automation audit](14-second-pass-automation-audit.md) and [reconstructed report](../../project/civiscope-project-and-implementation-report.md). This chapter is retained as first-pass research; its scope choices are not current team decisions.

All three are viable prototypes if tightly scoped. Scores below are reasoned judgments under current constraints, not empirical measurements or predictions of jury scores. No operator/partner has validated these assumptions.

## A. Citizen-to-reviewer investigation service

**Product:** citizens submit suspicions to a central team; reviewers consolidate cases and return assessed responses. Primary user is a newsroom/verification desk. Entry point is an open or invitation-limited tipline. Output is an editorially reviewed case response.

- **Value/fit:** clear demonstration, closely preserves the application and makes citizen observations useful. Weakest on year-round organization and reviewer capacity.
- **Differentiation:** low against Check, Ushahidi and existing newsroom tiplines. A novel similarity component is unlikely to change adoption.
- **Sustainability:** needs an operator with an audience and recurring editorial capacity; open intake creates demand before capacity. Feedback can help, but retention is unproven.
- **Governance:** central desk sets appointments, conflicts, release and appeals. Intake brigades and captured editors remain major risks; reputation offers no shortcut.
- **Technical/scientific:** modest retrieval assistance is defensible; campaign/coordination claims need richer data. Small scoped corpus sufficient for workflow; actual population data unavailable.
- **Privacy/misuse:** broad submissions can contain private messages, political opinions and allegations. Restrict pilot scope and publication.
- **Effort/demo:** roughly 140–190 team-hours for intake, review, feedback and minimum safety; public authentication/support expands unpredictably. Four-week feasibility medium; demo clarity high.
- **Choose it instead if:** an established verification desk wants a specific intake workflow and will operate it, or organizers prioritize broad intake over local-cell organization.

## B. Local vigilance-cell kit — recommended

**Product:** an existing local group coordinates small observation tasks and a capacity-limited case queue; a second cell reviews a proposed handoff; contributors receive outcomes and corrections. Primary user is its coordinator. Demo has two simulated cells in one installation.

- **Value/fit:** addresses network activity, roles, accountability and cross-local collaboration directly. Training is a small part of the operational loop, not a standalone Challenge 3 game.
- **Differentiation:** the accessible combination of bounded tasks, independent review constraints, correction distribution and abuse demonstration. This combination remains unvalidated and may be configurable in existing tools.
- **Sustainability:** host organization owns onboarding, a monthly rhythm and a review budget. Does not solve recruitment/funding; makes costs and ownership explicit.
- **Governance:** fixed reviewer roster, no activity-based promotion, COI declaration, cross-cell authorization, audit and appeal. Hidden affiliation and steward capture remain unsolved.
- **Technical/scientific:** ordinary relational workflow plus optional retrieval; no new research breakthrough claimed. Mechanisms can be tested with synthetic cases. Network retention requires later longitudinal observation.
- **Privacy/misuse:** narrower invite-only scope, no accusation feed and no identity export; geographic context can still identify contributors in a real deployment.
- **Effort/demo:** plan 152 team-hours including reserve, with seeded membership and no role-management UI. High clarity: an observation becomes an inspectable correction/handoff despite abuse. Nationwide reach is explicitly not demonstrated.
- **Choose another direction if:** no local host owns the workflow, independent review is unavailable, or the added process produces no advantage over existing tools.

## C. Collaborative evidence registry for organizations

**Product:** vetted associations/newsrooms create and exchange provenance-rich dossiers with revision history; citizens contribute through their existing organizations rather than a new intake site. Primary user is an investigator or documentation lead. Output is a shared, controlled evidence package.

- **Value/fit:** useful inter-organization memory and public-service support; citizen empowerment and recurring participation are less visible without a host workflow.
- **Differentiation:** weak against Uwazi, shared documentation platforms and Check. A narrow interoperable case format could become useful, but agreement on it matters more than a bespoke graph.
- **Sustainability:** organizations may already have editorial staff, but nobody has committed to maintain shared classifications or access agreements.
- **Governance:** partner onboarding, consent to sharing, common standards and independent redress. An apparently reputable partner can still be compromised or captured.
- **Technical/scientific:** evidence references and revision consistency are defensible. Interoperability, artifact permissions and rights management create complexity; substantial ML is unnecessary.
- **Privacy/misuse:** shared dossiers can magnify exposure and allegations. Cross-organization access is a serious boundary, not an export checkbox.
- **Effort/demo:** roughly 150–220 team-hours even with a small registry; true federation excluded. Demo less immediate, but technically credible. Strongest competitor if real investigators are available and already have intake.
- **Choose it instead if:** two organizations identify a concrete evidence exchange gap and prefer to retain their citizen channels.

## Transparent comparison

Ratings: 1 poor, 3 mixed, 5 strong under the scoped hackathon design. Governance score includes sustainability, staffing and anti-capture; feasibility includes integration burden. Privacy score means manageability of risk, not absence of risk.

| Criterion | Weight | A | B | C |
|---|---:|---:|---:|---:|
| Direct Challenge 4 fit | 20% | 4 | 5 | 4 |
| Plausible user utility | 15% | 4 | 4 | 4 |
| Durability and governable operation | 20% | 2 | 4 | 3 |
| Four-student feasibility | 20% | 3 | 4 | 3 |
| Demo clarity/reliability | 10% | 4 | 5 | 3 |
| Differentiation | 5% | 2 | 3 | 2 |
| Scientific defensibility | 5% | 4 | 4 | 5 |
| Privacy/manageability | 5% | 2 | 4 | 3 |
| **Weighted score / 5** | **100%** | **3.20** | **4.25** | **3.40** |

B wins primarily because it demonstrates the human network mechanisms that the original proposal leaves unspecified. These are judgment calls: if B's governance and feasibility both fall one point because no host/second-cell reviewer is available, its score falls to 3.85. If C obtains real partner demand while B does not, C's utility/feasibility/governance can reasonably rise enough to reverse the decision. Do not choose from decimal differences alone.

## Recommendation and reversal conditions

Approve B only as a **bounded prototype with an operator hypothesis**. Use C as the strongest strategic alternative; retain its inspectable evidence package inside B. Keep A's familiar reporting interaction, but avoid an open nationwide inbox.

This is a substantial scope change from the application: remove propagation analysis as the central proof, replace it with tested governance and feedback, retain provenance and retrieval where they help. [I1, E1–E5, E21, T1–T4](sources.md)

Before implementation: agree the host persona, exact evidence question, release authority, data boundary and actual hours. Revisit on November 13 if mentors reject the handoff or no potential coordinator can identify a repeated need. After the event, configure existing tools before assuming this prototype deserves a new permanent service.
