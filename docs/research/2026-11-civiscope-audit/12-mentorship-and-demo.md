# Mentorship, workstation demonstration and pitch

> **Edition note, 6 November:** the first-pass local-cell product recommendation is superseded by the [second-pass automation audit](14-second-pass-automation-audit.md) and [reconstructed report](../../project/civiscope-project-and-implementation-report.md). This chapter is retained as first-pass research; its scope choices are not current team decisions.

No mentor or organizer was contacted. Questions and outreach below are drafts for the team, not sent messages. The official kit asks teams to define needs and approach volunteer mentors with focused questions; availability is not guaranteed. [O1 p. 12; O2 p. 2](sources.md)

## Three highest-value conversations

### 1. Elsie Russier — VIGINUM Academy

**Decision:** what a citizen cell can usefully do, and where a responsible handoff ends. Kit p. 29 describes training, societal resilience, collaborative resources and official terminology. This is the closest expertise to the core Challenge 4 uncertainty, rather than another model discussion. [O2](sources.md)

Ask:

1. Which narrowly scoped citizen task yields useful context without asking citizens to infer intent or foreign attribution?
2. Would a local host with bounded tasks, two-cell review and a correction digest be a credible operating model? What recurring activity is missing?
3. Official guidance describes a manual reporting route for suspected foreign-origin campaigns. Who is it intended for, what minimum facts should a dossier contain, and which material should not be sent?
4. What would cause you to reject our hypothetical handoff as unhelpful or outside remit, even if technically well documented?
5. The kit and public missions page summarize the interference criteria differently, including the content criterion. Which formulation and terms should we use without implying official qualification or endorsement?

**Consequences:** if useful citizen work is mainly training/context, make the kit's practice and source documentation central; if a recipient needs specific behavioral evidence, add only those fields or exclude institutional escalation. If no operational route is suitable, keep a recipient-neutral journalist/educator handoff and state the limit.

**Latest useful date:** November 11–12, before scope freeze. A later reply can still revise wording, but should not trigger a new pipeline.

### 2. Alexandre Li — Arcep

**Decision:** what makes intake/feedback useful enough to return to, and how workload should be bounded. Kit p. 21 describes data-driven regulation, crowdsourced reporting tools and governance expertise. It does **not** establish that he personally operates J’alerte l’Arcep; ask for relevant experience rather than presume it. [O2; E20](sources.md)

Ask:

1. In reporting systems you know, what useful feedback can be given when an organization cannot resolve each report individually?
2. Which fields most improve actionability, and which discourage or exclude contributors?
3. How should a small cell cap intake and communicate backlog without making report volume a measure of truth or importance?
4. What evidence would distinguish a lasting contribution loop from a campaign of one-off submissions?
5. Would a versioned source-context dossier help a recipient more than a spreadsheet row and shared folder? Which part would justify switching tools?

**Consequences:** if acknowledgement plus self-help guidance is more realistic than case-specific replies, keep clear expectations and useful task feedback; do not promise personalized investigations. If tools are adequate but staffing is missing, reduce software scope and emphasize the operating kit. If correction distribution is a real burden, prioritize it over retrieval.

**Latest useful date:** November 12–13. Feedback can refine receipts by November 20 without changing the whole architecture.

### 3. Chloé Rousset and, if available in the same session, Romain Pialat — CNIL

**Decision:** acceptable data boundaries, controller responsibility and revision/redress design. Kit pp. 24–25 describe legal-basis/sensitive-data/redress expertise and privacy engineering/re-identification expertise respectively. One focused combined conversation avoids duplicate context. [O2](sources.md)

Ask:

1. For an association-hosted pilot, what purpose/basis analysis is needed for source observations, especially political-opinion data? Which planned fields should be excluded entirely?
2. How can an affected person challenge a case without public exposure, and how should correction/erasure interact with historical evidence and backups?
3. Which linkability risks remain when aliases, exact times and local source URLs are retained? Is a narrower provenance design preferable?
4. Does this private retrieval/review purpose raise AI Act classification or disclosure issues; what changes if outputs target voters or public election discourse? Can you confirm the amended timeline relevant to this purpose?
5. Which real-world pilot change would first require a DPIA or a more formal deployment/privacy assessment?

**Consequences:** unresolved Art. 9 processing means synthetic-only; inability to maintain personal data indefinitely means purgeable content with restricted minimal history; high-risk intended use means narrow the use case rather than add a compliance narrative. Advice here cannot turn a fictional demo into a validated service.

**Latest useful date:** November 13 for data/schema boundaries; any real-data pilot must wait for resolution regardless of date. If unavailable, the synthetic/no-public-launch boundary remains.

## Focused backups and assigned mentor

Clément Hammel-Cazenave, kit p. 31, is the best scope/competitive-challenge backup: ask what makes the cell workflow stronger than configuring Check/Ushahidi and which single feature he would cut. Use by November 13 if the primary-user choice remains uncertain. Do not treat graph expertise as a reason to reintroduce a graph.

Eric Blaudez, kit p. 4, can review retrieval traceability and failure analysis once there is a measured model question, ideally by November 23. With no generative model in core, a knowledge-graph architecture session has lower value than the three conversations above.

Estebann Alegre is reported by the team as assigned through Agorize. Detailed mentoring role remains unverified, and no profile was found in the supplied kit. Team owner should check the authenticated team page and ask what support to expect; do not invent expertise or route every question through that assumption.

## Three outreach drafts for review

Keep attachments to a one-page concept and one fictional example; use restricted contact records outside Git. These drafts are in English; a short French adaptation may be more natural for actual outreach.

> Subject: Civiscope, Challenge 4 — a bounded citizen task and responsible handoff
>
> Hello Elsie, we are four Ensimag students preparing Civiscope for Challenge 4. We propose a small local-cell workflow: citizens document observations, two cells review a limited assessment, and contributors receive corrections. Before freezing scope, we would value a 20-minute conversation about which citizen task is useful and what a responsible manual handoff should contain. We are not assuming a partnership or an integration. Would you have availability before November 12? We can send one fictional case in advance.

> Subject: Civiscope, Challenge 4 — useful reporting feedback under limited capacity
>
> Hello Alexandre, our current design gives a local coordinator a small review queue and contributors a source-based outcome and correction history. Our key uncertainty is whether this provides enough value to return without creating an impossible response promise. Would you have 20 minutes before November 13 to challenge the intake fields, feedback and capacity model? We would bring one fictional case and a form/spreadsheet baseline for comparison.

> Subject: Civiscope, Challenge 4 — data boundary and correction history
>
> Hello Chloé and Romain, we are scoping a synthetic prototype for local citizen vigilance cells. Before any real pilot, we need to clarify political-data processing, identity exposure and correction/erasure versus revision history. Could we request one focused 20–30-minute discussion before November 13, jointly if convenient? We would send a one-page data flow and five concrete questions; no real case data would be included.

If someone is unavailable, proceed with explicit uncertainty and the safe synthetic boundary. Do not flood the mentor list or interpret lack of reply as endorsement.

## Confirmed judging process versus internal targets

Onboarding pp. 15–17 and 22–23 describe workstation evaluation of technical details, implementation and progress, followed by selected finalist pitches. All materials/oral delivery are requested in English; stage timing is indicated as 3–5 minutes pending confirmation. The rules still describe final challenge criteria as forthcoming. No detailed final Challenge 4 rubric was located in reviewed public materials; private updates were inaccessible. [O1; O5](sources.md)

Thus the 6½-minute workstation sequence below is an **internal rehearsal target**, not an organizer-specified slot. Prepare interruption points after intake, review gate and correction; judges may give less time.

## Workstation demonstration: target 6–7 minutes

| Time | Action in running candidate | Claim allowed only when implemented/tested |
|---|---|---|
| 0:00–0:35 | State the coordinator problem and show two fictional cells plus task card | “We are testing how a small group handles an observation and returns a checkable answer.” |
| 0:35–1:20 | Contributor submits notice excerpt with unknown year; opens own receipt | Observation recorded with provenance; receipt makes no truth judgment. |
| 1:20–2:15 | Reviewer inspects exact excerpt; sees related candidate from another date and rejects an unsupported link | Retrieval saves navigation when useful; it does not establish the same event. |
| 2:15–3:05 | Propose limited/inconclusive revision; unilateral finalize fails; second-cell reviewer checks and approves | API policy constrains one reviewer. Different cells are a simulated independence assumption. |
| 3:05–4:00 | Replay short duplicate flood; show results/count separation and unrelated case still reachable | Volume changes workload, not the accepted assessment. Display actual run counts, including rate-limit rejections. |
| 4:00–5:15 | Supply fuller notice; open dispute; show export blocked; accept corrected/contextualized revision through required review | Same evidence/history rules apply to a correction; old version is identifiable and superseded. Use prepared text but perform actual transitions. |
| 5:15–6:00 | Show contributor correction summary and recipient's redacted dossier | One useful outcome for contributor and recipient; no automatic external message or institution submission. |
| 6:00–6:40 | Show recorded evaluation limits, next practice task and ownership/capacity plan | Working mechanism, proposed sustainability model; no retention, national coverage or institutional partnership claim. |

Keep the rare operations close together in the UI. Use seeded aliases in separate browser sessions; announce when switching roles. Do not secretly bypass gates to save time. If the encoder is precomputed or disabled, say so. Do not narrate planned behavior as completed behavior.

### Likely jury questions and rigorous answers

- **Why not Check or a spreadsheet?** Existing tools cover much of this. The test is whether a complete local review/correction loop with enforced permissions is useful enough to justify adoption; we have not established that yet.
- **How does this prevent political infiltration?** It limits unilateral actions and volume-based influence under stated assumptions. Hidden affiliation, collusion and steward capture remain organizational risks.
- **Where is the learning component?** Candidate retrieval can be compared with lexical baselines; it is optional assistance. The prototype's stronger contribution is measured accountable use of that assistance.
- **Does a graph prove coordination?** No. We do not infer campaigns from these observations.
- **Will VIGINUM receive this?** No arrangement exists. We produce a manual, recipient-neutral dossier and seek guidance about appropriate scope.
- **How is it sustainable?** A proposed host/cadence/capacity model exists; sustainability requires a later longitudinal pilot and committed operator.

## Finalist pitch: 3-minute core, extensible to 5

The text must be updated against actual results at freeze. Bracketed items are **placeholders**, never claims to leave unfilled on stage.

1. **0:00–0:25 — Problem:** local observations arrive without enough context, review ownership or a reliable correction path. A citizen network needs people and procedures as well as detection tools.
2. **0:25–0:50 — Existing approaches:** tiplines and evidence platforms already exist. Our bounded question is whether a small local group can handle an observation responsibly and share review across cells.
3. **0:50–1:40 — Demonstration:** show the observation, related-source suggestion, evidence inspection, blocked unilateral release, cross-review and corrected contributor response. Use one short live/video segment.
4. **1:40–2:10 — Proof and limits:** report [actual corpus/run counts] and [actual failures]. Synthetic tests demonstrate mechanisms; they do not establish real-world detection accuracy, independent organizations or long-term participation.
5. **2:10–2:40 — Durability:** host organization, bounded tasks, monthly practice, capacity limits, meaningful feedback, reviewer renewal and independent appeal are the proposed operating model. No report-volume rewards.
6. **2:40–3:00 — Next step:** validate the workflow with a real coordinator/recipient and compare existing tools; resolve privacy/governance before a limited pilot. Ask for expert challenge and a defined pilot opportunity, not endorsement already received.

For 4–5 minutes add measured baseline comparison, adverse case and operator costs. Do not add an architecture inventory. Show one limitation adjacent to the corresponding result, rather than hide them in a final disclaimer slide.

## Offline and live failure ladder

1. Full local candidate with cached dependencies, image and fixture sources; no Internet needed.
2. Disable encoder and use lexical candidates, with visible mode label; same workflow persists.
3. Restore evaluated synthetic snapshot on prepared second laptop; show exact commit/fixture version.
4. Play a locally stored recording of the actual evaluated run and open its exported dossier/raw results. Explicitly say playback, not live code.
5. Static screenshots/history explain the mechanism only; do not imply they validate execution if no recorded/tested run exists.

Before travel, disconnect the network, reboot, restore and run the complete flow against the timer. Keep adapters/power and backup separate from the primary machine. Final submission must have source credits, rights boundary and team-approved publication/license treatment; no restricted originals or personal records.
