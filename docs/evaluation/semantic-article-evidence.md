# Semantic evidence for unfamiliar articles

This research branch adds an offline analyzer for an existing format-1 capture. It reads the
reported article, extracts checkable assertions with exact source offsets, and searches the other
stored articles. The deployed analyzer and the
WMO and DART demo controls keep their existing paths.

## Candidate

1. spaCy's English dependency parser selects up to eight assertions from the lead. It splits a
   coordination when each side has its own subject and predicate and the first clause gives no
   leading qualifier that could apply to both. The result uses the original text. Obvious
   editorial labels, dangling coordinators and common unbound subjects are skipped. A remaining
   fragment can still depend on missing context.
2. Multilingual E5-small encodes each assertion and up to 120 available evidence passages. The
   analyzer fuses E5 and BM25 ranks and reads the first four paragraphs per claim. It records
   the three top-four runs separately for scoring. Copied wording is flagged before verification.
3. A directional cross-encoder reads the entire evidence passage as premise and the extracted
   assertion as hypothesis. Pair length is checked before inference. Scope checks guard proper
   names, time anchors, quantities, units, population and modality. Numeric differences stay
   with the deterministic comparator. A minimum score margin and a trained threshold govern
   each label. If neither label clears the threshold, or passages conflict, the result abstains.
4. The result gives artifact IDs, code-point ranges, exact quotes and reasons. A comparison
   describes what the cited passage establishes. It carries no truth probability.

The parser and models are pinned. The verifier candidates are mDeBERTa XNLI, MiniLM and an
English DeBERTa checkpoint trained with FEVER examples. All three are local CPU cross-encoders.
[spaCy English parser](https://spacy.io/models/en#en_core_web_sm) ·
[E5-small](https://huggingface.co/intfloat/multilingual-e5-small) ·
[mDeBERTa XNLI](https://huggingface.co/MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7) ·
[MiniLM NLI](https://huggingface.co/cross-encoder/nli-MiniLM2-L6-H768) ·
[DeBERTa with FEVER](https://huggingface.co/MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli)

## Evaluation protocol

The calibration sample has 90 SciFact train pairs and 90 official dev pairs, 30 per label in
each split. The sampler uses the rationale range when annotated and a cited abstract otherwise.
The labels and sampled pair IDs are fixed by hashing. On train, each label needs at least five
accepted examples and 90% empirical precision. The lowest passing threshold is used. A label
with no passing threshold is disabled. The dev pairs measure the operating point and the
coverage tradeoff at shared thresholds. These thresholds are decision policies for this sample.
[SciFact dataset and paper](https://aclanthology.org/2020.emnlp-main.609/)

The public holdout has 40 automatically extracted assertions across five genuine investigations.
The HSTS, NOAA, USGS and ORR captures use acquired article text. The PACE publication also has
archived NASA records added as contributions. Four assertions have a designated supporting
passage in the stored material. The other 36 have insufficient captured evidence under the
annotation. This public set has no labeled contradiction. The labels were assigned against
exact spans before running the final verification. A correct public decision must match both
the relationship and a designated evidence span. See the [frozen anchors and checksums](../../apps/api/evaluation/semantic_article/public-gold.json).

[MDN HSTS guide](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Strict-Transport-Security) ·
[NOAA seasonal article](https://buoybay.noaa.gov/web/news/spring-2024-brings-mixed-bag-habitat-conditions-bay-species) ·
[USGS earthquake report](https://www.usgs.gov/news/featured-story/strong-quake-and-aftershocks-rattle-eastern-taiwan) ·
[ORR rail usage release](https://www.orr.gov.uk/search-news/orr-says-most-journeys-made-great-britains-rail-network-1920) ·
[NASA PACE release](https://www.nasa.gov/news-release/nasa-launches-new-climate-mission-to-study-ocean-atmosphere/)

## Cloud benchmark

The benchmark used a temporary `e2-custom-4-8192` Compute Engine VM with four x86-64 vCPUs
and 8 GiB configured memory. The host reported Intel Broadwell and 8,123,988 KiB usable memory.
Weights were cached before each inference run. Each warm time includes decomposition, passage
ranking and verification. The original MiniLM numbers use three passes over each of the five
captures. The measured cold load is one fresh process with files already on disk.

| Verifier with the same parser and retrieval | Model assets | Peak RSS | Load / first warmup | Warm p50 / p95 | Public decisions / correct |
| --- | ---: | ---: | ---: | ---: | ---: |
| MiniLM, original calibration | 777 MiB | 1,918 MiB | 21.58 s / 0.26 s | 3.22 s / 8.23 s | 3/40 / 0 |
| mDeBERTa XNLI | 995 MiB | 2,300 MiB | 15.23 s / 1.17 s | 13.60 s / 68.86 s | 2/40 / 0 |

BM25 found 2 of the 4 designated public passages in its top four. E5 and the fused rank each
found 3. Those rankings only cover pages actually stored by collection. On the freshly acquired
GOV.UK article, all three ranked the one designated passage in their top four.

The 90-pair MiniLM policy on SciFact dev had 6.7% coverage and 6/6 correct decisions. Raw argmax
was 19/24 correct at 26.7% coverage. On the public articles the same policy made three decisions,
all false contradictions. It treated partial paragraphs about the right topic as contrary
assertions. The support label was disabled by the train calibration.

mDeBERTa's raw directional dev results were 30/49 correct at 54.4% coverage. In the fitted
policy they were 9/10 at 11.1% coverage. The two public decisions were false contradictions.
Its warm PACE runs took about 69 s. The two first-stage tests therefore showed a retrieval
benefit and failed to establish a safe public verdict policy.

A follow-up increased the train sample to 270 SciFact pairs, with the same dev set. It enabled
support at 0.80 and contradiction at 0.70. This policy made 9/9 correct SciFact dev decisions
at 10% coverage. On the original 40 public assertions it made three decisions and all three
were wrong, including a false support on a context-dependent extracted fragment. In a separate
fresh GOV.UK collection it abstained on all eight assertions. The top four included the one
designated passage, which covered the effective date. The classifier abstained when the report
used a relative date. This follow-up was calibrated on a laptop. The compute measurements above
come from the Linux VM. [Supplementary GOV.UK article](https://www.gov.uk/government/news/single-use-vapes-banned-from-1-june-2025) ·
[Supplementary frozen anchors](../../apps/api/evaluation/semantic_article/govuk-gold.json).

The public sample is small and the positive examples are concentrated in two captures. There
are no public contradiction labels. Exact offsets verify citations back to stored text. The
adjudication still depends on available passages and the frozen list of designated evidence.
The current verdict calibration needs domain-specific negatives from retrieved public passages
before it can be used for automatic public decisions.

## Replay

Run from `apps/api` in a Python environment with the API's base dependencies, CPU PyTorch
`2.15.0`, Transformers `5.23.0`, Sentence Transformers `6.3.0`, spaCy `3.8.11`, and the English
model wheel `3.8.0`. Pre-populate the pinned Hugging Face snapshots listed in `semantic_article.py`
and `retrieval/encoder.py`. Cached weights are required at inference time. The captures and
original full-text results belong in local research storage.

```sh
python evaluation/freeze_semantic_calibration.py /path/to/scifact/data > calibration.json
python evaluation/freeze_semantic_calibration.py /path/to/scifact/data \
  --train-per-label 90 > expanded-calibration.json
HF_HUB_OFFLINE=1 python evaluation/semantic_article_bench.py \
  --nli minilm --threads 4 --repeat 3 --calibration calibration.json \
  --gold evaluation/semantic_article/public-gold.json \
  /path/to/captures/{hsts-analysis,noaa,pace-frozen,quake-v2,rail}.json > benchmark.json
jq '{verifier, thresholds}' benchmark.json > policy.json
HF_HUB_OFFLINE=1 python evaluation/semantic_article_bench.py \
  --nli minilm --threads 4 --repeat 1 --thresholds policy.json /path/to/new-capture.json
```

The [expanded MiniLM policy](../../apps/api/evaluation/semantic_article/minilm-expanded-policy.json)
reproduces the second research setting without refitting. Use it for offline evaluation. The
observed errors make it unsuitable for automatic public verdicts.

Selective accuracy counts correct decisions divided by decisions. Coverage counts decisions
divided by extracted claims. RSS is measured for one process. Model load excludes downloads,
and warm time starts with the models loaded. Capture acquisition is outside the timing.
