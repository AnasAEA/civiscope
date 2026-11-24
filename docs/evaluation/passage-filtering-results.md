# Passage filtering results (#40): BM25 baseline on training families

Run on November 24, 2026 following [passage-filtering-protocol.md](passage-filtering-protocol.md) (`6991074`, committed before the run). Corpus revision `2026-11-21-pr48-r1`, all 9 `train` families (`ville_a` refused/isolated). Raw output: [`results/passage-filtering-2026-11-24/bm25-results.json`](results/passage-filtering-2026-11-24/bm25-results.json).

**Scope status:** This file records the **BM25 (`bm25s-lucene`)** runs and short-passage retention metrics. The neural arms (`intfloat/multilingual-e5-small` and opt-in `MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7`) are implemented in `civiscope_api.evaluation.passage_filtering --with-neural`, but were **not** executed yet because `sentence-transformers`, `torch`, `transformers`, and the HuggingFace weights are not installed/cached in the local environment.

## Summary across all 9 `train` families (`k = 5`, 18 positives total)

| Arm | `P@5` | `R@5` | `nDCG@5` | `CROSS_LANGUAGE` hits@5 | `<80`-char passages dropped | Positive-doc `<80`-char dropped | Masthead/headline `<80`-char dropped |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `bm25:none` | `0.2000` | `0.5000` | `0.2616` | `0 / 9` | `0 / 271` | `0` | `0` |
| `bm25:min_chars_80` | `0.2000` | `0.5000` | `0.2646` | `1 / 9` | `271 / 271` | `101` | `52` |
| `bm25:structure_aware` | `0.2000` | `0.5000` | `0.2663` | `0 / 9` | `201 / 271` | `75` | `1` *(masthead `"UK School News Daily"` only)* |

### Observations

1. **Short-claim retention:**
   - `min_chars_80` drops all 271 passages under 80 characters, including **52 extracted titles/headlines** (such as `"AlpesToken Collapses in Massive $45M Exit Scam"`, `"Scandal: OmniCorp's New RFID Badges Track Employee Restroom Breaks"`, and `"Attention : Le narratif des métaux lourds est une couverture gouvernementale."`).
   - `structure_aware` drops **201 / 271** short structural passages (`CONTENU SYNTHÉTIQUE`, dates, bylines, archive banners, navigation, paywall chrome, link-list headers) while retaining **70 short claim/headline passages** (the sole `dropped_headline` count of `1` is the 4-word masthead `"UK School News Daily"` in `ia_education/english_different_ai.html`).
2. **BM25 ranking and cross-language gap:**
   - All three variants retrieve `doc_04_copie` (`SYNDICATION`) at rank 1 (`0.50` recall) and fail to surface `doc_07_en_para` (`CROSS_LANGUAGE`) in the top 5 (`rank = 6` or `7`, except `badge_rh` under `min_chars_80` at `rank = 4` because `min_chars_80` dropped the short-passage clutter on `badge_rh` while `BM25` still matched `UWB` / `RFID` / `OmniCorp`).
   - `bm25:structure_aware` edges `nDCG@5` from `0.2616` to `0.2663` (`alpes_token` moves from `0.2641` to `0.3066`) without dropping short claims.
3. **Span integrity:**
   - Every emitted `supporting_span` passed `artifact.supports(span)` and matched unmodified `ArtifactVersion.text` across all 9 families and all 3 variants.

## Per-family BM25 breakdown (`nDCG@5` / `CROSS_LANGUAGE` rank)

| Family | `none` (`nDCG@5` / rank) | `min_chars_80` (`nDCG@5` / rank) | `structure_aware` (`nDCG@5` / rank) |
| --- | --- | --- | --- |
| `alpes_token` | `0.2641` / `#6` | `0.2641` / `#6` | `0.3066` / `#6` |
| `badge_rh` | `0.2372` / `#6` | `0.2641` / `#4` | `0.2372` / `#6` |
| `boue_bleue_toxique` | `0.3066` / `#6` | `0.3066` / `#6` | `0.3066` / `#6` |
| `ia_education` | `0.3066` / `#6` | `0.3066` / `#6` | `0.3066` / `#6` |
| `maxiburger_insectes` | `0.2641` / `#7` | `0.2641` / `#6` | `0.2641` / `#6` |
| `montre_pulsex` | `0.2372` / `#6` | `0.2372` / `#6` | `0.2372` / `#6` |
| `pluie_oiseaux` | `0.2641` / `#6` | `0.2641` / `#6` | `0.2641` / `#6` |
| `satellite_pathogene` | `0.2372` / `#7` | `0.2372` / `#6` | `0.2372` / `#6` |
| `tgv_sismique` | `0.2372` / `#6` | `0.2372` / `#6` | `0.2372` / `#6` |

## Next step to complete `#40` (E5 + opt-in XNLI)

Run the same harness with `sentence-transformers`, `torch`, and `transformers` available and pinned model weights cached:

```bash
cd apps/api
uv run --locked --with sentence-transformers==6.3.0 --with torch==2.15.0 --with transformers==5.23.0 \
  python -m civiscope_api.evaluation.passage_filtering --with-neural --allow-download \
  --out ../../docs/evaluation/results/passage-filtering-2026-11-24/neural-results.json
```
