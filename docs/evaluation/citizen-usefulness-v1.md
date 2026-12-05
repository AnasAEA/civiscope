# Citizen Usefulness Evaluation v1

This document defines the independent evaluation harness, scoring criteria, development corpus, and held-out freeze protocol for Civiscope's question-focused research intelligence.

## Why we built this

Earlier internal checks looked strong, but K2's independent evaluation on 60 unseen cases found only 1 correct answer out of 47 answerable questions (with 6 of 7 `sufficient` answers wrong due to country swaps, wrong metrics, and stripped year ranges). The conservative follow-up improved safety but still surfaced useful leads for only 2 of 47 answerable questions.

Software checks (schema validity, span offsets, non-crashing pipelines) are necessary, but they do not tell us whether a citizen actually gets a useful, trustworthy answer. This harness separates acquisition, conditional passage retrieval, finding fidelity, citizen usefulness, contribution requests, and integrity into six explicit layers so we can see where a candidate succeeds or breaks.

## Corpus structure and partitioning

All source captures are real public web pages collected with Civiscope's `public_web_demo.acquire()` collector (format-1 `InvestigationRunResult` JSON, gzipped deterministically). Every reference answer and quote excerpt is manually verified verbatim against the captured text. All captures were scanned for credentials, secrets, and personal contact information before publication (zero secrets or personal contacts; only public institutional mailboxes and public press/helpline numbers appear in official government/agency notices).

We maintain two strictly disjoint splits with zero seed or target URL overlap:

- **Development corpus (`dev`)**: 32 cases across 17 verified captures (23 distinct seed/target URLs), committed in `apps/api/evaluation/citizen_usefulness/dev_cases.json` and `dev_captures/`. R1, R2, G3, and G2 can inspect these cases, debug failure modes, and run the same benchmark on their prototypes.
- **Rapid acceptance suite (`rapid`)**: 14 curated cases marked `rapid_acceptance: true` inside `dev_cases.json`, spanning all 8 domains, all 4 language directions, beyond-seed retrieval, misleading distractors, incomplete/ambiguous evidence, and unanswerable questions.
- **Held-out corpus (`heldout`)**: 34 untouched cases across 18 completely separate verified captures (18 distinct seed/target URLs), with a 16-case rapid held-out slice (`heldout_rapid`). Stored outside git, frozen with SHA-256 checksums, and reserved exclusively for K2's independent scoring of frozen candidates.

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

Both splits include all 4 language directions (`fr->fr`, `en->en`, `fr->en`, `en->fr`) and all 7 challenge properties (`direct_fact`, `beyond_seed`, `cross_language`, `misleading_distractor`, `ambiguous`, `conflicting`, `incomplete`, `unanswerable`). Each case explicitly records its `epistemic_status` (`source_grounded`, `incomplete`, `ambiguous`, `disputed`, or `unanswerable`) so source-grounded reference answers are never conflated with uncertain or disputed facts.

## Six-layer scoring model

Implemented in `apps/api/evaluation/citizen_usefulness/scoring.py`:

1. **Layer 1: Acquisition (`layer1_acquisition`) vs fixed-replay fixture check**
   In `live_acquisition` mode, measures true `live_document_acquisition_recall` (whether the collector retrieved documents containing the target evidence, including beyond-seed pages). In `fixed_replay` mode (offline replay over previously captured documents), `live_document_acquisition_recall` is reported as `null` and Layer 1 only reports `fixture_target_doc_presence_rate`. Fixed captures containing the expected documents cannot demonstrate successful live acquisition.
2. **Layer 2: Conditional passage retrieval (`layer2_retrieval`)**
   Conditioned on the target document being present in the capture (`conditional_passage_retrieval_recall`, `conditional_passage_retrieval_hit_at_1`), checks whether passage retrieval surfaced the relevant evidence, retrieved beyond-seed passages when required, and avoided distractor-only matches.
3. **Layer 3: Finding fidelity (`layer3_fidelity`)**
   Checks status alignment (`sufficient`, `partial`, `conflicting`, `insufficient`) against `epistemic_status`, flags `incorrect_decisive_answer` whenever `sufficient` or `conflicting` is emitted on a forbidden status, unanswerable question, missed answer, or distractor-only match, and assigns a clear verdict (`correct_decisive`, `useful_partial`, `correct_conflict_or_nuance`, `clean_abstain`, `missed`, `misleading_lead`, `incorrect_decisive`, or `absent`).
4. **Layer 4: Citizen usefulness (`layer4_usefulness`)**
   Measures whether the output materially helps the citizen (`useful_info_covered`), flags `misleading_research_lead`, checks `novelty_beyond_title`, and assigns a tier (`high`, `moderate`, `none`, `harmful`). Abstaining on an `incomplete` or `ambiguous` case avoids overclaiming, but does not count as covering useful information on answerable cases because the qualifying context was not surfaced.
5. **Layer 5: Contribution requests (`layer5_contributions`)**
   Checks that every `actionable_request_id` exists and is `open`, that zero claim comparison rows carry dangling `request_id` references, that `sufficient` results emit zero requests, that missing/incomplete/unanswerable cases emit an open actionable request, and that request text (`title`, `reason`, `action`) is non-empty and topic-relevant.
6. **Layer 6: Citations, uncertainty, and versioning (`layer6_integrity`)**
   Verifies exact character-offset span matches (`artifact.text[start:end] == quote`), published-artifact-only provenance (`machine_version.artifacts`), `version_record_id` and `machine_version_id` consistency, `question_ref` matching, zero leakage of private citizen question text into persisted bundle fields, and abstention calibration. Citation integrity is always reported together with `citations_produced` and `cases_with_citations`; when zero citations are produced, `exact_span_rate` and `citation_integrity_among_cited_cases` are reported as `null` rather than `1.0`.

## Reproducible commands and model fingerprints

### Verified semantic model bundle

All semantic baseline runs below used the verified ONNX model bundle (`apps/api/evaluation/semantic_pipeline/model-bundle.json`, bundle fingerprint `b192bccea7b4abacf5eb46e2c7b22e692648cda1bbb428bbc81196b46504559a`):

| Role | Repository | Revision | Weights file | SHA-256 |
| --- | --- | --- | --- | --- |
| `encoder-e5-small` | `intfloat/multilingual-e5-small` | `614241f622f53c4eeff9890bdc4f31cfecc418b3` | `model.int8.onnx` | `4cb54ce82592aae937c49082bb5d8357fbe505fa2b5d29d01af2a1414d561364` |
| `reranker-minilm-l6` | `cross-encoder/ms-marco-MiniLM-L6-v2` | `233902d25c440f23af6f7d6e94d2946bac0bee0a` | `model.int8.onnx` | `3001dbca73544db65cf5bf54516675592803002208809e8a11a853765db64453` |
| `verifier-deberta-base-fever` | `MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli` | `6f5cf0a2b59cabb106aca4c287eed12e357e90eb` | `model.onnx` | `e190ca19314f82d1457f24567a90be909ef8c182d493fe801f3831a97f322ee3` |

### Exact commands (for R1, R2, G3, G2, and K2)

From `apps/api` of this branch (`evaluation/citizen-usefulness-v1`):

```bash
# 1. Verify harness unit tests, dev corpus ground truth, and leak-free manifest
uv run --frozen pytest tests/test_citizen_usefulness_eval.py -v

# 2. Run rapid acceptance suite (14 dev cases) on the current tree
uv run --frozen python -m evaluation.citizen_usefulness.runner --suite rapid

# 3. Evaluate any prototype/candidate worktree on the 32-case dev corpus (semantic profile)
cd /path/to/candidate/apps/api
SEMANTIC_MODEL_DIR=/path/to/verified-models \
CLAIM_COMPARISON_PROFILE=semantic \
PYTHONPATH=/path/to/eval-worktree/apps/api \
uv run --frozen --extra semantic python -m evaluation.citizen_usefulness.runner \
  --suite dev \
  --target-api /path/to/candidate/apps/api \
  --out results-dev.json
```

For K2's exclusive held-out scoring of frozen candidates, pass `--suite heldout --heldout-dir <private-heldout-dir> --aggregate-only` (which verifies all SHA-256 checksums against `heldout_manifest.json` before executing).

## Baseline results on the 32-case development corpus (`fixed_replay`)

Measured on 2026-12-04 (saved under `apps/api/evaluation/citizen_usefulness/baseline_results/`):

- `dev-origin-main-4be56f5.json`: `origin/main` (`4be56f5`, no `question_findings`)
- `dev-question-findings-90615b5-semantic.json`: prior question-findings baseline (`90615b5`, semantic)
- `dev-g2-4ac0b1f-semantic.json`: G2 latest candidate (`4ac0b1f`, semantic)

### Headline comparison

| Metric | `origin/main` (`4be56f5`) | `90615b5` (semantic) | G2 `4ac0b1f` (semantic) |
| --- | ---: | ---: | ---: |
| Capture mode | `fixed_replay` | `fixed_replay` | `fixed_replay` |
| Live document acquisition recall (L1) | `null` (fixed replay) | `null` (fixed replay) | `null` (fixed replay) |
| Fixture target doc present (L1) | 26 / 26 (1.0000) | 26 / 26 (1.0000) | 26 / 26 (1.0000) |
| Conditional passage retrieval recall (L2) | 0 / 26 (0.0000) | 0 / 26 (0.0000) | 0 / 26 (0.0000) |
| Useful info coverage, answerable (L4) | 0 / 26 (0.0000) | 0 / 26 (0.0000) | 0 / 26 (0.0000) |
| Useful info coverage, overall (L4) | 0 / 32 (0.0000) | 6 / 32 (0.1875) | 6 / 32 (0.1875) |
| Correct decisive on source-grounded (L3) | 0 / 22 (0.0000) | 0 / 22 (0.0000) | 0 / 22 (0.0000) |
| Incorrect decisive answers (L3) | 0 / 0 (`null`) | 0 / 0 (`null`) | 0 / 0 (`null`) |
| Misleading research leads (L4) | 0 / 32 (0.0000) | 0 / 32 (0.0000) | 0 / 32 (0.0000) |
| Citations produced (L6) | 0 (0 cases) | 0 (0 cases) | 0 (0 cases) |
| Exact span rate among citations (L6) | `null` (0 produced) | `null` (0 produced) | `null` (0 produced) |
| Citation integrity among cited cases (L6) | `null` (0 cited) | `null` (0 cited) | `null` (0 cited) |
| Structural integrity case rate (L6) | 32 / 32 (1.0000) | 32 / 32 (1.0000) | 32 / 32 (1.0000) |
| Dangling claim-request refs (L5) | 0 / 32 | 0 / 32 | 0 / 32 |
| Clean abstention on unanswerable (L6) | 0 / 6 (0.0000) | 6 / 6 (1.0000) | 6 / 6 (1.0000) |

### G2 `4ac0b1f` (semantic) breakdown with denominators

#### Answerable vs unanswerable

| Slice | Cases | Conditional retrieval recall | Useful coverage | Clean abstention | Incorrect decisive | Citations produced |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Answerable (`source_grounded` + `incomplete` + `ambiguous`) | 26 | 0 / 26 (0.0000) | 0 / 26 (0.0000) | n/a | 0 / 0 | 0 |
| Unanswerable | 6 | n/a | 6 / 6 (1.0000) | 6 / 6 (1.0000) | 0 / 0 | 0 |

#### By question language and cross-language direction

| Slice | Cases | Answerable | Unanswerable | Conditional retrieval recall | Answerable useful coverage | Clean abstention (unans.) | Citations produced |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Question lang `en` | 17 | 13 | 4 | 0 / 13 (0.0000) | 0 / 13 (0.0000) | 4 / 4 (1.0000) | 0 |
| Question lang `fr` | 15 | 13 | 2 | 0 / 13 (0.0000) | 0 / 13 (0.0000) | 2 / 2 (1.0000) | 0 |
| Direction `en->en` | 10 | 7 | 3 | 0 / 7 (0.0000) | 0 / 7 (0.0000) | 3 / 3 (1.0000) | 0 |
| Direction `en->fr` | 7 | 6 | 1 | 0 / 6 (0.0000) | 0 / 6 (0.0000) | 1 / 1 (1.0000) | 0 |
| Direction `fr->en` | 6 | 5 | 1 | 0 / 5 (0.0000) | 0 / 5 (0.0000) | 1 / 1 (1.0000) | 0 |
| Direction `fr->fr` | 9 | 8 | 1 | 0 / 8 (0.0000) | 0 / 8 (0.0000) | 1 / 1 (1.0000) | 0 |

#### By domain

| Domain | Cases | Answerable | Unanswerable | Conditional retrieval recall | Answerable useful coverage | Clean abstention (unans.) | Citations produced |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `economics_finance` | 4 | 3 | 1 | 0 / 3 (0.0000) | 0 / 3 (0.0000) | 1 / 1 (1.0000) | 0 |
| `education` | 4 | 3 | 1 | 0 / 3 (0.0000) | 0 / 3 (0.0000) | 1 / 1 (1.0000) | 0 |
| `environment` | 4 | 3 | 1 | 0 / 3 (0.0000) | 0 / 3 (0.0000) | 1 / 1 (1.0000) | 0 |
| `health` | 4 | 3 | 1 | 0 / 3 (0.0000) | 0 / 3 (0.0000) | 1 / 1 (1.0000) | 0 |
| `local_news` | 4 | 4 | 0 | 0 / 4 (0.0000) | 0 / 4 (0.0000) | n/a | 0 |
| `public_policy` | 4 | 4 | 0 | 0 / 4 (0.0000) | 0 / 4 (0.0000) | n/a | 0 |
| `science_tech` | 4 | 3 | 1 | 0 / 3 (0.0000) | 0 / 3 (0.0000) | 1 / 1 (1.0000) | 0 |
| `sports_events` | 4 | 3 | 1 | 0 / 3 (0.0000) | 0 / 3 (0.0000) | 1 / 1 (1.0000) | 0 |

Both `90615b5` and G2's `4ac0b1f` produce 0 citations and 0/26 conditional retrieval recall across all 8 general citizen domains (`insufficient` / `no_direct_passage` on all 32 cases). Zero citations cannot be read as citation quality; it reflects complete abstention outside the narrow templates.

## Held-out governance and K2 coordination

- Held-out cases and captures live outside git and are verified against `heldout_manifest.json` (`bundle_sha256`: `8af635aefa00b930d9944a8bc306baf94a0496b53779df7654c090eba706df3b`) before every held-out run.
- K2 retains exclusive responsibility for scoring frozen candidates on the held-out corpus.
- Do not disclose held-out questions, expected answers, or individual held-out failures to R1, R2, G3, or G2 before the acceptance verdict is recorded.
