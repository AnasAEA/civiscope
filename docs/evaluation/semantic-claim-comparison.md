# Semantic claim comparison

The deterministic comparison (`civiscope-bounded-claim-comparison` version 2) only decides when
a claim fits one of its explicit rules. On the frozen unseen evaluation from #140 it made 2
correct decisions and 7 abstentions, and on EQUATE it abstained on all 1,384 pairs. The WMO and
DART controls show the mechanism works, but most real claims never reach a rule.

This change adds an opt-in semantic profile to the analyzer. It keeps the same output contract
(`claim-comparison-1`), the same exact spans and the same stable request IDs, so the reader shows
it without any frontend change. The deterministic comparison stays the default and is also the
fallback whenever the models are missing or fail.

It builds on A2's research branch (`semantic_article.py`, kept in this branch with its results in
[semantic-article-evidence.md](semantic-article-evidence.md)). A2's runs found the retrieval part
useful but every public decision was wrong: whole paragraphs about the right topic were read as
contradictions, and a fragment that depended on the previous sentence was read as supported. Most
of the design below comes from those two failures.

## Pipeline

1. **Claims.** The claim requests of the publication come first, with their request IDs. If
   there are fewer than ten, checkable sentences of the reported page are added: declarative,
   6 to 70 words, with figures, dates or names ranked higher, and no questions, first-person
   testimony or editorial labels. A sentence that opens with a reference ("That's up 143% in a
   decade") carries the previous sentence as context for retrieval and verification, but the
   cited claim span stays the sentence itself.
2. **Evidence units.** Body passages of every published artifact except the reported page,
   split into windows of one or two sentences (at most 480 characters). A2 used full paragraphs,
   which is where the topical false contradictions came from. When the conservative DOM filter
   keeps less than 35% of a page (some news templates put a chrome class on the article body),
   a lighter structural filter is used instead.
3. **Retrieval.** BM25 and multilingual E5-small (INT8 ONNX) each rank the windows, the two lists
   are fused with reciprocal rank fusion (k = 20), and the top 24 go to the MiniLM-L6 cross-encoder
   reranker (INT8 ONNX). The four best non-overlapping windows per claim are verified.
4. **Rules first.** Every window goes through the deterministic comparison first. Its decisions
   and its deliberate abstentions (disputed framing, dates, periods, conflicting statements) are
   kept as they are. The verifier only reads windows the rules did not address.
5. **Verifier with gates.** A DeBERTa-v3 NLI cross-encoder (fp32 ONNX) reads window and claim.
   A label is only kept when it clears its calibrated threshold with a 0.30 margin, and then:
   - years in the claim must appear in the window or its passage, and named entities in the
     claim (after removing the attribution, "the BLS said") must appear in the passage;
   - every figure in the claim must be in the window, compared at the precision the claim shows
     (13.1 million matches 13.12 million) and with a 10% tolerance when the claim says "about";
   - a contradiction also needs real word overlap with the claim (otherwise `topic_only`), and is
     never drawn from an approximate figure ("about 82%" against "85%").
6. **Aggregation.** The existing rule: supports or contradicts only when the evidence agrees,
   abstain on conflicts. Copied wording from the same claim is flagged before verification and
   never counts as support.
7. **Budget.** The best window of every claim is verified first, in batches of eight, and the
   remaining ones are marked `time_budget_exhausted` when the 20 s budget runs out. The hosted
   analyzer has 45 s per request, model loading included.

Acquisition, retrieval and verification are measured separately. A claim with no evidence in
the capture is an acquisition problem (robots.txt, HTTP errors, navigation pages). A claim
whose designated passage is captured but not in the top four is a retrieval miss. Only the rest
is scored as a verification decision.

## Models

All models are exported to ONNX from pinned Hugging Face commits by
[`export_onnx.py`](../../apps/api/evaluation/semantic_pipeline/export_onnx.py). Each model
directory has a `provenance.json` with the repository, commit, labels, export settings, parity
against PyTorch and the SHA-256 and size of every file. The analyzer checks file sizes against it
when loading. The image only needs `onnxruntime` and `tokenizers`; torch and transformers stay in
the build stage.

| Role | Repository | Commit | File |
| --- | --- | --- | --- |
| Dense retrieval | `intfloat/multilingual-e5-small` | `614241f622f5` | INT8 |
| Reranker | `cross-encoder/ms-marco-MiniLM-L6-v2` | `233902d25c44` | INT8 |
| Verifier candidate | `tasksource/deberta-small-long-nli` | `9a77395d4d37` | fp32 |
| Verifier candidate | `MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli` | `6f5cf0a2b59c` | fp32 |
| Verifier candidate | `MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli` | `b3546ea6b034` | fp32 |

At first we planned INT8 for everything. Dynamic INT8 was fine for the two retrieval models but
not for DeBERTa: on 180 SciFact pairs the quantized small verifier changed 15% of the argmax
labels (best variant, MatMul only with reduced range), and the PyTorch parity pairs agreed only
40 to 60% for base and large. The VM's Broadwell CPU has no VNNI, so INT8 was also only 23%
faster. Verifiers ship in fp32.

<!-- results below are filled from the runs -->
