# Retrieval, model and data feasibility

> **Edition note, 6 November:** the first-pass local-cell product recommendation is superseded by the [second-pass automation audit](14-second-pass-automation-audit.md) and [reconstructed report](../../project/civiscope-project-and-implementation-report.md). This chapter is retained as first-pass research; its scope choices are not current team decisions.

**Recommendation:** ship exact duplicate presentation and lexical candidate retrieval first. Evaluate one small multilingual encoder against those baselines; retain it only if it improves the chosen task without harming controls. No model is needed to decide review authority, preserve provenance or return a correction.

## Where computation can help

Costs below are engineering estimates for a small text corpus, not measured inference results. “Days” mean focused team workdays, not a promise about calendar availability. No model weights were downloaded or deployed in this audit.

| Task; input → output | Non-ML baseline / candidate families | Data and metrics | Failure modes, display and effort |
|---|---|---|---|
| Exact/near duplication: URL/excerpt → candidates | Conservative URL key + exact-byte hash; normalized text/character n-grams; optional MinHash/SimHash | Own controlled variants; precision/recall of duplicate candidates; false collapse rate | Same URL may change; normalization can erase a crucial date/negation. Preserve all observations; group presentation, never delete evidentiary differences. 4–8 hours for simple mechanism/tests. |
| Semantic matching: observation → related case excerpts | Lexical overlap/FTS/BM25; multilingual E5-small or multilingual MiniLM | French authored paraphrases, different dates/places, negations; Recall@5, MRR, irrelevant-candidate rate | Topic match ≠ same claim; same claim ≠ same event or truth. Display “related material,” score type/method and source. 8–16 hours including evaluation and integration after baseline. |
| Claim/entity extraction: excerpt → proposed span/entity | User identifies question; regex for dates/URLs; optionally small token classifier or local model | Span annotations; precision/recall; date/entity error rates | Entity resolution can connect different people/places. User-supplied fields sufficient for demo. Exclude learned extraction from core; 1–3 extra days not justified. |
| Evidence retrieval: question → cited source passages | Search curated local sources lexically; optional dense retrieval | Corpus with relevant and contrary evidence; source-level recall and citation validity | Finding a passage does not establish reliability or completeness; no Web-wide claim. Restricted readable corpus only. Reuse semantic-matching component. |
| Report grouping: candidates → suggested group | Exact key/manual case association; optional threshold graph or clustering | Pair labels and event-family holdout; pairwise precision, merge errors, reviewer effort | Transitive chains bridge unrelated claims; cluster size reflects sampling. Manual acceptance essential; no clustering service needed. |
| Relationship suggestion: artifacts → possible citation/shared wording | Literal cited URL lookup; no model needed for explicit links | Known link fixtures; false/missing links | A user assertion that a citation exists is not a server-observed link. Distinguish submitted claim from inspected source. No generic knowledge graph. |
| Temporal anomaly: timestamps → indicator | Counts/histograms against a known sampling window | Needs account activity and repeated accurate timestamps; false alarms on scheduling/syndication | Sparse citizen reports have biased times and no denominator. Content/timing cannot identify intentional coordination. Exclude for MVP. |
| Reviewer assistance: evidence → structured summary | Human template with evidence IDs; optional 1–3B local generative model or hosted LLM | Citation entailment, unsupported statement count, edits/time, adversarial text | Fluent unsupported claims and prompt injection. No model output becomes evidence. Human template wins current effort/value comparison; no generative summary in core. |
| Queue triage: reports → next review item | Manual urgency + age + bounded duplicate group | Attack replay, unrelated-case visibility, backlog/time | Volume-based priority rewards brigades; model ranking could encode political bias. Rules and visible capacity suffice. |

These tasks occupy different scientific levels. Document matching can be validated without validating coordination detection; neither validates network resilience. BEIR supports using a strong lexical baseline, not assuming embeddings always win. D3lta already implements matching of copied/reworded/translated content; its documentation even includes semantically opposed sentences among similar items. That is a useful warning about the task definition, not a defect claim based on our own run. [T1, T4](sources.md)

## Candidate model comparison and costs

| Approach | Resource / inference considerations | Judgment |
|---|---|---|
| Exact keys + lexical FTS | No model weights; corpus/index memory dominates; native database support. French tokenization/stemming may help but requires testing dates and negation. | Mandatory baseline and fallback. |
| BM25 evaluation baseline | CPU, no learned weights; parameters and tokenization pinned. Separate small evaluation implementation; do not relabel PostgreSQL rank as BM25. | Worth measuring to avoid a weak baseline. |
| `intfloat/multilingual-e5-small` | MIT; 12 layers, 384-dimensional vectors, 512-position limit. Follow model-card query/passage prefixes, masked pooling and normalization; chunk/truncate explicitly. Config-derived ~117.65M parameters, ~449 MiB FP32 weights before runtime. | First dense candidate. Budget roughly 1–2 GiB process memory as an unmeasured planning allowance; measure on weakest team laptop. |
| `paraphrase-multilingual-MiniLM-L12-v2` | Apache-2.0; 384-dimensional output; sentence configuration caps at 128 tokens. Similar order of weight memory, despite “MiniLM” name. | Alternative for short excerpts, not automatically cheaper. Avoid testing many encoders. |
| Larger multilingual encoder/reranker | More model/runtime memory and integration; reranking adds work per candidate. | No demonstrated need for current corpus. |
| Small local generative model, 1–3B parameters | At 4-bit, raw weights alone roughly 0.5–1.5 GB decimal; runtime/cache/tokenizer add memory. CPU generation could dominate interaction; exact latency unknown. License/model/runtime selection adds work. | Optional research later, excluded from shipping core. |
| Hosted LLM | Network, keys, terms, recurring cost and data transfer. No guaranteed credit or provider chosen. | Not a critical dependency; no personal/case data sent externally. |

Model facts from [T2–T3](sources.md); weight estimates are arithmetic, not observed resident memory. Do not claim a model is sovereign or safe solely because its weights are downloadable. Supply chain, runtime, training provenance and operator practices still matter.

At 10,000 × 384 float32 embeddings, vector values occupy **14.65 MiB** before identifiers/index overhead. A simple exact cosine scan is sufficient to evaluate at demo scale; no vector database, Faiss, ANN tuning or graph database is necessary. Keep corpus updates explicit and versioned. Use cached/precomputed outputs only with a label and manifest identifying their inputs/model revision.

**Latency plan, not forecast:** benchmark warm p50/p95 and cold load separately, batch size 1, on the target CPU. Target retrieval p95 ≤2 seconds on the 100-item evaluation corpus and core non-model writes p95 ≤1 second under the agreed local load. If encoder load or inference makes the workflow unreliable, disable it; lexical retrieval remains functional. Record hardware, threads, runtime, package/model revision and token limits.

## Feasibility observations actually obtained

On November 6, fetched model configuration only, without weights. E5 config declares vocabulary 250,037, hidden size 384, 12 layers, intermediate size 1,536 and 512 positions. Summing standard BERT embedding, attention, feed-forward, normalization and pooler parameter shapes gives **117,653,760 parameters** and **448.81 MiB** FP32 parameter storage. Parameter counting excludes tokenizer, activations, allocator and model-serving overhead. MiniLM sentence configuration explicitly says `max_seq_length: 128`. [T2–T3](sources.md)

A deliberately small lexical counterexample was executed with standard Python, using fictional text. It is **not a retrieval benchmark**, has no independent labels and says nothing about any encoder's quality:

```python
import re

def tokens(text):
    return set(re.findall(r"\w+", text.casefold()))

base = "La bibliothèque de Montvallon ferme lundi."
variants = {
    "negation": "La bibliothèque de Montvallon ne ferme pas lundi.",
    "paraphrase": "Le service municipal de lecture restera inaccessible au début de la semaine.",
    "different_place": "La bibliothèque de Valdesources ferme lundi.",
}
a = tokens(base)
for label, text in variants.items():
    b = tokens(text)
    print(label, round(len(a & b) / len(a | b), 4))
```

Observed Jaccard: negation **0.75**, paraphrase **0.1333**, different place **0.7143**. The authored paraphrase deliberately omits identifying context, so its case identity is itself uncertain. This illustrates two distinct needs: matching suggestions can be useful, and high overlap cannot establish an event match or conclusion. No threshold should be tuned on these four sentences or displayed as product accuracy.

## Ranked corpus shortlist

Rank is suitability for this specific demo under access/rights/time constraints, not general scientific quality. Preparation times are planning estimates. No candidate is accepted for ingestion by this document.

| Rank / source | Access and rights today | Time/labels/language/reproducibility | Fit, controls, privacy and preparation |
|---|---|---|---|
| **1. Team-authored synthetic case pack** | Fully controllable; team must agree licensing before sharing; original text/fictional reserved domains | Explicit observation/publication/collection times; labels are scenario-author intent; French first with small English subset; seed/manifest pinned | Best for history, permissions, flood and correction mechanisms. Include benign near matches and false accusations. Cannot validate natural prevalence, realistic model quality or volunteer retention. 8–12 hours plus second-author review. |
| **2. Official public method/report references** — organizer resources, VIGINUM, DITP | Public documents/metadata, but some source URLs blocked. No blanket rights granted by listing on O6; third-party figures may be restricted | Report dates exist; incident chronology may be partial; institutional conclusions are source assessments, not complete event labels | Use citation manifests and limited justified excerpts after rights review; keep sensitive content outside Git. Good context/provenance demonstration; weak matching ground truth. Half to one day for a very small approved set. [O6, E15–E18](sources.md) |
| **3. D3lta synthetic benchmark release** | Public code/README and release link; underlying seeds drawn from external book/news/tweet datasets. Code license ≠ all data rights | Copied/reworded/translated pair labels; seed families identifiable; original generation creates dependence. No reliable campaign chronology | Useful optional component comparison with seed-family split. No coordination ground truth. Review seed rights/privacy and archive version before downloading; 0.5–1 day for a bounded subset if cleared. [T4](sources.md) |
| **4. AVeriTeC** | Public JSON repository; CC BY-NC 4.0 declared. Prize/public distribution and later commercial reuse require specific assessment; source articles separate | English real-world claims; claim dates, URLs, evidence Q&A and verdicts; source decay possible | Secondary reference for provenance/contrary-evidence format, not French matching or coordination. Contains real people/politics; no wholesale Git ingestion. 1–2 days review/prep, likely not worth core scope. [D1](sources.md) |
| **5. MultiClaim v2** | Metadata public; files **Restricted**, research-only access. No request sent | Multilingual post–fact-check matching; original paper includes French. Published May 19, 2025, versionable; incomplete negative labels and rights/access constraints | Most relevant external matching evaluation candidate, but approval cannot be assumed before Nov 13. Not a core dependency; 1–2 days after permission plus unknown wait. No download or rights clearance claimed. [D2](sources.md) |
| **6. FEVER** | Public download links; reviewed page did not fully settle reuse terms for all components | English edited Wikipedia claims with support/refute/insufficient-evidence labels; no social propagation timing | Useful evaluation-design reference. Domain mismatch and synthetic editing limit local-report transfer; not coordination data. Rights check before any use; 0.5–1 day for an appropriate subset, low incremental value. [D3](sources.md) |
| **7. Community Notes tables** | Public note/rating/status downloads described; post text not included just because IDs exist; blanket redistribution terms not established here | Timestamps and evolving statuses; multilingual, highly selected annotations; helpfulness ≠ truth; changing/deleted data | Potential later governance analysis, not safe core corpus. Contributor/post identities and politically sensitive content create exposure. Bounded acquisition needs 1–3 days plus terms review; no hydration pipeline. [D4](sources.md) |
| **8. Fact-check archives / ClaimReview metadata** | Google API needs key/terms; public AFP/other article access grants no automatic corpus license | Publication dates and publisher labels, partial matching relevance; multilingual but selection-biased | Manual links can enrich provenance; full text and publisher verdicts cannot be treated as open universal ground truth. Prefer a few rights-cleared references; 1 day review, variable access. [D5](sources.md) |
| **9. Resource-page surveys / Arcep annual aggregates** | Source-specific published dataset terms must be checked | Public attitudes or telecom reporting counts, not case-level source/claim/coordination labels | Useful background or operating analogy; cannot train/test the selected matching or anti-infiltration mechanism. Exclude from demo corpus despite official listing. [O6, E20](sources.md) |

No reviewed graph/activity dataset provides both an immediately cleared French corpus and reliable benign/malicious coordination labels. A takedown label would reflect platform/institution selection, not establish unseen negatives. CooRnet is a method, not unrestricted platform data. [E25](sources.md)

## Platform access constraints

- **X:** current official docs describe credit-based paid reads. No free acquisition budget assumed; no purchase or promised future rate. [D6](sources.md)
- **TikTok:** eligibility and project approval required; student status alone is not an access token. [D7](sources.md)
- **Meta:** direct page was rate-limited; ICPSR's access guide describes application and controlled environments. Not a four-week bulk-collection guarantee. [D8](sources.md)
- **Telegram:** bot visibility depends on permissions/chat context. Do not infer unrestricted channel history or consent for profiling from public visibility. [D9](sources.md)
- **EUvsDisinfo:** programmatic access advertised by request; no access was requested. [E14](sources.md)

## Acquisition plan and gate

By November 10: agree synthetic-only core, source manifest schema and target mechanism. Create about 12 independent fictional event families with 100 short excerpts/observations total; include archived notices, negations, benign syndication, legitimate shared campaigning and unrelated near matches. Add 30 query observations, with 10 deliberately lacking a relevant case. Keep exact, paraphrase and same-topic/different-event labels distinct.

Two team members independently check ambiguous labels, evidence lineage and expected outcomes; preserve disagreements. Split **whole event families**, not random paraphrase pairs, before tuning. Suggested split: 6 development families and 6 held-out families with queries/negatives from each. Do not let boilerplate case names trivially reveal labels; record this known synthetic bias.

For every external item proposed later, record URL, title/owner, version/access time, license or permission, permitted use/redistribution, content checksum, dates/method, sensitivity review and why it tests a claimed mechanism. Store only source register entries in Git until reviewed; existing repo policy admits synthetic data only. If permissions/access are unresolved by November 13, proceed synthetic-only with honest limitations. No real personal-data ingestion is necessary to demonstrate the core value.
