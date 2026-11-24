# Passage filtering protocol (#40)

Pre-registered November 24, 2026 by Ilias El Marzouki (`@iliaselmarzouki2006-gif`) on branch `feat/structure-aware-passage-filter`, before running any filtering variant on the training families.

## Question

In the second-pass audit (`docs/research/2026-11-civiscope-audit/14-second-pass-automation-audit.md`), E5 retrieved 5 of 8 English paraphrases by default and 8 of 8 when short passages were dropped. Our hypothesis is that short structural passages (dates, bylines, archive banners, navigation, link-list labels, and repeated synthetic headers) match across pages and push claim-bearing passages down.

A naive `len < 80` character cutoff also drops short claim-bearing passages (for example, `<h1>` headlines in `english_paraphrase.html` or short one-line claims/denials). We evaluate a structure-aware filter against both baselines:

1. Does `structure_aware` match or improve `Recall@5`, `P@5`, and `nDCG@5` over `none` and `min_chars_80` for BM25 and E5 on the training families?
2. How many gold-relevant short passages (`< 80` chars) does each variant drop?
3. Does every emitted `supporting_span` still resolve identically against the unmodified `ArtifactVersion.text`?

## Corpus, split, and isolation

- **Training families (9):** `alpes_token`, `badge_rh`, `boue_bleue_toxique`, `ia_education`, `maxiburger_insectes`, `montre_pulsex`, `pluie_oiseaux`, `satellite_pathogene`, `tgv_sismique` (`split: train`, `corpus_revision: 2026-11-21-pr48-r1`).
- **Held-out reserve (`ville_a`):** explicitly refused by the evaluation runner; never read or run during development.
- **Full-family pool (isolated from acquisition):** every family runs retrieval over **all 8 documents** defined in its manifest, extracted locally with `acquisition.extract.extract_html` (not only collector-fetched pages). That prevents `#39` acquisition gaps from confounding `#40` retrieval measurements.
- **Label mapping to `retrieval/evaluation.py`:**
  - `doc_01_original` -> seed (anchor)
  - `doc_04_copie` (`shared_text`) -> `CandidateLabel.SYNDICATION` (positive)
  - `doc_07_en_para` (`same_assertion`) -> `CandidateLabel.PARAPHRASE` / `CROSS_LANGUAGE` (`CROSS_LANGUAGE`, positive)
  - `doc_02_dementi` (`denial` / `opposing_stance`) -> `CandidateLabel.DENIAL` (negative control for retrieval relevance; expected `OPPOSING_STANCE` in XNLI)
  - `doc_03_rumeur` (`opposing_cause`) -> `CandidateLabel.SAME_TOPIC_OTHER_CLAIM` (negative control for `SAME_ASSERTION`; see [corpus-second-pass-review.md](corpus-second-pass-review.md) regarding claim-level caveats)
  - `doc_05_date` (`temporal_conflict`) -> `CandidateLabel.OLD_YEAR_OR_PLACE`
  - `doc_08_en_diff` (`multilingual_different_place`) -> `CandidateLabel.OLD_YEAR_OR_PLACE`
  - `doc_06_cassee` (`broken_login_wall`, no gold relation to seed) -> `CandidateLabel.UNRELATED`
  - Positive set per family: `doc_04_copie` (`SYNDICATION`) and `doc_07_en_para` (`CROSS_LANGUAGE`) = **2 positives per family** (18 total across 9 families). Note: we also track `CROSS_LANGUAGE` (`doc_07_en_para`) rank separately so lexical copy matching on `doc_04_copie` cannot mask paraphrase recall.

## Variants

Filtering applies **only** to which passages are indexed for ranking (`chunk_artifacts(..., passage_filter=...)`). Stored `ArtifactVersion.text`, `ArtifactVersion.passages`, and character offsets stay completely untouched.

1. **`none` (baseline):** current `chunk_artifacts` behavior — every non-whitespace passage is indexed.
2. **`min_chars_80` (audit reference):** drop every passage strictly shorter than 80 characters (`len(text.strip()) < 80`).
3. **`structure_aware` (candidate):** drop passages identified as structural noise while preserving short claim-bearing passages:
   - **Synthetic marker & repeated short chrome:** exact synthetic markers (`CONTENU SYNTHÉTIQUE`) or short passages (`< 60` chars) repeated identically across `>= 4` documents in the same family (headlines appear on at most 3: original, copy, archive).
   - **Dates & bylines:** passages matching publication/update/archive date stamps or author bylines without claim clauses (e.g. `Publié le ...`, `Published: ...`, `Date du rapport : ...`, `Observation du ...`, `Diffusé le ...`, `Posté par ...`, `10 NOVEMBRE 2026 - 08:00 UTC | PAR LA RÉDACTION`).
   - **Archive / cache / paywall chrome:** short banners (`MODE ARCHIVE WEB ...`, `ARCHIVE RESTAURÉE ...`, `CACHED VERSION: ...`, `Accès Réservé`, `Abonnement requis`, `Connectez-vous pour ...`).
   - **Navigation & link-list chrome:** menu items (`Navigation`, `- Accueil`, ...), trailing-colon section headers (`Sources liées au dossier :`, `Related Documents:`, ...), short label-only headers (`METRICS`, `DANS CETTE ÉDITION`), and pure single-anchor link labels (`< 120` chars where the entire passage equals a single extracted `<a>` link span).
   - **Fallback guard:** if filtering would leave an artifact with zero passages (e.g. an extremely sparse stub), retain all its passages so no document silently vanishes.

## Metrics and controls

- **Retrieval (`k = 5`):** `Recall@5`, `P@5`, `nDCG@5`, and `CROSS_LANGUAGE` (`doc_07_en_para`) hit count & rank, computed separately for:
  - `BM25Baseline` (`bm25s-lucene`, `chunk_size=1200`, `chunk_overlap=200`)
  - `MultilingualEncoderRetriever` (`intfloat/multilingual-e5-small`, pinned revision `614241f622f53c4eeff9890bdc4f31cfecc418b3`, `chunk_size=1000`, `chunk_overlap=150`) when neural dependencies and pinned weights are available locally.
- **Short-claim retention metric:** for each family and variant, count how many short passages (`< 80` chars) in `POSITIVE_LABELS` artifacts (`doc_01_original`, `doc_04_copie`, `doc_07_en_para`) — and across all non-boilerplate headline/claim passages (`<h1>` or `<p>` not matching structural chrome) — are dropped by the filter.
- **Span integrity assertion:** every emitted `InferredRelationship.supporting_spans` must satisfy `artifact.supports(span)` and `artifact.text[span.start:span.end] == span.quote`.
- **Opt-in stance (`RETRIEVAL_MODE=verified`):** XNLI remains opt-in. If executed, its relationship-typing accuracy (`type_matches_at_k` on `DENIAL` / `CROSS_LANGUAGE` / `OLD_YEAR_OR_PLACE`) is reported in its own separate table and never merged into retrieval recall.
- **No default change here:** `BM25Baseline` and default unfiltered chunking stay unchanged in production until team review and held-out `ville_a` verification.
