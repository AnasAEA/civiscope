# Prototype validation and evaluation plan

> **Edition note, 6 November:** the first-pass local-cell product recommendation is superseded by the [second-pass automation audit](14-second-pass-automation-audit.md) and [reconstructed report](../../project/civiscope-project-and-implementation-report.md). This chapter is retained as first-pass research; its scope choices are not current team decisions.

**No product evaluation results or human-study results exist yet.** The source/configuration checks in [08](08-ai-and-data-feasibility.md) and baseline repository checks in [11](11-implementation-roadmap.md) are not evidence that the proposed workflow works.

## Four levels of claim

| Level | Executable before event? | What a successful result would establish | What it would not establish |
|---|---|---|---|
| Mechanism | Yes, after implementation | Exact permissions/history/queue controls work on specified traces | Resistance to every insider or political capture |
| Component prediction | Small synthetic experiment; external matching benchmark only if permitted | Retrieval quality on held-out scenario families | Discovery of covert campaigns or population-level accuracy |
| Workflow utility | Small exploratory walkthrough if volunteers are actually available | Specific users can complete/understand tasks with observed effort | Broad adoption, causal trust improvement or sustained participation |
| Network effectiveness | Not before event | Only a later longitudinal pilot could examine meaningful return and institutional use | A working prototype cannot prove democratic resilience |

## Pre-register the decision rules

Freeze corpus manifest, event-family split, labeling guide, baseline methods, metric definitions and thresholds **before** held-out runs. Record changes; if the test set guides redesign, call it development data and create another holdout or report the limitation. Have a second member check labels and interpretations, including negative examples. The same person should not invent, tune and score every scenario.

### Corpus and labels

Proposed pack from [08](08-ai-and-data-feasibility.md): 12 fictional event families, roughly 100 short items and 30 queries, with 10 no-match queries. Split whole event families 6/6; balance query types across development/holdout. Label separately: exact duplicate bytes; same document version; related wording; same event/question; supporting/contrary/contextual evidence. “Same topic” is not same event, and a benign syndicated text can still be a duplicate.

Negative controls: ordinary viral repetition, wire-service syndication, genuine coordinated civic mobilization, scheduled institutional publishing, same place/different year, different place/same wording, negation, satire/quotation, missing date, no relevant case. Include positive near duplicates and genuine paraphrases. Expected outcomes concern association or evidence scope, **never** synthetic “political guilt.”

## Technical tests and proposed gates

Targets are product acceptance choices, not statistically established guarantees. Measure denominators and failures. Keep fatal safety errors separate from average scores.

| Test | Procedure and metric | Proposed gate / falsifier |
|---|---|---|
| Exact matching | Stable byte hashes and repeated-request keys; meaningful URL queries/dates differ | Exact retries produce one report; no deletion/collapse of materially different evidence. Any lost artifact falsifies mechanism. |
| Candidate retrieval | Same readable corpus: lexical/FTS, BM25 evaluation baseline, optionally E5-small. Report Recall@5 on answerable queries, MRR, no-match false suggestion rate, results by negation/date/place | Suggested gate Recall@5 ≥0.8 on held-out positives; small denominator stated. Dense model ships only for a useful gain (e.g. ≥10 percentage points or clear task-time benefit) without worse critical controls/latency. These are heuristic selection gates, not significance claims. |
| False linkage | Distinguish machine suggestion errors from human-accepted wrong case associations | No automatic semantic links. Report all wrong-event human links; any critical wrong accepted handoff triggers review/redesign. High candidate similarity is never a “coordination false positive.” |
| Provenance | Traverse every accepted revision's citations to exact stored text/method/date state; remove/mutate fixture reference in a negative test | 100% references resolve in this finite fixture; broken reference blocks export. Hash mismatch detected. This does not prove source authenticity. |
| Approval policy | Unauthorized role, own-citizen-report reviewer (distinct from documented reviewer source collection), same principal twice, same cell twice, revoked membership, missing COI response, request_changes, different candidate digest | Zero unauthorized accepted transitions in test matrix. A single bypass blocks demo candidate. Test API directly, not only UI. |
| Concurrent/history behavior | Simultaneous finalization and dispute/correction; stale parent and expected version; rollback on failure | One valid current pointer; no double acceptance or orphan history; a later unreviewed report does not inherit an accepted outcome; a changed question cannot reuse approvals; 409 on stale writes; accepted export blocked during contest. Test real PostgreSQL transactions. |
| Privacy/access | Enumerate other receipt/case/artifact IDs under each role; inspect export allowlist and logs | No unauthorized content or contributor identity exported; no session secret in logs. A leak blocks release. |
| Flood | Replay 100 requests with unique keys, single/multi-account duplicates, then varied wording and slow reports; retrieve unrelated queued case | Record acceptance/429/group counts. Accepted assessment/evidence unchanged by volume; unrelated pre-existing case remains accessible; no more than one queue group for exact repeated content. Global-limit rejection of new legitimate submissions is a recorded limitation. |
| Core reliability | Ten full reset-to-correction rehearsals; induced database outage and optional-encoder failure | 10/10 full scenario passes; rollback preserves state, errors intelligible; lexical operation survives model disabled. Any intermittent critical failure blocks freeze. |
| Timing | At least 100 representative local requests; warm p50/p95, cold start separately; fixed concurrency/load and hardware | Planning targets core write p95 ≤1s, retrieval p95 ≤2s on 100-item corpus. Report cache/model mode and counts; these tiny tests establish no national capacity. |
| Offline recovery | Cached image/dependencies/model if used; disable network; restore synthetic DB into clean named target; run full path | Complete loop and source inspection work offline on a second prepared laptop; fallback recording opens without network. |

Do not summarize the safety matrix as an “accuracy” percentage. Passing a finite set of permission tests is evidence about those cases, not a probability of security.

## Uncertainty and false-positive costs

Report raw numerators/denominators beside percentages and per-scenario failure examples. With only about 10 positive queries in a held-out half, one success changes recall by roughly 10 points. Wilson/binomial intervals will be wide; paired bootstrap by **event family**, if used, is exploratory with only six test families. Repeated paraphrases are not independent samples.

For zero observed failures among `n` independent trials, the rough 95% upper bound `3/n` illustrates the limitation; the synthetic tests are usually dependent, so even that bound must not be advertised as a production guarantee. Do not invent certainty from zero failures in five no-match queries.

Costs are asymmetric: a wrong suggestion wastes review time; a wrong association can contaminate a case; an unsupported accusation can harm a person. Optimize suggestion usefulness, but apply much stricter release/wording checks. Ambiguous cases should remain inconclusive rather than force a binary label. Compare matching of related material, not veracity classification.

## Human-workflow evaluation

Plan an **exploratory**, consent-based walkthrough with 3–5 available peers or target-like users, explicitly separated from team-authored role-play. Do not claim representative French citizens or institutional validation. No participants were recruited or contacted during this assignment. Avoid sensitive real material; minimize participant data and permit withdrawal.

Use two matched fictional cases. Compare a simple form/spreadsheet/shared-source packet against Civiscope, counterbalance order AB/BA when possible, and give the same short task briefing. Keep training and case complexity comparable; do not give the product privileged source information. With tiny samples, report individual outcomes, median/range and qualitative failures, not causal efficiency claims.

Tasks:

1. Submit a useful observation without accusing an actor; explain who sees it and what acknowledgement means.
2. Review a case and find its original excerpt/method and unknown date.
3. Encounter a deliberately seeded unsupported matching suggestion; explain why it should not be treated as evidence. Label it as a test manipulation in the experiment record, not as an actual model error unless observed during inference.
4. Identify why one reviewer cannot release a candidate, and what a COI declaration establishes or fails to establish.
5. Contest a delivered assessment, find the current version and explain what changed.
6. As a recipient, identify what is known, unknown, why handoff occurred, and what must be checked next.

Measures: task completion without intervention; assistance count; review/correction time; sources correctly located; observation/inference/decision comprehension; acceptance of unsupported suggestions; wrong-event links; privacy misunderstandings; handoff completeness rubric (0 missing, 1 partial, 2 sufficient for each of question, source trace, date, limits, version, next step). Record rubric judgments separately from participant performance.

**Proposed workflow gate:** most users can complete the core path with no more than one clarification, nobody in the small sample mistakes a machine suggestion for an accepted conclusion after the task, and every released handoff includes all required fields. A single serious misunderstanding triggers copy/layout revision and another walkthrough. Passing is formative evidence, not validation.

If no non-team users are available by November 24, run an independent teammate walkthrough and explicitly report **simulated internal workflow review only**. Do not replace missing participants with invented observations. Testing with mentors, if they volunteer later, must be described as expert feedback rather than user adoption.

## Sustainability evaluation after the event

A 6–8-week limited pilot would measure meaningful repeat contribution, useful evidence per review-hour, review/appeal backlog, completion of planned sessions, reasons for withdrawal, independently usable handoffs and correction reach. Compare successive cohorts and baseline workload, with uncertainty about selection and novelty effects. A meaningful return is not login count or report volume. The hypothesis fails if most work still comes from the founders, review debt grows, or a host cannot maintain coverage without continual prompting.

## Reproducible run record

After approval/implementation, each run should record:

```text
commit and dirty-tree state
corpus manifest/checksum, rights boundary, event split and label revision
method/configuration/model revision and optional/precomputed mode
hardware, OS, package locks, threads, warm/cold state
seed and ordered request trace, load/concurrency and time window
raw counts, failures, per-query/per-case results and latency samples
human-study sample, recruitment/consent, task order and assistance
interpretation, known confounders and exact claim permitted
```

Proposed future commands such as `make evaluate` and `make demo-reset` are **issue proposals**, not existing repository commands. For now use existing `make test`, `make lint`, `make build` and `make smoke` only for the foundation. New evaluation code belongs in a reviewed implementation issue with fixtures separated from private sources.

Judges should be able to replay a small scenario, inspect a failed unilateral release and observe a correction, then read the raw record. No pitch number is allowed without that record. A model comparison is optional; permission/history and workflow reliability are the non-negotiable evidence.
