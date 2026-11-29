# Investigation Intelligence V2

29 November 2026. Branch `research/investigation-intelligence-v2` from main `e2427b8`, opened as
a draft PR (not merged, nothing deployed). Development data only: the nine train families and Salah's bench_20. `ville_a` was never
read, loaded or scored, and every loader refuses it.

## Short answer

- **The strongest improvement with enough evidence is claim-anchored ranking.** We take the
  report's headline and lead sentences as E5 queries over `conservative_dom` content, then BGE-v2-m3
  reranks the top 20 (claim, passage) pairs.
  - Against the frozen BM25 baseline, pooled recall@5 of decision-relevant pages goes from 0.49
    to 0.77 (+0.27 [+0.21, +0.34], 26 of 29 families better).
  - nDCG@5 goes from 0.17 to 0.79, and pages from other stories in the top 5 from 1.3 to 0.24.
  - It is built as an opt-in, ranking-only `RETRIEVAL_MODE=claims`. Defaults do not change.
- **Better ranking does not change the evidence requests.** The request rules never read the
  ranking: every provider produced exactly the same requests in all 9 end-to-end families. So
  ranking makes review faster. It does not change what Civiscope asks for.
- **What would change an investigation is claim-level stance, and it is not ready.**
  - The registered design (S6) beats today's `verified` on macro-F1 (+0.28 [+0.22, +0.34]) and
    finds 17 of 20 quote-only denials where `verified` finds none.
  - But it makes more false supports, not fewer (H3, 14 vs 7, not significant).
  - The best variant (S9) has the same false support as `verified` and surfaces contradictions
    BM25 never shows (6 of 18 on the real path, none false). It was chosen after looking at these
    same families, though.
  - It also costs 8.6 to 14.5 s per investigation on CPU, against a 10 s budget.
- **On the real worker path the ranker fits on the Mac:** 1.4 to 1.6 s p50, no timeouts at
  10 s, 1.8 to 2.5 GB for the child, and identical output across runs. A forced timeout falls
  back correctly but makes the next job reload the models. The linux/amd64 2 and 4 vCPU numbers,
  which decide anything, are not measured yet.
- **Similarity is not corroboration, and the numbers show it.** Calling the 3 most similar pages
  "support" gives 48 to 72 false supports, whatever the ranker.
- **Reuse.** We reused Salah's bench_20 generator, pinned BGE revision and model comparison
  (#47, PR #107) instead of repeating them. We read the CPU numbers through Ilias's container
  measurements (#102).

Section 6 has the prioritised proposal. Section 7 lists what was not done.

## 1. What we have today (audit)

### Retrieval

- **Default:** `RETRIEVAL_MODE=bm25`, `BM25Baseline` (bm25s Lucene, `1.0-k1.2-b0.75-c1200-o200-tall`),
  with `RETRIEVAL_PASSAGE_FILTER=none`. The whole reported page is the query: every seed chunk is
  scored against every chunk, and each page keeps its best pair. Everything it returns is
  `topical_similarity` with an unnormalised BM25 score. This is the frozen baseline (B0) below.
- **Opt-in:** `e5` (multilingual-e5-small, pinned `614241f6`) and `verified` (e5 plus mDeBERTa XNLI).
  `conservative_dom` (#99) drops chrome passages through the structure sidecar without touching
  text or offsets.
- **Measured before (train_9):** in-family nDCG@5 is 0.2616 for B0 and 0.6984 for `e5` +
  `conservative_dom`, and cross-language@5 goes from 0/9 to 9/9 (+0.4368 [+0.3376, +0.5437],
  p = 0.0039). E5 needs about 1 GB of RSS against about 125 MB for BM25. On a 2-vCPU linux/amd64
  container it is over 10 s at 32 pages (Ilias, PR #102).

### Relationship construction

- **Observed:** `observed_relationships` in `acquisition/collector.py` records hyperlinks, and
  `shared_text` for identical passages of 80 characters or more on two different artifacts, keeping
  the longest shared passage per pair.
- **Inferred:** the provider's relationships. Only `verified` can produce `same_assertion` or
  `opposing_stance`.
- **`verified` judges the wrong thing.** It compares two passages (seed best span vs candidate best
  span), averages entailment over both directions and checks a year or "Ville X" pattern. On
  quote-only denials the matched span is the quote, so it said `same_assertion` 22/22 times
  (2026-11-26 investigation, experiment C).
- **The production context check over-fires.** `has_context_mismatch` is true whenever the
  candidate names a year and the report names none. That flags ordinary dated denials.

### Evidence spans

- **Validity is solid.** Every relationship cites `EvidenceSpan`s whose quote must equal the text at
  the offsets, and that holds on every run we have.
- **But the span is a document chunk, not the claim.** Nothing says which sentence of the report
  the evidence is about. A reviewer gets "these two passages are lexically close".

### Gap derivation (`gaps/rules.py`, evidence-request-1)

There are four request kinds:

- **Missing primary source** and **inaccessible document** come from collection outcomes.
- **Conflicting publication date** comes from shared-text passages whose declared dates are more
  than 7 days apart. It is deduplicated by passage text.
- **Insufficient independent corroboration** is always open.

The corroboration request lists `same_assertion` pages with no observed connection as candidates.
So in the default mode it never has a candidate, and in `verified` mode a quoted denial can become
one.

- **Probe:** we replayed each train family through the real collector, BM25 and `derive_requests`.
- **Date requests work:** each family got exactly one, always naming the seed, its syndicated copy
  and the 2019 copy.
- **Shared text was clean:** all observed shared-text relationships quoted article content, with no
  boilerplate.
- **The boilerplate risk is still real, just latent.** The fixtures put every page on its own site,
  so they share no chrome. On a real site, a cookie banner or newsletter box of 80 characters or
  more inside `<main>` survives extraction. It would link every page of that site as "identical
  text" with the report, and could open date-conflict requests on the banner. A unit test now
  reproduces it (`tests/assessment/test_assessment_rules.py`).

### Prior research we reuse instead of repeating

| Work | What we take from it |
| --- | --- |
| Salah, #47 / PR #107 (`2d6f2bb`) | bench_20 generator and specs (run from his commit, not copied), the pinned BGE-v2-m3 revision, the conclusion that BGE-v2-m3 is the best small reranker and that 4B/8B are not worth it, CPU timings (about 4 s for 30 pairs), the XNLI oracle result (AUROC 0.94 to 0.96 but 5/40 supports at threshold 0.5), and the L4 region caveat |
| Salah, PR #31 | `BM25Baseline` and the E5 retriever, used unchanged as the B0 and A2 arms |
| PR #99 | `conservative_dom` and the structure sidecar, used for every V2 arm |
| Ilias, PR #85 (#7) | the system evaluation framing (citation validity, correction invariants); not rerun here |
| Ilias, PR #102 | the linux/amd64 and 2-vCPU timings we use to read our Mac latencies |
| Ilias, #40 / PR #80 | its regex filter is not used (62.7% evidence loss in the 2026-11-26 investigation) |
| 2026-11-26 integration investigation | the bounded-context fix for quoted denials, now part of V2 |

We did not rerun Salah's model comparison (BGE vs Qwen3 0.6B/4B/8B vs mxbai). The question here
is narrower: what BGE adds on the production `conservative_dom` path, what it costs on CPU, and
what has to happen after it so that relevance never turns into "corroboration".

## 2. What we built

Everything is in `apps/api/src/civiscope_api/assessment/`. Production reaches it only through a
new opt-in `RETRIEVAL_MODE=claims`, with these rules:

- It requires `RETRIEVAL_PASSAGE_FILTER=conservative_dom`.
- It refuses to start without E5 and BGE at their pinned revisions in the local cache.
- It is ranking only: every relationship is `topical_similarity`.
- The stance part below runs only from code (`ClaimEvidenceAssessor(stance="research")`), for
  the experiments. No setting reaches it: a test goes through every retrieval mode and passage
  filter and checks that none turns it on, and the worker refuses a provider whose stance is not
  `off` before it prepares anything.
- In research mode the method is named `civiscope-claim-assessor-research` and every
  relationship carries the limitation "Research prototype: the support and contradiction labels
  were tuned on development data and are not validated. Never use them as findings." The ranker
  is `civiscope-claim-ranker` with a `-rankonly` version.
- Defaults are unchanged (`bm25` and `none`), and a test pins both.

- **Claims (`claims.py`).** The headline and up to three lead sentences of the report, each one an
  exact `EvidenceSpan` of the seed. This is deliberately not a model. We keep sentences that end
  like sentences, have at least 5 words and are mostly letters. That last rule came from the first
  e2e run: the ticker line "ALPES/USD : $0.00014 (-99.8%) | Volume 24h" had been taken as a
  claim. On all 29 families, every claim span matches the seed text at its offsets.
- **Claim-to-evidence retrieval.** Each claim is an E5 query ("query: " prefix) against the
  `conservative_dom` chunks of the other pages (1000/150, same as production). BGE-v2-m3 then
  reranks the 20 best (claim, chunk) pairs, each chunk paired with its best claim. The ranking
  arms in section 3 also cover BM25 claim queries and a BM25 + E5 RRF hybrid.
- **Stance (`stance.py`, `assessor.assess_pages`).**
  - For each page we read only its two most relevant (claim, chunk) pairs, with distinct claims.
  - The premise is the matched passage plus its neighbour (bounded context, capped at 1200
    characters), with any quote of the claim replaced by « […] ».
  - The XNLI model gives entailment and contradiction, read with the production thresholds
    (0.5 and 0.6, not tuned).
  - A page with both a support pair and a contradiction pair never counts as support.
  - Context gates turn a support into "insufficient" when the page was published more than 7
    days before the report, names only other years, or shares no proper noun with the claims.
- **Independence (`independence.py`).**
  - Copies of the report are found by observation, with no model involved: content-only shared
    text from the collector, plus 5-word-shingle near-duplicates (Jaccard 0.5 or containment
    0.8). They are grouped transitively.
  - A copy is marked `same_assertion` with an explicit "this is a copy, not a confirmation"
    limitation. It can never be a corroboration candidate.
  - Shared passages that `conservative_dom` classifies as chrome (cookie banners, newsletter
    boxes inside `<main>`) are not treated as copying.
- **Relationships.** One `InferredRelationship` per page. It cites the claim span, the decisive
  passage and the neighbour passage the model read, with `uncalibrated_model_score` and
  limitations that say what `same_assertion` does and does not mean.
- **Copies are never `same_assertion`.** A copy is always `topical_similarity` with the copy
  limitation, because the gap rules would list a shingle-only near-duplicate (no observed link)
  as a corroboration candidate. We caught that in our own first version; a test now covers it.

### Wrong turns (kept because they matter for reading the results)

- **The first stance aggregation was wrong.** It took the maximum contradiction over every claim
  x chunk pair, so in 4 of the 9 train families the syndicated copy of the report came out as
  `opposing_stance` (9 of 18 opposing verdicts were false). Three bugs combined:
  - the ticker line taken as a claim (above);
  - a straight-quote mask that matched across two separate quotes and masked the copy's own
    wording;
  - the max over all pairs, which finds some pair that XNLI calls a contradiction (0.95 for
    "n'a rien d'une correction" against an unrelated headline chunk).
- **How we fixed them.** We fixed all three before the 29-family run: top-2 distinct-claim pairs
  per page, copies decided by observation, and a mixed page is never support. So the stance
  design was debugged on train data and is not a blind test.
- **S7, S8 and S9 came after looking at results.** S7 (relevance gate) was added after a
  two-family smoke run showed contradictions on a login wall. S8 and S9 were added after the
  first full run (section 3). We report them as hypotheses. The registered comparisons H1 to H3
  use S6.

## Method

- **Data.**
  - train_9: 9 families, 72 pages.
  - bench_20: 20 families, 200 pages, generated by Salah's own `materialize_benchmark_corpus`
    at `2d6f2bb`.
  - Each family's role labels come from its manifest (train_9) or `BENCH_GT_RELATIONS` (bench_20).
    Support = syndication or a paraphrase. Contradict = denial, quote-only denial or opposing
    cause. The date-shifted copy, the different-place story, the mechanism dispute and the login
    wall are "insufficient" for the three-class stance score.
- **Two retrieval settings.**
  - In-family: the seed against its own family, what one investigation sees.
  - Pooled: the seed against every other page of its corpus (71 or 199 pages). This is the
    harder setting, because pages from other families are distractors.
- **Registered hypotheses.**
  - H1: pooled recall@5 of decision-relevant pages, A6 vs B0.
  - H2: per-family stance macro-F1, S6 vs production `verified` (S1).
  - H3: per-family false-support count, S6 vs S1.
- **Statistics.** Paired at family level, 29 pairs. Bootstrap 95% CI (10,000 resamples, seed 42),
  sign-flip test (Monte Carlo, 200,000), Holm over H1 to H3. Everything else is a secondary
  comparison with an unadjusted p-value, so it should be read as descriptive.
- **Negative controls.** "Top 3 most similar pages are support" for B0, A2 and A6. This is
  exactly the "similarity as corroboration" shortcut the brief rules out, and it shows what that
  shortcut would cost.
- **Not done.**
  - No claim-level human labels (labels are page-level roles).
  - No new development families.
  - No GPU.
  - No linux/amd64 run of V2 yet: our latency numbers are from an M-series Mac, read through
    Ilias's container measurements. The full-pipeline harness for his 2 and 4 vCPU run is in
    section 5.
  - ONNX Runtime came later, once installing it in a separate environment was approved
    (section 5).

## 3. Component results (29 development families)

Results file: `docs/evaluation/results/investigation-intelligence-v2-2026-11-29/quality.json`.
Deltas are paired family-level means with bootstrap 95% CIs.

### Retrieval: which pages a reviewer sees first

"Decision-relevant" means a page that supports or contradicts the report. "Off-family" counts
pages from other stories in the top 5 (pooled setting only).

The manifests label the syndicated copy as support, so it counts as decision-relevant. That
could inflate a ranker that puts copies first. Each family has only one syndicated copy, though,
and the number of distinct copy groups among the decision-relevant pages in the top 5 also goes
up (in-family 2.93 for B0, 3.76 for A6). So the gain does not come from the copy alone.

| Arm | Pooled nDCG@5 | Pooled recall@5 | Pooled recall@10 | Pooled contra@5 | Pooled cross-lang@5 | Pooled off-family@5 | In-family nDCG@5 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| B0 BM25, whole seed (production) | 0.167 | 0.493 | 0.597 | 1.000 | 0.035 | 1.345 | 0.248 |
| A1 BM25 + `conservative_dom` | 0.176 | 0.491 | 0.621 | 0.966 | 0.069 | 1.379 | 0.267 |
| A2 E5 + `conservative_dom` (today's opt-in) | 0.504 | 0.705 | 0.835 | 0.966 | 0.862 | 0.724 | 0.587 |
| A3 E5, claim queries | 0.696 | 0.726 | 0.922 | 0.931 | 0.552 | 0.448 | 0.735 |
| A3b BM25, claim queries | 0.567 | 0.588 | 0.795 | 0.931 | 0.138 | 0.621 | 0.584 |
| A4 hybrid RRF (A3 + A3b) | 0.608 | 0.619 | 0.888 | 0.966 | 0.172 | 0.621 | 0.617 |
| **A6 E5 claims + BGE fp32, top 20** | **0.793** | **0.767** | **0.936** | 0.897 | 0.931 | **0.241** | **0.807** |

- **H1 (registered).** A6 vs B0, pooled recall@5: +0.274 [+0.207, +0.343], p < 0.0001 (Holm),
  26 families better, 2 tied, 1 worse. It holds on each corpus alone: train_9 +0.417
  [+0.306, +0.528], bench_20 +0.210 [+0.140, +0.280].
- **A6 vs today's opt-in A2.**
  - Pooled nDCG@5 +0.289 [+0.211, +0.368].
  - Off-family pages in the top 5 −0.48 [−0.86, −0.10].
  - Recall@5 +0.062 [−0.016, +0.145], which is not significant. So BGE mostly reorders what E5
    already found and pushes other stories out of the top 5.
- **Claim queries vs whole-page queries.**
  - Claims as queries help E5: A3 vs A2 pooled nDCG +0.19.
  - With BGE on top, claim queries also beat Salah's seed-passage pool shape: A6 vs A5,
    in-family nDCG@5 +0.063 [+0.029, +0.098].
  - On their own, claim queries lose some cross-language recall (A3 0.55 vs A2 0.86). BGE
    gets it back (0.93).
- **The hybrid does not help here.** Adding BM25 claim queries by RRF (A4) pulls cross-language
  recall down to 0.17, because lexical matches in the report's language outrank the translation.
  On these bilingual families, dense alone is better. We did not try a weighted fusion.
- **Pool size.** In-family nDCG@5 is 0.767 at 10 pairs, 0.807 at 20 and 0.809 at 30, so 20 is
  enough.
- **INT8 vs fp32.** The rankings match: in-family nDCG@5 0.807 vs 0.807, recall@5 0.809 vs
  0.807, 27 families tied. But on this Mac INT8 is slower, so it buys nothing (section 5).
- **The one regression.** Contradiction@5 goes from 1.000 (B0) to 0.897 (A6) pooled: 3
  families (`pluie_oiseaux`, `v2_07_forage_lithium`, `v2_09_bibliotheque_ia`) lose their denial
  from the top 5. For two of them it is still in the top 10. BGE scores a flat denial as less
  relevant to the claim than a paraphrase. Section 4 shows the same effect much more strongly.

### Stance: what the system says about each page

Three classes per page: support, contradict, insufficient. Totals are over 29 families, with
49 eligible corroborations (paraphrases that do not copy the text) and 58 contradicting pages.

| Arm | Macro-F1 | Support found | False support | of which quote-only denials | Contradictions found | False contradictions | Corroboration hits | False corroboration |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| S0 BM25 (topical only) | 0.203 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| S1 production `verified` | 0.319 | 11 | 7 | 3 | 23 | 61 | 10 | 4 |
| NC "top 3 similar = support" (B0) | 0.258 | 15 | 72 | 20 | 0 | 0 | 13 | 57 |
| NC "top 3 similar = support" (A6) | 0.356 | 39 | 48 | 16 | 0 | 0 | 10 | 19 |
| S2 claim-matched chunk only | 0.371 | 43 | 52 | 16 | 23 | 57 | 17 | 24 |
| S3 + bounded context | 0.441 | 38 | 31 | 2 | 41 | 61 | 26 | 15 |
| S4 + quote masking | 0.443 | 38 | 30 | 1 | 42 | 61 | 26 | 14 |
| S5 + context gates | 0.517 | 38 | 13 | 1 | 42 | 61 | 26 | 11 |
| **S6 + copies by observation (registered)** | **0.603** | 55 | 14 | 1 | 42 | 59 | 26 | 11 |
| S7 + BGE relevance gate (post-hoc) | 0.643 | 53 | 6 | 1 | 19 | 11 | 24 | 4 |
| S8 S6 + gates on contradictions (post-hoc) | 0.655 | 55 | 14 | 1 | 41 | 40 | 26 | 11 |
| S9 S8 + relevance gate on support only (post-hoc) | 0.665 | 53 | 6 | 1 | 41 | 40 | 24 | 4 |

- **H2 (registered).** S6 vs production `verified`, macro-F1: +0.284 [+0.224, +0.342],
  p < 0.0001 (Holm), 28 of 29 families better.
- **H3 (registered) went the wrong way.** False support, S6 vs `verified`: 0.48 vs 0.24 per
  family, +0.24 [−0.03, +0.55], p = 0.20. It is not significant, but the point estimate is
  worse.
  - S6 finds five times more support (55 vs 11), and its 14 false supports are denials,
    opposing causes and disputes that agree on the event but not on the rest.
  - Production `verified` makes few false supports mostly because it rarely says support at all.
- **The negative controls answer "is similarity corroboration?"** No. Calling the 3 most similar
  pages support gives 48 to 72 false supports, whatever the ranker. Even the best ranking (A6)
  puts 16 quote-only denials in its top 3.
- **Which ablation steps matter.**
  - Bounded context: false support −0.72 per family [−1.03, −0.38], and quote-only denials
    taken as support drop from 16 to 2. This matches experiment C of 26 November.
  - Context gates: −0.59 [−0.83, −0.38], mostly the 2019 copy and the other-place story.
  - Copies by observation: support found from 38 to 55, because syndicated copies no longer
    depend on XNLI.
  - Quote masking adds nothing measurable once bounded context is in.
- **The relevance gate is not neutral about stance.** Gating every verdict on BGE ≥ 0.5 (S7)
  removes the login-wall and other-place false contradictions, but 24 of 29 denials also fall
  below 0.5. Contradictions found go from 42 to 19.
- **S9 is the best stance design here, but post-hoc.** It gates support only on relevance, and
  applies the place and year gates to contradictions too. Against `verified`:
  - same false support (6 vs 7);
  - contradictions found 41 vs 23;
  - false contradictions 40 vs 61;
  - corroboration hits 24 vs 10, with the same 4 false corroborations.

  Each of those choices came from reading S6's errors on these families, so this is a
  hypothesis for fresh families and not a result.
- **What S9 still gets wrong.**
  - Login walls read as contradictions (14 of 29).
  - Mechanism and quantity disputes as contradictions (12 of 20). These are arguably real
    disputes, so the label is debatable.
  - Same-language paraphrases as contradictions (6 of 20).
- **Pooled, top 10 pages per seed.**
  - S9 never says support for a page from another story (0 of 54 supports).
  - It says contradict for 14 off-family pages across the 29 seeds. S6 did that 78 times.
- **Claim spans are exact on all 29 families.**
- **Copies.** Copy grouping found all 58 copies (syndication plus the date-shifted copy) with no
  false groupings. The fixtures' copies share passages word for word, so the near-duplicate
  path is never what decides here.

## 4. Does it make the investigation more useful? (end to end, 9 train families)

Section 3 measures components on pages we hand to the models. Here each train family goes
through the real path instead:

- fixture collector (only what it actually reaches);
- `analyze` with the provider anchored on the seed;
- `assemble_investigation`;
- the unchanged evidence-request rules (`derive_requests`, evidence-request-1).

Only the database is left out. Results file: `e2e.json`.

| Provider | Cited spans | Invalid spans | Contradictions surfaced (of 18 collected) | False `opposing_stance` | False `same_assertion` | Corroboration candidates (hits / false) | Duplicate requests |
| --- | --- | --- | --- | --- | --- | --- | --- |
| B0 BM25 (production) | 177 | 0 | 0 | 0 | 0 | 0 / 0 | 0 |
| V2 S6 (registered) | 202 | 0 | 7 | 2 | 6 | 0 / 0 | 0 |
| V2 S7 (relevance gate) | 184 | 0 | 1 | 0 | 3 | 0 / 0 | 0 |
| V2 S9 (post-hoc best) | 202 | 0 | 6 | 0 | 3 | 0 / 0 | 0 |

What this says, in order of how much it matters:

- **The evidence requests do not change at all.** Every provider produces the same requests in
  every family. Basically, the rules read collection outcomes, observed relationships and
  `same_assertion`, never the ranking. So everything in the retrieval table changes what a
  reviewer reads first, and nothing about what Civiscope asks for. That is the clearest
  difference between component metrics and investigation usefulness in this work.
- **Corroboration is limited by collection, not assessment.** The collector reached only 2 of
  the 9 multilingual paraphrases, the only eligible corroborations in train_9. V2 did not mark
  either as support, so no arm has a corroboration hit. On bench_20, where all pages are given,
  S9 gets 24 of 49. The difference is collection coverage.
- **The observed-connection rule protects corroboration.** S6 calls 6 denial or opposing-cause
  pages `same_assertion`. None became a corroboration candidate, because they link to the
  report and the gap rules exclude connected pages. A reviewer would still see a wrong
  `same_assertion` on the relationship. That is why the copy path now emits
  `topical_similarity`: a shingle-only near-duplicate has no observed link and would not be
  protected.
- **Contradictions are the real gain.** BM25 never says `opposing_stance`, so today a denial is
  just one more "topically similar" page. S9 surfaced 6 of the 18 collected denials and opposing
  causes, with no false ones. That is the one place where V2 changes what an
  investigator would conclude.
- **Citation validity holds.** All 202 cited spans match their artifact's text at the stated
  offsets, including the claim spans and the neighbour passages the model read.
- **Opposing causes show that page-level verdicts are the wrong unit.** An opposing-cause page
  agrees the event happened and disputes why. For the headline it is support, and for the cause
  sentence it is a contradiction. V2 already scores claim by claim, then collapses to one verdict
  per page because the contract has one relationship per (source, target, type, method). That is
  a contract question for later (section 6).

## 5. Latency, memory and cost (CPU)

`latency.json`. Each configuration runs in its own fresh process and times
`ClaimEvidenceAssessor.related` on each train family's own pages (7 to 9 pages, what one
investigation analyses). Memory is the peak RSS of that process.

**Read these as upper bounds.** The Mac (Apple Silicon, torch 2.15.0) was not quiet: load
average was 18 to 21, with a Docker VM using about 1.8 cores that is not part of this work. One
investigation's 20 BGE pairs took anywhere from 1.7 to 11 s depending on the family and the
moment.

| Configuration | p50 per investigation | Max | Over the 10 s analysis timeout | Peak RSS |
| --- | --- | --- | --- | --- |
| BM25 (production) | 5 ms | 90 ms | 0 / 9 | about 125 MB (#102) |
| Ranking only, fp32, 8 threads | 3.1 s | 11.2 s | 1 / 9 | 1.8 GB |
| Ranking only, fp32, 2 threads | 2.8 s | 12.8 s | 2 / 9 | 1.9 GB |
| Ranking + S9 stance, fp32, 8 threads | 8.6 s | 13.8 s | 4 / 9 | 3.0 GB |
| Ranking + S9 stance, fp32, 2 threads | 14.5 s | 23.9 s | 8 / 9 | 2.0 GB |
| Ranking + S9 stance, INT8 BGE, 8 threads | 11.2 s | 14.9 s | 5 / 9 | 3.0 GB |
| Ranking + S9 stance, INT8 BGE, 2 threads | 24.4 s | 33.7 s | 9 / 9 | 3.0 GB |
| Ranking (top 10) + S9 (1 pair per page), fp32, 2 threads | 10.0 s | 12.8 s | 4 / 9 | 1.7 GB |

Per investigation (median) that is 30 E5 texts, 20 BGE pairs and 8 XNLI pairs. Model loading
takes 7 to 14 s per process, then the warm-up. Both happen once in `prepare`
(`PREPARE_TIMEOUT_SECONDS = 180`), outside the 10 s analysis budget
(`ANALYSIS_TIMEOUT_SECONDS`, `worker.py`).

What I take from it:

- **Ranking only fits the budget on this Mac at the median but not every time.** BGE is most of
  the cost (about 2 to 2.6 s for 20 pairs when the machine is calm, in line with Salah's 4.0 s
  for 30 pairs on CPU).
- **Stance does not fit.** XNLI adds 3.5 to 11 s at 2 threads. Even the cheapest stance setting
  is at the timeout. Running it inside the synchronous analysis is not an option.
- **INT8 dynamic quantization is a loss on this machine.** The rankings are identical, but BGE is
  slower: 5.0 vs 3.2 s at 8 threads, 12.1 vs 4.2 s at 2. qnnpack on arm is slow compared with
  the fp32 Accelerate path. On x86 (fbgemm) INT8 usually helps; not tested.
- **Threads matter less than expected for BGE here.** fp32 BGE barely changes between 8 and 2
  threads, probably because the Accelerate path does not follow torch's thread count. XNLI does
  scale (about 1.8x). So "2 threads on the Mac" is not a good stand-in for 2 vCPU on linux/amd64.
- **The production container is probably much slower.** Ilias measured E5 + `conservative_dom`
  alone at 4.14 s p50 for 8 documents on 2 vCPU linux/amd64 (#102), while E5 takes 0.3 to 0.6 s
  per family here. If that ratio holds, even ranking only will not fit 10 s there. That is an
  inference, not a measurement.
- **Money is not the constraint.** Take a 2 vCPU / 4 GiB instance at $0.000024 per vCPU-second
  and $0.0000025 per GiB-second (Cloud Run list prices as I remember them; check before
  budgeting).
  - Ranking only: about 5.7 vCPU-s per investigation, so about $0.16 per 1,000 investigations.
  - With stance: about $0.84 per 1,000.
  - BM25: negligible.

  The real costs are the timeout, a 4 GiB instance instead of a small one, and a 7 to 14 s model
  load on each cold start.
- **Not measured:** x86 INT8, a GPU, and the real container (ONNX Runtime is below).

### ONNX Runtime for BGE (added after approval to install it)

`onnx.json` and `onnx-quality.json`. ONNX Runtime 1.32.0, `CPUExecutionProvider` only, in a
benchmark-only overlay (`evaluation/requirements-onnx-bench.txt`, used through
`uv run --with-requirements`). `pyproject.toml` and `uv.lock` do not change.

- **Export.** BGE is exported once with `torch.onnx.export(dynamo=True)` (2,185 MB with external
  data). A dynamic INT8 copy is made by `onnxruntime.quantization.quantize_dynamic` (562 MB).
  Both live in a scratch folder and are never committed. Export plus quantization took 73 s.
- **What is scored.** Exactly the pairs the ranker sends to BGE, the top 20 per family on all
  29 families. Each backend and thread count runs in a fresh process. Load average was 7.5 to 9.

| BGE backend | 8 threads | 4 threads | 2 threads | Peak RSS | Against PyTorch fp32 |
| --- | --- | --- | --- | --- | --- |
| PyTorch fp32 (the candidate) | 1.8 s | 1.7 s | 1.6 s | 1.6 to 2.1 GB | reference |
| ONNX Runtime fp32 | 3.7 s | 5.1 s | 9.1 s | 1.8 to 2.0 GB | max score difference 1.2e-5, page order identical in 29 of 29 families |
| ONNX Runtime INT8 | 1.2 s | 1.7 s | 2.9 s | about 1.2 GB | scores move by up to 0.27 (median 0.17), page order differs in 5 of 29 families, 19 pairs cross 0.5 |

Times are for one investigation's 20 pairs.

- **ONNX fp32 is a faithful export but slower here.** On this Mac, PyTorch goes through
  Accelerate and ONNX Runtime's CPU kernels do not, so this says nothing yet about x86. On
  linux/amd64 the order may well flip, and parity there is what matters.
- **ONNX INT8 is the interesting one, for ranking only.** The scores drift, but the ranking
  barely moves:
  - in-family nDCG@5 −0.004 [−0.028, +0.018], with 25 of 29 families tied;
  - recall@5 −0.007 [−0.021, 0];
  - contradiction@5 and cross-language@5 identical.

  What it buys is memory: about 1.2 GB against 1.6 to 2.1 GB for fp32, and a 562 MB model.
  On this Mac it is not faster than PyTorch fp32 at 2 threads (2.9 vs 1.6 s), but PyTorch's
  Accelerate path does not follow the thread count here, so the 2 vCPU comparison has to come
  from linux/amd64. It is not usable anywhere a BGE threshold matters: 19 pairs cross the
  stance gate's 0.5.
- **INT8 has two different stories.** PyTorch dynamic INT8 on qnnpack keeps the scores but is
  slower. ONNX Runtime INT8 is faster but moves the scores. Neither replaces fp32 without the
  amd64 check.

### The full worker path (Mac reference for the linux/amd64 run)

`pipeline-mac-*.json`, from `evaluation/investigation_intelligence_v2_pipeline.py`. This is
`worker.run_once` without the database:
- fixture collection of each train family;
- the real spawned `AnalysisProcess`, with `prepare` under `PREPARE_TIMEOUT_SECONDS` and
  `investigate` under the analysis budget;
- on a timeout, the worker's own `_fallback_investigation`, then assembly and the request rules.

Each mode runs in its own process. The Mac was calmer than for `latency.json` (load average
7 to 9), so these are lower than the table above.

| Mode | Prepare (model load) | Analysis p50 | Max | Timeouts at 10 s | Child RSS (sampled) |
| --- | --- | --- | --- | --- | --- |
| `bm25` / `none` (production) | 0.27 s | 11 ms | 145 ms | 0 / 9 | 84 MB |
| `claims` / `conservative_dom` | 23.5 s cold, 8.1 s warm | 1.44 to 1.56 s | 2.2 to 2.5 s | 0 / 9 | 1.8 to 2.5 GB |

- **Parity.** Two runs of each mode give the same relationships in the same order, the same
  types, scores identical to 4 decimals and the same requests in 9 of 9 families. `bm25` and
  `claims` give the same requests in 9 of 9, again.
- **What the reviewer sees first changes.** Under `claims`, the first relationship is a copy of
  the report in all 9 families (the syndicated copy in 7, the 2019 copy in 2), carrying the copy
  limitation. Under `bm25` it is the opposing-cause or denial page in 8 of 9. That is the
  copies ranking high, as expected, not an error. Whether the admin view should fold copies is a
  question for its owner.
- **Timeouts, forced with tiny budgets.**
  - At 0.5 s every family times out. At 1.4 s, 6 of 9 time out and 3 finish.
  - The worker returns within 0.07 s of the budget each time.
  - Every fallback carries `RETRIEVAL_TIMEOUT_LIMITATION`, has no inferred relationships and
    gives the same requests as `bm25`. The 3 families that finished at 1.4 s match the
    reference exactly.
  - The cost of a timeout is the model reload for the next job: 5.7 to 11.9 s here. It happens
    in `_prepare_analysis`, before the next claim (`worker.py`), so it delays the queue and not
    the next job's lease. A worker that times out on every job would spend most of its time
    reloading models. That is another argument for (3) in section 6.
- **Memory.** macOS has no peak counter for the child, so these are samples after prepare and
  after each job, and the true peak may be higher. On Linux the script reads `VmHWM` instead.
- **Not measured yet.** The same script on native linux/amd64 at 2 and 4 vCPUs, which is the
  number that decides anything. It is asked of Ilias on #47 with the exact commands. The
  script records the cgroup CPU and memory limits and torch's default thread count, because the
  worker never sets threads and in a CPU-limited container torch may still see every host core.

## 6. Proposal, in priority order

The order follows evidence divided by risk. Production defaults stay `bm25` / `none`
everywhere.

1. **Model-free independence fixes (no models, low risk, do first).** (a) and (b) are now two
   small stacked draft PRs from main, separate from this branch, both off by default:
   - (a) `content_only`: `shared_text`, and so the date-conflict passages built on it, leave out
     passages that `conservative_dom` classifies as chrome. A cookie banner or newsletter box
     inside `<main>` can no longer link two pages as copies. A test reproduces the problem with
     the current rule.
   - (b) `near_copies`: runs of whole sentences of at least 80 characters inside passages are
     compared too, so a copy with one sentence changed is still `shared_text` and the request
     rules already count it as connected. It is still identical wording, never similarity, and
     needs no contract change. This is narrower than the copy groups first proposed (shingle
     near-duplicates, counting corroboration by group): those stay a proposal for the
     evidence-request owner.
   - Replayed on the nine train families through the collector, BM25 and the request rules,
     either option or both changes nothing: same shared text, same requests, same request IDs.
     The fixtures have neither shared chrome nor edited copies, so this shows the options are
     safe on our data, not that they help. Each PR says so.
   - (c) Never mark a copy `same_assertion` (done in the prototype).

   Owners: the backend owner for the activation decision and the method versions, and the admin
   UI and instrumentation owner for whether anything there counts `shared_text`. It changes observed relationships once turned
   on, so neither PR turns it on.
2. **Claim-anchored ranking (prototype built, opt-in).** `RETRIEVAL_MODE=claims` with
   `RETRIEVAL_PASSAGE_FILTER=conservative_dom` runs E5 claim queries and BGE-v2-m3 fp32 over the
   top 20 pairs. Every relationship is `topical_similarity` and cites the claim it matched.
   - It has the strongest evidence here (H1, nDCG, off-family noise).
   - Before anyone enables it: a 2 vCPU linux/amd64 timing with Ilias's #102 harness, and a
     decision on (3).
   - Known cost: BGE ranks some denials lower (3 of 29 families lose the denial from the
     pooled top 5).
3. **Asynchronous enrichment instead of a longer timeout (not built).** Publish the BM25 version
   as today, then run the heavy assessment as a background pass that publishes a later machine
   version with the claim relationships. The 10 s synchronous budget stays as it is. It also fits
   the existing version model: a new version supersedes, nothing is edited in place. This needs
   the worker and orchestration owners.
4. **Claim-level stance (research, not ready).** S9 is the best design we have:
   - on the real path, it surfaced 6 of 18 contradictions with none false, against 0 for BM25;
   - on bench_20 and train_9 it got 24 of 49 corroborations with 4 false, against 10 of 49 for
     today's `verified`.

   But it was chosen on these families, and it still reads login walls as contradictions. It
   needs:
   - fresh development families (never `ville_a`);
   - claim-level labels (#7, #40);
   - a minimum-content gate for login walls and stubs;
   - (3) for latency;
   - a contract decision on per-claim output, because an opposing-cause page supports the event
     and contradicts the cause.

   Until then it stays in code (`stance="research"`), the worker refuses it, and no setting
   reaches it.
5. **More useful evidence requests (not built, needs the evidence-request owner).**
   - (a) A request kind for an unresolved contradiction: when an `opposing_stance` page exists,
     ask for the primary source that settles it.
   - (b) Order requests by whether they block a conclusion: contradiction, then missing primary
     source, then date conflict, then corroboration, then inaccessible document.
   - (c) Group corroboration candidates by copy group.

   Today's rules already produce no duplicates (0 in every run).
6. **Collection coverage for corroboration (acquisition workstream).** The collector reached 2
   of 9 multilingual paraphrases. Better assessment cannot confirm with pages that were never
   collected. Claim-driven discovery queries are the next lever there.

Not recommended, on this evidence:
- the BM25 + E5 RRF hybrid (it costs cross-language recall);
- dynamic INT8 on arm, and ONNX Runtime INT8 anywhere a BGE score threshold matters;
- any BGE relevance threshold as a stance gate;
- using similarity rank as support (the negative controls);
- changing a production default now.

## 7. What is not done or not tested

- **Data and labels.**
  - No held-out evaluation, by design. Every number is on development data that #47 and the
    26 November work had already looked at.
  - No claim-level labels. Page roles are a proxy, and some "errors" (opposing causes,
    disputes) are partly label artefacts.
- **Version-aware assessment.** It covers the publication-date and year gates (the 2019 copy is
  "insufficient" in 28 of 29 families). We did not build anything for several versions of the
  same URL, and the fixtures have none.
- **Ranking.** No weighted hybrid fusion. No cross-encoder other than BGE-v2-m3 (Salah's #47
  comparison stands). CPU work covers threads, pool size, PyTorch INT8 and ONNX Runtime fp32 and
  INT8, on the Mac only.
- **Latency** was measured on a busy Mac, not the container. The linux/amd64 2 and 4 vCPU run is
  asked of Ilias on #47 and not done yet.
- **Process.** This work and the two model-free changes are draft PRs, nothing is merged or
  deployed, and no remote CI was triggered by hand. Locally, the full backend suite against a
  disposable `postgres:17.11-alpine` (the CI image, `CIVISCOPE_REQUIRE_FULL_SUITE=1`) gives
  1224 passed, 2 xfailed, 0 skipped in 806 s. The two xfails are known gaps already marked in the
  suite (GAP-6 admission bound, GAP-3 reviewer rejection of an observed link). Without the
  database the same tree gives 719 passed and 507 skipped, and every skip is waiting for
  `CIVISCOPE_TEST_DATABASE_URL`. So all 507 database tests ran. (An earlier draft said 290
  skipped; that figure was wrong.)

## 8. How to reproduce

Development data only. Every loader refuses `ville_a`, and the scripts name the nine train
families explicitly instead of listing the data folder.

Models, from the local Hugging Face cache only (`HF_HUB_OFFLINE=1` works):
- `intfloat/multilingual-e5-small@614241f622f53c4eeff9890bdc4f31cfecc418b3`
- `BAAI/bge-reranker-v2-m3@953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e`
- `MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7@b5113eb38ab63efdd7f280f8c144ea8b13f978ce`
  (stance research only)

The ML stack is a benchmark-only overlay, never a project dependency:
`evaluation/requirements-v2-bench.txt` (torch 2.15.0, transformers 5.23.0, sentence-transformers
6.3.0) and `evaluation/requirements-onnx-bench.txt` (adds onnxruntime 1.32.0, onnx 1.23.2,
onnxscript 0.7.2). `uv run --with-requirements` builds a separate cached environment.
`pyproject.toml`, `uv.lock` and the image stay as they are. On linux/amd64, add
`--index https://download.pytorch.org/whl/cpu --index-strategy unsafe-best-match` for the CPU
torch wheel.

bench_20 is generated from Salah's code at `2d6f2bb` (PR #107), not copied:

```sh
git fetch origin pull/107/head
UPSTREAM=$(mktemp -d)
git archive 2d6f2bb apps/api/evaluation | tar -x -C "$UPSTREAM"
```

From `apps/api`, one at a time, with nothing else heavy on the machine:

```sh
ML="uv run --offline --with-requirements evaluation/requirements-v2-bench.txt"
OUT=../../docs/evaluation/results/investigation-intelligence-v2-2026-11-29

# tests, no models (stand-in models for the provider tests)
uv run --offline pytest -q tests/assessment tests/investigation

# 29 families: ranking arms, stance ablations, paired tests (about 15 min on an M-series Mac)
PYTHONPATH=. $ML python evaluation/investigation_intelligence_v2.py --upstream "$UPSTREAM" --out $OUT/quality.json

# 9 train families through the collector, analysis, assembly and the evidence-request rules
PYTHONPATH=. $ML python evaluation/investigation_intelligence_v2_e2e.py --out $OUT/e2e.json

# assessor latency and memory, one fresh process per configuration
PYTHONPATH=. $ML python evaluation/investigation_intelligence_v2_latency.py --out $OUT/latency.json

# full worker path per mode (add --reference to compare with another run, --timeout to force one)
PYTHONPATH=. $ML python evaluation/investigation_intelligence_v2_pipeline.py --out $OUT/pipeline-mac-timeout10.json

# ONNX Runtime export, latency and parity of the exact BGE pairs, then the ranking check
ONNX="uv run --offline --with-requirements evaluation/requirements-onnx-bench.txt"
PYTHONPATH=. $ONNX python evaluation/investigation_intelligence_v2_onnx.py --workdir "$(mktemp -d)" --upstream "$UPSTREAM" --out $OUT/onnx.json
PYTHONPATH=. $ONNX python evaluation/investigation_intelligence_v2_onnx.py --quality --workdir <same workdir> --upstream "$UPSTREAM" --out $OUT/onnx-quality.json
```

Full backend suite, as CI runs it, against a disposable database:

```sh
docker run -d --rm --name civiscope-v2-pg -p 127.0.0.1:55437:5432 \
  -e POSTGRES_USER=civiscope -e POSTGRES_PASSWORD=ci-placeholder -e POSTGRES_DB=civiscope_test \
  postgres:17.11-alpine
CIVISCOPE_TEST_DATABASE_URL=postgresql://civiscope:ci-placeholder@127.0.0.1:55437/civiscope_test \
  CIVISCOPE_REQUIRE_FULL_SUITE=1 uv run --locked --extra hosted pytest -q
docker stop civiscope-v2-pg
```

The opt-in mode, never a default:

```sh
RETRIEVAL_MODE=claims RETRIEVAL_PASSAGE_FILTER=conservative_dom
```
