# Discovery recall protocol (#39)

Registered 17 November 2026, before any training-family experiment. Code base: `main` at
`b974cc1`. Corpus: `data/synthetic` tree `ad87eee` (last changed by #32, `479c7b4`).

This file is the pre-registration. It is committed and pushed before the harness runs on the
training families, and every result file records the commit of this file. Changes made after
that point go in the amendments section at the end, with the date and the reason, and say
whether any result had been seen.

## Question

The collector fetches a feed or index item only if at least 20% of the words in its title,
description and URL also appear in the seed's vocabulary (`MIN_DISCOVERY_RELEVANCE = 0.2` in
`acquisition/collector.py`). Hyperlinks are never filtered. A page in another language scores
close to 0 even when it says the same thing as the seed, so it is never fetched and retrieval
never sees it.

We want to know, under a fixed fetch budget:

1. how often the current gate drops the gold `same_assertion` page (the English paraphrase) on
   the training families;
2. whether bounded exploration or multilingual candidate ranking gets it back without losing
   the other gold pages or spending the budget on unrelated pages;
3. which variant, if any, goes to the single held-out run on `ville_a`.

Acquisition is the thing measured here. Retrieval ranking is measured separately on what was
acquired, and stance classification is not measured at all (see the metrics section).

The production default does not change in this work, whatever the results. A default change
would need the held-out result and a separate team decision in its own PR.

## What we saw before registering

So the reader can judge how blind this is:

- PR #34 reported that on `boue_bleue_toxique` the gate skipped `english_paraphrase` and
  `source_cassee`. We reproduced it today through the unchanged checkpoint path
  (`collect_corpus`, checkpoint budget): status `complete`, stop `frontier_exhausted`, 6 pages,
  1 discovery request, 6 robots.txt requests, 13 HTTP requests, 21,461 bytes. The paraphrase
  feed item scored 0.1538 and `source_cassee` 0.1429, both under 0.20. Same numbers as #34.
- We read the eight training manifests and feeds to design the conditions: roles, gold
  relations, the link graph and the feed items. In all eight families the English paraphrase
  is only reachable through the feed; no page links to it. The seed links to the English
  "different event" page in some families.
- Several feed descriptions and URLs name the role of the page: "English paraphrase of ...",
  "Coverage of a different ...", "unrelated", `english_paraphrase.html`. This is why the
  title-only sensitivity run below exists.
- We did not compute any relevance or encoder score on the other seven families, and did not
  run any variant on any family. We did not open any `ville_a` file. We only listed its
  manifest's split (`held-out`) and document count (8).

## Corpus and splits

Training families (8), all `split: train`, served from their own manifests:

`badge_rh`, `boue_bleue_toxique`, `ia_education`, `maxiburger_insectes`, `montre_pulsex`,
`pluie_oiseaux`, `satellite_pathogene`, `tgv_sismique`.

Each has 8 pages (seed, denial, opposing cause, syndicated copy, temporal conflict, broken
login wall, English paraphrase, English different event) plus a `feed.xml` at the seed's
origin. All eight load with `load_corpus` at this revision.

Not used:

- `ville_a` (`split: held-out`) is reserved for one run at the end, described below. The
  harness has an explicit list of the eight training families and refuses any manifest whose
  split is not `train`.
- `alpes_token`: its manifest is 0 bytes (#37).
- `demo_dev`: development scratch family without a seed role or gold relations (#37).
- The internal checkpoint corpus (`fixtures/corpus`): it has no gold relations. The harness
  tests use it, the experiments do not.

#37 will change the corpus (dates, titles, `alpes_token`, `badge_rh` relations). Results are
tied to tree `ad87eee`. When the corpus changes, the raw traces can be rescored for labels
but the runs have to be redone for anything that depends on page content.

## Labels

Each page gets one label relative to its family's seed, from `ground_truth_relations` where
the target is the seed:

| Label | Gold relation | Pages per family |
|---|---|---|
| SA | `same_assertion` (English paraphrase) | 1 |
| related | `opposing_stance` (2), `shared_text` (1), `temporal_conflict` (1) | 4 |
| topical | `topical_similarity` (English, different event) | 1 |
| unlabelled | no relation (broken login wall) | 1 |
| off-event | a page of another family (pooled condition only) | 56 |

"Gold-relevant" means SA plus related, 5 pages per family.

`badge_rh` has no `ground_truth_relations` yet (#37). For it we use a provisional mapping from
`intended_evidence_role`: denial and opposing_cause to `opposing_stance`, syndication to
`shared_text`, temporal_conflict to `temporal_conflict`, multilingual_paraphrase to
`same_assertion`, multilingual_different_place to `topical_similarity`, broken_login_wall to
no relation. This mapping gives exactly the gold relations in all seven labelled families.
`badge_rh` is reported in its own row and is left out of every aggregate and of the selection
rule. When #37 adds its relations, it is rescored from the stored traces.

Labels are read only by the scoring step, after the collector has finished. The collector and
the scorers never see them.

## Conditions

**F, family feed (as authored).** Each family is served alone, exactly as the checkpoint
serves it: its manifest's policy, its own `feed.xml`, robots.txt `Allow: /`. This reproduces
the reported failure. The feed lists only pages of the same event, so it cannot show the cost
of admitting unrelated items.

**P, pooled feed (distractor control).** The pages of all eight training families are served
and permitted (exact paths, as `_scoped_origins` does). The target family's feed URL serves one
pooled feed with the items of the eight training feeds (64 items: 8 of the event, 56 from other
events), newest `pubDate` first, ties by link URL. Other feed URLs return 404. The pooled feed
is built in memory at run time; corpus files are not modified, and the sha256 of each pooled
feed is recorded. Distractor pages keep their own hyperlinks, so a fetched distractor can pull
in more off-event pages at depth 2.

P is our construction, not part of the authored corpus. It is there because a real feed or
index mixes stories, and that is what the gate is for. The 56 distractors include 14 English
pages (other events' paraphrases and different-event pages), which also controls for a scorer
that just prefers English or the word "paraphrase".

## Budgets

The primary budget is the checkpoint's (`checkpoint_corpus.BUDGET`), max depth 2:

| Field | B8 (primary) |
|---|---|
| `max_page_fetches` | 8 |
| `max_discovery_requests` | 2 |
| `max_elapsed_seconds` | 10 |
| `max_response_bytes` | 100,000 |
| `max_concurrency` | 2 |
| `max_retries_per_url` | 0 |

Secondary budgets B6 and B12 change only `max_page_fetches` (6 and 12). They are descriptive and
do not enter the selection rule.

Every variant runs under the same request: same seed, policy, depth and budget. Robots.txt
requests are not limited by the page budget (one per new origin); they are counted and reported.

## Variants

All variants score every candidate (hyperlinks included) to order the frontier. Only feed and
index items can be gated; hyperlinks are always enqueued, as now. Exploration only applies to
the feed and index items found at depth 1, which is the only place an adapter runs.

| ID | Admission of feed/index items | Frontier order | Role |
|---|---|---|---|
| B0 | lexical score >= 0.20 | lexical | baseline, the production default |
| X1 | B0, plus the 1 best item below 0.20 by lexical score | lexical | candidate |
| X2 | B0, plus the 2 best items below 0.20 by lexical score | lexical | candidate |
| E1 | B0, plus the 1 best item below 0.20 by e5 score | lexical | candidate |
| E2 | B0, plus the 2 best items below 0.20 by e5 score | lexical | candidate |
| R | every item (no threshold) | e5 | candidate |
| U | every item (no threshold) | lexical | reference upper bound, not selectable |

Details fixed now:

- **Lexical score**: the current `relevance(seed_vocabulary(title, text), hint + url_words(url))`.
  B0 is the unchanged production code path (no gate argument passed).
- **Exploration does not reserve budget.** An explored item is enqueued like any other and keeps
  its lexical score for ordering, so it competes with everything else in its level. Ties among
  items below the threshold are broken by discovery order.
- **e5 score**: cosine similarity from `intfloat/multilingual-e5-small` at the pinned revision
  `614241f622f53c4eeff9890bdc4f31cfecc418b3` (`E5_SMALL_REVISION`), loaded from the local cache
  only, on CPU, normalised embeddings. Seed text: `"query: " + title + "\n" + text`, truncated
  by the model at 512 tokens. Candidate text: `"query: " + hint + " " + url_words(url)`, the
  same string the lexical score reads. We use the `query:` prefix on both sides because this is
  a symmetric similarity (seed against a short title and summary), which is what the model
  card recommends that prefix for.
- **No thresholded e5 gate.** e5 cosine values are not calibrated and we have no a priori
  threshold. Picking one on these families would be tuning a free parameter on eight
  near-identical templates. E1/E2 bound the number of admitted items instead, and R lets the
  budget be the bound.
- Packages for e5 runs: `sentence-transformers==6.3.0`, `torch==2.15.0`,
  `transformers==5.23.0` with `uv run --locked --offline --with ...`. The project's own
  dependencies come from `uv.lock`.

### How the variants are implemented

The collector gets one optional keyword argument, `gate`, holding a trusted `DiscoveryGate`
(threshold, scorer, exploration count, exploration scorer). Its default is the current lexical
gate at 0.20 with no exploration, and the worker and checkpoint never pass it. A test checks
that the default produces the same trace as before. No other production behaviour changes.

The harness lives in `apps/api/src/civiscope_api/evaluation/discovery_recall.py`. It calls
`collect()` directly on the fixtures, as #39 allows, with the fixture network boundary.

## Metrics

### Acquisition (the measured stage)

Computed from the `InvestigationRunResult` only. A page is **acquired** when its URL has an
acquisition with fetch status `fetched` and extraction status `extracted`.

Per run:

- `sa_acquired` (0 or 1)
- `related_acquired` (0 to 4)
- `topical_acquired`, `unlabelled_acquired` (0 or 1)
- `off_event_acquired` (P only), and how many of those are English pages
- for each gold page: the trace decision (`enqueued`, `skipped_low_relevance`,
  `skipped_budget`, not discovered) and its score

Aggregates over the 7 labelled families: SA count out of 7, related count out of 28, totals of
the other counts. We report raw counts per family. For SA we also give a Wilson 95% interval
and, against B0, the paired discordant families (variant gets it and B0 does not, and the other
way) with an exact two-sided sign test. With 7 families this is descriptive, not proof.

### Cost

Per run: `page_fetch_attempts`, `discovery_requests`, `robots_requests`, `http_requests`,
`bytes_received`, the collector's `elapsed_seconds`, the harness wall time, `stop_reason` and
the number of candidates skipped for budget. The e5 model load time is recorded once per
process, outside the runs. Timing comes from a laptop on loopback, so only relative overhead
(mainly e5 scoring) means anything, not absolute latency.

### Retrieval (separate stage, on what was acquired)

For F and P at B8, first repetition, we run the two retrievers the pipeline has on the acquired
artifacts: `SeedAnchoredBM25` (the default `bm25` mode) and the e5 retriever
(`MultilingualEncoderRetriever`, pinned, no lexical fallback). For the SA page, when it was
acquired, we record its rank among the seed's suggestions (1 is best), the number of acquired
candidates, and whether it ranks above the topical page when both were acquired.

These numbers are never folded into the acquisition numbers. A variant that fetches the
paraphrase and then ranks it low is an acquisition win and a retrieval loss, and the tables
show the two separately. Retrieval pools differ between variants (they acquired different
pages), so ranks are compared with the pool size next to them.

### Stance

Not measured. Stance classification (XNLI, `verified` mode) stays opt-in and belongs with #40.
Nothing here says whether an acquired page supports or contradicts the seed.

## Controls and sensitivity

- **Off-event distractors** (P), including 14 English pages from other events.
- **Topical page** (English, different event): reported on its own, never counted as relevant.
- **S1, title-only hints.** Same as P at B8, but every scorer reads only the feed item title
  (for hyperlinks, only the anchor text): no description, no URL words. It applies to all
  variants, B0 included (so S1's B0 is a modified baseline, compared only within S1). It checks
  whether a variant's gain depends on text that names the role.
- **Harness check.** The harness's F/B8/B0 run on `boue_bleue_toxique` must give the same
  trace and budget as the checkpoint path above. If it does not, the harness is wrong and no
  result is reported until it is fixed.

## Runs

Every combination of family (8), variant (7), condition (F, P) and budget (B6, B8, B12), plus
S1 (8 families, 7 variants, P, B8): 392 configurations. Each runs 3 times. The fetched set and
trace should be identical across repetitions; any difference is reported, and for the
selection rule the worst repetition counts. Latency is reported as the median and maximum of
the 3.

The harness refuses to start if this file or the harness code has uncommitted changes, and
writes into each result: code commit, protocol commit, corpus tree hash and per-file sha256,
pooled feed sha256, Python and package versions, model id and revision, platform and CPU,
budget, variant, condition, repetition and timestamps.

## Selection rule

Fixed before any run. Applied to B8, the 7 labelled families. Selectable variants: X1, X2, E1,
E2, R. A variant is eligible when all of these hold:

1. it acquires SA in at least as many families as B0 in F and in P, and in strictly more in at
   least one of them;
2. it acquires at least as many related pages as B0 in total, in F and in P;
3. none of its runs stops on the time budget.

Among eligible variants, pick the one with the most SA acquisitions in P, then most in F, then
fewest off-event pages in P, then fewest HTTP requests (F plus P), then the simpler one in the
order X1, X2, E1, E2, R (lexical variants need no model).

If no variant is eligible, the baseline stays and `ville_a` is not run for #39.

S1, B6 and B12 do not change the selection. If the selected variant's SA advantage over B0 in
P disappears in S1, we say so in the results (the gain depends on role-naming text), and the
held-out run then also reports S1.

## Held-out run (`ville_a`)

Only after the training results and the selection are reviewed (Ilias as part of #7, plus an
independent reviewer). Then once, with B0 and the selected variant, conditions F and P (the
distractors are the eight training families), B8, 3 repetitions, parameters unchanged. Results
go in their own file and are reported as they come out. Nothing is retuned after it.

## The audit's 7/8 claim

The research audit says the gate drops the English paraphrase in 7 of the 8 training families.
We count it as reproduced only if, in F/B8/B0, the SA page's trace decision is
`skipped_low_relevance` in exactly 7 of the 8 families (with `badge_rh` on its provisional
label). We report the count and every family's score either way.

## What this cannot show

- The eight families were written by the same author from one template. They are not
  independent samples of the web, and gate behaviour on them is close to identical by
  construction.
- Feed descriptions and URLs name the roles (S1 covers the scorers, not the corpus).
- P is our own construction. Its distractors are other synthetic French disinformation stories
  with the same structure and URL names (`dementi_officiel`, `copie_exacte`).
- Synthetic results show how the mechanism behaves on this corpus. They are not a real-world
  recall figure.
- The same person registered the protocol and runs the experiments. The protocol commit
  being pushed before the runs is the only guard.

## Amendments

Amendments 1 to 3 were made on 17 November, after the registration commit and before the
recorded run. No result had been read.

1. **Candidate score table.** For each family and condition the harness also records the
   lexical and e5 scores (full and title-only hints) of every depth-1 candidate, so the score of
   every gold page is on record. It comes from a probe collection with one page fetch and no
   threshold. It is not a measured run and no metric uses it.
2. **Trial run.** The harness was run once (one repetition, `--allow-dirty`, into a scratch
   directory outside the repository) to find pipeline bugs. We only checked that it finished,
   that it passed the harness check on all eight families and that every acquired URL had a
   label. Its metrics were not read and it is not reported. After it, only the score step
   changed (retrieval scoring and the generated tables); the run step did not.
3. **Harness check on all families.** Besides `boue_bleue_toxique`, the default gate was compared
   with the unmodified collector at `b974cc1` on all eight families (F, B8): traces, fetches,
   budgets, stop reasons and limitation texts are identical. The harness's own F/B8/B0 runs give
   the same traces as the checkpoint path.
4. **After the results: last trace event in the diagnostics.** When an enqueued page is later cut
   by the page budget, the collector records a second event for it (`skipped_budget`). The score
   step reported the first event (`enqueued`) in the per-page diagnostics. It now reports the
   last one and lists all of them. Acquisition counts come from the fetches, not the trace, so no
   metric, table or selection changed; `summary.md` is identical before and after.
