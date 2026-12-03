# Known limitations and measured boundaries

Civiscope is designed to abstain and show its gaps rather than guess. Every limitation below pairs
its current measured number (from [#153's semantic evaluation](evaluation/semantic-claim-comparison.md)
and the [Fire Drill red-team harness](../apps/api/evaluation/fire_drill/README.md)) with how the
product handles the boundary today and what is planned next.

## Summary of current boundaries

| Area | Measured figure | Behavior today | Next step |
|---|---|---|---|
| Held-out semantic recall | `1 / 23` decisive gold passages on frozen set 2 (`100%` precision on decisions made, `0` false supports) | Unresolved claims remain open evidence requests instead of weak labels | Per-artifact pool quotas and broader claim-candidate recall |
| Pool crowding (`MAX_POOL = 480`) | `14 / 22` gold passages cut on the US crime investigation by a single `548`-window report | Citizen contributions are placed first; dropped window and artifact counts are recorded in `comparison_profile.pool` | Per-artifact window cap before global pool truncation |
| Contradiction detection | `0` NLI contradictions emitted (`90%` calibration target not met); rules caught `56 / 82` altered claims from templates and Ministral 3 8B (`0` false supports) | Only deterministic rules emit `contradicts`; the NLI model is restricted to gated entailment and abstains elsewhere | Dedicated contradiction calibration and cross-window conflict abstention |
| AI-path gates (defence in depth) | With the verifier wrongly confident, #153's gates alone stop `54 / 82` altered claims (`55%–75%` Wilson 95%) | The verifier must reach `0.98` entailment before the gates run, and contradictions come from rules only | Units and numbers below `10` in `quantity_check`; a negation and quantifier gate |
| Speaker & copy independence | `128 / 128` same-speaker reports blocked (`97%–100%` Wilson 95%); `27 / 42` copies blocked | `reported_claim` and `same_story` / same-site near-copy gates block repeats; single-sentence cross-site rewrites remain indistinguishable from text alone | Provenance-graph timestamp ordering and time-unit figure gate fix |
| Language coverage | English evaluated (`155 / 174` EQUATE, `89%`); day-first dates (`26 September 2022`) not supported by the rules; French verification `not measured` | Multilingual E5 retrieves passages, but claim extraction, speaker rules and NLI verification assume English | French extraction, speaker grammar and bilingual Fire Drill seeds |
| Semantic latency on CPU | `19.0–26.0 s` median (`37.2 s` max, `1,868 MiB` peak RSS on `4 vCPU`) vs `2.9–3.1 s` deterministic | Hard `33 s` semantic deadline (`14 s` minimum to load models) with automatic deterministic fallback | Warm worker model residency and quantized verifier benchmarking |
| Multimodal & social access | Images, audio/video and closed social feeds `not measured` | Ingests public HTML and PDF text only; refuses access-gated pages explicitly | Citizen-contributed primary URLs, OCR/transcript intake and C2PA display |

---

## 1. Source coverage, pool crowding and syndication

- **Bounded acquisition.** The collector follows explicit links within fixed hop and domain budgets,
  honors `robots.txt`, and records HTTP errors or anti-bot challenges as explicit extraction outcomes
  instead of bypassing them. If no primary source is linked from the seed page, the machine run
  cannot invent one; it opens a citizen evidence request.
- **Window pool crowding.** The semantic stage caps candidate windows at `MAX_POOL = 480`. On the
  frozen US crime investigation, one long report (`548` windows) consumed most of the pool and
  crowded out the AP report and FBI release (`14` of `22` designated gold passages never entered
  reranking). Citizen contributions are now ordered ahead of linked pages and every cut is logged in
  `comparison_profile.pool`, but a per-artifact window quota is still needed.
- **Cross-site paraphrased syndication.** `independence.py` flags `same_story` when an artifact
  repeats at least three sentences (`>= 6` words) and `20%` of the reported page, and flags near
  copies on the same registrable domain. When a seed consists of a single sentence and another
  domain rewrites its wording (`12` of the syndicated-copy probes in Fire Drill), text alone cannot
  tell an independent restatement apart from wire syndication without publication-graph metadata.

## 2. Contradictions and numerical gates

- **Contradictions come from bounded rules only.** During calibration for `#153`, DeBERTa-v3 NLI
  contradiction scores did not reach the `90%` precision threshold (for example, Migration
  Observatory windows scored `0.77` and `0.88` contradiction on `"up 143% in a decade"` and were
  discarded). Rather than surface noisy model contradictions, only `compare_claim()` rules emit
  `contradicts`.
- **Distortions that miss a rule become citizen missions.** On Fire Drill's frozen WMO and NASA DART
  seeds, `compare_claim()` produced **zero false supports** on altered figures, units, dates and
  quantifiers. Where a rule matches (such as seconds-to-minutes mismatch or quantifier negation), it
  returns `contradicts` with the exact stored sentence (`56 / 82`); where the passage cannot settle
  the new claim (`"exceeded 2.5°C"` against `"exceeded 1.5°C"`, or another year), it abstains
  (`26 / 82`) and Fire Drill turns the gap into a targeted citizen source mission. Attacks that
  keep the claim true (a lower threshold, `"exceeded 1.5°F"`, the same duration in other units) are
  rejected before scoring, so they are never counted as findings.
- **Figure gate gap in the AI path (`#153` finding, 21 findings, one root cause).**
  `semantic/text.py` reads `"0.5 hours"` as a bare number and `quantity_check` skips numbers below
  `10` and compares numbers without units (`"32 minutes"` against `"32 seconds"`). With a verifier
  double forced to a confident support (`0.999`), this lets an off-topic banner sentence support a
  claim stated in hours (`3` copies) and lets `18` altered figures or units through the gates. The
  verifier itself must still reach `0.98` entailment, so this measures defence in depth, not a
  false support of the product.
- **No negation or quantifier gate in the AI path (`10` findings).** `"No WMO dataset exceeded
  1.5°C"` passes the gates when the verifier is wrongly confident; only the rules and the
  verifier's own judgement stand in the way.
- **The rules' negation and quantifier checks depend on wording.** The model agent found that
  `"DART never hit Dimorphos on 2022-09-26"` and `"None of the global WMO datasets exceeded 1.5°C
  in 2024"` make the rules abstain, while `"did not"` and `"No WMO dataset"` are caught (`9 / 13`
  quantifier attacks caught). Abstaining is safe, but the claim stays open.
- **Restatements the rules cannot support yet.** Metamorphic tests found `"half an hour"`, a
  day-first date (`"26 September 2022"`, the French order) and `"went above"` for `"exceeded"`. The
  rules abstain on them, which is safe but leaves the claim open.
- All of these are pinned as strict `xfail` tests or frozen regression rows
  ([`test_fire_drill_properties.py`](../apps/api/tests/test_fire_drill_properties.py),
  [`test_fire_drill_regression.py`](../apps/api/tests/test_fire_drill_regression.py)), so a fix
  turns the suite red until the pin is removed.

## 3. English-only extraction and verification

- **What is multilingual vs English-only.** Dense retrieval uses `multilingual-e5-small` (INT8
  ONNX), which embeds non-English text. However, checkable-sentence selection, reporting-verb and
  surname/organization attribution (`independence.py`), deterministic quantity/date rules, and the
  calibrated DeBERTa-v3 NLI verifier are English-only. Non-English accuracy is **not measured**.
- **Planned path.** Add language detection on stored artifacts so non-English runs disclose rule
  scope explicitly, extend speaker/date patterns to French, and benchmark a multilingual NLI
  cross-encoder against a frozen French Fire Drill seed set before turning semantic verification on
  for French cases.

## 4. Latency and compute budgets

- **Fresh-process CPU timings.** Measured inside the isolated AMD64 semantic image (`4 vCPU`,
  `8 GiB RAM`, `--network none`):
  - Deterministic profile: **`2.9–3.1 s`** per request.
  - Semantic profile (`SEMANTIC_VERIFY_DIGESTS=1`): **`19.0–22.9 s`** median on V1 (`27.1 s` max)
    and **`22.9–26.0 s`** median on V2 (`37.2 s` max), peaking at **`1,868 MiB`** RSS.
  - Hashing ~`1 GB` of ONNX weights at startup (`SEMANTIC_VERIFY_DIGESTS=1`) accounts for **`~3.0 s`**
    of each x86-64 semantic request (`7.65 s` vs `4.56 s` model load).
- **Bounded degradation.** An absolute `33 s` deadline (`SEMANTIC_DEADLINE_SECONDS`) guards the
  `45 s` hosted request ceiling: if fewer than `14 s` remain before model load, or if retrieval or
  reranking passes `33 s`, the analyzer falls back to deterministic rules in `~3 s` and records the
  reason in `comparison_profile.fallback`.

## 5. Multimodal content and closed-platform access

- **Images, audio and video (`not measured`).** Civiscope currently verifies HTML and PDF text.
  C2PA Content Credentials can confirm camera or tool signing when intact, but major social
  platforms strip credentials on upload, and provenance metadata proves origin rather than whether a
  post's factual claim is accurate. Reverse-image first-appearance search requires a web-scale
  index outside a self-hosted stack.
- **Social-media data access.** EU Digital Services Act Article 40 vetted-researcher access
  requires institutional accreditation and formal review per platform, while open firehoses (such as
  Bluesky) represent a small fraction of viral misinformation traffic. Rather than scraping closed
  platforms, Civiscope relies on **citizen-submitted links and structured evidence missions**:
  anyone encountering a claim on a closed feed can submit the public article or statement behind it
  and attach primary public records to advance the case.
