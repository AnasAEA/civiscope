# Independent review of `#39` discovery recall protocol and results (PR `#44`, for `#7`)

Reviewed November 24, 2026 by Ilias El Marzouki (`@iliaselmarzouki2006-gif`) on PR `#44` (`research/multilingual-discovery-recall`: `docs/evaluation/discovery-recall-protocol.md` and `docs/evaluation/discovery-recall-results.md`).

## Summary assessment

The pre-registered protocol, harness design, and reported findings are sound and ready for the single held-out `ville_a` check (`B0` vs `E2` at `B8`), subject to the two methodological caveats recorded below.

## What was checked

1. **Held-out isolation (`ville_a`):**
   - The protocol explicitly restricts development/selection runs to the 8 `train` families (7 labelled + `badge_rh` provisional at the time of PR `#44`), and `tests/evaluation/test_discovery_recall.py` verifies refusal of `ville_a` before reading any file.
2. **Fairness across variants and budgets:**
   - Baseline `B0` and all exploration/ranking variants (`X1`, `X2`, `E1`, `E2`, `R`, `U`) run under identical budgets (`B8` primary, `B6` and `B12` secondary) and identical hyperlink rules (hyperlinks never gated).
   - Acquisition recall (`SA`, `related`, `off-event` fetches, bytes, latency) is reported separately from retrieval ranking (`BM25` vs `e5`) and explicitly states that stance is not measured.
3. **Sensitivity and leakage checks:**
   - The protocol honestly discloses that authored `feed.xml` descriptions/URLs carry language/role cues (`F`) and tests both pooled distractors (`P`, 56 off-event items including 14 English pages) and title-only hints (`S1`).
   - Under `S1`, `E2`'s `SA` recall drops from `5/7` to `2/7` because short title-only items pass the 0.20 lexical gate more often and consume page budget ahead of explored items — even though `e5` itself still ranked `SA` 1st or 2nd among skipped items in `6/7` families. This failure mode is accurately diagnosed rather than hidden.

## Interaction with corpus review (`#37` / `#3`)

1. **`badge_rh` and `alpes_token` on `main`:**
   - Since corpus revision `2026-11-21-pr48-r1` landed on `main`, `dataset_badge_rh.json` now contains `ground_truth_relations` (matching the provisional mapping used in PR `#44`), and `dataset_alpes_token.json` is populated. Rescoring `badge_rh` from PR `#44`'s stored traces can now use the committed manifest directly.
2. **Meaning of `related` (`opposing_stance`) in `#39`:**
   - PR `#44` groups `opposing_stance` (2 per family: `doc_02_dementi` and `doc_03_rumeur`), `shared_text` (1), and `temporal_conflict` (1) into `related` (4 pages/family).
   - As documented in [corpus-second-pass-review.md](corpus-second-pass-review.md), `doc_03_rumeur` often disputes only a secondary cause or parameter (and in `ia_education` does not oppose `doc_01_original` at all).
   - For **acquisition recall (`#39`)**, counting `doc_03_rumeur` as a relevant target to fetch remains valid because competing hypotheses belong in the collected evidence pool. However, **no claim about stance accuracy** may be drawn from these counts (`#40` / `#7`).

## Recommendation for `#7`

- Proceed with the single pre-registered `ville_a` held-out run (`B0` vs `E2` under `F` and `P` at `B8`), keeping `B0` as the production default until those held-out results are recorded and reviewed in their own PR.
