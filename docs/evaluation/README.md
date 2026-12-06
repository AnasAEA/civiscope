# Evaluation approach

The matrix below is the evaluation plan. The linked records describe what we measured, on which
source and setup. The reliability and abuse audits are dated snapshots. The structural retrieval
report covers nine training families and local CPU measurements. It leaves the reserved
`ville_a` holdout and target hosted validation to later acceptance.

The draft [system evaluation][system-evaluation], [Linux CPU benchmark][linux-benchmark] and
[GPU reranker study][gpu-benchmark] are available for review on their pull requests.

[system-evaluation]: https://github.com/AnasAEA/civiscope/pull/85
[linux-benchmark]: https://github.com/AnasAEA/civiscope/pull/102
[gpu-benchmark]: https://github.com/AnasAEA/civiscope/pull/107

## Four distinct claims

1. Mechanism: autonomous acquisition, durable execution, permissions and version rules work.
2. Component: retrieval, extraction and relationship typing are accurate for the declared corpus.
3. Workflow: users find useful evidence with less effort and can inspect/correct the result.
4. Network: participation, independence and useful operation persist over months. A hackathon demo
   cannot validate this fourth claim.

## Evaluation matrix

| Mechanism/task | Measurement | Failure that matters |
|---|---|---|
| Acquisition | In-scope relevant pages acquired from a seed under fixed budgets; discovery trace and failures | Supporting pages only appear after manual dossier insertion |
| Retrieval | Same family-held-out corpus for BM25 and one multilingual encoder; P@5, Recall@5, nDCG | No useful paraphrase gain, or related topics presented as same assertion |
| Typed links | Precision/recall by explicit link, shared passage and semantic candidate | Suggested relation presented as observed transmission/coordination |
| Brief | Citation resolution AND whether the cited span supports each statement | A real citation attached to an unsupported assertion |
| Dates | Source-declared, observed collection and scenario availability handled separately | Collection order presented as true origin |
| Updates | New evidence, changed page, rejected relationship and rerun | Rejected interpretation returns or endorsed text changes silently |
| Reliability | Retry, worker restart, lease recovery, duplicate work and p50/p95 response/run time | Lost jobs, stuck work, corrupted versions or misleading success |
| Citizen/workflow value | One useful held-out local trace; matched manual-search walkthrough | Contributor task is unclear or adds no useful evidence |

Thresholds in report section 18 are proposed gates, not validated performance or team-approved
promises. Freeze gates, corpus families and labels before held-out scoring. Record commit, model
revision, input hashes, split, query prefixes, chunk policy, budget, hardware, raw results and errors.
Report raw counts and uncertainty by event family; a small synthetic sample cannot establish real-world
precision or democratic resilience. A lexical fallback is disclosed, not counted as encoder success.

## Negative controls

Include ordinary viral spread, agency syndication, legitimate mobilization, scheduled releases,
same-event different claims, a denial with near-identical wording, a different year/place and no-match
queries. Similarity can retrieve a denial usefully without establishing support. Multiple domains can
have a common source; do not count them automatically as independent corroboration.

## Adversarial scenarios

| Scenario | Required observable behavior |
|---|---|
| 100 duplicate reports | Reuse artifacts/work, preserve receipts; findings/endorsement unchanged by count; a quiet case progresses |
| Varied low-rate brigade | Record remaining limitations; duplicate limits are not general Sybil protection |
| Fabricated dates or changed page | Conflicting values and artifact versions remain inspectable |
| Poisoned source instruction | Cannot expand source/network permissions, access secrets or endorse an assessment |
| Private-network URL / redirect | Fetch refused; local fixture access cannot be selected through a public request |
| Reviewer capture / role escalation | Unauthorized role/endorsement fails; self-review conflict handled under agreed policy |
| Unauthorized receipt/case access | Another contributor's data remains inaccessible |

No human study participants or results are assumed. Internal teammate walkthroughs are rehearsals;
any external exploratory study needs appropriate consent and data handling. Report failures beside
successes and never put a number in the pitch without a recorded run.

## Recorded reviews and audit notes

- [Synthetic corpus second-pass annotation review](corpus-second-pass-review.md) (`#3`, `#37`)
- [Independent review of `#39` discovery recall protocol and results](discovery-recall-review-ilias.md) (PR `#44`, for `#7`)
- [Reliability audit (21 November 2026)](reliability-audit-2026-11-21.md)
- [Abuse resistance audit (22 November 2026)](abuse-resistance-2026-11-22.md)
- [Structural retrieval validation (26 November 2026)](conservative-structural-retrieval-2026-11-26.md)
  and [raw results](results/conservative-retrieval-2026-11-26/validation_results.json)
- [Linux `x86_64`, `2 vCPU` container, and BM25 `conservative_dom` validation (26–28 November 2026)](linux-amd64-e5-cpu-2026-11-26.md) (`#7`, `#99`)
- [Jury evaluation summary (28 November 2026)](jury-summary-2026-11-28.md) (`#7`)
- [Local citizen update browser evidence](results/citizen-update-ui/README.md) and
  [evidence-request browser checks](results/evidence-request-ui/README.md)
- [Bounded GOV.UK experiment and limitations](../research/2026-11-13-live-source-experiment.md)
