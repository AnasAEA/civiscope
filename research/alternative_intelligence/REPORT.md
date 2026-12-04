# Alternative Intelligence Architectures for Civiscope

**Scope:** Architectural audit of Civiscope's question-focused research backend (`ad114e1` / PR #192, PR #193, G2's `b422b90`, and K2's 60-case independent evaluation), comparative evaluation of alternative multilingual intelligence architectures, local experimental results on K2's 60 unseen bilingual cases, and concrete near-term and longer-term recommendations.

**Constraint boundary:** Analysis respects Civiscope's existing deployment invariants (`deploy/google-cloud/live/README.md`):
- **Analyzer:** 4 vCPU, 8 GiB RAM, 45 s subprocess deadline, zero network egress (Direct VPC egress deny + socket guard), zero secrets.
- **Collector:** 2 vCPU, 1 GiB RAM, 120 s timeout; never receives raw private question text.
- **Evidence provenance:** Every published quote must resolve to exact Unicode `[start, end)` code-point offsets inside an immutable `ArtifactVersion.text`.
- **Frontend compatibility:** `apps/web` (`c6bb0f0`) is frozen for the current release and already renders `question-findings-1` (`QuestionFindings`).

---

## 1. Architectural Diagnosis

The core failure of the current backend is **not** a missing regex or a slightly miscalibrated threshold—it is an architectural inversion. In both `ad114e1` (1/47 correct decisive, 6/7 decisive wrong) and `b422b90` (2/47 useful leads, 58/60 abstentions), the system attempts to perform open-domain multilingual reading comprehension using hand-written regular expressions *before* any neural model ever sees a sentence.

### Five Structural Limitations

1. **Hard-coded 3-schema regex gatekeeper (`question_findings.py:376-664`):**
   - `Scope.from_question()` forces every citizen question into `award`, `measure`, `event`, or `unknown`.
   - `market()` knows only 5 regions (`canada`, `france`, `euro_area`, `united_kingdom`, `united_states`). Any other country (Spain, Italy, Belgium) either bypassed checks (`ad114e1`, causing 4 of the 6 wrong decisive answers) or forced total abstention (`b422b90`).
   - Any question outside the three shapes (`unknown`: Ballon d'Or, Louvre jewel value/count, CSO-3 builder, Ariane inaugural flight, Europe temperature) falls back to `literal_terms <= _literal_terms(unit.text)` (`question_findings.py:653`). Requiring every non-stopword question token to appear literally in a single sentence guarantees ~0% recall on cross-lingual pairs (`FR->EN`, `EN->FR`) and lexical paraphrases.
2. **Neural stack is misused or English-only (`claim_comparison/semantic/models.py`):**
   - `intfloat/multilingual-e5-small` (bi-encoder) only ranks the tiny handful of sentences that survive the regex gatekeeper. Furthermore, as our P1 experiment empirically proves, a bi-encoder's cosine similarity cannot separate answerable from unanswerable questions (`0.8751` vs `0.8686` median top-1 score).
   - `cross-encoder/ms-marco-MiniLM-L6-v2` and `DeBERTa-v3-base-mnli-fever-anli` are English-only and are not used in `question_findings.py` at all.
3. **Single-sentence isolation + aggressive DOM filtering (`chunking.py:77-105`):**
   - Splitting blocks into isolated sentences destroys coreference and section-header binding (e.g., an Insee IPCH heading followed by *"Sur un an, il augmente de 0,8 %"*).
   - `keep_passage_conservative_dom` drops any non-`h1/h2` block with `meta.css_chrome_match`, silently discarding key summary paragraphs (Copernicus 1.47 °C, Insee headline callouts, date headers) before retrieval even begins.
4. **Search query bottleneck (`question_focus.py:14-43`):**
   - To keep private questions out of Tavily, `QueryFocus` compresses questions into 25 closed-vocabulary codes (`CUES`). Questions outside those 25 codes lose all specificity during discovery.
5. **No semantic reading comprehension or independent claim-to-quote verification:**
   - There is no cross-encoder reader, extractive QA head, or grounded synthesis model, nor an independent verifier checking whether a cited span actually entails every entity, metric, and time constraint in the question.

---

## 2. Experimental Results on K2's 60 Unseen Bilingual Cases

To measure real information gain without overfitting, we built an isolated local prototype (`research/alternative_intelligence/prototype_eval.py`) reusing Civiscope's exact `InvestigationRunResult`, `ArtifactVersion.span()`, `bm25s`, and pinned ONNX `intfloat/multilingual-e5-small`. We evaluated two untuned architectures on K2's exact 60 unseen captures (47 answerable, 13 unanswerable; 27 FR, 33 EN; all 4 language directions: `en->en`, `fr->en`, `fr->fr`, `en->fr`):

- **Prototype P1 (Zero-Regex Structure-Aware Hybrid Retrieval):** Removes the 3-schema regex gatekeeper and `css_chrome_match` over-filtering; tracks section headings for context; chunks long blocks into overlapping 2-sentence windows with exact Unicode `[start, end)` offsets; ranks with `multilingual-e5-small` + `bm25s` via Reciprocal Rank Fusion (RRF). Zero LLM, zero new weights.
- **Prototype P2 (Hybrid Retrieval + Local Multilingual LLM + Deterministic Span Gate):** Feeds P1's top-8 passages (with source host, title, date, and section heading) to a local `qwen3:8b` (GGUF via Ollama, `think: false`, `temperature: 0`, JSON schema), followed by a **deterministic Python grounding gate** that resolves every cited passage/quote to exact Unicode `[start, end)` offsets in `ArtifactVersion.text` and downgrades to `insufficient` if no valid span resolves.

### Overall Comparison (K2 60-Case Held-Out Corpus)

| Architecture | Correct Decisive (/47) | Useful Lead / Hit (/47) | Wrong Decisive (Ans + Unans) | Correct Abstain (/13) | Exact-Span Integrity | Local Latency p50 / p95 |
|---|---:|---:|---:|---:|---:|---:|
| **G2 `ad114e1`** (regex + E5) | 1 / 47 (2.1%) | 1 / 47 (2.1%) | 6 / 7 (85.7% error) | 9 / 13 | 100% | ~0.3 s |
| **G2 `b422b90`** (conservative regex + E5) | 0 / 47 (by design) | 2 / 47 (4.3%) | 0 | 13 / 13 (58/60 abstain) | 100% | 0.02 s / 4.70 s |
| **Prototype P1** (zero-regex E5 + BM25, no LLM) | N/A (leads only) | **20/47 @1, 36/47 @3 (76.6%), 40/47 @8 (85.1%)** | N/A (cannot calibrate abstention) | N/A | **100%** | **0.36 s / 1.18 s** |
| **Prototype P2** (P1 top-8 + `qwen3:8b` + span gate) | **29 / 47 (61.7%)** | **34 / 47 (72.3%)** (29 decisive + 5 partial hit) | **9 / 38 (23.7% error)**: 3 ans + 6 unans | 4 / 13 (+3 partial) | **100%** | 17.2 s / 25.3 s (M1 Pro) |

### Prototype P2 Breakdown by Language Direction & Family (47 Answerable Cases)

| Slice | Total | Correct Decisive | Partial Hit | Wrong Decisive | Missed |
|---|---:|---:|---:|---:|---:|
| `en->en` | 19 | 13 (68.4%) | 2 | 1 | 3 |
| `fr->en` | 13 | 6 (46.2%) | 2 | 1 | 4 |
| `fr->fr` | 10 | 6 (60.0%) | 1 | 1 | 2 |
| `en->fr` | 5 | 4 (80.0%) | 0 | 0 | 1 |
| **Award** | 11 | 6 | 1 | 0 | 4 |
| **Measure** | 21 | 13 | 3 | 0 | 5 |
| **Event** | 11 | 7 | 1 | 3 | 0 |
| **Other (open-domain)** | 4 | 3 | 0 | 0 | 1 |

### Key Empirical Findings

1. **Removing the regex gatekeeper alone yields an 18x jump in useful leads:** P1 achieves **76.6% Recall@3 (36/47)** and **85.1% Recall@8 (40/47)** in **0.36 s median** using only models already packaged in Civiscope (`multilingual-e5-small` + `bm25s`).
2. **Bi-encoder cosine similarity cannot calibrate abstention:** P1's median top-1 E5 cosine score is `0.8751` on answerable cases vs `0.8686` on unanswerable cases (`be-cpi-fr-on-insee` scores `0.907`). Bi-encoders are strictly Stage-1 recall engines, never decision gates.
3. **100% decisive precision when retrieval succeeded on answerables:** Across all 40 answerable cases where `P1@8 = 1`, Prototype P2 produced **29 correct decisive answers and 0 wrong decisive answers**. All 3 wrong decisive errors on answerable cases (`ariane-inaugural-fr`, `ariane-inaugural-en-airbus`, `s-ariane-commercial-fr`) occurred only when `P1@8 = 0`.
4. **Why a single small non-thinking LLM pass is still unsafe for decisive claims:** On the 13 unanswerable cases, `qwen3:8b` (`think: false`) produced **6 wrong decisive answers** via entity/period conflation (e.g., quoting Insee's France CPI `0,9 %` and writing *"en Belgique"*; quoting Spain's 2026 `4.9%` and writing *"in October 2025"*; quoting the Apollo Gallery reopening as the Louvre museum). **Conclusion:** Small LLMs require either (a) a conservative **research-leads + cautious synthesis** UX (no decisive lock-out), or (b) an **independent Stage-3 verification gate** (multilingual NLI / cross-encoder + deterministic entity/date/number entailment check) before elevating any finding to `sufficient`.

---

## 3. Ranked Alternative Architectures & Trade-Offs

| Rank | Architecture | Accuracy Potential (FR/EN) | Multilingual | Latency (4 vCPU Analyzer) | Memory / Footprint | Cost / 600 runs | Privacy & Egress | Deployment Complexity | Exact Provenance |
|---:|---|---|---|---|---|---|---|---|---|
| **1 (Near-term)** | **Zero-Regex Hybrid Retrieve + Multilingual Cross-Encoder Reranker** (`E5 + BM25 -> bge-reranker-v2-m3` or `jina-reranker-v2-base` INT8 ONNX, leads-only `partial/insufficient`) | High lead recall (~80–88% @3); calibrated lead threshold; **0 decisive errors** (no decisive claims) | 100+ langs (FR/EN cross-lingual strong) | **~1.0–2.5 s** (INT8 ONNX on 4 vCPU) | **~1.2–1.8 GiB** (fits easily in 8 GiB Analyzer) | **$0** incremental (existing Cloud Run) | **Maximum** (100% offline, zero egress) | **Low** (replaces English MiniLM ONNX slot; zero frontend or infra change) | **100%** (exact `ArtifactVersion.span`) |
| **2 (Target v2)** | **Hybrid Architecture: Retrieve + Rerank -> Grounded LLM Synthesis -> Deterministic Span + Independent Entailment Gate** | **Very high** (~75–88% correct decisive, <2–5% decisive error with Stage-3 verifier + high-recall reranker) | Strong FR/EN/cross-lingual | **1.5–4 s** (hosted EU API) or **8–20 s** (local 3B–4B GGUF CPU / <2 s on L4 GPU) | **~2 GiB** (hosted API) or **~3.5–5 GiB** (local 3B–4B Q4 GGUF) | **~$0.10–$0.30** / 600 runs (Vertex Gemini 2.5 Flash-Lite or Mistral EU) | **High** if self-hosted or EU ZDR (requires Vertex `europe-west9` ZDR exemption or Mistral EU ZDR) | **Medium** (adds LLM client/runtime + Stage-3 verifier; backward-compatible with `question-findings-1`) | **100%** (deterministic quote-to-offset grounding gate) |
| **3** | **Small Local Instruction-Tuned LLM (`Qwen3-4B` / `Ministral-3-3B` GGUF via `llama.cpp` inside Analyzer)** | High (~60–75% decisive if paired with Stage-3 verifier; lower without) | 100+ langs (`Qwen3`) / strong FR+EN (`Ministral-3`) | **10–30 s** on 4 vCPU CPU (tight against 45 s deadline; fast on GPU) | **~2.5–4.5 GiB** (Q4_K_M) | **$0** API (higher Cloud Run CPU-seconds) | **Maximum** (100% offline, zero egress) | **Medium-High** (add `llama.cpp` / `llama-cpp-python` native build to Analyzer image) | **100%** (via deterministic grounding gate) |
| **4** | **Hosted EU Inference API Only (Long-Context RAG: full articles -> Vertex Gemini 2.5 Flash-Lite / Mistral Small EU)** | Very high (~80–90% with strong model + verification prompt) | Excellent | **1.5–4 s** | Minimal | **~$0.15–$0.60** / 600 runs | **Medium** (breaks Analyzer's zero-egress boundary; needs VPC/gateway proxy + ZDR contract) | **Medium** (requires egress architecture change & secret management) | **Medium-High** (requires post-hoc quote alignment; risk of paraphrase drift) |
| **5** | **Multilingual Extractive QA (XLM-RoBERTa / mDeBERTa-v3-QA span head)** | Moderate (~45–60% on direct factoids; fails on multi-sentence, comparative, or negation/unanswerable nuance) | Good FR/EN | **~1.0–2.0 s** (ONNX INT8) | **~1.2 GiB** | **$0** incremental | **Maximum** (offline) | **Low-Medium** (ONNX export + SQuAD-v2 style unanswerable calibration) | **100%** (native token-offset spans) |
| **6** | **Question Decomposition & Iterative Multi-Hop Retrieval** | Highest ceiling for complex/multi-source investigations; unnecessary overhead for single-factoid lookups | Depends on planner LLM | **15–45+ s** (multi-round search + fetch) | Depends on LLM | Higher Tavily + LLM quota (2–4x) | **Low-Medium** (harder to keep private question out of iterative search queries) | **High** (requires stateful multi-round collector/analyzer loop) | **100%** (if grounded on fetched originals) |

### Note on Hosted EU Inference Providers (Verified Pricing & Privacy)
- **Google Cloud Vertex AI (`europe-west9`, Paris) — Gemini 2.5 Flash-Lite:** ~$0.10/1M input tokens, ~$0.40/1M output tokens. At ~3,000 input + 300 output tokens per investigation, 600 investigations cost **~$0.25 total**. Data residency is guaranteed in `europe-west9`, but true Zero Data Retention (ZDR) requires requesting Google Cloud's abuse-monitoring log exemption and avoiding Google Search grounding.
- **Mistral API EU (`api.eu.mistral.ai`) — Ministral-3-8B / Mistral Small:** ~$0.165/1M input (1.1x EU surcharge), ~$0.165–$0.66/1M output (~$0.30–$0.50 per 600 runs). EU inference residency is built in, but ZDR/non-training guarantees require enterprise tier/DPA rather than standard pay-as-you-go.

---

## 4. Reusable Civiscope Components

| Existing Component | Reuse Decision | Rationale |
|---|---|---|
| `ArtifactVersion`, `EvidenceSpan`, `InvestigationRunResult` (`contracts/`) | **Keep as-is** | Immutable text + exact Unicode `[start, end)` offsets are Civiscope's strongest asset. |
| `QuestionFindings` (`question-findings-1`) & `apps/web` (`c6bb0f0`) | **Keep as-is near-term** | Frontend already displays `partial`/`sufficient`/`insufficient`, exact highlighted quotes, and actionable requests. (Optional v2 field: `synthesis` text with inline `[1]` citations.) |
| `claim_comparison/semantic/models.py` (ONNX loader, SHA-256 provenance, `PairClassifier`, `Encoder`) | **Keep & extend** | Already supports `CPUExecutionProvider`, INT8 ONNX, and digest verification. Can directly load `jina-reranker-v2-base` or `bge-reranker-v2-m3` via `PairClassifier`. |
| `intfloat/multilingual-e5-small` ONNX + `bm25s` | **Keep as Stage-1 Recall** | Proven 85.1% Recall@8 in 0.36 s across FR/EN/cross-lingual cases. |
| `acquisition/web_search.py` & Collector privacy boundary | **Keep & extend** | Keep raw question text out of Collector; evolve `QueryFocus` beyond 25 regex codes (see §6). |
| `investigation/question_findings.py` (3-schema regex gatekeeper) | **Replace** | Root cause of 2/47 recall; unmaintainable across domains and languages. |
| `retrieval/chunking.py` (`keep_passage_conservative_dom` `css_chrome_match`) | **Fix / relax** | Stop dropping long substantive `<p>` blocks solely on CSS class name heuristics. |
| `gaps/question_requests.py` (3 generic templates) | **Replace / enrich** | Generate concrete gap descriptions (or fall back to topic-specific requests) instead of 3 static templates. |

---

## 5. Recommended Near-Term Implementation (Coordinate with G2 & P)

**Goal:** Deliver an immediate **15x–18x increase in useful evidence** with **zero decisive errors**, **zero frontend changes (`c6bb0f0`)**, **zero egress changes**, and **zero new API spend**—fitting inside the existing 4 vCPU / 8 GiB Cloud Run Analyzer.

### Phase 1 (Immediate, 1–2 days, zero-egress, `apps/api` only)
1. **Replace the 3-schema regex gatekeeper in `question_findings.py`** with the **Zero-Regex Structure-Aware Hybrid Retriever** (Prototype P1):
   - Extract heading-aware, overlapping 2-sentence windows with exact `[start, end)` spans.
   - Relax `keep_passage_conservative_dom` so substantive paragraphs (>= 80 chars or containing digits/dates) are not dropped by `css_chrome_match`.
   - Retrieve top-24 candidates via `multilingual-e5-small` + `bm25s` RRF.
2. **Add a multilingual cross-encoder reranker (ONNX INT8) in the Analyzer** (`jina-reranker-v2-base-multilingual` ~278M or `BAAI/bge-reranker-v2-m3` ~568M, exported via existing `export_onnx.py` with SHA-256 provenance):
   - Rerank top-24 -> top-3 passages. Cross-attention fixes the 7 P1@8 misses (entity/period/cross-lingual precision) and provides calibrated relevance scores for abstention.
3. **Publish top-3 reranked passages as `role: "context"` (`status: "partial"`), keeping `sufficient` disabled** until Phase 2's verification gate passes K2's held-out bar.
   - Preserve exact-span integrity (100%) and keep contribution requests open so citizens can always submit corroborating or contradicting sources.

### Phase 2 (Next milestone: Grounded Synthesis + Independent Verification Gate)
1. **Add a Grounded Reader + Deterministic Span Gate** (Prototype P2 architecture), using either:
   - **Option A (Zero-egress / self-hosted):** `Qwen3-4B` or `Ministral-3-3B` (Q4_K_M GGUF) on a Cloud Run GPU (L4, scale-to-zero, <2 s latency) or dedicated CPU worker.
   - **Option B (Lowest ops / fastest):** Vertex AI `europe-west9` (`gemini-2.5-flash-lite`) invoked from Gateway (preserving Analyzer's zero-egress sandbox!) *only after* obtaining Google Cloud's ZDR abuse-monitoring exemption and owner approval.
2. **Mandatory Stage-3 Independent Verification Gate before `status = "sufficient"`:**
   - Never trust a single LLM pass to emit `sufficient`. Run a second independent check on `(question, generated_answer, cited_quote)`:
     - **Deterministic constraint check:** Every explicit country/entity, year/month, and numeric figure asserted in `generated_answer` must appear in (or be translated-equivalent to) the cited verbatim quote + its section heading/title. (This single rule blocks `be-cpi-fr-on-insee`, `es-oct25-en-te`, and `louvre-museum-en-on-apollo`!)
     - **Multilingual NLI check** (`mDeBERTa-v3-base-xnli-multilingual-nli-2mil7` ONNX, already cached locally): verify `entailment(cited_quote, generated_answer) > threshold` and `contradiction < threshold`.
   - Any candidate that fails Stage-3 is deterministically downgraded to `partial` (research lead) or `insufficient` with a concrete `gap_description`.

---

## 6. Longer-Term Research Direction

1. **Privacy-Preserving Query Synthesis for Discovery:** Replace the 25-code `QueryFocus` bottleneck with an **on-premise / offline query-sanitization step** in the Analyzer/Gateway that strips PII (names, emails, addresses, phone numbers, client codes) and emits 2–3 topic-level public search queries derived from the intersection of the seed article and de-identified question concepts—unlocking discovery for open-domain questions (Ballon d'Or, unemployment, CSO-3, Apollo Gallery) without leaking private text.
2. **Structured Table & Key-Figure Extraction:** Official statistical releases (Insee, ONS, Eurostat) encode answers in HTML `<table>` and `<dl>` callouts. Preserving table row+column headers as linearized text with exact DOM offsets will eliminate the remaining statistical misses (`es-oct25-en-on-fr`, `it-oct25-fr`).
3. **Iterative Multi-Hop Retrieval (Question Decomposition):** For complex citizen investigations spanning multiple claims or sources, decompose the question into atomic sub-questions, retrieve per sub-question, and synthesize a versioned dossier with sentence-level `[1][2]` citations linked to exact `EvidenceSpan`s.
4. **Automated Held-Out Regression Suite:** Incorporate K2's 60-case corpus (plus newly collected unseen cases) as a permanent offline evaluation benchmark gating any intelligence release on four metrics: Recall@3, Decisive Precision (>= 95%), Unanswerable Abstention Rate (>= 90%), and 100% Exact-Span Integrity.

---

## 7. Explicit Limitations & Deployment Requirements

- **Prototype hardware vs. production Analyzer:** Prototype P2 ran `qwen3:8b` on Apple M1 Pro Metal (`p50 = 17.2 s`, `p95 = 25.3 s`). On the current 4 vCPU CPU-only Cloud Run Analyzer, an 8B model would exceed the 45 s subprocess deadline; CPU-only deployment requires either Phase 1 (cross-encoder reranker only, ~1–2.5 s) or a 1.7B–4B quantized model, whereas 8B+ models require Cloud Run GPU (L4) or an approved EU ZDR hosted API.
- **No paid resources or external calls were used:** All experiments ran 100% locally on K2's saved captures. Hosted API latency and Vertex/Mistral ZDR contracts are documented from vendor specifications and require explicit owner approval before any integration.
- **Discovery recall not re-measured live:** Our prototype evaluated the Analyzer/Reader stage on K2's saved captures (including K2's 6 Tavily search captures). Fixing discovery for questions outside the 25 `QueryFocus` codes remains a separate acquisition track.
- **Coordination with G2 and P:**
  - **G2:** Phase 1 drops directly into `apps/api/src/civiscope_api/investigation/question_findings.py` and `claim_comparison/semantic/models.py` without breaking `question-findings-1`, `question_ref` privacy, or claim comparisons.
  - **P:** Frontend (`apps/web` `c6bb0f0`) requires zero changes for Phase 1; Phase 2's optional grounded synthesis text and specific gap descriptions can be added as backward-compatible optional fields on `question-findings-2`.
