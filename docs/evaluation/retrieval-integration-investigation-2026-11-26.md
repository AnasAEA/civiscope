# Independent Retrieval Integration Investigation

Date: 2026-11-26  
Branch: `research/retrieval-integration-investigation` (worktree from `origin/main` `00edb23`)  
Inputs inspected: Salah's `research/gpu-reranker-benchmark` pinned at `7877e1b`, Ilias's PR #80 (`e0ca0af`), Issue #47 protocol, and `origin/main` extraction/retrieval/verification/worker code.  
Holdout boundary: `ville_a` was never read, loaded, or executed in any experiment.

## Bottom line (Go / No-Go)

| Component | Recommendation | Condition / Rationale |
|---|---|---|
| Conservative DOM structural cleaner | **GO (opt-in first)** | Only after fixing four concrete bugs in Salah's `S0-C` (header-headline ordering, linked claim sentences, dashed list items, cross-doc repetition). Zero evidence loss (51/51) on the independent corpus while removing 84% of boilerplate. |
| PR #80 text-regex filter (`e0ca0af`) | **NO-GO** | Lost 32/51 evidence passages (62.7% loss) on the independent corpus due to `short_label`, numbered/bullet list prefixes, and corpus-specific phrase literals. |
| `multilingual-e5-small` + conservative cleaning | **GO (opt-in `RETRIEVAL_MODE=e5`)** | Largest production-ready gain: on `train_9`, in-family nDCG@5 jumps from `0.2616` to `0.6984` (+0.4368, 9W/0T/0L, exact `p = 0.0039`), cross-language@5 goes from `0/9` to `9/9`, and warm `AnalysisProcess` latency is `125 ms` p50 (vs `10 s` timeout). |
| `BAAI/bge-reranker-v2-m3` cross-encoder | **DEFER (no-go for CPU default)** | Not cached locally (~2.27 GB download avoided). Salah's `7877e1b` CPU telemetry shows `~4.0 s` for 30 pairs (`4.27 s` full path); workable only on GPU or as a tightly capped (`top_n <= 15`) opt-in stage, and premature before fixing cleaner + E5 integration. |
| `VerifiedSemanticRetriever` (`RETRIEVAL_MODE=verified`) | **NO-GO for default; fix context bug first** | Production best-span verification misclassified **22/22 (100%)** quoted denials (`20/20` `bench_20` + `2/2` independent) as `SAME_ASSERTION`. Adding bounded surrounding context (`+/- 1` passage, max 1200 chars) cuts false `SAME_ASSERTION` to `1/22` (4.5%) with no threshold tuning, but CPU latency (`3.9 s` p50 / `5.6 s` max on 8 docs) will exceed the `10 s` worker timeout above ~15-18 candidates. |

---

## Experiment A: Structural cleaner robustness

We built an independent 12-document synthetic corpus (6 French, 6 English; 76 passages: 51 evidence, 25 boilerplate) outside `train_9`, `bench_20`, and `ville_a` covering HTML5 `<article><header><h1>` headlines, short unpunctuated claims, repeated legitimate assertions, linked claim sentences, cookie/nav/paywall chrome, official documents with `<table>` and `<ol>`/`<ul>` evidence, and quoted claims followed by refutations. Every extracted passage was verified against `ArtifactVersion.supports(span)` on immutable text.

Script: `apps/api/evaluation/retrieval_integration_exp_a.py`  
Raw output: `docs/evaluation/results/retrieval-integration-2026-11-26/exp_a_cleaner_robustness.json`

| Cleaner | Evidence kept | Evidence lost | Boilerplate removed | `<article><header>` H1/H2 kept |
|---|---:|---:|---:|---:|
| Raw unfiltered | 51/51 (100.0%) | 0 | 0/25 (0.0%) | 7/7 |
| PR #80 regex (`e0ca0af`) | 19/51 (37.2%) | 32 | 21/25 (84.0%) | 0/7 |
| Salah `S0-C` (`7877e1b`) | 30/51 (58.8%) | 21 | 22/25 (88.0%) | 0/7 |
| Conservative DOM | 51/51 (100.0%) | 0 | 21/25 (84.0%) | 7/7 |

### Confirmed bugs in Salah's `S0-C` (`apps/api/evaluation/utils/cleaners.py`)

1. **Header-container ordering bug (`cleaners.py:258-261`)**: `if anc & {"header", "footer", "nav", "aside"}:` runs *before* `is_primary_headline = profile.block_tag in {"h1", "h2"}`. Because `extract.py` intentionally keeps `<header>` inside `<article>` and `<main>` (`_DROP_AT_PAGE_LEVEL` only drops `<header>` at `<body>` level), `S0-C` dropped **7/7** genuine `<h1>`/`<h2>` headlines inside `<article><header>` and `<main><header>` as `dom_chrome_tag`.
2. **Repeated legitimate assertions (`cleaners.py:268`)**: `repeated_count >= 4 and n < 60` dropped **10/10** occurrences of short wire/official statements (`Le préfet confirme la fermeture du tunnel.`, `The recall applies nationwide.`). Cross-document repetition is unsafe when syndication or official notices repeat short claims.
3. **Linked claim sentences (`cleaners.py:256`)**: `link_density >= 0.75 and n < 240` dropped **2/2** full claim sentences wrapped in an anchor tag (`<p><a href="...">...</a></p>`).
4. **Dashed official list items (`cleaners.py:283`)**: `nav_bullet` on `"- "` dropped **2/2** official inspection findings in `<ul><li>`.

The conservative DOM cleaner fixes all four (protecting `h1`/`h2` inside `<header>`, restricting link-density drops to `<li>`/link-boxes or short non-sentence labels, removing `"- "` nav-bullet and cross-document repetition rules, and removing corpus literals like `"metrics"`). It kept 51/51 evidence passages with 0 loss and removed 21/25 boilerplate passages (the 4 kept boilerplate items were three `<th>` table headers and one 8-word download sentence ending in a period).

> **Disclosure**: the `51/51` conservative cleaner result comes from this targeted 12-document development corpus built to exercise those failure modes, not from independent confirmation of the corrected implementation. Independent validation is still required before promoting it.

---

## Experiment B: Production-path retrieval

We ran the actual Civiscope production classes (`BM25Baseline`, `MultilingualEncoderRetriever`, `SeedAnchoredBM25`, and `AnalysisProcess` from `civiscope_api.investigation.isolation`) on all 9 `train` families in `data/synthetic/` (72 HTML documents, `ville_a` excluded). Conservative structural cleaning kept `259/454` passages (42.95% boilerplate dropped) without modifying `ArtifactVersion.text`, `version_id`, or `EvidenceSpan` offsets (`artifact.supports(span)` passed on 100% of returned spans).

Script: `apps/api/evaluation/retrieval_integration_exp_b.py`  
Raw output: `docs/evaluation/results/retrieval-integration-2026-11-26/exp_b_production_retrieval.json`

### In-family production mode (1 seed vs 7 candidates, 9 families)

| Arm | P@5 | R@5 | nDCG@5 | MRR | XLang@5 | Denial@5 | Paired nDCG@5 delta vs BM25 raw (95% CI, exact p) |
|---|---:|---:|---:|---:|---:|---:|---|
| `bm25_raw` (current default) | 0.2000 | 0.5000 | 0.2616 | 0.2463 | 0/9 | 9/9 | baseline |
| `bm25_cleaned` | 0.2000 | 0.5000 | 0.2663 | 0.2555 | 0/9 | 9/9 | `+0.0047` (`[0.0000, +0.0142]`, `p = 1.000`, 1W/8T/0L) |
| `e5_raw` (ablation) | 0.2889 | 0.7222 | 0.5030 | 0.5204 | 5/9 | 8/9 | `+0.2414` (`[+0.0775, +0.4129]`, `p = 0.031`, 6W/1T/2L) |
| `e5_cleaned` | **0.3778** | **0.9444** | **0.6984** | **0.6944** | **9/9** | 7/9 | **`+0.4368`** (`[+0.3376, +0.5437]`, `p = 0.0039`, 9W/0T/0L) |

### All-corpus fixed-depth mode (1 seed vs 71 candidates, 9 families)

| Arm | P@5 | R@5 | nDCG@5 | MRR | R@10 | R@20 | XLang@5 | Denial@5 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `bm25_raw` | 0.0222 | 0.0556 | 0.0681 | 0.1457 | 0.1111 | 0.1111 | 0/9 | 7/9 |
| `bm25_cleaned` | 0.0222 | 0.0556 | 0.0681 | 0.1747 | 0.1667 | 0.3333 | 0/9 | 6/9 |
| `e5_raw` | 0.0889 | 0.2222 | 0.2133 | 0.3553 | 0.3889 | 0.6111 | 1/9 | 5/9 |
| `e5_cleaned` | **0.2444** | **0.6111** | **0.5373** | **0.6852** | **0.9444** | **0.9444** | **7/9** | 6/9 |

In all-corpus mode, `e5_cleaned` beats `e5_raw` by `+0.3240` nDCG@5 (`95% CI [+0.1865, +0.4679]`, exact `p = 0.0156`, 7W/2T/0L). The reason is straightforward: without cleaning, E5 matches shared synthetic boilerplate across unrelated families, pushing true paraphrases and cross-language matches out of top-10. Cleaning alone barely moves BM25 (`+0.0047` in-family) because BM25 still cannot match English paraphrases (`0/9` cross-language).

### Complete `AnalysisProcess` latency vs `ANALYSIS_TIMEOUT_SECONDS = 10.0 s`

Measured on Apple Silicon (10 cores, 16 GB RAM, local HF cache, full child-process spawn + JSON IPC + `assemble_investigation`):

| Arm | Cold `prepare()` | Warm 8-doc p50 | Warm 8-doc max | Warm 72-doc | Fits 10 s timeout? |
|---|---:|---:|---:|---:|---|
| `bm25_raw` | 1.74 s | 7.4 ms | 23.4 ms | 37.2 ms | Yes |
| `bm25_cleaned` | 0.81 s | 4.8 ms | 9.5 ms | 32.7 ms | Yes |
| `e5_raw` | 11.92 s | 202.5 ms | 2348.9 ms | 716.2 ms | Yes |
| `e5_cleaned` | 10.73 s | **125.2 ms** | **939.9 ms** | **532.5 ms** | Yes |

Cleaning cuts warm E5 latency by 38% (fewer passages to encode) and keeps 72-doc analysis under `0.55 s`. Cold `prepare()` takes `~10.7 s`, well inside `PREPARE_TIMEOUT_SECONDS = 180.0 s`.

### BGE-v2-m3 reranker audit (not downloaded locally)

`BAAI/bge-reranker-v2-m3` is not in the local Hugging Face cache (~2.27 GB), so we did not download it. From Salah's pinned `7877e1b` diagnostics (`phase0_pre_m3_diagnostics.json`):
- On `bench_20`, `e5_only` + `BGE-v2-m3` (top-20) reaches `0.4581` semantic nDCG@5 (vs `0.2916` for E5 alone).
- On CPU, `BGE-v2-m3` takes `3.0 s` to load, `2.38 s` for 18 pairs, and `4.01 s` for 30 pairs (`4.27 s` estimated full path). That fits `10.0 s` only when the candidate pool is strictly capped and `VerifiedSemanticRetriever` (which itself takes `3.9-5.6 s` on 8 docs) is not also running on CPU. Adding BGE before shipping conservative cleaning + E5 is unnecessary complexity for now.

---

## Experiment C: Production verifier diagnostic

We ran the unmodified production `VerifiedSemanticRetriever.related()` (`e5-small` + `mDeBERTa-v3-base-xnli`, default thresholds `entailment=0.5`, `contradiction=0.6`, no threshold tuning) against:
1. All 20 families from Salah's `benchmark_20_families_specs.json` (`quote_only_denial`, `direct_denial`, `fr_paraphrase`, `en_paraphrase`, `temporal_conflict`).
2. The 2 independent FR/EN quoted-denial pairs from Experiment A.
3. All 9 `train_9` families (cleaned passages).

We compared production best-span verification (`rel.supporting_spans[1].quote`) against bounded surrounding context (`+/- 1` adjacent passage around the selected span, preferring the following passage first, capped at 1200 chars, keeping `rel.supporting_spans` unchanged).

Script: `apps/api/evaluation/retrieval_integration_exp_c.py`  
Raw output: `docs/evaluation/results/retrieval-integration-2026-11-26/exp_c_verification_diagnostic.json`

| Suite & role | n | Production best-span | Bounded surrounding context (`+/- 1` passage) |
|---|---:|---|---|
| `bench_20` `quote_only_denial` | 20 | **20 `same_assertion`** (100% false support) | **12 `opposing_stance`**, 7 `topical_similarity`, **1 `same_assertion`** |
| Independent FR/EN `quote_only_denial` | 2 | **2 `same_assertion`** (100% false support) | **1 `opposing_stance`**, 1 `topical_similarity`, **0 `same_assertion`** |
| `train_9` `denial` | 9 | 3 `opposing_stance`, 6 `topical_similarity` | **6 `opposing_stance`**, 3 `topical_similarity` |
| `bench_20` `direct_denial` | 20 | 18 `opposing_stance`, 2 `topical_similarity` | 15 `opposing_stance`, 5 `topical_similarity` |
| `bench_20` `temporal_conflict` | 20 | 20 `topical_similarity` | 20 `topical_similarity` |
| `bench_20` `fr_paraphrase` | 20 | 2 `same_assertion`, 15 `topical`, 3 `opposing` | 1 `same_assertion`, 15 `topical`, 4 `opposing` |
| `bench_20` `en_paraphrase` | 20 | 5 `same_assertion`, 8 `topical`, 7 `opposing` | 2 `same_assertion`, 10 `topical`, 8 `opposing` |

Two findings stand out:
1. **Quoted-denial inversion is 100% reproducible in production**: E5 selects the `<blockquote>` quoting the seed claim, and `VerifiedSemanticRetriever` scores only that quote, labeling `22/22` quoted denials as `SAME_ASSERTION`. Passing bounded surrounding context to XNLI eliminates `21/22` false `SAME_ASSERTION` labels without touching `supporting_spans` or tuning thresholds, and doubles denial recall on `train_9` (`3/9` -> `6/9`).
2. **Verifier quality and CPU latency limits**: Even on best-span inputs, `mDeBERTa-v3-base-xnli` has low `SAME_ASSERTION` recall on multi-sentence paraphrases (`2/20` FR, `5/20` EN) and high false `OPPOSING_STANCE` on English paraphrases (`7/20`). In `AnalysisProcess` on CPU (note `verifier.py` only moves to `"cuda"`, not `"mps"`), 8-doc cleaned runs took `3.91 s` p50 / `5.58 s` max (`0/9` timeouts at 10 s, cold prepare `9.89 s`). Because XNLI scales linearly with candidate count (`~560 ms` per candidate), runs with ~18+ candidates will hit `ANALYSIS_TIMEOUT_SECONDS = 10.0`.

---

## Smallest architectural change for structural metadata

Today `extract_html()` walks the lxml DOM once and discards tag, ancestor, and CSS context, forcing research code (`corpus.py`) to duplicate `_walk()`. The smallest change that avoids duplicating extraction logic and preserves every immutability invariant is:

1. **`apps/api/src/civiscope_api/acquisition/extract.py`**: Record a small `ExtractedPassageMeta(block_tag, in_header, in_chrome_container, css_chrome_match, link_density)` per passage during the existing `_walk()` pass (computing `link_density` in 3 lines from the already-computed `ExtractedDocument.links` overlaps). Keep `ExtractedDocument.text` and `ExtractedDocument.passages` offsets byte-for-byte identical.
2. **`apps/api/src/civiscope_api/contracts/artifacts.py`**: Decide artifact identity before storing structural metadata. Because `artifact_version_id_for()` hashes `(artifact_id, text_digest, extraction.name, extraction.version)`, adding optional `Passage.structure: PassageStructure | None = None` without bumping `EXTRACTION_METHOD.version` would allow two stored representations of the same `version_id` to differ. The next phase should choose explicitly between bumping `EXTRACTION_METHOD.version` or storing structural metadata in a sidecar keyed by `version_id` (not implemented here).
3. **`apps/api/src/civiscope_api/acquisition/collector.py`**: Pass `ExtractedPassageMeta` into `Passage(..., structure=...)` when constructing `ArtifactVersion` (~4 lines).
4. **`apps/api/src/civiscope_api/retrieval/chunking.py` (plus `bm25.py`, `encoder.py`)**: Add opt-in `passage_filter: Literal["none", "conservative_dom"] = "none"` to `chunk_artifacts()`. When `passage_filter == "conservative_dom"` and `passage.structure is not None`, skip boilerplate passages before `_split_passage_ranges()`; fall back to keeping all passages if a document would become empty. Production default remains `"none"` until explicitly promoted after held-out validation.

## Unresolved limitations and next steps

- `train_9` has only 9 synthetic families; confidence intervals are narrow for `e5_cleaned vs bm25_raw`, but real-world HTML diversity (beyond our 12-doc Experiment A corpus) still needs verification on live/GOV.UK snapshots before changing production defaults.
- `ville_a` remains untouched and reserved for the final pre-merge gate once the conservative cleaner is implemented on `Passage.structure`.
- Before enabling `RETRIEVAL_MODE=verified` in production, `VerifiedSemanticRetriever` needs bounded-context verification (with a cap on candidates verified per run so CPU latency stays under `10.0 s`) and a separate investigation into why `mDeBERTa-v3-base-xnli` misclassifies `7/20` English paraphrases as `OPPOSING_STANCE`.
