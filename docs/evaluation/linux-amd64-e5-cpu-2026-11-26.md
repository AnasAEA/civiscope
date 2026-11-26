# Linux `x86_64` CPU, `2 vCPU` Container, and BM25 `conservative_dom` Validation

Date: 2026-11-26 (metadata & BM25 audit updated 2026-11-28 on `9ec0dc2`)  
Branch: `eval/linux-amd64-e5-cpu-benchmark` (PR `#102`, follows PR `#99` without modifying production defaults)  
Recorded by: Ilias El Marzouki (`@iliaselmarzouki2006-gif`)  
Holdout boundary: `ville_a` was never read, loaded, or executed; production defaults remain unchanged (`RETRIEVAL_MODE=bm25`, `RETRIEVAL_PASSAGE_FILTER=none`).

## Why this benchmark ran

[Conservative structural retrieval validation (26 November 2026)](conservative-structural-retrieval-2026-11-26.md) established quality and CPU-only timings on Apple Silicon (`macOS-27.0.1-arm64`, 10 cores) and flagged a **native `linux/amd64` container CPU benchmark** as Remaining Validation Gap #1 before promoting `e5` or `conservative_dom` in Google Cloud hosted workers.

All runs below exercise the production pipeline (`AnalysisProcess` IPC + `SeedAnchoredBM25` / `NeuralRetrieval(mode="e5", device="cpu")`, Python `3.13.18`, `torch==2.15.0+cpu`, `torch_num_threads=4`, `sentence-transformers==6.3.0`, `transformers==5.24.1`, `HF_HUB_OFFLINE=1`):

1. **Native Linux `x86_64` host (`effective_cpu_limit=8`, no cgroup cap)**: [`results/linux-amd64-e5-cpu-2026-11-26/native_x86_64.json`](results/linux-amd64-e5-cpu-2026-11-26/native_x86_64.json)
2. **`linux/amd64` Docker container (`python:3.13-slim-bookworm`, `--cpus=2 --memory=4g --memory-swap=4g`, cgroup `effective_cpu_limit=2.0`, `cgroup_memory_limit_mb=4096.0`)**: [`results/linux-amd64-e5-cpu-2026-11-26/docker_2vcpu_4gb.json`](results/linux-amd64-e5-cpu-2026-11-26/docker_2vcpu_4gb.json)
3. **Constrained `2 GiB` memory smoke check (`--cpus=2 --memory=2g --memory-swap=2g`)**: `tests/retrieval/test_conservative_dom_integration.py` + `evaluation/test_e5_cpu_integration.py` (`11 passed in 22.96s`, zero OOM).
4. **BM25 + `conservative_dom` denial preservation and evidence quality audit on `train_9`**: [`results/linux-amd64-e5-cpu-2026-11-26/bm25_conservative_dom_audit.json`](results/linux-amd64-e5-cpu-2026-11-26/bm25_conservative_dom_audit.json)

`docker_2vcpu_4gb.json` was run with `configured_analysis_timeout_seconds = 30.0` (`timeout_override_active: true`) so timings beyond the production `10.0 s` worker limit (`ANALYSIS_TIMEOUT_SECONDS`) could be measured cleanly alongside exact `> 10.0 s` breach counts (`exceeded_production_10s_fraction`).

## 1. Latency, cold `prepare()`, and Peak RSS across platforms (`train_9`)

Retrieval quality metrics reproduced identically across macOS `arm64`, native Linux `x86_64`, and the `2 vCPU` container (`e5_conservative_dom`: in-family `nDCG@5 = 0.6984`, `XL@5 = 9/9`, `Den@5 = 7/9`; all-72 `nDCG@5 = 0.5373`, `R@10 = 0.9444`, `Den@5 = 6/9`; `100%` exact spans).

| Environment & Arm (`device="cpu"`) | Cold `prepare()` | 8-doc 1st / warm p50 / max (`n=9`) | 16-doc p50 / max (`n=5`) | 32-doc p50 / max (`n=5`) | 72-doc p50 / max (`n=9`) | `> 10 s` at 32 / 72 docs | Peak child RSS |
|---|---:|---:|---:|---:|---:|---:|---:|
| macOS `arm64` 10c — `bm25_none` *(PR `#99`)* | 0.72 s | 9.2 / 4.1 / 4.4 ms | 7.3 / 8.3 ms | 13.2 / 13.6 ms | 28.8 / 57.6 ms | `0/5` / `0/9` | 125.5 MB |
| Linux `x86_64` 8c — `bm25_none` | 0.87 s | 10.8 / 7.0 / 7.5 ms | 11.7 / 13.0 ms | 21.5 / 22.8 ms | 44.2 / 92.5 ms | `0/5` / `0/9` | 125.1 MB |
| Docker `2 vCPU / 4 GiB` — `bm25_none` | 3.54 s | 18.3 / 8.5 / 9.3 ms | 14.1 / 14.6 ms | 26.0 / 26.8 ms | 55.2 / 111.1 ms | `0/5` / `0/9` | 128.6 MB |
| Linux `x86_64` 8c — `bm25_conservative_dom` | 0.86 s | 8.8 / 6.0 / 7.1 ms | 10.6 / 10.9 ms | 18.7 / 19.6 ms | 37.4 / 41.9 ms | `0/5` / `0/9` | 124.1 MB |
| Docker `2 vCPU / 4 GiB` — `bm25_conservative_dom` | 3.41 s | 12.6 / 7.5 / 7.8 ms | 12.5 / 12.8 ms | 22.4 / 23.0 ms | 47.1 / 49.6 ms | `0/5` / `0/9` | 127.9 MB |
| Linux `x86_64` 8c — `e5_none` | 15.03 s | 999.6 / 1042.9 / 1486.7 ms | 1545.8 / 2932.6 ms | 4059.1 / 5012.0 ms | 7587.3 / 8936.5 ms | `0/5` / `0/9` | 1106.3 MB |
| Docker `2 vCPU / 4 GiB` — `e5_none` | 19.25 s | 2970.2 / 3611.7 / 4973.1 ms | 4791.3 / 5796.8 ms | 7484.7 / 9511.6 ms | 18998.0 / 20271.9 ms | `0/5` / `9/9` | 1292.7 MB |
| macOS `arm64` 10c — `e5_conservative_dom` *(PR `#99`)* | 9.03 s | 171.6 / 202.8 / 275.1 ms | 240.2 / 249.5 ms | 404.6 / 441.7 ms | 968.0 / 1290.1 ms | `0/5` / `0/9` | 1014.6 MB |
| Linux `x86_64` 8c — `e5_conservative_dom` | 7.45 s | 775.2 / 1164.2 / 1761.3 ms | 1353.8 / 3099.4 ms | 3307.9 / 3452.1 ms | 6574.5 / 9536.2 ms | `0/5` / `0/9` | 1081.2 MB |
| **Docker `2 vCPU / 4 GiB` — `e5_conservative_dom`** | **20.58 s** | **1868.4 / 2421.5 / 4023.5 ms** | **4820.1 / 5197.2 ms** | **8196.8 / 9133.2 ms** | **16761.2 / 20333.8 ms** | **`0/5` / `9/9`** | **1297.4 MB** |

Note: Earlier `2 vCPU / 4 GiB` runs under heavier background host load pushed `32-doc` `e5_conservative_dom` above `10.0 s` as well (`10.92 s` p50, `11.17 s` max); even on an idle host, `32` docs (`9.13 s` max) leaves less than `0.9 s` of margin under `ANALYSIS_TIMEOUT_SECONDS = 10.0`, and `72` docs fail **`9/9`** families against `10.0 s` (`16.76-20.33 s`).

## 2. BM25 + `conservative_dom` on `train_9`: denial preservation and evidence quality

Audited via `apps/api/evaluation/bm25_conservative_dom_audit.py` across all 9 `train` families (zero `ville_a` access):

- **No denial statements dropped**: Across the 9 `denial` documents (`64` passages), `conservative_dom` dropped `29` non-substantive passages (`CONTENU SYNTHÉTIQUE` banners, publication dates, bylines, legal-reference headings, and outbound hyperlinks to the accused seed article) and kept all `35` substantive body/headline passages.
- **In-family denial preservation (`8` docs/family)**: `Denial@5` remains **`9/9`** for both `bm25_none` and `bm25_conservative_dom`. Four families improve denial rank (`alpes_token` `2 -> 1`, `badge_rh` `3 -> 2`, `boue_bleue_toxique` `2 -> 1`, `ia_education` `2 -> 1`, lifting in-family `nDCG@5` from `0.2616` to `0.2663`), one shifts within top 2 (`pluie_oiseaux` `1 -> 2`), and all 9 cite identical core denial paragraphs.
- **Why `all-72` `Denial@5` moves `7/9 -> 6/9` while `Denial@10` improves `7/9 -> 8/9`**:
  - Removing cross-corpus boilerplate improves `alpes_token` (`12 -> 9`, bringing it into `@10`) and `badge_rh` (`14 -> 11`) and lifts all-72 `Recall@10` from `0.1111` to `0.1667`.
  - The single `Denial@5` drop (`satellite_pathogene`, `rank 5 -> 9`) happens because **`bm25_none` ranked `dementi_officiel.html` at #5 solely by citing an outbound hyperlink citing the seed headline** (`'Article : "Un satellite s\'écrase dans le bois local"'`, `link_density=1.0`). With that link chrome filtered out, `bm25_conservative_dom` cites the actual meteorite denial paragraph (`"Il s'agit d'une météorite pierreuse de type chondrite..."`), which scores lower lexically against the seed (`10.41` vs `13.75`).
- **Evidence citation quality (`0%` boilerplate citations)**:
  - Under `bm25_none`, **`11/63` (`17.5%`)** of in-family target `supporting_spans` and **`142/639` (`22.2%`)** of all-72 target `supporting_spans` pointed directly at filtered-out boilerplate (mainly standalone publication timestamps like `"November 5, 2026 - 09:00 UTC"` or link chrome matching seed date tokens).
  - Under `bm25_conservative_dom`, boilerplate target citations drop to **`0/61` in-family and `0/597` all-72**; the 2 dropped in-family links were both unrelated cross-language negative controls (`english_different_chain.html` and `english_different_device.html`).

## 3. Operational conclusions for Google Cloud sizing

1. **`bm25` stays the safe default for `2 vCPU` hosted workers**: `< 60 ms` p50 (`72` docs), `0/9` timeouts, `~128 MB` child RSS. Even when paired with opt-in `conservative_dom`, it adds negligible overhead and removes `100%` of boilerplate citation spans.
2. **Hosted `e5_conservative_dom` requires either `>= 4 vCPU` or a document cap / higher analysis timeout**: `2 vCPU` passes `prepare()` (`20.58 s < 180 s`) and single `8-16` doc analyses (`< 5.2 s`), leaves minimal margin at `32` docs (`8.20 s` p50 / `9.13 s` max), and fails `9/9` families at `72` docs (`16.76-20.33 s > 10.0 s`).
3. **Memory & container image footprint**: Child RSS reaches `1,297 MB` (`2 vCPU` container) and `1,081-1,205 MB` on bare Linux host, so **`4 GiB` RAM** remains strongly recommended over `2 GiB`. Measuring `python:3.13-slim-bookworm` images matching `private-api.Dockerfile` gives **`524.8 MB`** base (`uv sync --locked --no-dev --extra hosted`), **`1,914.5 MB`** with CPU-only ML deps (`torch==2.15.0+cpu`, `sentence-transformers`, `transformers`), and **`2,696.2 MB`** with dereferenced `470 MiB` (`493 MB`) E5 weights baked in.

## Reproduction commands

```bash
# 1. BM25 conservative_dom denial & citation audit (base venv, ville_a excluded)
cd apps/api && uv run --no-sync python evaluation/bm25_conservative_dom_audit.py

# 2. Native Linux x86_64 benchmark (CPU-only torch venv)
HF_HUB_OFFLINE=1 PYTHONPATH=. <cpu-ml-venv>/bin/python evaluation/conservative_retrieval_validation.py \
  --output docs/evaluation/results/linux-amd64-e5-cpu-2026-11-26/native_x86_64.json

# 3. Containerized linux/amd64 (2 vCPU / 4 GiB, no swap)
docker run --rm --cpus=2 --memory=4g --memory-swap=4g \
  -e HF_HUB_OFFLINE=1 -e HF_HOME=/hf-ro -e HOME=/tmp -e PYTHONPATH=/work/apps/api \
  -v "$(pwd)":/work -v ~/.cache/huggingface:/hf-ro:ro \
  -w /work/apps/api <e5-cpu-eval-image> \
  /srv/civiscope/apps/api/.venv/bin/python evaluation/conservative_retrieval_validation.py \
  --analysis-timeout 30 \
  --output docs/evaluation/results/linux-amd64-e5-cpu-2026-11-26/docker_2vcpu_4gb.json
```
