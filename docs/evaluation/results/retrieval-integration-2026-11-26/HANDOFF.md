# Retrieval Integration Investigation Handoff

Date: 2026-11-26  
Branch: `research/retrieval-integration-investigation`  
Base / source pins:
- `origin/main`: `00edb23`
- Salah `research/gpu-reranker-benchmark`: `7877e1b21623bf3144ca97afb4cc6a3bd3970bc1`
- Ilias PR #80 (`feat/structure-aware-passage-filter`): `e0ca0af`
- Models evaluated locally (cached, offline):
  - `intfloat/multilingual-e5-small` @ `614241f622f53c4eeff9890bdc4f31cfecc418b3`
  - `MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7` (unpinned in `verifier.py`, loaded from local HF cache)
- Holdout boundary: `ville_a` was never read, loaded, or executed.

## Decisions

1. **Conservative structural cleaning + cleaned E5** are candidates for opt-in integration (`passage_filter="conservative_dom"` with default `"none"`, and opt-in `RETRIEVAL_MODE=e5`).
2. **Neither existing cleaner is approved as-is** (PR #80 `e0ca0af` lost `32/51` evidence passages; Salah's `S0-C` `7877e1b` lost `21/51`, including `7/7` `<article><header>` `h1`/`h2` headlines).
3. **BGE-v2-m3 and larger rerankers remain research-only** (not cached locally, ~2.27 GB download avoided; Salah's `7877e1b` CPU telemetry shows `4.01 s` for 30 pairs).
4. **Current `verified` mode must remain disabled for hosted use** pending contextual verification improvements and CPU latency bounding.

## Key Findings

- **Experiment A (Cleaner robustness, 12 synthetic FR/EN HTML docs, 76 passages: 51 evidence, 25 boilerplate)**:
  - `raw_unfiltered`: `51/51` evidence kept, `0/25` boilerplate removed.
  - `pr80_regex` (`e0ca0af`): `19/51` evidence kept (`32` lost), `21/25` boilerplate removed, `0/7` `<article><header>` headlines kept.
  - `salah_s0c` (`7877e1b`): `30/51` evidence kept (`21` lost), `22/25` boilerplate removed, `0/7` `<article><header>` headlines kept (header-container check at `cleaners.py:258` runs before `is_primary_headline` at line 261; also drops repeated legitimate assertions, full linked claim sentences, and `"- "` list items).
  - `conservative_dom`: `51/51` evidence kept (`0` lost), `21/25` boilerplate removed (`84.0%`), `7/7` `<article><header>` headlines kept.
  - **Disclosure**: the `51/51` conservative cleaner score is from a targeted development corpus designed during this investigation to test those specific failure modes. It is not independent confirmation of the corrected implementation; an independent evaluation set is still required before promotion.
- **Experiment B (Production retrieval on `train_9`, 72 HTML docs, via `BM25Baseline`, `MultilingualEncoderRetriever`, and `AnalysisProcess`)**:
  - In-family (7 candidates): `e5_cleaned` reaches `0.6984` nDCG@5 vs `0.2616` `bm25_raw` (`+0.4368`, 95% CI `[+0.3376, +0.5437]`, exact sign-flip `p = 0.0039`, 9W/0T/0L) and `9/9` cross-language@5 (vs `0/9` BM25, `5/9` `e5_raw`).
  - All-corpus (71 candidates): `e5_cleaned` vs `e5_raw` improves nDCG@5 from `0.2133` to `0.5373` (`+0.3240`, 95% CI `[+0.1865, +0.4679]`, exact `p = 0.0156`, 7W/2T/0L) and Recall@10 from `38.9%` to `94.4%`.
  - Timing methodology: full `AnalysisProcess` spawn + `prepare()` + JSON IPC `investigate()` + `assemble_investigation()` on Apple Silicon (10 cores, 16 GB RAM, offline cache) vs `ANALYSIS_TIMEOUT_SECONDS = 10.0` (`PREPARE_TIMEOUT_SECONDS = 180.0`):
    - `bm25_cleaned`: `0.81 s` prepare, `4.8 ms` p50 (`9.5 ms` max) on 8-doc, `32.7 ms` on 72-doc.
    - `e5_cleaned`: `10.73 s` prepare, `125.2 ms` p50 (`939.9 ms` max) on 8-doc, `532.5 ms` on 72-doc.
- **Experiment C (Production `VerifiedSemanticRetriever.related()`, default thresholds `entailment=0.5`, `contradiction=0.6`, no threshold tuning)**:
  - Production best-span verification misclassified `20/20` `bench_20` `quote_only_denial` and `2/2` independent FR/EN quoted denials as `SAME_ASSERTION` (`100%` false support).
  - Bounded surrounding context (`+/- 1` adjacent passage, max `1200` chars, `supporting_spans` unchanged) reduced false `SAME_ASSERTION` to `1/20` on `bench_20` (`12` `opposing_stance`, `7` `topical_similarity`) and `0/2` on independent fixtures, and doubled `train_9` denial detection (`3/9` -> `6/9`).
  - Full `AnalysisProcess` warm latency for `verified` (cleaned 8-doc): `3.91 s` p50, `5.58 s` max (`0/9` timeouts at 10 s, `~560 ms/candidate` on CPU; >18 candidates will exceed the `10.0 s` worker timeout).

## Artifacts and Reproduction Commands

All scripts and raw JSON outputs are preserved in this branch:
- Report: `docs/evaluation/retrieval-integration-investigation-2026-11-26.md`
- Experiment A: `apps/api/evaluation/retrieval_integration_exp_a.py` -> `docs/evaluation/results/retrieval-integration-2026-11-26/exp_a_cleaner_robustness.json`
- Experiment B: `apps/api/evaluation/retrieval_integration_exp_b.py` -> `docs/evaluation/results/retrieval-integration-2026-11-26/exp_b_production_retrieval.json`
- Experiment C: `apps/api/evaluation/retrieval_integration_exp_c.py` -> `docs/evaluation/results/retrieval-integration-2026-11-26/exp_c_verification_diagnostic.json`

Run from `apps/api/` (offline, using local uv + HF caches):
```bash
PYTHONPATH=. uv run --no-sync python evaluation/retrieval_integration_exp_a.py
PYTHONPATH=. uv run --offline --with sentence-transformers --with transformers --with torch python evaluation/retrieval_integration_exp_b.py
PYTHONPATH=. uv run --offline --with sentence-transformers --with transformers --with torch python evaluation/retrieval_integration_exp_c.py
```

## Proposed Minimal Architecture (Next Phase)

1. Emit 5 compact structural signals (`block_tag`, `in_header`, `in_chrome_container`, `css_chrome_match`, `link_density`) during `extract_html()`'s single `_walk()` pass in `apps/api/src/civiscope_api/acquisition/extract.py`, keeping `text` and `passages` character offsets byte-for-byte identical.
2. Thread opt-in `passage_filter: Literal["none", "conservative_dom"] = "none"` through `chunk_artifacts()`, `BM25Baseline`, and `MultilingualEncoderRetriever` without altering `EvidenceSpan` offsets or production defaults.

### Flagged Architectural Issue: Artifact Identity vs Structural Metadata

**Do not blindly add optional structural metadata onto `Passage` inside `ArtifactVersion` without resolving artifact identity first.**

Today `artifact_version_id_for()` hashes `(artifact_id, text_digest, extraction.name, extraction.version)`. If optional structural metadata is stored on `ArtifactVersion.passages` without bumping `EXTRACTION_METHOD.version` (or keeping it in a separate sidecar keyed by `(version_id, extraction_meta_version)`), two acquisitions of the same text (one before the change with `structure=None` and one after with populated `structure`) would share the exact same `version_id` while having different stored JSON representations and different retrieval behavior under `conservative_dom`.

The next phase should decide explicitly between:
- **Option 1 (bump extraction version)**: emit `Passage.structure` under `EXTRACTION_METHOD(name="civiscope-html-text", version="2")`, giving new extractions a distinct `version_id` while preserving old `version="1"` artifacts untouched.
- **Option 2 (sidecar / run-scoped metadata)**: keep `ArtifactVersion` and `EXTRACTION_METHOD` unchanged and store structural passage annotations in a separate sidecar structure keyed by `version_id`, with explicit fallback when absent.

## Remaining Uncertainties

- The conservative cleaner's `51/51` score is from our targeted 12-doc development corpus, not an independent test split or live HTML crawl (e.g. GOV.UK snapshots).
- `train_9` has only 9 synthetic families; `ville_a` remains reserved for final pre-merge validation once the cleaner is implemented on real extraction metadata.
- `mDeBERTa-v3-base-xnli` showed low `SAME_ASSERTION` recall on `bench_20` paraphrases (`2/20` FR, `5/20` EN) and `7/20` false `OPPOSING_STANCE` on English paraphrases even on best-span inputs; contextual verification and candidate capping need a dedicated pass before hosted `verified` mode can be considered.
