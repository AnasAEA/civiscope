# Evidence ledger experiments: registration proposal

17 November 2026. No dataset generated, experiment executed or held-out result observed for this
protocol. Freeze this document and an implementation manifest in reviewed commits before any run.
Changes after freezing require dated amendments; after test unblinding they require a new test set.
See [architecture](../architecture/evidence-ledger-v0.md) and [decision](../research/evidence-ledger-research-audit.md).

## Isolation and common design

Do not inspect, import, register or run `ville_a`, or reuse PR #44 families/templates/results as
ledger test data. Harness must reject old corpus paths before opening files. Existing CI is not a
ledger experiment. New corpus lives in a separately reviewed evaluation package, not the production
fixture registry. Its creation is future work, not authorized by this documentation PR.

Proposed size: 48 independent event/template families, split 12 development, 12 validation and 24
sealed test families. Every family has ten matched variants below. Split the author/template and
paraphrase-mechanism groups before generating content, not individual documents. Use at least four
independent author/template groups per split; no skeleton or event crosses splits. Domain subjects
include transport, water, procurement and public facilities, without real accusations. French,
English and bilingual cases are balanced within split. No role-revealing paths, titles or feed text.

Use separately authored originals, human edits, bilingual translation and a pinned paraphraser as
separate generation mechanisms. Record author/template group, transformation, prompts, model
revision, seed and edit history privately with gold labels. Keep an unseen paraphrase mechanism
in test. Different prompts to one generator do not count as independent templates. Two annotators
independently label claim scope, support, contradiction, attribution spans and temporal eligibility;
resolve disputes before model runs, preserve disagreement and report agreement per label.

Maintain TWO gold layers: construction history (actual dependency in the synthetic scenario) and
observable evidence (what a reader could establish from exposed material). Opaque derivatives may
have known construction parents while observational labels remain unknown. Systems never receive
generation lineage, gold fields, role names, future text or hidden availability labels.

A custodian independent of method tuning seals test artifacts and SHA256 manifest; implementation
owner sees development and validation only. If no custodian is available, do mechanism development
only and do not claim held-out validation. Register all exclusions before running. Invalid spans or
contradictory scenario metadata invalidate the whole matched family, with reason and denominator;
no result-based exclusions. Replace only before unblinding, otherwise report reduced sample size.

Every scenario has `scenario_as_of = 2026-11-17T12:00:00Z`. Availability witnesses in the simulation
are server release schedules, separate from source dates and actual execution collection times.
Future content is absent from the fetchable snapshot and scoring inputs. Missing or contradictory
availability witnesses are ineligible for historical evidence with an explicit unknown status;
retain them only in diagnostic outputs. Event times and declared dates remain source assertions.
A second, later cutoff is a separately scored scenario, never a repair of the earlier score.

The immutable run manifest must include corpus/file hashes, split map hash, registration commit,
implementation SHA, dependency lock hash, algorithm/config digests, model/tokenizer revisions and
weight hashes, generation/scoring seeds, hardware, language, all budgets, source-policy version,
cutoff and availability witness hash. Seeds: generation 1701, splits 1702, random rankings 1703,
bootstrap 1704. No model API or live web source is needed for V0; any future provider needs approval.

## V0 correctness and usability acceptance

Use a private demo fixture for these checks. Replay a pinned projection, open each selected quote
in context, and exercise missing, invalid and newly bound configurations. Require identical output
on exact replay, correct scope after correction or withdrawal, and the documented diagnostic for
each configuration failure. In a walkthrough, the reader must be able to locate the source span,
identify the observed overlap, distinguish collection occurrences from original publications, and
point to the open evidence requirement. Record any task the reader cannot complete. This is demo
acceptance. Product effectiveness needs the separate user study described below.

Experiments A and B govern advancement of proposed extensions. Mark provenance detection and
semantic stance metrics inapplicable to V0 and omit V0 from their pass/fail comparisons.

## Experiment A: V1 false corroboration

H-A: claim-scoped observable provenance with explicit unknown reduces unsupported assertions of
multiple lineages relative to counting/clustering, while retaining useful decisions when evidence
of distinct sourcing exists. Compare the smallest V1 detector with the baselines below.

All methods receive identical acquired evidence, so acquisition cannot explain differences.
Each event family supplies ten matched scenarios, each with five report documents unless noted:

| Variant | Construction and observable evidence | Required interpretation |
|---|---|---|
| Exact | One original + four exact copies at different URLs | One constructed lineage. The collector observes matching text at five URLs. |
| Edited | Original + four light edits; vary whether attribution survives | Dependence when evidenced; otherwise unknown, never four new confirmations |
| Multilingual | Original + four translated/paraphrased derivatives | Same history; semantic similarity alone insufficient to establish direction |
| Press release | Five outlets cite one named release; release is an additional candidate | Shared upstream for the scoped claim, not outlet independence |
| Separate sourcing | Five independently authored reports with distinct measurement IDs/methods | Five documented lineages; hidden real-world independence still not asserted |
| Opaque | Five differently worded reports, no reliable upstream evidence | Unknown; number of connected components is not lineage count |
| Mixed stance | Support and denial with matched entities/event scope | Preserve both; contradiction does not imply maliciousness |
| Temporal | Source-date conflict and independently manipulated availability/event time | Exclude unavailable content; preserve unresolved chronology |
| Quoted denial | Claim quoted only to reject it; match lexical overlap to support case | Contradiction/mention in context, never quote-only support |
| Other event | Similar vocabulary, different place/date/entity | No claim support or contradiction without event alignment |

Baselines: document count; registrable-domain count (pinned suffix list); exact whole-text equality
plus existing shared-text grouping; lexical token 5-shingle Jaccard clustering; E5 cosine clustering;
provenance-aware rules with unknown. Similarity thresholds selected only on development from
Jaccard {0.5,0.7,0.9}, cosine {0.8,0.9,0.95}; validation selects one configuration, tie goes to simpler.
Connected components in naive clustering are intentionally tested as a flawed lineage proxy;
report chaining errors. Claim-level provenance uses directed attributed edges and explicit
observation IDs, not transitive closure over all citation/similarity edges.

Use a common relation reader for all count/cluster comparisons so provenance quality is isolated.
Run an oracle-stance mechanism track and a fully predicted track separately. In the oracle track
supply gold stance only, never provenance. Use the same human-selected claim spans across strategies.

### Metrics and decision rules

Primary false-corroboration rate (FCR): fraction of eligible scenario/claim evaluations that assert
at least two separately documented supporting lineages when observable gold does not warrant
that assertion. All eligible cases remain in denominator, including abstentions. Also report FCR
conditional on non-abstention and decision coverage. Report construction-history overcount separately;
it diagnoses hidden copying but must not penalize correct epistemic unknown as a factual error.

Provenance pair precision/recall/F1: predicted same-lineage pairs against observable same-lineage
pairs; unknown is neither a negative nor a singleton cluster. Report coverage of known pairs and
false merges of distinct documented pairs. ARI only on fully labelled equivalence partitions in
exact/known-lineage cases, never on overlapping multi-source graphs. Directed parent-edge P/R is
separate from clustering. Lineage-count MAE and signed error use cases with fully observable gold;
report collection occurrences and distinct observed URLs separately. Unknown abstention: recall of unknown cases and
precision of unknown predictions, plus false abstention rate on known provenance. Stance has
per-class support/contradiction precision/recall and macro-F1 with abstentions counted as misses.

An unknown-only model has FCR zero but known-case coverage zero. It fails. Report all denominators,
confusion matrices and strata (exact, edited, multilingual, common upstream, distinct, opaque).
Report claim entity/polarity/date/quantity preservation errors separately from stance errors.

Proposed research thresholds for advancing V1

- At least 10 percentage-point paired absolute FCR reduction versus exact/shared-text baseline,
  with 95% interval lower bound above zero; superiority over count/domain alone is insufficient.
- Known-case decision coverage at least 70%; distinct-lineage recall at least 80%; false merges at
  most 5%; unknown-case abstention recall at least 90% and unknown precision at least 80%.
- Support AND contradiction precision at least 90% and recall at least 70% for a semantic extension.
- Zero unavailable-evidence uses, cross-investigation citations or unresolved span mismatches.

Reject or simplify the V1 extension if any applicable gate fails. No improvement over exact clustering means no
justification for the richer detector. A wide interval is inconclusive, not success. Frequent
false independence, collapse of separate measurements or confident opaque-source labels blocks release.

## Experiment B: marginal evidence under fixed budgets

H-B: provenance-aware selection gains useful evidence per fetch beyond hybrid retrieval and MMR.
This tests marginal investigation value, not PR #44's acquisition recall. Use the same split groups,
but a separate bank of candidate documents and requirement labels so A tuning cannot inspect B test.
Each case has one seed and 20 candidates, containing duplicates, denials, primary observations,
date witnesses and irrelevant/out-of-policy controls. All strategies see the same initial candidate
IDs, metadata, permitted status and release schedule. A static replay transport reveals bodies only
after a charged fetch. No strategy may precompute body embeddings or provenance of unfetched pages.
The seed is charged as one page; budgets are 4, 8 (primary), 12 total page attempts, 30 total HTTP
requests, 2 MiB transferred and 10 seconds collection time. Stop at the first exhausted budget.
Robots, feed, redirects and failures count; per-response limits inherit the pinned policy. These
experimental ceilings never widen production defaults. Record unused budget and early stops.

Strategies (same passage extraction and frozen relation reader):
1. B0: current 0.20 lexical discovery gate/frontier with BM25 downstream, pinned baseline SHA.
2. H: identical candidate pool, hybrid lexical/E5 metadata ranking via RRF with k=60, no gate.
3. M: H with MMR, lambda=0.7, cosine redundancy on available metadata; rerank after every fetch.
4. P: H, demote candidates only when available metadata or collected citations explicitly establish
   same claim-specific upstream as selected evidence; preserve unknowns; no body oracle.
5. G: P plus a priority tier for a candidate explicitly referenced by an open requirement (e.g. an
   uncollected cited document); otherwise P order. Include only if development shows valid triggers.

For P demote known duplicate candidates behind equally relevant unknown candidates (same relevance
quintile); do not discard. G priority applies within the same quintile and never bypasses policy.
Tie-break by canonical candidate ID. Pin quintile calculation on the fixed candidate set. No inferred
truth/confidence or gold facet labels enter acquisition. A separate oracle-provenance upper bound
may diagnose headroom but cannot qualify for advancement. Ranking after acquisition is scored
separately to expose acquisition versus passage-classification errors.

Gold useful units are unique, pre-annotated claim facets, contradiction pairs, observed lineage IDs,
temporal conflicts identified/resolved, and requirement predicates satisfied. Report each count,
coverage and marginal gain at each fetch. Primary outcome: satisfied requirements per charged page
attempt at budget 8; denominator includes seed, failed and redundant attempts. Secondary utility:
unique eligible useful units per attempt, reporting its components so arbitrary weighting cannot
hide regressions. Generated explanations, new URLs and reworded facts earn no units. Never count
five copies as five event observations. Contradiction discovery requires enough context to identify
both incompatible assertions, not just fetching one keyword-bearing page.

Report HTTP requests, bytes, cold/warm p95 latency, model scoring calls/tokens/cost, redundant fetches,
incorrectly demoted/discarded useful documents and all sufficiency-axis transitions. Three runtime
repetitions estimate timing, not three independent accuracy observations. Count preparation cost
separately; no free model loading/cache advantage for an arm.

Negative controls: seeded random ranking (10 permutations); M with redundancy penalty disabled;
P/G with provenance labels shuffled within family/language; title-only metadata; short claims;
cross-language paraphrases; out-of-policy bait; unavailable-before-cutoff evidence. Run every
control on every applicable family and identify applicability in advance. Shuffled labels should
remove the provenance advantage; if they do not, investigate confounding before claiming mechanism.

Advancement: P or G must improve satisfied requirements per fetch over BOTH H and M by at least
0.10 absolute, paired 95% lower bound above zero, without losing more than 5 percentage points of
contradiction or distinct-lineage coverage. Require warm p95 no more than 2x M, no extra fetch/HTTP/
byte allowance, and zero policy/cutoff leaks. Failure means retain H or M after its own validation;
no adaptive selector ships for the hackathon merely because it beats B0. G must beat P under the
same gate to justify gap adaptation. Budget 4/12 are sensitivity, not alternative winning endpoints.

## Statistics, reports and reproduction

Unit of resampling is the independent author/template family group, not article/pair/variant/run.
Report matched per-family differences, mean/median, raw numerators/denominators and 95% percentile
cluster-bootstrap intervals (10,000 resamples, seed 1704). Treat scenario variants/languages as
within-family repeated measures. For A primary comparison and B primary comparisons use paired
permutation tests across independent groups, Holm correction within each experiment. Report effect
sizes even when p-values are uninformative. Twenty-four test families are a feasibility choice, not
a power guarantee; document a development-only minimum-detectable-effect analysis before freezing.
Do not increase test size after inspecting results. Keep minority strata visible; no pooled success
can override a safety violation. Zero observed errors does not establish zero population risk.

Raw JSONL: manifest ID, family/template group, scenario, split, language, strategy, seed, cutoff,
input hashes, ordered candidates/scores, decisions with evidence available at decision time, fetch
trace/cost/stop reason, exact predicted records, gold references (scoring output only), per-metric
numerators/denominators, abstentions/errors and runtime. Preserve failures and aborted runs.

Proposed future CLI contract, NOT existing commands and not run by this PR:

```sh
python -m civiscope_api.evaluation.evidence_ledger validate --manifest ledger-manifest.json
python -m civiscope_api.evaluation.evidence_ledger run --experiment A --split validation --manifest ledger-manifest.json --out results/A
python -m civiscope_api.evaluation.evidence_ledger run --experiment B --split validation --manifest ledger-manifest.json --out results/B
python -m civiscope_api.evaluation.evidence_ledger score --manifest ledger-manifest.json --out results
```

Before test, replace the proposal with an implemented, tested CLI, frozen manifest hashes and signed
off registration commit. Custodian executes the same commands with `--split test` once after approval.
Missing model revisions or dirty protocol/source trees must fail startup. No runnable test command
or test content is supplied here. Reviewer checks harness leakage guards and scoring on development.

These are mechanism tests. They do not establish citizen comprehension, trust, retention, accuracy
in the wild or democratic benefit. A later product study should randomize a ledger versus existing
evidence reader on matched tasks, measuring correct interpretation of independence, unresolved gaps
and useful contributions, with participants independent of the implementation team. Rehearsals are
not such a study and generated explanations are not a proxy for usefulness.
