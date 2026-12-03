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

## Addendum: second held-out set (registered 2026-12-02, after review of #153)

The first held-out run was used once, then a gate was added after looking at it (`610d8d9`).
Changes made in answer to the review (source independence, model integrity, deadline, pool
order) are developed on A2's captures and on the calibration pairs only. Any rerun on the first
held-out set is reported as post-hoc.

Three more public investigations were collected with the real collector and labeled before any
semantic run on them (`frozen-2/public-investigations.json`, frozen at the time in
`frozen-2/FROZEN_AT`, capture digests in `frozen-2/captures.sha256`):

- US crime statistics: a Sinclair "Fact Check Team" article, with the FBI release, an AP report
  and the Council on Criminal Justice report reached by its links. Contribution: the same article
  syndicated on another station's site.
- UK greenhouse gas emissions: a Reuters story republished by Global Banking & Finance Review.
  Contributions: the DESNZ provisional statistics and the same Reuters story on ARY News.
- NHS waiting times: an LBC (PA) article on the August figures. Contributions: the BMA's monthly
  analysis (already updated to September) and the gov.uk announcement page. The NHS England
  press notice was blocked by robots.txt, so most sentences are insufficient or ambiguous.

The syndicated copies are there on purpose: a contribution can be the same story on another
site, and it must not count as support. They are never designated evidence. A sentence that
reports what someone said is labeled by its content.

This set is run once with the final configuration, scored like the first one. The registered
metric stays a correct decision = the gold relationship and a designated passage cited.

Run record: run once on 2026-12-02 at `d296b75` (method version `4-e1a4c9a51afe`, bundle
`b192bccea7b4...`), after the development run and the calibration rescoring at the same commit.
Results: `results/e2e-heldout2.json`. The later commit `78ad136` only changes the reason given
for some abstentions, never a status.
