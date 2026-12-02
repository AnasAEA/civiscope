# Semantic evidence for unfamiliar articles

This research branch adds an offline analyzer for an existing format-1 capture. It reads the
reported article, extracts checkable assertions with exact source offsets, and searches the other
stored articles. It never uses the seed as its own evidence. The deployed analyzer and the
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

The parser and models are pinned. The two verifier checkpoints are directional mDeBERTa XNLI
and the smaller MiniLM cross-encoder. Neither needs a GPU or a hosted prediction endpoint.
[spaCy English parser](https://spacy.io/models/en#en_core_web_sm) ·
[E5-small](https://huggingface.co/intfloat/multilingual-e5-small) ·
[mDeBERTa XNLI](https://huggingface.co/MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7) ·
[MiniLM NLI](https://huggingface.co/cross-encoder/nli-MiniLM2-L6-H768)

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

## Replay

Run from `apps/api` in a Python environment with the API's base dependencies, CPU PyTorch
`2.15.0`, Transformers `5.23.0`, Sentence Transformers `6.3.0`, spaCy `3.8.11`, and the English
model wheel `3.8.0`. Pre-populate the pinned Hugging Face snapshots listed in `semantic_article.py`
and `retrieval/encoder.py`. Cached weights are required at inference time. The captures and
original full-text results belong in local research storage.

```sh
python evaluation/freeze_semantic_calibration.py /path/to/scifact/data > calibration.json
HF_HUB_OFFLINE=1 python evaluation/semantic_article_bench.py \
  --nli minilm --threads 4 --repeat 3 --calibration calibration.json \
  --gold evaluation/semantic_article/public-gold.json \
  /path/to/captures/{hsts-analysis,noaa,pace-frozen,quake-v2,rail}.json > benchmark.json
jq '{verifier, thresholds}' benchmark.json > policy.json
HF_HUB_OFFLINE=1 python evaluation/semantic_article_bench.py \
  --nli minilm --threads 4 --repeat 1 --thresholds policy.json /path/to/new-capture.json
```

Selective accuracy counts correct decisions divided by decisions. Coverage counts decisions
divided by extracted claims. RSS is measured for one process. Model load excludes downloads,
and warm time starts with the models loaded. Capture acquisition is outside the timing.
