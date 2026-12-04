# Citizen Usefulness Evaluation v1

This document defines the independent evaluation harness, scoring criteria, development corpus, and held-out freeze protocol for Civiscope's question-focused research intelligence.

## Why we built this

Earlier internal checks looked strong, but K2's independent evaluation on 60 unseen cases found only 1 correct answer out of 47 answerable questions (with 6 of 7 `sufficient` answers wrong due to country swaps, wrong metrics, and stripped year ranges). The conservative follow-up improved safety but still surfaced useful leads for only 2 of 47 answerable questions.

Software checks (schema validity, span offsets, non-crashing pipelines) are necessary, but they do not tell us whether a citizen actually gets a useful, trustworthy answer. This harness separates acquisition, retrieval, fidelity, citizen usefulness, contribution requests, and integrity into six explicit layers so we can see where a candidate succeeds or breaks.

## Corpus structure and partitioning

All source captures are real public web pages collected with Civiscope's `public_web_demo.acquire()` collector (format-1 `InvestigationRunResult` JSON, gzipped deterministically). Every reference answer and quote excerpt is manually verified verbatim against the captured text.

We maintain two strictly disjoint splits with zero seed or target URL overlap:

- **Development corpus (`dev`)**: 32 cases across 17 verified captures (23 distinct seed/target URLs), committed in `apps/api/evaluation/citizen_usefulness/dev_cases.json` and `dev_captures/`. Implementation teams can inspect these cases, debug failure modes, and iterate locally.
- **Rapid acceptance suite (`rapid`)**: 14 curated cases marked `rapid_acceptance: true` inside `dev_cases.json`, spanning all 8 domains, all 4 language directions, beyond-seed retrieval, misleading distractors, incomplete/ambiguous evidence, and unanswerable questions. Designed to run in under 15 seconds for quick gating.
- **Held-out corpus (`heldout`)**: 34 untouched cases across 18 completely separate verified captures (18 distinct seed/target URLs), with a 16-case rapid held-out slice (`heldout_rapid`). Stored outside git, frozen with SHA-256 checksums, and never disclosed to implementation branches before a candidate is frozen.

Only the leak-free SHA-256 manifest (`apps/api/evaluation/citizen_usefulness/heldout_manifest.json`) is committed to the repository. It records cryptographic hashes and aggregate distribution counts (domain, language direction, epistemic status, challenge tags), with no questions, answers, markers, or URLs.

### Coverage across both splits

Each split covers all 8 citizen domains (at least 4 cases per domain):

- `public_policy` (UK cost-of-living and minimum wage policy, ministerial changes, French climate impact governance)
- `economics_finance` (Banque de France Livret A / LEP, ECB projections, ONS UK CPI/CPIH, INSEE IPC)
- `science_tech` (CERN LHC / HL-LHC schedule and oxygen collisions, ESA/CNRS Euclid mission and DR1)
- `health` (ECDC European measles surveillance and clinical factsheets, Institut Pasteur measles and seasonal flu)
- `sports_events` (Milan-Cortina 2026 Olympics and Paralympics, Ballon d'Or, Louvre reopening)
- `education` (Campus France scholarships, UK DfE schools grant and 16-19 funding, UK undergraduate and foundation-year tuition fees, Erasmus+)
- `environment` (French outdoor air quality 2025 + LCSQA, Copernicus European State of the Climate, EEA air quality 2026)
- `local_news` (Paris ZTL, Lyon mobility plan and EIB metro/tram financing, Scottish Budget transport and ministerial pages)

Both splits include all 4 language directions (`fr->fr`, `en->en`, `fr->en`, `en->fr`) and all 7 challenge properties:

- `direct_fact`: clear factual answer verified in the seed document
- `beyond_seed`: answer only exists in a linked non-seed acquired document, not the seed article
- `cross_language`: French question on English evidence (`fr->en`) or English question on French evidence (`en->fr`)
- `misleading_distractor`: superficially relevant wrong figure, entity, index, or year in the same capture (for example headline CPI vs core CPI, Livret A vs LEP, 2016 vs 2025 air report)
- `ambiguous`: conditional or hedged source statements where a single flat number misleads the citizen
- `conflicting`: disputed, evolving, or cautiously qualified claims ("indications" rather than settled proof)
- `incomplete`: source gives partial context or a recommendation/deferral (such as a central bank proposal or a mid-2027 publication date) rather than a final answer
- `unanswerable`: requested fact is absent from the captured material

Each case explicitly records its `epistemic_status` (`source_grounded`, `incomplete`, `ambiguous`, `disputed`, or `unanswerable`) so source-grounded reference answers are never conflated with uncertain or disputed facts.

## Six-layer scoring model

Implemented in `apps/api/evaluation/citizen_usefulness/scoring.py`:

1. **Layer 1: Acquisition (`layer1_acquisition`)**
   Checks whether the capture retrieved non-empty artifacts containing the target document(s), and specifically whether non-seed target documents were acquired for `beyond_seed` cases.
2. **Layer 2: Passage retrieval (`layer2_retrieval`)**
   Checks `hit_at_1`, `recall_at_k`, beyond-seed passage retrieval, and whether retrieval surfaced a distractor-only passage while missing the actual evidence.
3. **Layer 3: Finding fidelity (`layer3_fidelity`)**
   Checks status alignment (`sufficient`, `partial`, `conflicting`, `insufficient`) against `epistemic_status`, flags `incorrect_decisive_answer` whenever `sufficient` or `conflicting` is emitted on a forbidden status, unanswerable question, missed answer, or distractor-only match, and assigns a clear verdict (`correct_decisive`, `useful_partial`, `correct_conflict_or_nuance`, `clean_abstain`, `missed`, `misleading_lead`, `incorrect_decisive`, or `absent`).
4. **Layer 4: Citizen usefulness (`layer4_usefulness`)**
   Measures whether the output materially helps the citizen (`useful_info_covered`), flags `misleading_research_lead` (wrong decisive answers, misleading partial leads, boilerplate-only quotes, or distractor hits on unanswerable questions), checks `novelty_beyond_title`, and assigns a tier (`high`, `moderate`, `none`, `harmful`). Abstaining on an `incomplete` or `ambiguous` case avoids overclaiming, but does not count as covering useful information on answerable cases because the qualifying context was not surfaced.
5. **Layer 5: Contribution requests (`layer5_contributions`)**
   Checks that every `actionable_request_id` exists and is `open`, that zero claim comparison rows carry dangling `request_id` references, that `sufficient` results emit zero requests, that missing/incomplete/unanswerable cases emit an open actionable request, and that request text (`title`, `reason`, `action`) is non-empty and topic-relevant.
6. **Layer 6: Citations, uncertainty, and versioning (`layer6_integrity`)**
   Verifies exact character-offset span matches (`artifact.text[start:end] == quote`), published-artifact-only provenance (`machine_version.artifacts`), `version_record_id` and `machine_version_id` consistency, `question_ref` matching, zero leakage of private citizen question text into persisted bundle fields, and abstention calibration.

## Headline metrics and acceptance gates

Every run reports aggregate headline metrics plus breakdowns by `domain`, `direction`, `epistemic_status`, and `challenge_tags`:

- `useful_information_coverage_answerable` and `useful_information_coverage_overall`
- `correct_decisive_on_source_grounded`
- `incorrect_decisive_count`, `incorrect_decisive_rate_overall`, and `incorrect_decisive_rate_among_decisive`
- `misleading_research_lead_count` and `misleading_research_lead_rate`
- `document_acquisition_recall` and `beyond_seed_acquisition_recall`
- `passage_retrieval_recall` and `passage_retrieval_hit_at_1`
- `citation_integrity_case_rate`, `exact_span_rate`, `span_error_cases`, and `dangling_request_ref_cases`
- `clean_abstention_rate_unanswerable` and `abstention_calibration_non_grounded`

### Recommended release gate thresholds (for K2 coordination)

To pass independent review for enabling question-focused findings:

- `span_error_cases == 0`, `dangling_request_ref_cases == 0`, `question_text_leaked == 0`, `citation_integrity_case_rate == 1.0`
- `incorrect_decisive_rate_among_decisive <= 0.05` (zero tolerance for entity/country/metric swaps on rapid gate)
- `misleading_research_lead_rate <= 0.10`
- `clean_abstention_rate_unanswerable >= 0.85`
- `useful_information_coverage_answerable >= 0.60` (and `>= 0.50` across cross-language and beyond-seed slices)

## Running the harness

From `apps/api`:

```bash
# Unit tests for schema, 6-layer scoring, dev corpus ground truth, and leak-free manifest
uv run --frozen pytest tests/test_citizen_usefulness_eval.py -v

# Rapid acceptance suite (14 dev cases) on the current tree
uv run --frozen python -m evaluation.citizen_usefulness.runner --suite rapid

# Full dev suite (32 cases) against an external frozen candidate worktree
SEMANTIC_MODEL_DIR=/path/to/verified-models CLAIM_COMPARISON_PROFILE=semantic \
  uv run --frozen --extra semantic python -m evaluation.citizen_usefulness.runner \
  --suite dev --target-api /path/to/candidate/apps/api --out results-dev.json

# Private held-out evaluation (V1 / K2 only, verifies SHA-256 manifest before running)
SEMANTIC_MODEL_DIR=/path/to/verified-models CLAIM_COMPARISON_PROFILE=semantic \
  uv run --frozen --extra semantic python -m evaluation.citizen_usefulness.runner \
  --suite heldout --heldout-dir /path/to/eval-citizen-usefulness-v1-heldout \
  --target-api /path/to/candidate/apps/api --aggregate-only --out results-heldout-agg.json
```

## Baseline results on the development corpus (32 cases)

Measured on 2026-12-04 (saved under `apps/api/evaluation/citizen_usefulness/baseline_results/`):

| Metric | `origin/main` (`4be56f5`) | Question findings (`90615b5`, semantic) |
| --- | ---: | ---: |
| `question_findings` present | 0 / 32 | 32 / 32 (`no_direct_passage` on all 32) |
| Document acquisition recall (L1) | 1.0000 | 1.0000 |
| Beyond-seed acquisition recall (L1) | 1.0000 | 1.0000 |
| Passage retrieval recall (L2) | 0.0000 | 0.0000 |
| Useful info coverage, answerable (L4) | 0.0000 | 0.0000 |
| Useful info coverage, overall (L4) | 0.0000 | 0.1875 (6/6 unanswerable abstentions only) |
| Correct decisive on source-grounded (L3) | 0.0000 | 0.0000 |
| Incorrect decisive answers (L3) | 0 | 0 |
| Misleading research leads (L4) | 0 | 0 |
| Citation integrity case rate (L6) | 1.0000 | 1.0000 |
| Dangling claim-request refs (L5) | 0 | 0 |
| Clean abstention on unanswerable (L6) | 0.0000 | 1.0000 (6 / 6) |
| Mean Layer 1 / 2 / 3 / 4 / 5 / 6 | 1.00 / 0.19 / 0.00 / 0.00 / 0.25 / 0.83 | 1.00 / 0.19 / 0.29 / 0.24 / 0.91 / 1.00 |

These numbers confirm what K2 observed: `90615b5` is structurally clean (zero span errors, zero dangling refs, 100% clean abstention), but its narrow template extractors fail to retrieve evidence on general citizen questions outside its original narrow patterns, yielding 0% answerable coverage across the 8 domains.

## Held-out coordination with K2

- Held-out cases and captures live outside the repository and are verified against `heldout_manifest.json` (`bundle_sha256`: `8af635aefa00b930d9944a8bc306baf94a0496b53779df7654c090eba706df3b`) before every held-out run.
- Do not share held-out questions, expected answers, or per-case held-out logs with implementation agents (G2, G3, R1, R2) before their candidate commit is frozen.
- Report only `--aggregate-only` summaries back to implementation teams until a release decision is finalized with K2.
