import assert from "node:assert/strict";
import test from "node:test";

import { BACKEND_LIMITATIONS, classifyAnalysisStatus } from "../lib/analysis-transparency.ts";

test("classifies all seven analysis states using exact backend limitation strings", () => {
  // 1. timeout (alone and combined with generic RETRIEVAL_FAILED)
  for (const lims of [
    [BACKEND_LIMITATIONS.BASE, BACKEND_LIMITATIONS.TIMEOUT],
    [BACKEND_LIMITATIONS.BASE, BACKEND_LIMITATIONS.RETRIEVAL_FAILED, BACKEND_LIMITATIONS.TIMEOUT],
  ]) {
    const res = classifyAnalysisStatus(lims, 0);
    assert.equal(res.kind, "timeout");
    assert.equal(res.degraded, true);
    assert.equal(res.badge, "Analysis timed out");
  }

  // 2. skipped (alone and combined with generic RETRIEVAL_FAILED)
  for (const lims of [
    [BACKEND_LIMITATIONS.BASE, BACKEND_LIMITATIONS.SKIPPED],
    [BACKEND_LIMITATIONS.BASE, BACKEND_LIMITATIONS.RETRIEVAL_FAILED, BACKEND_LIMITATIONS.SKIPPED],
  ]) {
    const res = classifyAnalysisStatus(lims, 0);
    assert.equal(res.kind, "skipped");
    assert.equal(res.degraded, true);
    assert.equal(res.badge, "Analysis skipped");
  }

  // 3. failed: both generic RETRIEVAL_FAILED alone AND PROCESS_FAILED (alone or combined)
  for (const lims of [
    [BACKEND_LIMITATIONS.BASE, BACKEND_LIMITATIONS.RETRIEVAL_FAILED],
    [BACKEND_LIMITATIONS.BASE, BACKEND_LIMITATIONS.PROCESS_FAILED],
    [
      BACKEND_LIMITATIONS.BASE,
      BACKEND_LIMITATIONS.RETRIEVAL_FAILED,
      BACKEND_LIMITATIONS.PROCESS_FAILED,
    ],
  ]) {
    const res = classifyAnalysisStatus(lims, 0);
    assert.equal(res.kind, "failed");
    assert.equal(res.degraded, true);
    assert.equal(res.badge, "Analysis failed");
  }

  // 4. unanchored (exact ANCHOR_MISSING_LIMITATION from reassembly.py)
  const unanchored = classifyAnalysisStatus(
    [BACKEND_LIMITATIONS.BASE, BACKEND_LIMITATIONS.ANCHOR_MISSING],
    0,
  );
  assert.equal(unanchored.kind, "unanchored");
  assert.equal(unanchored.degraded, false);
  assert.equal(unanchored.badge, "Analysis not run");

  // 5. disabled (exact NO_RETRIEVAL_LIMITATION from investigation/retrieval.py)
  const disabled = classifyAnalysisStatus(
    [BACKEND_LIMITATIONS.BASE, BACKEND_LIMITATIONS.NO_RETRIEVAL],
    0,
  );
  assert.equal(disabled.kind, "disabled");
  assert.equal(disabled.degraded, false);
  assert.equal(disabled.badge, "Analysis off");

  // 6. empty_ok (normal BM25 limitations, 0 inferred, 0 suppressed)
  const emptyOk = classifyAnalysisStatus(
    [BACKEND_LIMITATIONS.BASE, BACKEND_LIMITATIONS.BM25, BACKEND_LIMITATIONS.BM25_SCORE],
    0,
    0,
  );
  assert.equal(emptyOk.kind, "empty_ok");
  assert.equal(emptyOk.degraded, false);
  assert.equal(emptyOk.badge, "Analysis complete");
  assert.match(emptyOk.detail, /completed normally/i);

  // 7. ok (normal completion with >= 1 inferred suggestion)
  const ok = classifyAnalysisStatus(
    [BACKEND_LIMITATIONS.BASE, BACKEND_LIMITATIONS.BM25, BACKEND_LIMITATIONS.BM25_SCORE],
    2,
    0,
  );
  assert.equal(ok.kind, "ok");
  assert.equal(ok.degraded, false);
});

test("unknown failure limitation never falls through to empty_ok", () => {
  const unknown = classifyAnalysisStatus(
    [
      BACKEND_LIMITATIONS.BASE,
      "Future retrieval backend aborted due to memory pressure.",
    ],
    0,
    0,
  );
  assert.equal(unknown.kind, "failed");
  assert.equal(unknown.degraded, true);
  assert.doesNotMatch(unknown.detail, /completed normally/i);
});

test("reviewer-suppressed suggestions are not reported as no suggestions found above threshold", () => {
  const suppressed = classifyAnalysisStatus(
    [BACKEND_LIMITATIONS.BASE, BACKEND_LIMITATIONS.BM25, BACKEND_LIMITATIONS.BM25_SCORE],
    0,
    2,
  );
  assert.equal(suppressed.kind, "suppressed");
  assert.equal(suppressed.degraded, false);
  assert.equal(suppressed.badge, "Suggestions suppressed");
  assert.match(suppressed.detail, /2 machine suggestions were suppressed/i);
  assert.doesNotMatch(suppressed.detail, /found no machine suggestions above threshold/i);
});
