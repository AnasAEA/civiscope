# Semantic claim comparison

The deterministic comparison (`civiscope-bounded-claim-comparison` version 2) only decides when
a claim fits one of its explicit rules. On the frozen unseen evaluation from #140 it made 2
correct decisions and 7 abstentions, and on EQUATE it abstained on all 1,384 pairs. The WMO and
DART controls show the mechanism works, but most real claims never reach a rule.

This change adds an opt-in semantic profile to the analyzer. It keeps the same output contract
(`claim-comparison-1`), the same exact spans and the same stable request IDs, so the reader shows
it without any frontend change. The deterministic comparison stays the default and is also the
fallback whenever the models are missing or fail.

It builds on A2's research branch (`semantic_article.py`, kept in this branch with its results in
[semantic-article-evidence.md](semantic-article-evidence.md)). A2's runs found the retrieval part
useful but every public decision was wrong: whole paragraphs about the right topic were read as
contradictions, and a fragment that depended on the previous sentence was read as supported. Most
of the design below comes from those two failures.

## Pipeline

1. **Claims.** The claim requests of the publication come first, with their request IDs. If
   there are fewer than ten, checkable sentences of the reported page are added: declarative,
   6 to 70 words, with figures, dates or names ranked higher, and no questions, first-person
   testimony or editorial labels. A sentence that opens with a reference ("That's up 143% in a
   decade") carries the previous sentence as context for retrieval and verification, but the
   cited claim span stays the sentence itself.
2. **Evidence units.** Body passages of every published artifact except the reported page,
   split into windows of one or two sentences (at most 480 characters). A2 used full paragraphs,
   which is where the topical false contradictions came from. When the conservative DOM filter
   keeps less than 35% of a page (some news templates put a chrome class on the article body),
   a lighter structural filter is used instead.
3. **Retrieval.** BM25 and multilingual E5-small (INT8 ONNX) each rank the windows, the two lists
   are fused with reciprocal rank fusion (k = 20), and the top 24 go to the MiniLM-L6 cross-encoder
   reranker (INT8 ONNX). The four best non-overlapping windows per claim are verified.
4. **Rules first.** Each selected window goes through the deterministic comparison first. Its decisions
   and its deliberate abstentions (disputed framing, dates, periods, conflicting statements) are
   kept as they are. The verifier only reads windows the rules did not address.
5. **Verifier with gates.** A DeBERTa-v3 NLI cross-encoder (fp32 ONNX) reads window and claim.
   A label is only kept when it clears its calibrated threshold with a 0.30 margin, and then:
   - years in the claim must appear in the window or its passage, and named entities in the
     claim (after removing the attribution, "the BLS said") must appear in the passage;
   - every figure in the claim must be in the window, compared at the precision the claim shows
     (13.1 million matches 13.12 million) and with a 10% tolerance when the claim says "about";
   - a contradiction also needs real word overlap with the claim (otherwise `topic_only`), and is
     never drawn from an approximate figure ("about 82%" against "85%").
6. **Aggregation.** The existing rule: supports or contradicts only when the evidence agrees,
   abstain on conflicts. Copied wording from the same claim is flagged before verification and
   never counts as support. The same applies to a report from the same speaker and to near copies
   from the reported page's site with matching figures.
7. **Budget.** The best window of every claim is verified first, in batches of eight, and the
   remaining ones are marked `time_budget_exhausted` when the 20 s budget runs out. The hosted
   analyzer has 45 s per request, model loading included.

Acquisition, retrieval and verification are measured separately. A claim with no evidence in
the capture is an acquisition problem (robots.txt, HTTP errors, navigation pages). A claim
whose designated passage is captured but not in the top four is a retrieval miss. Only the rest
is scored as a verification decision.

## Models

All models are exported to ONNX from pinned Hugging Face commits by
[`export_onnx.py`](../../apps/api/evaluation/semantic_pipeline/export_onnx.py). Each model
directory has a `provenance.json` with the repository, commit, labels, export settings, parity
against PyTorch and the SHA-256 and size of every file. The analyzer checks file sizes against it
when loading. The image only needs `onnxruntime` and `tokenizers`; torch and transformers stay in
the build stage.

| Role | Repository | Commit | File |
| --- | --- | --- | --- |
| Dense retrieval | `intfloat/multilingual-e5-small` | `614241f622f5` | INT8 |
| Reranker | `cross-encoder/ms-marco-MiniLM-L6-v2` | `233902d25c44` | INT8 |
| Verifier candidate | `tasksource/deberta-small-long-nli` | `9a77395d4d37` | fp32 |
| Verifier (shipped) | `MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli` | `6f5cf0a2b59c` | fp32 |
| Verifier candidate | `MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli` | `b3546ea6b034` | fp32 |

At first we planned INT8 for everything. Dynamic INT8 was fine for the two retrieval models but
not for DeBERTa: on 180 SciFact pairs the quantized small verifier changed 15% of the argmax
labels (best variant, MatMul only with reduced range), and the PyTorch parity pairs agreed only
40 to 60% for base and large. The VM's Broadwell CPU has no VNNI, so INT8 was also only 23%
faster. Verifiers ship in fp32.

## Verifier calibration

The protocol was committed before any run
([PROTOCOL.md](../../apps/api/evaluation/semantic_pipeline/PROTOCOL.md)). Calibration uses half of
the Climate-FEVER claims (split by a hash of the claim ID, one claim in four kept, commit
`e596b4fc4e14`) plus A2's 90 SciFact train pairs, 1,135 pairs in all. For each label we take the
lowest threshold that reaches 90% precision with at least 10 decisions, with the gates applied.
Climate-FEVER is useful here because most of its evidence sentences are on the right topic
without settling the claim, which is exactly what fooled A2's verifier.

| Verifier (fp32) | ms per pair | Support | Contradiction | Best gated precision (support / contradiction) |
| --- | ---: | --- | --- | --- |
| DeBERTa small-long | 54 | disabled | disabled | 75% / 60% |
| DeBERTa base FEVER | 113 | 0.98 (12 decisions, 11 correct) | disabled | 92% / 60% |
| DeBERTa large WANLI | 354 | disabled | disabled | 86% / 76% |

The registered rule picks the verifier with the highest calibration coverage among those under
500 ms per pair, so the analyzer ships DeBERTa base with support at 0.98 and the verifier never
reports a contradiction on its own. Contradictions still come from the deterministic rules.

At first I expected the large model to win. It is more accurate as a raw classifier (61% vs 59%
argmax on calibration, 74% vs 72% on EQUATE) but its confident support decisions were wrong more
often, and it never reached 90%. Contradiction was out of reach for all three. The gates matter
there: for base at 0.90, the model alone gives 168 contradictions at 33% precision, the gates keep
35 at 54%. Looking at the gated ones that were still wrong, about half are real contradictions
that Climate-FEVER labels "not enough info" ("sea level rise ... has not accelerated" against
"accelerated sea-level rise detected"), and the rest are topic-level ("Postma disproved the
greenhouse effect" against a general sentence about the greenhouse effect; a single capitalized
word at the start of a sentence is not treated as a name, so the entity gate let it through).

Held-out pairs, with the chosen policy:

| Set | Pairs | Decisions | Correct | False supports |
| --- | ---: | ---: | ---: | ---: |
| Climate-FEVER, other half | 970 | 6 | 6 | 0 |
| SciFact dev | 90 | 2 | 2 | 0 |
| EQUATE (NewsNLI, RTE-Quant, RedditNLI) | 1,384 | 185 | 165 | 20 |

On EQUATE the deterministic comparison abstained on all 1,384 pairs. The semantic profile decides
13% of them at 89% accuracy. I read the 20 false supports one by one. Most of them look like
fair entailments that EQUATE labels neutral ("Pinterest secures extra investment worth $225
million" from "Pinterest just received another $225 million in funding"). At least four are real
errors where the figure matches but the relation does not: "18 months" given to the wrong person
in a "respectively" sentence, "20 other official EU languages" read as 20 in total, "gained 33
seats" read as "got 33 seats", and a headline phrased as a question. This is my own reading, the
counts above keep EQUATE's labels. The reports are in
[`results/`](../../apps/api/evaluation/semantic_pipeline/results/).

## Development run (A2's captures)

These are the six public captures A2 already reported on (HSTS, NOAA, PACE, USGS, ORR and the
GOV.UK vapes article), with A2's frozen labels. They were allowed for fixing bugs before the
held-out run. Nothing was changed after this run.

- The deterministic comparison reads the 18 claim requests and decides none.
- The semantic profile reads 60 claims (the requests plus extracted sentences, at most 10 per
  investigation). It makes no decision on the 20 claims A2 labeled, so no false support and no
  false contradiction there.
- It makes 4 support decisions on extracted sentences A2 did not label. I checked them by hand
  and all four are right: two sentences on the PACE launch aboard a Falcon 9, its two
  polarimeters, and "Single-use vapes banned from 1 June 2025" from the GOV.UK guidance ("On
  1 June 2025, it will become illegal for businesses to sell or supply all single-use vapes").
- Extraction: of the 5 claims A2 labeled as supported, the requests cover 1 and the semantic
  claim list covers 3.
- Retrieval, rank of the designated passage (BM25 / E5 / fused / reranked): HSTS 19 / 12 / 14 / 5,
  PACE 12 / 7 / 10 / 3, GOV.UK 1 / 2 / 1 / 1. The reranker moves HSTS from 14 to 5 and PACE from
  10 to 3, but HSTS stays just outside the four windows that are verified.
- Verification misses: the HSTS sentence is a paraphrase the verifier reads as neutral (0.32
  entailment), and the GOV.UK lead uses a relative date ("from tomorrow"), as A2 found.

## Held-out run (four new investigations)

Four public investigations collected with the real collector on 2026-12-02, labeled sentence by
sentence before any semantic run (`frozen/public-investigations.json`, SHA-256 `e850f665...`):

- **Migration statistics (UK).** An IBTimes article on Zia Yusuf's claim that 13.1 million
  foreign-born people lived in the UK in 2024, "up 143% in a decade". Contributions: the
  Migration Observatory briefing and the Full Fact check, reassembled into V2. The gold has real
  contradictions: Full Fact says the increase over the decade was "significantly less", and the
  Migration Observatory corrected its own "143% increase compared to 2004" to 149% (a typo it
  acknowledged), which the IBTimes article still repeats.
- **US consumer prices.** An ABC7 article on the October CPI, with the CBS News and
  StockAnalysis reports as contributions.
- **Cholera** (CIDRAP) and **Ebola** (Sahara Reporters), without contributions. For cholera the
  WHO and CDC pages were `blocked_by_robots`; for Ebola the five-page budget went to Sahara
  Reporters' own section pages and never reached WHO. Only same-publisher pages were captured, so
  every claim is labeled insufficient. These two measure abstention when the primary source was
  never acquired, which is an acquisition failure, not a verification one.

The run was registered to happen once, with the configuration at `1c284da`. The first attempt
stopped while loading the cases: my contribution captures had been collected without
`--investigation-id`, and reassembly refused them. Nothing was scored or printed. The bench now
binds a contribution to the report's investigation the way the live flow does (`93cc306`), and
the scored run below is the only one with that configuration.

| | Deterministic | Semantic |
| --- | ---: | ---: |
| Claims compared | 9 (the claim requests) | 40 (requests and extracted sentences) |
| Decisive gold sentences covered (of 21) | 3 | 13 |
| Decisions | 0 | 7 |
| Right relationship | 0 | 6 |
| Right relationship and a designated passage cited | 0 | 3 |
| False supports | 0 | 1 |
| False contradictions | 0 | 0 |

Retrieval, for the 13 decisive gold sentences the semantic claim list covers, with the designated
passage in the first four: BM25 8, E5 10, fused 9, after reranking 11.

The three verified supports with a designated passage are the CPI figures (0.6% in September,
energy up 0.7% after 5.2%) and the 13.1 million estimate from Full Fact. The other decisions:

- **False support on "That's up 143% in a decade."** The cited window is Full Fact reporting the
  claim: "Zia Yusuf claimed that the UK's foreign-born population was 13.1 million in 2024, and
  that this was 'up 143% in a decade'." The verifier is right that the window says this, but a
  report of the claim is not evidence for it. The copied-wording check did not catch it because
  the claim is quoted inside a longer sentence.
- Two right supports on the 13.1 million figure cite Full Fact's report of the claim ("Yusuf
  claimed that ..."), one of them also Full Fact quoting the briefing's earlier wording, instead
  of the designated estimate. Right label, wrong evidence.
- The ABC7 headline ("Consumer prices increased 0.4% in October, higher than expected") is
  supported in part by ABC7's own tag page repeating the story, with “rose” in place of “increased”. It misses the designated passages.

On cholera and Ebola nothing was decided, which is the right outcome when the source was not
captured.

### After the held-out run: reported claims

The first failure is general enough to fix: a window that reports someone making the claim
("claimed that", "alleged", "wrote on X", "in a post") is now never read as support
(`reported_claim`). This was decided after seeing the held-out results, so the numbers below are
not a clean test. With the saved verifier readings the gate changes nothing on calibration (same
0.98 threshold and 12 decisions) and removes 2 correct EQUATE supports (183 decisions, still 20
false supports).

Rerun on the held-out set with the gate (`610d8d9`, not a clean test): 5 decisions, all with the
right relationship, 3 of them citing a designated passage, no false support and no false
contradiction. The gate removed exactly the three windows where Full Fact reports Yusuf's post.
The two remaining ungrounded supports are the ABC7 headline (including its own tag page) and the
13.1 million figure supported by Full Fact quoting the Migration Observatory briefing.

The registered held-out numbers in the table above stay the reference.


## Latency and memory

Measured on a temporary `e2-custom-4-8192` VM (4 x86-64 vCPUs, 8 GiB, Intel Xeon 2.20 GHz with
AVX2 and no VNNI, no GPU),
the same shape as the hosted analyzer. `cold_runs.py` calls the analyzer the way the hosted
service does: one fresh `public_web_demo.py analyze` process per request, with the 24 MB input
cap, so every semantic run pays for Python start-up and model loading.

| Per request, fresh process | Deterministic | Semantic |
| --- | ---: | ---: |
| Median | 1.8 s | 15.5 s |
| Slowest | 2.3 s | 22.2 s |
| Peak RSS | 126 MiB | 1,839 MiB |
| Over the 45 s deadline | 0 | 0 |
| Windows cut by the 20 s budget | | 0 |

That is 10 captures, twice per profile. Three more of A2's older captures (HSTS, PACE, USGS) are
refused by the analyzer's own input validation before any comparison, the same way in both
profiles ("the capture predates the current scope and request accounting", "seed acquisition does
not match the capture"); the bench reads them directly, which is why they appear above.

Inside one process (`bench.py`, held-out run): models load in 4.7 s, the first investigation takes
14.1 s and warm investigations 10.8 s median, 13.8 s p95, with 1.96 GiB peak RSS. The time goes
mostly to the verifier: up to 40 pairs at roughly 110 ms each on four threads. On the small
verifier dynamic INT8 was only 23% faster on this CPU, and it changed too many labels.

## Linux AMD64 image

`deploy/google-cloud/live/analyzer-semantic.Dockerfile` was built natively on the same VM
(`docker build --platform linux/amd64`, 209 s with the base images already pulled). The first
stage installs CPU torch and Transformers, exports the three models from their pinned commits and
requires fp32 parity and classifier argmax agreement before packaging. The analyzer checks every
file in each shipped model inventory, including the tokenizer and label map. The
[reference export](../../apps/api/evaluation/semantic_pipeline/model-export-reference.json) records
the arm64 model files used for the integration checks. Native release exports carry their own
model manifests. The final stage is the existing analyzer runtime plus
`onnxruntime` 1.32.0 and `tokenizers` 0.23.3; torch and Transformers are not in it.

- Image: 1,316,087,451 bytes, `linux/amd64`. The models take 866 MiB of it (verifier 713 MiB
  fp32, E5 130 MiB INT8, reranker 23 MiB INT8).
- Same cold-process runs inside the container, with `--network none --cpus 4 --memory 8g`:
  deterministic 2.8 s median (3.4 s slowest, 113 MiB), semantic 16.8 s median (24.2 s slowest,
  1,826 MiB). Every request finished inside the 45 s deadline and no window hit the 20 s budget.

Those runs used the image built from `610d8d9`. The image was rebuilt at `20254e4` (ONNX Runtime
telemetry turned off, no other runtime change): 1,316,087,632 bytes, ID `sha256:1e0ff602b91b...`,
with the three pinned revisions read back from `provenance.json` inside it. A smoke run on two
held-out captures took 19.2 s and 16.4 s with the semantic profile (3.2 s and 2.9 s without).

The image was not pushed anywhere. To try it on the hosted analyzer, only the analyzer service
needs the new image; `cloud.sh` already starts it with its own command
(`uvicorn public_web_live:analyzer_from_env`), and 4 vCPU, 8 GiB, concurrency 1 and the 55 s
service timeout all fit the numbers above. Setting `CLAIM_COMPARISON_PROFILE=deterministic` on
the service turns the profile off without a rebuild.

## Limits

- The verifier only adds supports. No model and threshold reached 90% precision for
  contradiction on calibration, so contradictions still come only from the deterministic rules.
  The real contradiction in the held-out set (143% in a decade) was not found.
- The public samples are small: 21 decisive gold sentences held out, 5 in development. The
  held-out set was used once, then a fix was made after looking at it; that rerun is reported
  separately and is not a clean test.
- A correct support can still cite secondary evidence (another outlet's headline, a fact-checker
  quoting the source) rather than the primary passage. The output says which passage was used,
  so a reader can see it, but the comparison does not rank sources.
- Claim extraction is English only, and the verifier is English. A French page keeps its claim
  requests, still compared, but no sentences are extracted from it.
- Single capitalized words at the start of a sentence are not treated as names by the entity
  gate ("Postma disproved ..."), which let some topic-level contradictions through in
  calibration.
- `ville_a` and the synthetic families were not read or used.

## Reproduce

From `apps/api`, with the API dependencies plus `evaluation/semantic_pipeline/requirements-export.txt`
and CPU torch 2.15.0:

```sh
python evaluation/semantic_pipeline/export_onnx.py MODELS \
  encoder-e5-small reranker-minilm-l6 verifier-deberta-small-long \
  verifier-deberta-base-fever verifier-deberta-large-wanli
python evaluation/semantic_pipeline/verifier_bench.py --models MODELS \
  --verifier verifier-deberta-base-fever --scifact scifact-frozen.json --equate EQUATE_DIR \
  --readings readings.json > vb-base.json
python evaluation/semantic_pipeline/choose_policy.py vb-*.json > policy.json
python evaluation/semantic_pipeline/bench.py --models MODELS \
  --verifier verifier-deberta-base-fever --support 0.98 --contradiction 1.01 \
  --gold evaluation/semantic_pipeline/frozen/public-investigations.json --captures CAPTURES
python evaluation/semantic_pipeline/cold_runs.py --models MODELS CAPTURE.json ...
```

`scifact-frozen.json` is A2's frozen SciFact sample (`freeze_semantic_calibration.py`), EQUATE is
the three public JSONL splits, and the captures stay in local research storage (their SHA-256 is
in the frozen gold and checked by `bench.py`). `verifier_bench.py --from-readings` rescores saved
probabilities after a change to the gates without running the model.
