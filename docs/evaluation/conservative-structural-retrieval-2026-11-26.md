# Conservative Structural Retrieval Integration and CPU Validation

Date: 2026-11-26  
Branch: `feat/conservative-structural-retrieval` (worktree from `origin/main` `4685b81`)  
Prior investigation: `research/retrieval-integration-investigation` (`0afab8fe`) and independent review on issue #47 (`#issuecomment-7194603183`).  
Holdout boundary: `ville_a` was never read, loaded, or executed.

## Summary

We integrated opt-in `conservative_dom` structural passage filtering into the production extraction, sidecar, chunking, and retrieval path while keeping production defaults unchanged (`RETRIEVAL_MODE=bm25`, `RETRIEVAL_PASSAGE_FILTER=none`).

Key architectural choices from the independent review:

- `ArtifactVersion`, `Passage`, `EXTRACTION_METHOD` (`civiscope-html-text` v1), `artifact_version_id_for()`, `artifact_versions` deduplication, and `publication_export.py` are unchanged.
- `extract_html()` emits five compact per-passage structural signals (`block_tag`, `in_header`, `in_chrome_container`, `css_chrome_match`, `link_density`) inside its existing `_walk()` pass without changing extracted text or character offsets.
- Structural metadata travels as an optional run-scoped sidecar `InvestigationRunResult.passage_structure` keyed by `(version_id, content_digest, meta_version)`. Missing or inconsistent metadata falls back explicitly to retaining all passages.
- `union_run()` merges sidecar entries in manifest order (oldest first) and only backfills an older metadata-less contribution when `content_digest` and passage count match. Metadata from a different HTML body with identical extracted text is never attached.
- `chunk_artifacts()` performs filtering without mutating `ArtifactVersion.passages` (no `model_copy`). Exact `SHARED_TEXT` observations in `observed_relationships()` and `shared_text_relationships()` stay unaffected.
- Non-default filtering appends `-fconservative_dom` to `MethodRef.version` for both `BM25Baseline` and `MultilingualEncoderRetriever` (and their worker wrappers `SeedAnchoredBM25` and `NeuralRetrieval`).
- `load_sentence_transformer_backend()` and `NeuralRetrieval` now default to explicit `device="cpu"`, and `NeuralRetrieval.prepare()` runs a small warmup forward pass outside any job lease.

## Corrections to the `0afab8fe` research report

The independent review on issue #47 flagged four omissions or framing issues in `0afab8fe`:

1. **Dev corpus framing**: the bottom-line table in `0afab8fe` called the 12-document synthetic cleaner set "the independent corpus", whereas it was a targeted development set built around `S0-C`'s specific failure modes. In this integration we added separate independent HTML regression fixtures in `apps/api/tests/retrieval/test_conservative_dom_integration.py`, including a GOV.UK Design System press release layout (`govuk-header`, `govuk-breadcrumbs`, `gem-c-title`, `gem-c-metadata`, `gem-c-govspeak`, `gem-c-contextual-sidebar`, `govuk-footer`) and a French municipal notice layout, exercising the real `extract_html()` -> `ArtifactPassageStructure` -> `chunk_artifacts(passage_filter="conservative_dom")` path.
2. **Denial retrieval coverage**: `0afab8fe` omitted the denial ranking trade-off in prose. On `train_9`, `e5_conservative_dom` drops in-family `Denial@5` from `9/9` (`bm25_none`) to `7/9` (`9/9` at `@10` and `9/9` in-pool), and all-corpus `Denial@5` is `6/9` vs `7/9` for `bm25_none` (`7/9` at `@10`, `9/9` in-pool). This must stay tracked before any future default promotion.
3. **Experiment C omitted `train_9` roles and expansion bug**: `0afab8fe` only tabulated `train_9` `denial` (`3/9 -> 6/9`) and omitted the other 6 `train_9` roles in the raw JSON (`syndication` `2/9 -> 3/9`, `temporal_conflict` `2/9 -> 3/9`, `multilingual_different_place` `2/9 -> 3/9`, `opposing_cause` `2/9`, `broken_login_wall` `2/9 -> 1/9`) as well as the `has_context_mismatch()` interaction where expanding context on `ia_education` pulled in a year/place token that overrode `contra=0.8525` to `topical_similarity`. Contextual XNLI verification is not integrated here and `RETRIEVAL_MODE=verified` remains disabled for hosted use.
4. **MPS vs CPU confounder and warmup spike**: `0afab8fe` ran `SentenceTransformer` without pinning `device="cpu"`, so on Apple Silicon it executed on MPS GPU rather than CPU, used a custom `PicklableE5Provider` with `art.model_copy`, had no warmup pass in `prepare()` (causing a 7.5x-11.6x first-call spike), and ran `n = 1` at 72 docs. All measurements below use the actual production `NeuralRetrieval(mode="e5", device="cpu")` through `AnalysisProcess` with repeated runs.

## Production retrieval quality on `train_9`

Script: `apps/api/evaluation/conservative_retrieval_validation.py`  
Raw output: `docs/evaluation/results/conservative-retrieval-2026-11-26/validation_results.json`

Every returned `EvidenceSpan` passed `artifact.supports(span)` with zero mutation to `ArtifactVersion.passages`. On `train_9` (72 HTML docs, 454 passages), `conservative_dom` kept 259 passages and dropped 195 boilerplate passages.

| Arm (production `AnalysisProcess`) | MethodRef version | In-fam nDCG@5 | In-fam XL@5 | In-fam Den@5 / @10 / Pool | All-72 nDCG@5 | All-72 R@10 | All-72 Den@5 / @10 / Pool |
|---|---|---:|---:|---|---:|---:|---|
| `bm25_none` (default) | `1.0-k1.2-b0.75-c1200-o200-tall` | 0.2616 | 0/9 | 9/9 / 9/9 / 9/9 | 0.0681 | 0.1111 | 7/9 / 7/9 / 9/9 |
| `bm25_conservative_dom` | `1.0-k1.2-b0.75-c1200-o200-tall-fconservative_dom` | 0.2663 | 0/9 | 9/9 / 9/9 / 9/9 | 0.0681 | 0.1667 | 6/9 / 8/9 / 9/9 |
| `e5_none` | `rev-614241f622f5-c1000-o150-m0-tall` | 0.5030 | 5/9 | 8/9 / 9/9 / 9/9 | 0.2133 | 0.3889 | 5/9 / 6/9 / 9/9 |
| `e5_conservative_dom` | `rev-614241f622f5-c1000-o150-m0-tall-fconservative_dom` | 0.6984 | 9/9 | 7/9 / 9/9 / 9/9 | 0.5373 | 0.9444 | 6/9 / 7/9 / 9/9 |

Paired `nDCG@5` comparisons (10,000-resample bootstrap 95% CI, seed 42, exact two-sided sign-flip test over `2^9 = 512`):

- In-family `e5_conservative_dom` vs `bm25_none`: `+0.4368`, 95% CI `[+0.3376, +0.5437]`, exact `p = 0.003906`, 9W/0T/0L.
- In-family `e5_conservative_dom` vs `e5_none`: `+0.1955`, 95% CI `[+0.0480, +0.3322]`, exact `p = 0.050781`, 7W/0T/2L.
- All-corpus (72 docs) `e5_conservative_dom` vs `e5_none`: `+0.3240`, 95% CI `[+0.1865, +0.4679]`, exact `p = 0.015625`, 7W/2T/0L.
- All-corpus (72 docs) `e5_conservative_dom` vs `bm25_none`: `+0.4692`, 95% CI `[+0.3066, +0.6395]`, exact `p = 0.007812`, 8W/1T/0L.

## Hosted-first validation and CPU-only telemetry

### Measurement environment boundary

All timings below were measured on **local Apple Silicon CPU** (`macOS-27.0.1-arm64`, 10 cores, Python 3.13.12, `torch 2.15.0`, `sentence-transformers 6.3.0`, explicit `device="cpu"`).

We did **not** run an emulated `linux/amd64` Docker benchmark for `e5` because no Linux PyTorch wheels are cached locally (running it would require downloading Linux PyTorch wheels) and Rosetta/QEMU emulation does not reflect native Google Cloud x86_64 vCPU performance anyway. Apple Silicon CPU numbers are useful as a lower-bound sanity check against MPS confounders, **not** as a substitute for actual hosted Google Cloud Linux amd64 vCPU benchmarks.

### Latency, warmup, IPC, and peak RSS (`AnalysisProcess`, `device="cpu"`)

Worker limits in production code: `ANALYSIS_TIMEOUT_SECONDS = 10.0`, `PREPARE_TIMEOUT_SECONDS = 180.0`, `LEASE_SECONDS = 30`, `LIVE_LEASE_SECONDS = 40`. Realistic single-run acquisition budgets are `max_page_fetches = 8` (`checkpoint_corpus.py`, `hosted/sources.py`, `acquisition/govuk.py`); multi-contribution reassembled unions scale to 16-32+ docs.

| Arm (`device="cpu"`) | Cold `prepare()` | 8-doc 1st call | 8-doc warm p50 / max (`n=9`) | 16-doc p50 / max (`n=5`) | 32-doc p50 / max (`n=5`) | 72-doc p50 / max (`n=9`) | Peak child RSS |
|---|---:|---:|---:|---:|---:|---:|---:|
| `bm25_none` | 0.72 s | 9.2 ms | 4.1 / 4.4 ms | 7.3 / 8.3 ms | 13.2 / 13.6 ms | 28.8 / 57.6 ms | 125.5 MB |
| `bm25_conservative_dom` | 0.68 s | 6.1 ms | 3.6 / 3.8 ms | 6.2 / 7.4 ms | 11.7 / 12.1 ms | 24.7 / 27.6 ms | 125.3 MB |
| `e5_none` | 6.83 s | 252.0 ms | 327.4 / 432.9 ms | 476.9 / 515.4 ms | 783.4 / 1090.1 ms | 1851.5 / 3110.3 ms | 940.5 MB |
| `e5_conservative_dom` | 9.03 s | 171.6 ms | 202.8 / 275.1 ms | 240.2 / 249.5 ms | 404.6 / 441.7 ms | 968.0 / 1290.1 ms | 1014.6 MB |

Takeaways from the CPU-only run:

- **Warmup eliminated the first-inference spike**: `e5_conservative_dom` first call after `prepare()` is `171.6 ms` vs `202.8 ms` warmed p50 (compared to `939.9 ms` vs `125.2 ms` before adding the warmup pass).
- **Filtering cuts E5 CPU inference time roughly in half**: at 72 docs, `e5_conservative_dom` runs in `968.0 ms` p50 (`1.29 s` max) vs `1851.5 ms` p50 (`3.11 s` max) for `e5_none`, because dropping boilerplate reduces the number of chunks encoded.
- **Extraction and sidecar IPC overhead are negligible**:
  - `extract_html()` across all 72 `train_9` HTML docs: `0.239 ms` p50, `2.803 ms` max, `21.95 ms` total.
  - JSON sidecar delta on an 8-doc run: `16,894 B` -> `23,408 B` (`+6,514 B`).
  - JSON IPC serialize + deserialize on an 8-doc run: `0.13 ms` + `0.72 ms` (`< 1 ms` total).
  - Adversarial HTML test (200 nested `<div>`s, 200 CSS classes, 600 nav links) completes extraction + `conservative_dom` chunking in well under `500 ms` with `len(passage_meta) == len(passages)`.
- **Timeout and lease margins**:
  - On Apple Silicon CPU, `e5_conservative_dom` uses `~2%` of `ANALYSIS_TIMEOUT_SECONDS` (10 s) at 8 docs, `~4%` at 32 docs, and `~13%` max at 72 docs.
  - Even assuming a conservative 3x-5x slowdown on smaller hosted Linux amd64 vCPUs (e.g. 2 vCPU), 8-doc (`~0.6-1.0 s`) and 32-doc (`~1.2-2.0 s`) runs stay well inside the 10 s analysis timeout and 30 s / 40 s job leases, whereas 72-doc unions could approach `4-6 s` and should be measured directly on the target Cloud Run / GCE machine type before enabling `e5` in production.

### Packaging, image size, and cloud sizing for Google Cloud (`linux/amd64`)

- **Current baseline hosted API image**: `civiscope-synthetic-api:8b71594` (built from `deploy/google-cloud/integration/private-api.Dockerfile` with `uv sync --locked --no-dev --extra hosted`) is **530 MB**. It does not include `torch`, `transformers`, or `sentence-transformers`.
- **Pinned E5 model footprint**: `intfloat/multilingual-e5-small` @ `614241f622f53c4eeff9890bdc4f31cfecc418b3` (MIT) is **486 MB** on disk in the local Hugging Face cache (**470 MB** excluding the unused `onnx/` directory: `449 MB` `model.safetensors`, `16 MB` `tokenizer.json`, `4.8 MB` `sentencepiece.bpe.model`).
- **Python ML dependencies on `linux/amd64`**:
  - Installing default PyPI `torch` on Linux pulls CUDA libraries (`> 2 GB` unpacked). Any hosted `linux/amd64` worker image for `RETRIEVAL_MODE=e5` **must** install CPU-only PyTorch (`--index-url https://download.pytorch.org/whl/cpu`, `~200-250 MB` wheel) alongside `sentence-transformers` and `transformers`.
  - Expected total `linux/amd64` E5 worker image size with baked-in pinned weights (without `onnx/`): roughly **1.3-1.6 GB** (`530 MB` base + `~350-500 MB` CPU torch/transformers/st + `470 MB` weights), or `~0.9-1.1 GB` if weights are mounted from an Artifact Registry / GCS read-only cache at startup.
- **Expected cloud CPU and memory sizing**:
  - `RETRIEVAL_MODE=bm25` (default, with `none` or `conservative_dom`): `~125 MB` child RSS; runs comfortably on 1 vCPU / 512 MiB-1 GiB RAM.
  - `RETRIEVAL_MODE=e5`: observed child process peak RSS is **1,015 MB** (`~832 MB` after `prepare()`, peaking at `1,015 MB` during inference). Alongside the parent worker process, a hosted E5 worker needs **at least 2 GiB RAM** (preferably 4 GiB if concurrent or large unions are expected) and **>= 2 vCPU** to keep `prepare()` and multi-document inference comfortably inside `PREPARE_TIMEOUT_SECONDS` (180 s) and `ANALYSIS_TIMEOUT_SECONDS` (10 s).

## Remaining hosted validation gaps

Before promoting `RETRIEVAL_PASSAGE_FILTER=conservative_dom` or `RETRIEVAL_MODE=e5` to a hosted default:

1. **Native Google Cloud `linux/amd64` CPU benchmark**: measure `NeuralRetrieval(mode="e5", passage_filter="conservative_dom", device="cpu")` inside the actual target Cloud Run / GCE container image (CPU-only PyTorch wheel + pinned snapshot) to confirm real vCPU latency, `prepare()` cold-start time, and container RSS under the target CPU/memory allocation.
2. **Reserved holdout gate (`ville_a`)**: untouched here; run `ville_a` only as the final pre-promotion gate, checking both `nDCG@5` and `Denial@5` / `Denial@10` coverage.
3. **Live GOV.UK crawl verification**: unit tests cover a realistic GOV.UK Design System layout, but a bounded live-pilot dry run against real GOV.UK pages is still worthwhile before flipping `RETRIEVAL_PASSAGE_FILTER` on by default.

## Reproduction commands

From `apps/api/`:

```bash
# Unit and regression suite (base venv, no ML packages required)
uv run --no-sync pytest tests/acquisition/ tests/contracts/ tests/investigation/ tests/retrieval/ tests/test_publication_export.py tests/test_settings.py -q

# CPU-only NeuralRetrieval integration test (offline cached ML packages)
uv run --offline --with sentence-transformers --with transformers --with torch pytest tests/retrieval/test_conservative_dom_integration.py -v

# Full train_9 CPU-only production validation benchmark (ville_a excluded)
PYTHONPATH=. uv run --offline --with sentence-transformers --with transformers --with torch python evaluation/conservative_retrieval_validation.py
```
