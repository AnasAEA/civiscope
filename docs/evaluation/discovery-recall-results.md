# Discovery recall results (#39): training families

Run on 17 November 2026, following the [protocol](discovery-recall-protocol.md) registered in
`4071919` (amendments in `58313c9`, before the run). Code `58313c9`, corpus tree `ad87eee`,
3 repetitions of 392 configurations, Apple M1 Pro, CPU only. `ville_a` was not run.

The generated tables are in
[`results/discovery-recall-2026-11-17/summary.md`](results/discovery-recall-2026-11-17/summary.md).
The raw records (every trace, fetch, budget and timing) are next to them. All numbers below come
from those tables. Aggregates are over the 7 labelled families; `badge_rh` has provisional labels
and is shown separately.

## Short answer

- **The audit's 7/8 reproduces.** With the production gate, the English paraphrase (SA) is skipped
  as low relevance in 7 of the 8 training families. The one that passes is `badge_rh` (0.2308).
  So, among the 7 labelled families, B0 acquires SA in 0 of 7.
- **The gate also drops one French gold page.** In `satellite_pathogene` the temporal-conflict
  archive scores 0.0909 and is skipped, which is why B0 has 27/28 related pages.
- **On the authored feeds (F) the budget is not the problem.** X2, E2, R and U all get SA in 7 of
  7 families at B8. X2 (admit the 2 best skipped items by lexical score) does it with 28/28
  related pages and no model.
- **With unrelated stories in the feed (P), only the e5-ranked variants hold up.** E2 gets SA in
  5 of 7 families, keeps 27/28 related pages and fetches 6 off-event pages. X2 gets 3/7. R and U
  also get 5/7, but they spend the budget on 23 and 16 off-event pages and lose related pages
  (16/28 and 21/28).
- **Selection rule: E2** (gate at 0.20, plus the 2 best skipped feed items by e5 score). X1, X2 and
  E1 are also eligible; R fails rule 2. E2 wins on SA in P (5 against 3 for X2 and E1).
- **Acquisition is not retrieval.** When SA is acquired, BM25 ranks it last or second to last in
  every family. The e5 retriever ranks it first in one family and 4th to 6th in the others, but
  always above the English different-event page.
- **Nothing changes in production.** The default stays the lexical gate at 0.20. The next step is
  review, then the single `ville_a` run with B0 and E2.

## The reported failure

F, B8, B0 (the production path; the harness gives the same traces as `collect_corpus`):

| family | SA decision | lexical score |
|---|---|---|
| badge_rh (provisional) | enqueued | 0.2308 |
| boue_bleue_toxique | skipped_low_relevance | 0.1538 |
| ia_education | skipped_low_relevance | 0.0 |
| maxiburger_insectes | skipped_low_relevance | 0.1 |
| montre_pulsex | skipped_low_relevance | 0.0556 |
| pluie_oiseaux | skipped_low_relevance | 0.1429 |
| satellite_pathogene | skipped_low_relevance | 0.0714 |
| tgv_sismique | skipped_low_relevance | 0.1538 |

The non-zero scores come from named entities the English feed text repeats (for example
"Chem-Industrie" in the `boue_bleue_toxique` description), not from the English words themselves.

## Acquisition at the primary budget (B8)

Labelled families only. SA out of 7, related out of 28. Requests include one robots.txt per new
origin. Time is the sum over families of the median collector time.

| variant | F: SA | F: related | F: pages / HTTP | F: ms | P: SA | P: related | P: off-event | P: pages / HTTP | P: ms |
|---|---|---|---|---|---|---|---|---|---|
| B0 | 0 | 27 | 41 / 89 | 78 | 0 | 27 | 0 | 41 / 89 | 147 |
| X1 | 5 | 28 | 48 / 103 | 90 | 2 | 28 | 3 | 48 / 103 | 191 |
| X2 | 7 | 28 | 53 / 113 | 101 | 3 | 28 | 8 | 53 / 113 | 198 |
| E1 | 4 | 27 | 48 / 103 | 538 | 3 | 27 | 2 | 48 / 103 | 6203 |
| E2 | 7 | 27 | 53 / 113 | 547 | 5 | 27 | 6 | 53 / 113 | 6195 |
| R | 7 | 28 | 56 / 119 | 997 | 5 | 16 | 23 | 56 / 119 | 6724 |
| U (reference) | 7 | 28 | 56 / 119 | 111 | 5 | 21 | 16 | 56 / 119 | 197 |

Against B0, E2 gains SA in 7 families in F and 5 in P, and loses it in none (sign test p = 0.016
and 0.063). With 7 template-built families these are descriptive numbers, not evidence about the
web.

A few things stand out:

- **In F everything that admits two or more skipped items works.** The authored feeds only list
  pages of the same event, so B0 leaves 1 to 4 feed items behind and two extra slots are almost
  always enough. This is the condition where the gate looks pointless, and it is also the one
  that cannot show what the gate is for.
- **In P lexical exploration picks the wrong items.** Among the 57 to 60 skipped items, the
  lexical score puts SA first in 2 families (`boue_bleue_toxique`, `pluie_oiseaux`, both helped
  by a French name in the description) and between 2nd and 54th elsewhere. e5 puts it first or
  second in 5 families.
- **E2 misses SA in two families in P.** In `maxiburger_insectes` e5 ranks SA 6th of the 57
  skipped items and in `pluie_oiseaux` 7th of 59, so two slots are not enough.
- **R fails because ranking everything by e5 also reorders the hyperlinks.** Hyperlinked French
  gold pages compete with 56 distractors for 7 slots, so R fetches 23 off-event pages and keeps
  only 16 of 28 related pages. U does the same with lexical order (16 off-event, 21/28). Neither
  fetched an English off-event page at B8.
- **None of the E variants fetched an English off-event page**, in any budget. The 14 English
  distractors were there to catch a scorer that just likes English. e5 did not pick them.

## Sensitivity

**S1, title-only hints (P, B8).** SA: B0 0, X1 0, X2 0, E1 1, E2 2, R 6, U 1. E2's advantage
shrinks from 5 to 2 but does not disappear, so the protocol's flag is not triggered. Still, we
looked at why, because the drop is large:

- e5 does not depend on the role-naming text. With titles only it still ranks SA first or
  second among the skipped items in 6 of 7 families (5 of 7 with the full text).
- The drop comes from the lexical side. Short title-only hints pass 0.20 more easily, so B0
  under S1 already fetches 15 off-event pages. E2 admits SA in 6 families, but in 4 of them
  (`boue_bleue_toxique`, `ia_education`, `montre_pulsex`, `tgv_sismique`) SA is then cut by the
  page budget. That follows from the registered rule that explored items keep their low lexical
  score for ordering.
- Lexical exploration (X1, X2) falls to 0/7. Its successes in P depended on descriptions that
  repeat a French name.

**Budgets.** At B12 the F results are the same as B8, and in P E2 stays at 5/7 (7 off-event)
while R and U fetch 48 and 42 off-event pages. At B6 the trade-off becomes visible: every
exploration variant loses related pages against B0 (F: X2 24/28, E2 23/28 against 27/28; P: E2
22/28), and E2 gets SA in 5/7 (F) and 3/7 (P).

So E2's gain at B8 holds at B12 but costs gold pages at B6. A smaller budget would need a
different trade-off, and we have not tested one.

## Retrieval of what was acquired (separate stage)

B8, first repetition, the two retrievers the pipeline has, on each run's acquired pages:

| run | SA acquired | BM25 rank of SA (pool) | e5 rank of SA (pool) | e5 SA above the topical page |
|---|---|---|---|---|
| F E2 | 7 | 6, 6, 7, 6, 6, 5, 6 (pools 5 to 7) | 5, 1, 6, 5, 6, 5, 5 | 5 of 5 |
| P E2 | 5 | 6, 7, 7, 5, 6 | 5, 1, 5, 5, 4 | 2 of 2 |

The order follows the families in the per-family tables, skipping those where SA was not
acquired. BM25 basically does not see the English paraphrase. e5 ranks it under the French pages
of the same event, except in `ia_education`, and always above the English page about a
different event. So E2 is an acquisition win and the ranking is still weak. That is a retrieval
problem and we leave it there. Stance was not measured.

## Cost

- E2 against B0, labelled families, B8: +12 page fetches and +24 HTTP requests in total (the
  extra pages and their robots.txt), +34 kB in F and +36 kB in P.
- e5 scoring takes about 0.9 s per run in P (6195 ms over 7 families) against about 21 ms for B0,
  and about 78 ms per run in F. Most of it is embedding about 60 skipped items one at a time on
  the CPU. We did not measure batching. Model load: 1.3 s once per process.
- No run stopped on the 10 s time budget, and the three repetitions of every configuration gave
  the same fetches and traces.

## What this does not show

- Eight families from one template, with roles named in feed text and URLs. P is our own
  construction. None of this is a real-world recall figure. It shows how the mechanisms behave
  on this corpus, and the protocol lists the other threats.
- `badge_rh` is on provisional labels until #37. It can be rescored from the stored traces.
- #37 will change the pages (dates, titles), so these runs belong to corpus tree `ad87eee`.
- The S1 result suggests that reserving budget for explored items would help when the lexical
  gate admits more items. That would be a new variant with its own registration, not a change
  to E2 after the fact.

## Next steps

1. Independent review of the protocol, the harness and these results (Ilias as part of #7, plus
   one other reviewer).
2. After that, the single `ville_a` run: B0 and E2, F and P, B8, 3 repetitions, unchanged
   parameters, results in their own file.
3. Any change to the production default goes in a separate PR with the held-out numbers next to
   it.

## Reproducing

```sh
cd apps/api
uv run --locked --offline --with sentence-transformers==6.3.0 --with torch==2.15.0 \
    --with transformers==5.23.0 python -m civiscope_api.evaluation.discovery_recall run \
    --out ../../docs/evaluation/results/discovery-recall-2026-11-17
uv run --locked python -m civiscope_api.evaluation.discovery_recall score \
    --out ../../docs/evaluation/results/discovery-recall-2026-11-17
```

The run step needs the pinned e5 weights in the local Hugging Face cache and refuses to start
with uncommitted changes to the protocol or `apps/api/src`.
