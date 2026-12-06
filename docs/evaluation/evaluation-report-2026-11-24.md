# Evaluation report (#7)

Recorded November 24, 2026 (re-run November 28, 2026 against `9ec0dc2`) by Ilias El Marzouki (`@iliaselmarzouki2006-gif`) on Linux `x86_64` (Python `3.13.18`, Compose PostgreSQL `17.11-alpine`).

This report consolidates the measured checks across the four evaluation claims in [evaluation/README.md](README.md), using only recorded runs and explicitly stating remaining gaps. Raw JSON for the system evaluation run is in [`results/eval-2026-11-24/system-eval.json`](results/eval-2026-11-24/system-eval.json).

## 1. Mechanism: system invariants and exploratory queue timings

Measured from `apps/api/` via `uv run --locked python evaluation/system_eval.py --replays 25 --flood 25` against an isolated local Compose PostgreSQL 17 schema (`system-eval.json`).

### Deterministic system invariants (reproducible across platforms)

| Check | Measured result | Source |
| --- | --- | --- |
| Idempotent replay deduplication (25 identical-key `POST /reports`) | `1` distinct receipt returned | `system-eval.json` |
| Distinct flood reports (25 `boue_bleue_toxique` reports) | All `25` succeeded with `[6]` artifacts (report volume never merges or strengthens findings) | `system-eval.json` |
| Quiet-case progress after flood (`town-a` submitted immediately after 50 reports) | `succeeded`, `4` artifacts | `system-eval.json` |
| Access boundaries (`GET /investigations/{id}`, `GET /receipts/{id}`) | Unauthenticated `401`, receipt token on investigation `403`, unknown receipt `404` | `system-eval.json` |
| Worker crash/restart, offline cold start, backup/restore | `10.0 s` offline cold start; worker restart recovered queued job in `0.87 s`; backup/restore verified | [reliability-audit-2026-11-21.md](reliability-audit-2026-11-21.md) |
| Flood, invitation limits, self-review / capture scenarios | Mitigations verified in `tests/abuse/` (`583 passed` on `0346eb4`) | [abuse-resistance-2026-11-22.md](abuse-resistance-2026-11-22.md) |

### Exploratory local latency measurements (`r=1`, not hosted SLA)

> **Scope note:** The timings below come from a **single run (`r=1`)** over an in-process ASGI `TestClient` with sequential `worker.run_once` draining against local Compose PostgreSQL. Initial receipt creation (`27` requests: first shared-key submission, `25` distinct flood writes, and `1` quiet `town-a` write) and duplicate-key idempotent replays (`24` requests) are reported separately. They reflect local loopback behavior on this machine (`Linux x86_64`), **not** concurrent multi-client load or hosted Google Cloud deployment latency.

| Timing series (local `r=1`, ASGI `TestClient` + sequential worker) | Measured result | Source |
| --- | --- | --- |
| Initial `POST /reports` submissions (`27` receipt-creating writes; quiet `town-a` `26.811 ms`) | `p50 = 27.433 ms`, `p95 = 28.885 ms`, `max = 66.864 ms` | `system-eval.json` |
| Idempotent `POST /reports` replays (`24` duplicate-key requests) | `p50 = 22.104 ms`, `p95 = 23.494 ms`, `max = 23.738 ms` | `system-eval.json` |
| Sequential worker step latency (`54` jobs drained) | `p50 = 84.162 ms`, `p95 = 99.404 ms`, `max = 974.046 ms` *(cold analysis process startup)* | `system-eval.json` |

## 2. Component: evidence quality, dates, corrections, and retrieval

### Evidence quality, chronology, and persistent corrections (`boue_bleue_toxique`)

Measured end-to-end via `run_evidence_quality_and_correction_probe` (`system-eval.json`):
- **Citation span resolution:** `21 / 21` `supporting_spans` in V1 (`6` artifacts, `13` relationships) resolved identically (`artifact.text[start:end] == span.quote`) through the versioned artifact API.
- **Date semantics:** `chronology[]` preserved separate declared years `["2024", "2026"]` (`doc_05_date` vs `doc_01_original`) distinct from `collected_at`.
- **Negative controls & citizen update (V1 -> V2):** Submitting `english_paraphrase.html` via a request-bound invitation (`insufficient_independent_corroboration`) produced V2 with `7` artifacts, moving `candidate.state` to `"received"` while keeping `gap.state == "open"`.
- **Persistent correction & unchanged rerun (V2 -> V3 -> rerun):** Rejecting a `machine_inferred` BM25 relationship persisted in V3 (`suppressed_by_correction`), and re-submitting `english_paraphrase.html` preserved the exact `machine_version_id` without restoring the rejected connection.

### Acquisition & retrieval components (`#39`, `#99`, `#3`)

- **Corpus quality (`#3`, `#37`):** `make corpus` passes with `0` errors across all 11 manifests (`9` `train`, `1` `development` with 1 expected `no feed.xml` warning, `1` `held-out`). Second-pass semantic review recorded in [corpus-second-pass-review.md](corpus-second-pass-review.md) (PR `#79`).
- **Acquisition recall (`#39`):** Independent review of PR `#44` recorded in [discovery-recall-review-ilias.md](discovery-recall-review-ilias.md) (PR `#79`). On the 7 labelled training families at `B8`, baseline `B0` acquires `0/7` English paraphrases vs `5/7` for `E2` in the pooled feed (`P`), dropping to `2/7` under title-only sensitivity `S1` due to lexical gate budget flooding.
- **Structural passage filtering & E5 validation (`#99`):** Merged on `main` via opt-in `conservative_dom` DOM metadata sidecars (`RETRIEVAL_PASSAGE_FILTER=none` default). In [conservative-structural-retrieval-2026-11-26.md](conservative-structural-retrieval-2026-11-26.md) across `train_9` (`device="cpu"`), `e5_conservative_dom` reaches in-family `nDCG@5 = 0.6984` vs `0.2616` for `bm25_none` (`9/9` `XL@5` vs `0/9`), and `0.5373` vs `0.2133` `e5_none` on the 72-doc pooled corpus.

## 3. Workflow: UI walkthroughs

Internal end-to-end Playwright walkthroughs over PostgreSQL 17, FastAPI, worker, and Next.js are recorded with screenshots in:
- [`results/citizen-update-ui/`](results/citizen-update-ui/README.md) (V1 -> citizen contribution -> V2 diff -> reviewer rejection -> V3)
- [`results/evidence-request-ui/`](results/evidence-request-ui/README.md) (V1 requests -> contextual contribution -> V2 candidate -> failed paywall V4 -> truncated comparison & unavailable V3)

These are internal teammate walkthroughs, not external user studies.

## 4. Explicit gaps and unvalidated claims

1. **Hosted `linux/amd64` vCPU sizing for `e5_conservative_dom`:** PR `#99` CPU timings were measured on Apple Silicon; Linux `x86_64` and `2 vCPU` container validation are tracked in a dedicated follow-up (`#102`).
2. **Stance verification (`RETRIEVAL_MODE=verified` / XNLI & rerankers):** Contextual XNLI and larger reranker experiments (`#47`) remain research-only and disabled in hosted production.
3. **Held-out `ville_a` run (`#39` / `#99`):** `ville_a` remains isolated and untouched until final team review; production defaults (`bm25` + `none`) remain unchanged.
4. **Long-term citizen network durability:** Multi-month contributor retention, institutional adoption, and resistance to coordinated Sybil brigades cannot be validated by finite synthetic suites or hackathon rehearsals.
