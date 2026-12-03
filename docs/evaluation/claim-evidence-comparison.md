# Claim evidence comparison

The optional comparison reads one claim and a list of passages from a stored publication. It
returns `supports`, `contradicts` or `abstains` relative to those passages. Every observation has
its exact quote and artifact version ID. It can show a reported measurement margin and preserves
both readings when the passages disagree.

## Run the demo offline

Use the local format-1 captures from the [public-web demo](https://github.com/AnasAEA/civiscope/pull/138).
The selected passages are already in the archived `wmo-analysis.json` and `dart-analysis.json`.
The commands read the captures without collecting anything. The full captures and sidecars with
publisher text stay in local rehearsal storage.

```sh
cd apps/api
captures="$HOME/civiscope-research-artifacts/2026-12-01/hackathon-live"

uv run --locked --offline python evaluation/claim_comparison_demo.py \
  "$captures/wmo-analysis.json" --claim 'Every WMO dataset exceeded 1.5°C in 2024.' \
  --passage av_aec5e97a2496e0d8787be4d598bd74c7:p0014 \
  --passage av_b3982721ef43d3cdebc77665a555677e:p0018 \
  --passage av_df2bbd86c450f69bac2eb7e20d9483bd:p0006 \
  --passage av_720a4dcd99aacc910f4c88336ae92157:p0020

uv run --locked --offline python evaluation/claim_comparison_demo.py \
  "$captures/dart-analysis.json" --claim 'DART changed Dimorphos’s orbital period by 32 seconds.' \
  --passage av_4313f04ac270c25acf31a6da6cf96f29:p0009 \
  --passage av_4313f04ac270c25acf31a6da6cf96f29:p0010
```

WMO explicitly gives an exception to “every.” The second WMO URL repeats the same passage. ERA5
and HadCRUT5 report estimates for their own series. NASA reports 1,920 seconds after converting
32 minutes, with a margin of about two minutes. The 73-second passage gives the mission benchmark.
Change the claim to 32 minutes to see `supports`, or keep only passage `p0007` for a related passage
that gives no measurement and yields `abstains`. A claim of 31 minutes also yields `abstains`
because it falls within the reported margin.

## Handoff for the request and reader workstreams

The demo command returns the `claim-comparison-1` object. A local reader can attach it as the
optional `claim_comparisons` field beside `evidence_requests`. Use `version_record_id` to bind it to
the correct publication and `claim.request_id` to join to a [#135 request](https://github.com/AnasAEA/civiscope/pull/135).
Controlled claims have a demo `claim_id` and `null` for `request_id` and `span`.

| Field | Meaning |
| --- | --- |
| `method` | Method name and rule version used for this output. |
| `comparisons[].claim` | Claim ID, text, and the optional request ID and original claim span. |
| `comparisons[].status`, `reason` | Passage-level readings summarized for the claim, with abstention when evidence is insufficient, absent, repeated only, or conflicting. |
| `comparisons[].evidence[]` | `relationship`, `reason`, human-readable `detail`, nullable `uncertainty`, and `source_independence`. The `span` contains `artifact_version_id`, `start`, `end` and `quote`. |

Offsets count Unicode code points with an exclusive end. Use the existing artifact reader against
that publication to open a citation. For entries marked `repeated` with `shared_wording`, display
the repeated quote as a provenance observation. The semantic profile
(`docs/evaluation/semantic-claim-comparison.md`) adds two values: `same_story` for a passage from a
copy of the reported article or a near copy on its own site, and `reported_claim` for a passage
that reports the claim, or one of the reported page's speakers, saying it. Neither counts as
support. Other entries carry `source_independence: unknown`.
The comparison has no vote count or truth score. The request keeps its existing open gap and its
normal contribution workflow.

A format-1 bundle carrying a #135 request projection can be replayed with `--requests`. If the
projection was written separately, append its JSON path. The adapter verifies its publication ID,
machine version ID and every claim and passage span against the capture. It consumes the existing
request references and skips the claim's own artifact. A candidate submission without a related
passage in the projection supplies no passage to compare.

```sh
uv run --locked --offline python evaluation/claim_comparison_demo.py \
  "$captures/wmo-analysis.json" --requests /path/to/wmo-requests.json
uv run --locked --offline python -c 'import json; from civiscope_api.claim_comparison import ClaimComparisons; print(json.dumps(ClaimComparisons.model_json_schema(mode="serialization"), indent=2))'
```

The first replay of the #135 projection produced three WMO and three DART comparisons with stable
request IDs. The WMO requests abstained on out-of-scope claim wording and carried their repeated
spans. The DART requests abstained because their only acquired page was the reported page.

## Evaluation

We labeled 27 mostly contrastive claim–passage pairs from the two captures. All passages are real,
including the WMO repeat at its second URL. The claim variants isolate changes in units and values,
dates, year, negation, quantifier, direction, entity and scope. Labels apply to the particular
passage. For example, “not all” establishes an exception and leaves “none” unresolved by that
passage alone.

| Method | Exact pair labels | True supports | False supports among 22 non-support pairs |
| --- | ---: | ---: | ---: |
| Bounded comparison | 27/27 | 5/5 | 0/22 |
| BM25 candidate treated as support | 13/27 | 4/5 | 12/22 |
| Cached XNLI verifier | 16/27 | 3/5 | 3/22 |

The BM25 proxy uses the current Lucene settings and #135's claim tokens and minimum shared terms.
The actual BM25 system ranks reading material. The proxy measures the error from interpreting a
lexical candidate as support. On the ten pairs with an explicit supporting or contradicting
passage, the designated passage ranked first in four pooled BM25 queries and three E5 queries.
These are rankings within the small captured pools used by the harness. XNLI used the current
bidirectional verifier and its 0.5 entailment and 0.6 contradiction thresholds. Its three false
supports were the repeated WMO passage, the wrong DART body and NASA's publication date used as
the impact date. Model revisions and each case outcome appear in the runner output.

On an Apple M1 Pro, two runs took 23–24 seconds for cached XNLI inference, 0.6–0.7 seconds for
E5 ranking, and 4–6 ms for the rules. These timings exclude model loading. This agrees with the
practical lesson from [#121](https://github.com/AnasAEA/civiscope/pull/121). Relevant results can contain
copies, indexed denials can rank low, and stance needs its own evaluation. The demo uses the
bounded rules without any model dependency.

```sh
uv run --locked --offline python evaluation/claim_comparison_eval.py "$captures"
HF_HUB_OFFLINE=1 uv run --offline --with torch==2.15.0 --with transformers==5.23.0 \
  --with sentence-transformers==6.3.0 python evaluation/claim_comparison_eval.py \
  "$captures" --semantic
```

These are development controls over two English-language publishers and the linked climate
series. Method v1 covered DART's orbital-period change and impact date and WMO's annual dataset
threshold. The v2 evaluation below adds other domains.

### Unseen examples

We ran nine cases from three additional topics against `e0f7788`, the already published comparison
commit. The HSTS passages came from the archived MDN capture. The ferry and reservoir passages
are authored controls. The case labels were set before the run, with no external annotator.
They cover a matching number attached to a different quantity, explicit negation, a preload-only
requirement, a single reservoir taken for the town, a different month and a related ticket notice.
The comparison rules were frozen for this run.

The rules abstained on all nine. Five abstentions matched the gold labels, and the other four
missed two supported claims and two contradictions. The BM25 proxy produced six false supports
across seven non-support pairs. The rules had zero false supports with zero decisive coverage.
The result shows how sharply coverage falls outside the two demo claim families.

```sh
uv run --locked --offline python evaluation/claim_comparison_unseen.py "$captures/hsts-analysis.json"
```

### Method v2

The general rules read English assertions with a subject, a predicate and its qualifiers.
They compare statements about the same entity, metric, group and period. For example, a record
that puts a named vehicle's speed limit at 10 m/s supports a limit of at least 36 km/h and
contradicts a limit above 36 km/h. A source range that overlaps both sides of the claimed
threshold leaves the comparison open. A reported margin stays attached to its evidence span.

The same comparison handles exact and bounded values, dates and date cutoffs, and explicit
negation. It can infer that all gauges exceeding 3 m implies some gauges exceeded 2 m if the
gauges and the period match. A measurement for a single reservoir stays scoped to that reservoir.
Conditional statements carry their condition into the match. The rules also abstain on
unbound references, forecasts and many paraphrases.

The method is `civiscope-bounded-claim-comparison` version `2`. The output still uses
`claim-comparison-1` with the original claim and evidence spans. The #141 offline analyzer and
reader replay accepted v2 with the rules v4 request IDs and exact quotes. The archived WMO run
still gives three abstentions. Its candidates include repeats and individual climate series,
and the exact passages leave the extracted claims unresolved. A separate offline analyzer
fixture with two simulated page captures supports a lab measurement stated in micrograms and
milligrams.

| Set | Method | Correct labels | Decisive | Abstentions | False supports / non-supports |
| --- | --- | ---: | ---: | ---: | ---: |
| Original WMO and DART development | v1 and v2 | 27/27 | 10/27 | 17 | 0/22 |
| Authored development across domains | v1 | 24/45 | 0/45 | 45 | 0/31 |
| Authored development across domains | v2 | 45/45 | 21/45 | 24 | 0/31 |
| Frozen nine-case evaluation | v1 | 5/9 | 0/9 | 9 | 0/7 |
| Frozen nine-case evaluation | v2 | 7/9 | 2/9 | 7 | 0/7 |
| EQUATE NewsNLI | v2 | | 0/968 | 968 | 0/477 |
| EQUATE RedditNLI | v2 | | 0/250 | 250 | 0/104 |
| EQUATE RTE-Quant | v2 | | 0/166 | 166 | 0/96 |

A decision means `supports` or `contradicts`. The original development set includes one
`repeated` observation, which counts as an abstention for coverage and retains its own pair label.
Both decisions on the frozen nine cases were correct. The two missed decisions are on the
archived HSTS passages. The published EQUATE pairs and author labels were used as provided,
with no case-level tuning or excerpts committed.
The three EQUATE runs show the coverage limit on open-ended quantitative inference.
[Benchmark paper](https://aclanthology.org/K19-1033/). [Pinned datasets](https://github.com/AbhilashaRavichander/EQUATE/tree/3f19e77c119940ebcfb4b77d19bbdd82180faa01/ProcessedDatasets).

The cached mDeBERTa verifier rerun on the original development set gave 16/27 correct labels
and 3/22 false supports. Inference took 23–27 seconds for those 27 pairs on the rehearsal
machine. E5 put the designated passage first in 3/10 candidate pools. The analyzer uses the
bounded rules as its comparison method and has no model dependency.
[mDeBERTa model card](https://huggingface.co/MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7).
[E5 model card](https://huggingface.co/intfloat/multilingual-e5-small).

From `apps/api`:

```sh
uv run --locked --offline python evaluation/claim_comparison_general.py

equate=$(mktemp -d)
revision=3f19e77c119940ebcfb4b77d19bbdd82180faa01
for split in NewsNLI RedditNLI RTE_Quant; do
  curl -fsSLo "$equate/$split.jsonl" \
    "https://media.githubusercontent.com/media/AbhilashaRavichander/EQUATE/$revision/ProcessedDatasets/$split.jsonl"
done
uv run --locked --offline python evaluation/claim_comparison_general.py --equate \
  "$equate/NewsNLI.jsonl" "$equate/RedditNLI.jsonl" "$equate/RTE_Quant.jsonl"
```
