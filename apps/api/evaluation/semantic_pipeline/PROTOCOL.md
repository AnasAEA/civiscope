# Semantic comparison protocol (registered 2026-12-02, before any held-out run)

## Splits

Development, where thresholds and pipeline rules may be changed:

- A2's six public captures and their frozen labels (`../semantic_article/public-gold.json`,
  `../semantic_article/govuk-gold.json`). A2 already reported results on them, so they are not
  a clean test anymore.
- Calibration pairs: Climate-FEVER claims whose SHA-256 of the claim ID is even, and the 90
  SciFact train pairs frozen by A2.

Held-out, run once with the final configuration:

- Four public investigations collected on 2026-12-02 with the real collector
  (`frozen/public-investigations.json`, frozen at the time in `frozen/FROZEN_AT`, before any
  semantic run). Two include citizen contributions that go through V1 to V2 reassembly.
- Climate-FEVER claims with an odd hash, SciFact dev (90 pairs), and the three EQUATE splits
  (1,384 pairs) where the deterministic comparison abstained on every pair.

`ville_a` and the synthetic families are not used.

## Labels

Gold is per sentence of the reported page, written as exact quotes and resolved to offsets by
`frozen/freeze_gold.py`, with SHA-256 of every capture. A sentence is `supports` or
`contradicts` only with a designated evidence passage, `insufficient` when the captured pages
do not establish it, and `ambiguous` when the evidence is partial or time-dependent. Ambiguous
sentences are left out of accuracy and listed when the method decides on them.

## Scoring

- Extraction: decisive gold sentences that the method turned into a claim (span overlap of at
  least half of the shorter span).
- Retrieval: rank of the first window overlapping a designated evidence passage, after BM25,
  dense, fused and reranked stages.
- Verification: a correct decision has the gold relationship and cites a designated passage.
  False supports and false contradictions are counted over all labeled claims.
- Selective accuracy and coverage over decisions on labeled claims, with a threshold sweep from
  the recorded verifier readings.
- Acquisition failures are reported from the capture (robots, HTTP errors, empty pages) and
  kept separate from retrieval and verification.

The baseline is the deterministic comparison at `7e8837c` (`civiscope-bounded-claim-comparison`
version 2) on the same publications.

## Choosing the verifier and thresholds (added before the calibration results)

- Thresholds: for each verifier, the lowest value on the grid in `verifier_bench.py` that reaches
  90% precision for that label on the calibration pairs, with at least 10 decisions. The margin
  (0.30) and the contradiction overlap gate (0.35) are fixed in advance and not tuned.
- Verifier: among the verifiers whose fp32 latency allows 40 pairs in the 20 s budget on the
  4 vCPU VM (at most 500 ms per pair), the one with the highest calibration coverage at its own
  thresholds. A tie goes to the smaller model.
- A2's development captures can then be used to fix pipeline bugs. Any change made after that
  is listed in the write-up. The held-out run happens once, after the configuration is committed.
