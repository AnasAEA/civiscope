# Research audit III: claim evidence, provenance and sufficiency

17 November 2026. **Conditionally justified:** build a small, deterministic claim evidence view only
after M2 is complete and independently approved. Do not add a source-independence classifier or
adaptive collector before comparison with simpler alternatives. The ledger's utility is unproven.

[Contract](../architecture/evidence-ledger-v0.md) · [Experiments](../evaluation/evidence-ledger-experiment-protocol.md)
· [Primary sources](evidence-ledger-sources.md). These files propose work; they do not record an
implemented ledger or new experimental results.

## Verified repository baseline

Base: `main`, `b974cc107518c06d7617cad8ded5007de4697fc2`, fetched 17 November.
Isolated branch: `research/evidence-ledger-design`. Existing contributor worktrees were not changed.
GitHub lists three open PRs: #23, #43, #44, all drafts. No published #38 implementation PR was found.
PR #42 has an approval from Abdel and is merged; its accepted contract supersedes the original
receipt-write suggestion in #38 and the earlier comment proposing automatic contribution tokens.

| Work | Fresh status and evidence | Consequence |
|---|---|---|
| [#34](https://github.com/AnasAEA/civiscope/pull/34) | Merged `f60342e253c38218bd7af453d46981c3e472b603`; one-family end-to-end measurements reported | Demonstrates collection/worker/BM25/private evidence path, not general stance or sufficiency accuracy |
| [#42](https://github.com/AnasAEA/civiscope/pull/42) | Merged baseline; approval inspected | Receipt read scope, invitations, publication UUIDs and review authority are accepted requirements, not all running features |
| [#38](https://github.com/AnasAEA/civiscope/issues/38) | Open, AbdelKader-lin; description plus all three comments inspected | Durable aggregate publication/contribution loop remains dependency |
| [#43](https://github.com/AnasAEA/civiscope/pull/43) | Draft head `5814a703444c1c39194052abb67b5138ad7d22f4`; no review/comment returned | Correction storage/API slice; real worker/current-pointer acceptance still depends on #38 |
| [#35](https://github.com/AnasAEA/civiscope/issues/35), [#36](https://github.com/AnasAEA/civiscope/issues/36) | Open, SEC130 | Submission/receipt and evidence reader belong to Salah; ledger must not block them |
| [#37](https://github.com/AnasAEA/civiscope/issues/37) | Open, iliaselmarzouki2006-gif | Corpus dates/context and labels need repair; old numbers remain pinned to old corpus |
| [#23](https://github.com/AnasAEA/civiscope/pull/23) | Draft `7c9c48c2b4a2b56444a769761cb92681133de0ee`, based on acquisition branch | Restricted planner/GOV.UK experiment is not a production source default |
| [#39](https://github.com/AnasAEA/civiscope/issues/39), [#44](https://github.com/AnasAEA/civiscope/pull/44) | Open/draft, research head `2353bddfc4af437936a108782e08faacb3abdd3e` | Training discovery experiment, held-out outcome pending |
| [#40](https://github.com/AnasAEA/civiscope/issues/40), [#41](https://github.com/AnasAEA/civiscope/issues/41) | Open, AnasAEA | Passage filtering and citizen requests are proposed, not verified product gains |
| [#7](https://github.com/AnasAEA/civiscope/issues/7) | Open, Ilias | Independent protocol/label review needed before evaluation |

Remote branch tips inspected: `salah` at `edf72a2808ce7e9af3672425923c8c347bc1d078`,
`ilias-corpus` at `d8fed3b98fd06a3617a2c19da35732b4fb8bc45e`. These tips establish availability,
not completion of assigned work. PR descriptions and merged discussion/review timelines for
#23/#34/#42/#43/#44 were checked; only #42 returned an approval, others returned no discussion.

### Capability map

Paths below refer to the exact baseline unless a branch is named. Static verification is distinct
from rerunning an experiment. No corpus contents, including `ville_a`, were inspected in this audit.

| Inspected paths | Confirmed capability | Limit |
|---|---|---|
| `apps/api/src/civiscope_api/acquisition/collector.py`, `contracts/artifacts.py`, `contracts/relationships.py` | Finite acquisition, lexical gate 0.20, explicit hyperlink/shared-text observations; immutable content/extraction-derived artifact IDs; source spans | Equal extracted text is not identical response bytes; neither gives copying direction |
| `retrieval/encoder.py`, `retrieval/verifier.py`, `investigation/orchestration.py` under the same package | Optional E5; inferred relation typing; exact span validation; correction suppression/assembly foundations | Topic/score is not support; XNLI loader does not pin model revision; do not use it for reproducible ledger classification without a separate fix |
| `worker.py`, `checkpoint_store.py`, `contracts/investigation.py` | Durable checkpoint jobs and private run evidence; machine content IDs and diffs | No completed persistent citizen aggregate update loop at baseline |
| `docs/architecture/m2-authorization-contract.md`, `update-loop.md` | Accepted publication UUID + content hash, latest attribution, invitation and correction rules | Accepted contract is not shipped persistence |
| #43 `review/api.py`, `review/contracts.py`, `review/store.py`, `review/schema.py`, `docs/architecture/reviewer-corrections.md` | Separate development review boundary and integration hooks in draft | Dependency fixtures do not prove durable worker publication; no generic ledger correction target |
| #23 `acquisition/planner.py` and research report | Bounded search-index/stop design, reported four live runs | Two seeds, 27 requests, 16 pages are exploratory, not web recall evidence |
| #44 `docs/evaluation/discovery-recall-results.md` and PR/protocol metadata | Registered training result: pooled B8 E2 5/7 paraphrases versus 0/7 baseline; both 27/28 other related pages, E2 six off-event fetches | Not reproduced here; no real-world recall, no stance measurement; title-only E2 falls to 2/7 |

Read also `CONTRIBUTING.md`, documentation indexes, evidence principles, CI and repository-safety
configuration. Some indexes still describe the pre-collector stack; use dated contracts/code and
this pinned map rather than interpreting those stale summaries as current capability statements.

## Structural problems versus ranking problems

Confirmed: current relationships are artifact-to-artifact; `same_assertion` and `opposing_stance`
are machine inferences, and shared text says nothing about origin. Current content hashes exclude
historical publication identity. The collector cannot rank an unfetched paraphrase. #44 is evidence
of this acquisition mechanism on synthetic training families, not a ledger experiment.

Inferred: better passage ranking can reduce byline/date noise and surface denials, but cannot by
itself represent a claim-specific unmet requirement, separate event from propagation evidence,
or preserve why an uncertainty changed after correction. Those are structural representation needs.
However, a better evidence reader with exact quotes and duplicate badges may meet most immediate
user needs. Experiments A/B test whether richer detection and adaptive selection earn their additional scope.

| Alternative | What it solves | What remains / decision |
|---|---|---|
| Existing relationships + readable spans | Immediate comprehension, correction of existing findings | Cheapest fallback; keep regardless of ledger outcome |
| BM25/E5 hybrid + structure-aware passages | Retrieval/ranking noise and multilingual matching | #40 experiment first; cannot prove provenance |
| Exact duplicate grouping + explicit unknown | Prevents obvious copy overcount without semantic detector | Required baseline; may be sufficient for hackathon |
| MMR diversity | Avoids similar results cheaply | Can hide independent measurements and denials; evaluate, do not call independent evidence |
| Small claim ledger | Scoped observations, gaps and stable references | Conditional V0; usefulness unmeasured |
| Learned provenance/iterative search | Potential translation and gap gains | Cost, calibration and hidden-source identifiability unresolved; defer until baselines fail |

## Strongest findings and conflicts

- **Confirmed:** #38's original body conflicts with #42 on receipt authority, current aggregate reads
  and version keys. Follow #42 and its superseding comments, never the stale body.
- **Confirmed:** #43 rejects existing logical relationship IDs; a new ledger edge is not an accepted
  correction target. V0 must not quietly extend that authority or regenerate rejected findings.
- **Inferred:** observed common attribution can reduce apparent corroboration, but disconnected
  graph components are not independent lineages. Claim-specific mixed sourcing rules out one
  universal document clustering as a sufficient provenance model.
- **Inferred:** a single sufficiency enum confuses completeness, disagreement, dependence and time.
  Separate axes with inspectable requirements avoid “insufficient means false.”
- **Speculative:** tailored citizen requests improve useful contributions. Deterministic templates
  reduce invented-source risk, but a valid invitation and permitted evidence are still prerequisites.
- **Unresolved:** reliable human claim selection, how new ledger records become correctable, and
  whether readers understand “distinct documented observations” without treating it as truth.

Correctness risks recorded, not patched: unpinned XNLI model revision (`retrieval/verifier.py`);
extraction-context loss already tracked in #37; stale authority/schema examples in #38; incomplete
real-worker integration in #43. No new exploitable security defect is claimed from static review.
The ledger cannot widen network policy, hide collection limits or infer reviewer independence.

## Delivery decision and schedule

M2 completion by 20 November is a hard dependency: real invitation contribution → durable worker →
new publication → authorized correction → new publication, including unchanged-hash attribution,
withdrawal and receipt isolation. If M2 slips, retain this research and postpone ledger implementation.
No ledger dependency is added to M2 or the December 1 freeze.

| Level / component | Incremental value / estimate for one engineer | Acceptance and failure consequence |
|---|---|---|
| V0, exact claim/span view | 0.5–1 day, at most two configured claims | Scope/negation intact; every quote resolves; malformed/foreign spans fail closed |
| V0, derived identity and duplicate/unknown view | 1 day | Same pinned inputs produce identical bytes; changed publication/algorithm gets new projection; no independent count from graph components |
| V0, compositional status and deterministic gaps | 0.5–1 day | No support from similarity; availability reasons distinct; no invented source existence; unresolved semantic requirements remain unresolved |
| V0, existing correction/read integration | 1 day after #38/#43 | Rejection/withdrawal via worker changes new view only; old artifacts/history unchanged; pending input shown; no receipt scope expansion |
| V0, acceptance tests and private demonstration | 1–1.5 days | Exact/opaque/denial/date examples; Unicode, A→B→A, cross-investigation, stale cache and truncation tests pass; independent review before use |
| V1, explicit claim-specific citations/observation IDs | Additional 2–3 days plus labelled evaluation | Must beat exact clustering in A; false attribution can manufacture corroboration, so failed gates mean defer |
| V1, passage matching/stance and requests | Additional 3–5 days plus annotation | #40 and stance gates; human correction contract for new targets approved first |
| V1, provenance/gap fetch selection | Additional 2–4 days plus B | Only if better than hybrid/MMR within cost gates; no pre-hackathon dependency |

Proposed V0 total 4–5.5 engineer-days, including integration and review but excluding dataset
construction/annotation. November 21: confirm M2 and freeze interfaces. November 22–23: pure projection
and exact evidence view. November 24: private request display and existing correction binding.
November 25–26: acceptance cases and independent review. November 27: go/no-go; preserve rollback
by disabling projection. These are estimates, not commitments from other contributors. Experiments
need a separate custodian/annotation budget and may not complete before the freeze; do not invent
validation to meet the date. Demonstration-only status must remain explicit if experiments are pending.

V0 acceptance additionally requires zero network requests during projection, unchanged machine
hash/receipt payload, no migration or model dependency, all old publication reads stable and an
explicit diagnostic when a selection is absent or its pinned inputs fail validation. The demo
walkthrough checks that a reader can trace a claim, explain observed overlap and identify the gap.
Experiment A governs V1 provenance detection. Stance metrics apply only to a semantic extension.

Defer general multi-agent orchestration (coordination cost without evidence), unrestricted search
(policy/budget conflict), learned independence (hidden dependencies unidentifiable), truth/confidence
scores (no calibration), full decomposition (scope errors), causal diffusion (missing histories),
source trust scores (credibility is not evidence), and automatic public publication (unapproved
review/governance). None is necessary to test the central claim.

## Independent decisions before implementation

Approve or reject A versus B based on historical reproducibility needs; confirm V0 claim selection
ownership; approve the new evaluation custodian/splits and pragmatic failure thresholds; confirm
availability witnesses; decide whether new provenance targets warrant extending corrections in V1.
No team endorsement is inferred from this draft. Immediate priority: Abdel and the correction owner
review publication binding and suppression compatibility after M2's real worker test passes.
