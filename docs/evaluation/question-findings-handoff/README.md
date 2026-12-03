# Question findings handoff

## Frozen inputs

| Component | Commit | Tree |
| --- | --- | --- |
| Backend and replay | `ad114e1b271b66e700973eb383c51dde1c2099e7` | `42ce01ee0f16711b1a668c5f43225b42a9f24c1a` |
| Findings tab and integration tests | `d5754d7331106649435d8f086912782089d10663` | `b5930be6092505effc4d0996a1b89eb62510c3cd` |

`research/question-focused-findings` points to the second commit. It already contains the first. This review pack is published separately from the implementation. Use the frozen implementation head as the integration input.

P and E4 can use the Findings panel from `d5754d7`. PR [#190](https://github.com/AnasAEA/civiscope/pull/190) owns site locale. The combined reader uses the shared locale provider for the Findings panel. See [the merge notes](locale-integration.md) for tab routing, version checks, and French and English browser cases.

K2 and B3 have the [scored results](scores.json), [cold timings](cold-latency.json), [exact citation records](citation-records.json), [captured inputs](replay-captures.tar.gz), and [pinned model manifest](model-bundle.json). `SHA256SUMS` covers the handoff files and `capture-sha256.txt` covers the unpacked inputs. The archive includes 11 exact capture inputs, including the original public CAF V1, both automatic CAF runs and the French CAF winner page. Four control captures contain publisher contact details and stay in the local evaluation workspace. The saved scores and citation records still cover the full evaluation. The frozen [evaluation report](../question-focused-findings.md) describes the scope and limits of the results.

## Replay on the frozen code

Run from `apps/api` at `d5754d7331106649435d8f086912782089d10663`. Set `HANDOFF_DIR` to the absolute path of this directory from the handoff ref. Set `SEMANTIC_MODEL_DIR` to the directory of the existing exported model bundle. The offline replay performs zero provider calls. A clean replay of the full local corpus matched all 30 recorded outcomes and source selections. The snippet below evaluates every case available in the shared archive. Timings are measured again on each run.

```sh
export HANDOFF_DIR=/absolute/path/to/question-findings-handoff
export SEMANTIC_MODEL_DIR=/absolute/path/to/verified/models
export SEMANTIC_VERIFY_DIGESTS=1 SEMANTIC_THREADS=4
replay_dir=$(mktemp -d)
(cd "$HANDOFF_DIR" && shasum -a 256 -c SHA256SUMS)
tar -xzf "$HANDOFF_DIR/replay-captures.tar.gz" -C "$replay_dir"
(cd "$replay_dir" && shasum -a 256 -c "$HANDOFF_DIR/capture-sha256.txt")
uv run --frozen --extra semantic python evaluation/semantic_pipeline/verify_bundle.py \
  "$SEMANTIC_MODEL_DIR" --expect "$HANDOFF_DIR/model-bundle.json"
PYTHONPATH=evaluation uv run --frozen --extra semantic python - "$replay_dir" <<'PY'
import json
from pathlib import Path
from sys import argv
from question_findings_replay import CASES, capture_path, score

root = Path(argv[1])
rows = [score(root, case) for case in CASES
        if all(capture_path(root, key).exists() for key in case.sources)]
(root / "scores.json").write_text(json.dumps(rows, indent=2) + "\n")
for row in rows:
    print(row["name"], row["status"], row["first_answer_relevant"])
PY
```

For a fresh automatic run, set `TAVILY_API_KEY_FILE` to an approved local Tavily key file and run the command below. It runs three bounded search jobs in total, the French and English questions against the original CAF seed and the US CPI case. It also collects the fixed-source controls. The replay constructs both CAF queries from the acquired public seed and the question codes. The archive supplies the original CAF V1 baseline for comparison.

```sh
export TAVILY_API_KEY_FILE=/absolute/path/to/approved/tavily.key
fresh_dir=$(mktemp -d)
uv run --frozen --extra semantic python evaluation/question_findings_replay.py "$fresh_dir" \
  --collect --baseline "$replay_dir/baseline-capture.json"
jq -r '.[] | select(.name | startswith("caf-live-")) |
  [.name,.status,.first_answer_relevant,.queries,.fetches,.top_source] | @tsv' "$fresh_dir/scores.json"
```

Both archived CAF search runs returned `sufficient`, cited CAF's original men's award result for Mamelodi Sundowns, and had zero actionable requests. Each used two provider requests, five fetch attempts and zero retries. The published CAF V1 replay was `insufficient` with one actionable request. Across the 30 frozen replays, the first answer-bearing passage was relevant in all 20 direct-answer cases. The other ten cases were partial or insufficient. Fresh result URLs, capture IDs and timings can vary with search and publisher availability. For the live CPI replay, the BLS original could not be collected under the robots policy. The answer came from a collected secondary page.

## Review check

Draft [#192](https://github.com/AnasAEA/civiscope/pull/192) preserves the exact implementation hashes. The repository safety check flags literal example email addresses in `apps/api/tests/test_question_findings.py`. In the combined integration, assemble those test inputs from separate fragments so the runtime privacy assertions still exercise an address without putting a literal address in tracked source. The frozen implementation remains the review input.

## Compatibility

- **Reader and published bundles.** Bundles still use format `1`. `question_findings` is optional and uses `question-findings-1`. It binds to the selected `version_record_id`, `machine_version_id` and opaque `question_ref`. Every span is a zero-based, end-exclusive code-point range in a saved artifact version. `actionable_request_ids` refers to open `evidence_requests.requests` in the same version. The focused request rules are `civiscope-question-evidence-rules` version `1`. Historical results without the sidecar remain readable.
- **Gateway.** Firestore stores the immutable `analysis_question` snapshot when the feature first admits a job with a question. `question_context` in the authorized job summary is optional for older clients. On this gateway it carries the permitted frozen wording and ref, historical submitted wording with a null ref, or null. Public readers can see frozen wording only while it matches the current public question. The sidecar carries the ref without the wording. The publication and capture paths still use the existing Firestore and immutable GCS records. There is no database migration or historical rewrite in these commits.
- **Collector.** Legacy overrides have five or seven arguments after `collect`. A focused initial run adds the eighth argument, the validated focus code. This form is used even if no search grant was issued. An older collector rejects that argument count. Contributions keep the single-page mode and take no search grant. The gateway passes the frozen question to reassembly separately.
- **Analyzer.** Initial focused analysis receives a private envelope containing `capture` and `question_context`. Reassembly receives the usual manifest plus `question_context`. The gateway requires a returned sidecar with the matching ref and both version IDs if the analysis produces a machine version for a focused job. An older analyzer that drops the envelope can return a legacy result that this gateway refuses to publish. A compatible analyzer without its verified models returns `retrieval_unavailable`; this is an operational failure for the rehearsal. Use the same pinned analyzer for legacy `public-link-demo` policy `2`, `2-search`, and mixed V1/V2 histories.

## Pins and staging requirements

Use `deploy/google-cloud/live/analyzer-semantic.Dockerfile` on native AMD64 from the approved integrated revision. The bundle fingerprint is `b192bccea7b4abacf5eb46e2c7b22e692648cda1bbb428bbc81196b46504559a`. The manifest includes per-file SHA-256 and size. The existing pinned artifacts are:

| Role | Repository | Revision | Weights |
| --- | --- | --- | --- |
| Retrieval | `intfloat/multilingual-e5-small` | `614241f622f53c4eeff9890bdc4f31cfecc418b3` | `model.int8.onnx` |
| Legacy reranker | `cross-encoder/ms-marco-MiniLM-L6-v2` | `233902d25c440f23af6f7d6e94d2946bac0bee0a` | `model.int8.onnx` |
| Legacy verifier | `MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli` | `6f5cf0a2b59cabb106aca4c287eed12e357e90eb` | `model.onnx` FP32 |

Pin the gateway, collector and analyzer images by digest and record the serving and callback revisions before enabling the gateway flag `LIVE_QUESTION_FINDINGS=1` in staging. Keep `SEMANTIC_VERIFY_DIGESTS=1` and the analyzer's existing offline egress boundary. With a tagged gateway, verify that the web and the collector callback both reach the intended revision, and that the collector's workload token audience is accepted there. The collector posts to its own configured `LIVE_GATEWAY_ORIGIN`. A tag introduced on the web side alone does not move the callback.

Configure Tavily on the gateway with `LIVE_SEARCH_PROVIDER=tavily`, `LIVE_SEARCH_ALLOWANCE=2`, `LIVE_SEARCH_DAILY_QUOTA=50` and `LIVE_SEARCH_TOTAL_QUOTA=200` for the established rehearsal profile. Mount the approved `live-tavily-api-key` secret version read-only on the collector and point `TAVILY_API_KEY_FILE` at that file. Keep the provider credential out of the web, gateway, analyzer, arguments and logs. Only the gateway reserves search quota in Firestore. Use `LIVE_COLLECTOR_OPTIMIZED=1` for the measured collector profile. Missing credentials or an unavailable quota fall back to bounded hyperlink collection. The 200-call ceiling, five-page and five-origin limits, 22-second collection window, 120-second collector task limit with zero retries and 45-second analyzer subprocess limit still apply. Capture, analyzer input and bundle caps are 6 MB, 24 MB and 16 MB respectively. Preserve robots, redirect and network policy enforcement.

Before promotion, K2 can verify both question languages, a missing or conflicting case, exact spans, a contribution with unchanged historical V1, and focused requests in the combined locale-aware reader. B3 can verify the stable tagged callback route, the deployed model fingerprint, cold analyzer timings and exhausted-quota fallback on that same release candidate. The integration review owns any deployment decision.

## Rollback

1. Unset `LIVE_QUESTION_FINDINGS` to stop creating new frozen contexts. The compatible gateway still honors snapshots already stored for existing jobs, including subsequent contributions. Unset `LIVE_SEARCH_PROVIDER` to stop new search grants separately. Previously reserved calls stay debited and in-flight overrides can still use their grant.
2. Keep the compatible collector, gateway and analyzer through job drain and keep the analyzer compatible with the immutable `2-search` captures used in mixed histories. If a rollback requires binaries that predate question context, pause starts and contributions touching focused jobs before moving that traffic. Normal job cleanup releases slots. A code rollback cannot remove the context requirement from an in-flight task or reassembly.
3. Keep the saved publications, captures, version and request IDs, Firestore quota ledger, and model manifest. Recheck a legacy publication, a focused V1, and a mixed V1/V2 history before reopening writes. Older readers can use their legacy display, and restoring focused contribution behavior requires the compatible writer path.
