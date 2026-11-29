import assert from "node:assert/strict";
import test from "node:test";

import { classifyAnalysisStatus } from "../lib/analysis-transparency.ts";

test("distinguishes timeout, skipped, and failed analysis from successful empty analysis", () => {
  const timeout = classifyAnalysisStatus(
    [
      "Retrieval did not finish within its time limit and was stopped. Related material may exist that is not suggested here.",
    ],
    0,
  );
  assert.equal(timeout.kind, "timeout");
  assert.equal(timeout.degraded, true);
  assert.equal(timeout.badge, "Analysis timed out");

  const skipped = classifyAnalysisStatus(
    ["Collection used most of the run's time, so retrieval was not started for this version."],
    0,
  );
  assert.equal(skipped.kind, "skipped");
  assert.equal(skipped.degraded, true);
  assert.equal(skipped.badge, "Analysis skipped");

  const failed = classifyAnalysisStatus(
    ["The retrieval process stopped unexpectedly or returned an invalid result, so it was discarded."],
    0,
  );
  assert.equal(failed.kind, "failed");
  assert.equal(failed.degraded, true);
  assert.equal(failed.badge, "Analysis failed");

  const emptyOk = classifyAnalysisStatus(
    ["Suggested relationships indicate material worth reading together, not proven fact."],
    0,
  );
  assert.equal(emptyOk.kind, "empty_ok");
  assert.equal(emptyOk.degraded, false);
  assert.equal(emptyOk.badge, "Analysis complete");
  assert.match(emptyOk.detail, /completed normally/i);

  const okWithSuggestions = classifyAnalysisStatus(
    ["Suggested relationships indicate material worth reading together, not proven fact."],
    2,
  );
  assert.equal(okWithSuggestions.kind, "ok");
  assert.equal(okWithSuggestions.degraded, false);
});
