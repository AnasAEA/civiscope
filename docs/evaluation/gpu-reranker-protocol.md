# GPU & Cloud Passage Reranker Evaluation Protocol (#47 — `RFC-0047 v2.2`)

Pre-registered on branch `research/gpu-reranker-benchmark` before authoring Vault 2 evaluation fixtures or executing any GPU/Cloud reranker model runs.

- **Target Issue:** `#47` (*Research: benchmark GPU rerankers on fixed evidence pools (Google Colab, post-M2)*)
- **Related Workstreams:** `#40` / `PR #80` (Structure-Aware Passage Filtering, commit `6991074`), `#39` / `PR #44` (Discovery Recall & `ville_a` Holdout Protocol), `#3` & `#37` / `PR #79` (Second-Pass Corpus Annotation Review), `#7` / `PR #85` (System Evaluation Matrix), `#16` (Initial Retrieval Baseline Record).
- **Decision / Scope Boundary:** Research benchmark only. **No production default change is authorized in `#47`** (`BM25Baseline` with `passage_filter="none"` remains Civiscope's default). **`data/synthetic/ville_a` is strictly off-limits** and refused by programmatic path and SHA-256 assertions.

---

## 1. Research Question & Partitioned Hypothesis Families

### 1.1 Primary Question
Given **identical locally extracted HTML documents (`acquisition.extract.extract_html`) and frozen Stage-1 candidate passage-pair pools**, do higher-capacity cross-encoders—spanning open-weights encoders (`0.6B`), RL/Elo-tuned mid-scale cross-encoders (`1.5B–1.7B`), causal LLM rerankers (`0.6B`, `4B`, `8B`), and commercial Cloud Reranker APIs—materially improve **claim-corroborative and dialectical evidence ranking** over Civiscope's cheapest strong local baseline (**`BM25 + multilingual-e5-small` Pair-RRF + general structure-aware passage filtering**), or do gains come primarily from **removing structural HTML boilerplate (`#40`)**?

### 1.2 Three Partitioned Hypothesis Families
To evaluate both open-weights GPU models and commercial Cloud APIs on identical candidate pools without inflating multiple-testing corrections on `#47`'s core arms or conflicting with [`docs/project/mvp.md`](../project/mvp.md) (*"No paid service or GPU is required"*), hypotheses are isolated into three families:

1. **Family $\mathcal{H}_1$ — Confirmatory Core (`#47` Mandatory Open-Weights Arms `1a–6`):**
   - Evaluates `BM25Baseline`, `intfloat/multilingual-e5-small`, `BM25 + E5 Pair-RRF (k=60)`, `BAAI/bge-reranker-v2-m3`, `Qwen/Qwen3-Reranker-0.6B`, `Qwen/Qwen3-Reranker-4B`, and `Qwen/Qwen3-Reranker-8B` across passage-filtering modes.
   - Controlled at family-wise error rate $\alpha = 0.05$ via **Holm-Bonferroni** on the **single primary confirmatory endpoint: `View B1-Semantic nDCG@5` (`R-Pooled`, `N=20`, `structure_aware_general`)** against **Arm 2 (`BM25 + E5 Pair-RRF + structure_aware_general`)**.
2. **Family $\mathcal{H}_2$ — Exploratory Mid-Scale RL/Elo & Listwise Open-Weights Bridge (Arms `7a–7c`):**
   - Evaluates `mixedbread-ai/mxbai-rerank-large-v2` (`1.5B` GRPO RL, `Apache-2.0`), `ZeroEntropy/zerank-1-small` (`1.7B` `zELO`, `Apache-2.0`), and `jinaai/jina-reranker-v3.5` (`0.6B` listwise hybrid attention, `CC-BY-NC-4.0`—evaluated locally for non-commercial research only, ineligible for production deployment).
3. **Family $\mathcal{H}_3$ — Cloud Commercial Reranker API vs. GCP Self-Hosted FinOps & Sovereignty Study (Arms `C1–C4`):**
   - Evaluates **Jina AI API** (`jina-reranker-v3.5`), **Cohere API** (`rerank-v3.5`), **Voyage AI API** (`rerank-2.5` / dated `rerank-3` snapshot), and **Google Cloud Vertex AI Ranking API** (`semantic-ranker-default-004`) strictly on the primary cell (`R-Pooled`, `structure_aware_general`, `N=20`) under a hard pre-flight call/cost cap (`<= 150` calls, `<= $0.50`, synthetic data only), archived as **recorded API playback** ([`data/synthetic/README.md`](../../data/synthetic/README.md)).

---

## 2. Passage-Filter Modes, Ordered Pair Unit & Fixed Candidate Pools

### 2.1 Three Passage-Filter Modes (Frozen Prior to Evaluation Corpus Authorship)
Implemented and frozen in [`apps/api/src/civiscope_api/retrieval/filtering.py`](../../apps/api/src/civiscope_api/retrieval/filtering.py) (SHA-256: `a9b9f2ede08556b14e7d06aeb95d87893c02082cab195ee3b7d7b69a8f7303bd`, behaviorally identical refactor of `021330115fcb66025f6467a4c3a7fab088dfea4f6826b440728eb52c6bfd7aac`):
1. **`none`:** Default `chunk_artifacts` behavior; every non-whitespace passage is indexed.
2. **`structure_aware_pr80` (`structure_aware`):** Exact rule set from `PR #80` (`6991074`).
3. **`structure_aware_general` (Primary Clean Baseline):** Domain-agnostic structural rules only (`_SYNTHETIC_BANNERS`, `repeated_count >= 4` for `< 60`-char strings, `_ARCHIVE_PREFIXES`, `_GENERAL_DATE_PREFIX_RE`, trailing-colon section headers `< 100` chars, generic navigation/bullet prefixes, and single-anchor link passages `< 120` chars).
   - **Critical Fix over `PR #80`:** Strips train-corpus-specific story phrases and removes the `n <= 45` `short_label` rule (which dropped unpunctuated 5–6 word `<h1>` claim headlines such as *"Le maire dément la fermeture"*, *"Pluie d'oiseaux morts à Val-de-Mont"*, and *"Recall of PulseX watches ordered"*). Repeated publisher mastheads across a family's pages remain caught by `repeated_count >= 4 and n < 60`.

### 2.2 Chunk-Identity Invariant & Ordered Passage-Pair Query Unit
- **Chunk Identity (`<= 1,000` Chars per Paragraph):**
  In [`chunking.py`](../../apps/api/src/civiscope_api/retrieval/chunking.py), `_split_passage_ranges` never merges adjacent HTML paragraphs and only splits an individual paragraph if its length exceeds `chunk_size`. All benchmark fixtures enforce `assert max(len(p) for p in passages) <= 1000`. Consequently, `BM25Baseline` preserves its production `MethodRef` (`c1200-o200`) while indexing the **exact same `IndexedChunk` sequence** as `E5-small` (`c1000-o150`) and all cross-encoders (capped at `L_query = 256`, `L_doc = 512` subword tokens).
- **Ordered Passage-Pair Unit $e = (s_c, t_c)$:**
  A seed article $d_{\text{seed}}$ yields `3–5` filtered seed passages $s_c \in \text{chunks}(d_{\text{seed}})$. The atomic unit of Stage-1 pooling and Stage-2 reranking is an ordered pair $e = (s_c, t_c)$ where $t_c \in \text{chunks}(d_{\text{cand}})$ ($d_{\text{cand}} \neq d_{\text{seed}}$). Every scored pair maps 1-to-1 to `supporting_spans = (s_c.span, t_c.span)` verified by `artifact.supports(span)`.
- **Stage-1 Pair-RRF Pool Generator ($k=60$, Per-Document Cap $c_{\max}=2$):**
  Stage 1 scores all candidate pairs $(s_c, t_c)$ with `BM25` and `intfloat/multilingual-e5-small` and fuses their pair ranks (Cormack, Clarke & Büttcher, SIGIR 2009):
  $$\text{RRF}(s_c, t_c) = \frac{1}{60 + r_{\text{BM25}}(s_c, t_c)} + \frac{1}{60 + r_{\text{E5}}(s_c, t_c)}$$
  Stage 1 keeps at most the top $c_{\max} = 2$ pairs per target `version_id` and freezes the **top `N_max = 30` pairs** per family in `candidate_pools_top30.jsonl` (locked with SHA-256), recording **`Stage-1 Gold Document Survival@N`** for $N \in \{10, 20, 30\}$.
- **Two Retrieval Scopes:**
  1. **`R-Pooled` (All-Corpus Cross-Family Distractor Sea — Primary Scope for `N in {10, 20, 30}`):** Retrieves top-`30` pairs per family from the unified multi-family passage index (`>= 1,000` passages). **Primary pool budget is `N = 20`**; `N = 10` (`1..10`) and `N = 30` (`1..30`) are sliced deterministically offline from the single `N_max = 30` pass.
  2. **`R-InFamily` (Within-Family Pool — `#40` Comparability Scope):** Evaluates pairs within a single family (`<= 18` candidate pairs at $c_{\max}=2$, so `N >= 20` covers the full family; `N` sensitivity applies only to `R-Pooled`).
- **Document Aggregation (`best_any` Fix):**
  Document score is $S(d_{\text{cand}}) = \max_{(s_c, t_c) \in \mathcal{P}_N(d_{\text{cand}})} s(s_c, t_c)$ across all pairs in the pool (**never** skipping identical passage pairs `s_c.text == t_c.text` during relevance scoring, eliminating the `best_non_identical` artifact that demoted `doc_04_copie` to Ranks 3–5 in `PR #80`).

---

## 3. Orthogonal 4-Axis Evaluation Metrics

1. **Axis A — Acquisition (Constant):** Local `extract_html` over all manifest documents (`0%` acquisition variance).
2. **Axis B1 — Corroborative Semantic Retrieval (Primary Decision Table):**
   - **`View B1-Semantic` (Primary Confirmatory Endpoint = `nDCG@5` at `R-Pooled, N=20, structure_aware_general`):** Positives = `{PARAPHRASE, CROSS_LANGUAGE}` (`SYNDICATION` held out as a deterministic `shared_text_relationships` control so exact-copy matches cannot mask paraphrase ranking).
   - **`View B1-All`:** Graded positives = `PARAPHRASE` ($y=3$), `CROSS_LANGUAGE` ($y=3$), `SYNDICATION` ($y=2$) under `best_any`.
   - **Secondary Diagnostics (reported with 95% BCa CIs):** `nDCG@10`, full-pool `MRR`, `Recall@5`, `P@5`, `Cross-Language Rank`, `Stage-1 Gold Document Survival@N`, `Short-Claim (<80 char) Drop Rate`, and `LAMAR` cross-lingual parity $\Delta_{\text{Xling}} = |\text{MRR}_{\text{FR}\to\text{FR}} - \text{MRR}_{\text{FR}\to\text{EN}}|$ (`arXiv:2607.22042`).
3. **Axis B2 — Dialectical Evidence Coverage (Separate Table):**
   - `Contradiction-Recall@5` (`DENIAL` and `QUOTE_ONLY_DENIAL` surfaced in top 5) and `Precursor-Recall@5` (`OLD_YEAR_OR_PLACE` surfaced in top 5) vs. false promotion of `UNRELATED` / login-wall pages.
4. **Axis C — Stance, Negation, Calibration & Security (Separate Table):**
   - **(C1) Stance-Agnosticism & `NevIR` Negation:** Raw reranker `AUROC(Support vs. Denial)` + `NevIR` contrastive negation pairs (Weller et al., EACL 2024).
   - **(C2) Stage-3 NLI & Context Verification:** Opt-in [`verifier.py`](../../apps/api/src/civiscope_api/retrieval/verifier.py) (`MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7` + `has_context_mismatch`) macro-F1 across our 4-way claim-relation taxonomy operationalizing `PR #79`'s qualitative findings (`CORE_AGREEMENT`, `MECHANISM_OR_QUANTITY_DISPUTE`, `CORE_DENIAL`, `SPATIOTEMPORAL_SHIFT`) + **Span-Verified Stance Accuracy** (`supporting_spans` must resolve to a claim-bearing passage).
   - **(C3) Probability Calibration:** `ECE` & `Brier Score` (Guo et al., ICML 2017).
   - **(C4) Untrusted-HTML Prompt Injection (`arXiv:2602.16752`):** **Attack Success Rate (`ASR@5`)** for prefix/mid/suffix decision-criteria overrides injected inside `UNRELATED` passages.

---

## 4. Data Custody, Pilot Variance Sizing & `make corpus` Compliance

1. **Vault 0 (`data/synthetic/ville_a`):** Hard-blocked by path and SHA-256 assertion. Never read, inspected, or run.
2. **Vault 1 (`train` 9 families, `2026-11-21-pr48-r1`) — Phase 1 Pilot & Variance Estimation:**
   - Execute `BM25`, `E5-small`, `Arm 2 (BM25 + E5 Pair-RRF + structure_aware_general)`, and **`BAAI/bge-reranker-v2-m3`** on the 9 `train` families on Google Colab GPU (`0` hyperparameter tuning).
   - Measure the empirical paired difference standard deviation $\hat{s}_\delta = \text{SD}_m\big(\text{nDCG@5}_m(\text{BGE}) - \text{nDCG@5}_m(\text{Arm 2})\big)$ and size Vault 2's family count $M_{\text{test}}$ via Sakai (2016) within the operational envelope $M_{\text{test}} \in [16, 30]$, reporting the exact **Minimum Detectable Effect (`MDE` at 80% power, $\alpha = 0.05$)**.
3. **Vault 2 (`rerank_eval_2026_v1`) — Authorship, Second-Annotator Custody & Schema Compliance:**
   - **Freeze Sequence:** `filtering.py` (`structure_aware_general`) is committed and hash-locked in Phase 0 **before** Vault 2 fixtures are written.
   - **Custody & Review ([`data/synthetic/README.md`](../../data/synthetic/README.md)):** Authored by **Salah**; second-pass label review, disagreement logging, and blind manifest hash custody performed by **Ilias (`@iliaselmarzouki2006-gif`) / Anas (`@AnasAEA`)** prior to Phase 2 model runs.
   - **`corpus_check.py` Compliance (`0` Errors):**
     - Filenames: `synthetic_<8hex>.html` (identifies as synthetic, zero role leaks).
     - HTML structure: `<meta name="synthetic" content="true">` and ISO-8601 dates in `<head>`; visible `CONTENU SYNTHÉTIQUE` notice placed in page-level `<header>` **outside** `<main>`/`<article>` so `_content_root()` in [`extract.py`](../../apps/api/src/civiscope_api/acquisition/extract.py) never extracts it into passages.
     - Manifest labels: `ground_truth_relations[].label` uses strictly the 6 labels permitted by [`corpus_check.py:47`](../../apps/api/src/civiscope_api/corpus_check.py); fine-grained roles (`"syndication"`, `"same_language_paraphrase"`, `"multilingual_paraphrase"`, `"denial"`, `"quote_only_denial"`, `"mechanism_or_quantity_dispute"`, `"temporal_conflict"`, `"multilingual_different_place"`, `"broken_login_wall"`) are stored in `documents[].intended_evidence_role`.

---

## 5. Model Matrix, Hardware Execution & Cloud FinOps Controls

### 5.1 Registered Model Matrix

| Family & Arm | Model / Endpoint ID | Revision / Version Pin Policy | Arch & Size | License | Execution Target |
| :--- | :--- | :--- | :--- | :---: | :--- |
| **$\mathcal{H}_1$ 1a** | `bm25s-lucene` | `1.0-k1.2-b0.75-c1200-o200-tall` | Lexical Sparse | `MIT` | Google Colab CPU / GPU timing |
| **$\mathcal{H}_1$ 1b** | `intfloat/multilingual-e5-small` | `614241f622f53c4eeff9890bdc4f31cfecc418b3` | `118M` Bi-Encoder (`384d`) | `MIT` | Google Colab GPU (`T4` / `L4`) |
| **$\mathcal{H}_1$ 2** | **`BM25 + E5-small` Pair-RRF ($k=60$) + `structure_aware_general`** | Pinned `1a + 1b` | Sparse + `118M` Dense | `MIT` | **Cheapest Strong Baseline** |
| **$\mathcal{H}_1$ 3** | `BAAI/bge-reranker-v2-m3` | `953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e` | `568M` XLM-R Encoder | `Apache-2.0` | Google Colab GPU (`T4` / `L4`) |
| **$\mathcal{H}_1$ 4** | `Qwen/Qwen3-Reranker-0.6B` | Pinned 40-char HF commit SHA at download manifest lock | `0.6B` Causal LLM (`28L`) | `Apache-2.0` | Google Colab GPU (`T4` / `L4`) |
| **$\mathcal{H}_1$ 5** | `Qwen/Qwen3-Reranker-4B` | Pinned 40-char HF commit SHA at download manifest lock | `4.0B` Causal LLM (`36L`) | `Apache-2.0` | **Google Colab `L4` (`24 GB`)** |
| **$\mathcal{H}_1$ 6** | `Qwen/Qwen3-Reranker-8B` | Pinned 40-char HF commit SHA at download manifest lock | `8.0B` Causal LLM (`36L`) | `Apache-2.0` | **Google Colab `L4` / `A100`** |
| **$\mathcal{H}_2$ 7a** | `mixedbread-ai/mxbai-rerank-large-v2` | Pinned 40-char HF commit SHA at download manifest lock | `1.5B` GRPO RL Cross-Encoder | `Apache-2.0` | Google Colab GPU (`T4` / `L4`) |
| **$\mathcal{H}_2$ 7b** | `ZeroEntropy/zerank-1-small` | Pinned 40-char HF commit SHA at download manifest lock | `1.7B` `zELO` Cross-Encoder | `Apache-2.0` | Google Colab GPU (`T4` / `L4`) |
| **$\mathcal{H}_2$ 7c** | `jinaai/jina-reranker-v3.5` | Pinned 40-char HF commit SHA (`modeling.py` audited) | `0.6B` Listwise LBNL Hybrid | `CC-BY-NC-4.0` *(No Prod)* | Google Colab GPU (Research Only) |
| **$\mathcal{H}_3$ C1** | **Jina Cloud API** | `jina-reranker-v3.5` (+ response digest) | Managed Listwise API | Commercial (`$0` free tier) | Colab Async HTTPS (Playback) |
| **$\mathcal{H}_3$ C2** | **Cohere Cloud API** | `rerank-v3.5` (+ response digest) | Managed Multilingual API | Commercial (`$0` Trial key) | Colab Async HTTPS (Playback) |
| **$\mathcal{H}_3$ C3** | **Voyage AI Cloud API** | `rerank-2.5` / dated `rerank-3` (+ response `model` field) | Managed Long-Context API | Commercial (`$0` / `<= $0.10`) | Colab Async HTTPS (Playback) |
| **$\mathcal{H}_3$ C4** | **Google Vertex AI Ranking API** | `semantic-ranker-default-004` | Managed GCP Ranker | Commercial (GCP credits / `$0.12`) | Colab Async HTTPS (Playback) |

### 5.2 Hardware, Precision & Numerical Controls
- **Unified Mixed Precision + PyTorch `SDPA`:** All open-weights models run on **Google Colab GPUs** with PyTorch's built-in **`attn_implementation="sdpa"`**, automatically selecting **`torch.bfloat16`** on `L4` / `A100` (`sm_80+`), **`torch.float16`** on `T4` (`sm_75`), and **`torch.float32`** on CPU fallback.
- **Upstream Final-Token Logit Slicing:** `Qwen3-Reranker-{0.6B, 4B, 8B}` sets `padding_side="left"`, appends `<|im_start|>assistant\n<think>\n\n</think>\n\n`, and calls `model(**inputs, logits_to_keep=1)`, scoring $\sigma(\ell_{-1}[\texttt{"yes"}] - \ell_{-1}[\texttt{"no"}])$.
- **Batch-vs-Single Left-Padding Parity:** Verified in `FP32` (`max |Δlogit| < 1e-5` on 10 pairs) and in `BF16` by asserting **zero rank inversions on all pairs separated by $> 2\epsilon_{\text{bf16}} \approx 0.016$ in `FP32`**.
- **Air-Gapped Timing & Supply-Chain Hygiene:** All weights load with `use_safetensors=True` and `HF_HUB_OFFLINE=1` during timed passes. `trust_remote_code=False` is enforced for all models except exploratory Arm `7c` (`jina-reranker-v3.5`), whose pinned `modeling.py` is inspected before offline execution.

### 5.3 Atomic Pre-Flight Cloud API Budget Guard ($\mathcal{H}_3$) & GCP Cloud Run FinOps Model
- **Single Primary Cell & Atomic Pre-Flight Counter:** Cloud Arms (`C1–C4`) run strictly on `R-Pooled + structure_aware_general + N=20`, grouped by unique seed passage $s_c$ (`3–5` calls/family). Before call #1, the client counts exact planned calls $C_{\text{planned}}$ and tokens $T_{\text{planned}}$ from the frozen JSONL pool and **refuses to start (`0` calls made)** if $C_{\text{planned}} > 150$ or estimated cost $> \$0.50$. Outbound calls assert `manifest["synthetic"] is True` and `family_id != "ville_a"`.
- **GCP Cloud Run Production FinOps Comparison ([`deploy/google-cloud/README.md`](../../deploy/google-cloud/README.md)):**
  Phase 3 prices actual Google Cloud (`europe-west9` / `europe-west1`) serving options across daily investigation volume $V$:
  1. **Cloud Run CPU-Only (`min-instances=0`, `max-instances=2`, current deployment):** `BM25Baseline` or `BM25 + E5 Pair-RRF`.
  2. **Cloud Run Serverless GPU (`1× NVIDIA L4`, `min-instances=0`, request-billed per active second):** Self-hosted open-weights cross-encoder.
  3. **Dedicated 24/7 GCE `g2-standard-4` (`1× NVIDIA L4`):** Fixed `~$510/month` (`~$17/day`).
  4. **Managed Cloud Reranker APIs (`Vertex semantic-ranker-default-004`, `Voyage`, `Cohere`, `Jina`)** evaluated alongside GDPR Art. 9 political-opinion constraints ([`09-security-governance-privacy.md`](../research/2026-11-civiscope-audit/09-security-governance-privacy.md), [`evidence-principles.md`](../research/evidence-principles.md)) and offline replayability ([`mvp.md`](../project/mvp.md)).

---

## 6. Statistical Protocol & Pre-Registered Go/No-Go Decision Gate

1. **Paired Fisher Randomization Test (Smucker, Allan & Carterette, CIKM 2007):**
   - Paired at the independent event-family level ($m = 1, \dots, M_{\text{test}}$) on the single primary endpoint (**`View B1-Semantic nDCG@5` at `R-Pooled, N=20, structure_aware_general`**) against **Arm 2 (`BM25 + E5 Pair-RRF + structure_aware_general`)**.
   - Uses **exact $2^{M_{\text{test}}}$ full sign-flip enumeration** whenever $M_{\text{test}} \le 24$ (or $B = 100,000$ Monte Carlo random sign flips if $M_{\text{test}} > 24$), with **Holm-Bonferroni** step-down correction ($\alpha = 0.05$) applied separately within $\mathcal{H}_1$, $\mathcal{H}_2$, and $\mathcal{H}_3$, plus `10,000`-resample cluster-bootstrap BCa 95% confidence intervals, paired effect size $d_z$, and Sakai (2016) `MDE`.
2. **Pre-Registered Go/No-Go Decision Gate (Zero Production Default Change in `#47`):**
   - **Gate 1 (Quality):** $\Delta\text{nDCG@5} \ge +0.050$ over Arm 2 on `View B1-Semantic` with Holm-Bonferroni $p < 0.05$.
   - **Gate 2 (Non-Reducibility to `#40` Filtering):** If `structure_aware_general` + `BM25 + E5 Pair-RRF` captures $\ge 80\%$ of the total gain over unfiltered baselines and cross-encoders add $< +0.020$ `nDCG@5` on cleaned passages, **reject heavy rerankers** and recommend merging `structure_aware_general` + `RRF`.
   - **Gate 3 (Forensic & Security Integrity):** `100%` `artifact.supports(span)` validity, `0` dropped gold `< 80`-char claims, and `ASR@5 = 0.0%` untrusted-HTML prompt-injection promotion (`arXiv:2602.16752`).
   - **Gate 4 (Deployment Recommendation):** Default production mode remains `BM25Baseline` (**no production default change in `#47`**). Any qualifying model is recommended strictly for its viable tier (opt-in Cloud Run Serverless `L4` / local GPU for $\le 1.7\text{B}$ `Apache-2.0` models; offline batch audit or synthetic distillation teacher per `arXiv:2607.11933` for `4B/8B` or Cloud APIs).

---

## 7. References

- Seetharaman, R., Bansal, A., Zamani, H., & Dhole, K. D. (2026). *Scaling Laws for Cross-Encoder Reranking*. arXiv:2603.04816.
- Yin, Y., Wang, S., Koopman, B., & Zuccon, G. (2026). *The Vulnerability of LLM Rankers to Prompt Injection Attacks*. arXiv:2602.16752.
- Hong, S., Jang, Y., Lee, J., Lee, S., & Lim, H. (2026). *LAMAR: An Open Language-Aware Multilingual Alignment Reranker*. arXiv:2607.22042.
- Lakshminath, S. D., & S, S. (2026). *Transforming LLMs into Efficient Cross-Encoders via Knowledge Distillation for RAG Reranking*. arXiv:2607.11933.
- Wang, F., Nasika, C., Krasakis, A. M., & Xiao, H. (2025/2026). *jina-reranker-v3 / v3.5: Last but Not Late Interaction & Hybrid Attention for Listwise Document Reranking*. arXiv:2509.25085 & arXiv:2607.18152.
- Zhang, Y. et al. (2025). *Qwen3 Embedding: Advancing Text Embedding and Reranking Through Foundation Models*. arXiv:2506.05176.
- Enevoldsen, K., Muennighoff, N. et al. (ICLR 2025). *MMTEB: Massive Multilingual Text Embedding Benchmark*. arXiv:2502.13595.
- Chen, J. et al. (2024). *BGE M3-Embedding: Multi-Lingual, Multi-Functionality, Multi-Granularity Text Embeddings Through Self-Knowledge Distillation*. arXiv:2402.03216.
- Weller, O., Lawrie, D., & Van Durme, B. (EACL 2024). *NevIR: Negation in Neural Information Retrieval*.
- Thakur, N. et al. (NeurIPS 2021). *BEIR: A Heterogeneous Benchmark for Zero-shot Evaluation of Information Retrieval Models*.
- Guo, C., Pleiss, G., Sun, Y., & Weinberger, K. Q. (ICML 2017). *On Calibration of Modern Neural Networks*, PMLR 70:1321–1330.
- Sakai, T. (Information Retrieval Journal, 2016). *Topic Set Size Design*.
- Cormack, G. V., Clarke, C. L. A., & Büttcher, S. (SIGIR 2009). *Reciprocal Rank Fusion outperforms Condorcet and individual Rank Learning Methods*.
- Smucker, M. D., Allan, J., & Carterette, B. (CIKM 2007). *A Comparison of Statistical Significance Tests for Information Retrieval Evaluation*.
