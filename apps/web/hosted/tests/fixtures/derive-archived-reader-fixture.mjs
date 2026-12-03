// Derives a committed reader fixture from an archived analyzer bundle.
//
// The archived bundles hold full third-party page text, which stays out of Git (same rule as
// apps/api/evaluation/semantic_pipeline/frozen). This keeps every field the hosted reader parses
// and every quoted span the bundle cites, at its exact code point offsets, and replaces the rest
// of each artifact's text with "·" (whitespace kept). Span checks in parseLiveAnalysisBundle and
// the saved-passage highlight then behave exactly as with the archive.
//
//   node hosted/tests/fixtures/derive-archived-reader-fixture.mjs <archived bundle> <output> <label>

import { createHash } from "node:crypto";
import { readFile, writeFile } from "node:fs/promises";
import { basename } from "node:path";

const [source, output, label] = process.argv.slice(2);
if (!source || !output || !label) {
  console.error("usage: derive-archived-reader-fixture.mjs <archived bundle> <output> <label>");
  process.exit(2);
}

const raw = await readFile(source);
const bundle = JSON.parse(raw.toString("utf8"));
const artifacts = bundle.run_result?.artifacts;
if (!Array.isArray(artifacts)) throw new Error(`${source}: run_result.artifacts is missing`);

// Not read by the web reader, and large. Outgoing link lists also hold third-party URLs, and one
// CPI news slug ("...says-no-risk-washington-...") trips the credential pattern in
// scripts/check-repo-safety.sh.
const DROPPED = [
  "run_result.passage_structure",
  "run_result.discovery_trace",
  "run_result.acquisitions[].outgoing_links",
];
delete bundle.run_result.passage_structure;
delete bundle.run_result.discovery_trace;
for (const acquisition of bundle.run_result.acquisitions ?? []) delete acquisition.outgoing_links;

const keep = new Map(artifacts.map((artifact) => [artifact.version_id, []]));

function remember(versionId, start, end, quote) {
  const ranges = keep.get(versionId);
  if (!ranges || !Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start >= end) return;
  ranges.push({ start, end, quote: typeof quote === "string" ? quote : null });
}

// Every {artifact_version_id, start, end, quote} span anywhere in the bundle.
function collectSpans(node) {
  if (Array.isArray(node)) {
    node.forEach(collectSpans);
    return;
  }
  if (!node || typeof node !== "object") return;
  if (typeof node.artifact_version_id === "string" && typeof node.start === "number") {
    remember(node.artifact_version_id, node.start, node.end, node.quote);
  }
  for (const value of Object.values(node)) collectSpans(value);
}
collectSpans(bundle.claim_comparisons);
collectSpans(bundle.review_spans);
collectSpans(bundle.machine_version);

// Evidence request references keep the span and the quote side by side.
for (const request of bundle.evidence_requests?.requests ?? []) {
  for (const ref of request.references ?? []) {
    if (ref.span) remember(ref.artifact_version_id, ref.span.start, ref.span.end, ref.quote);
  }
}

let keptCodePoints = 0;
let totalCodePoints = 0;
for (const artifact of artifacts) {
  if (typeof artifact.text !== "string") continue;
  const original = Array.from(artifact.text);
  const masked = original.map((ch) => (/\s/u.test(ch) ? ch : "·"));
  for (const { start, end, quote } of keep.get(artifact.version_id) ?? []) {
    const slice = original.slice(start, end).join("");
    if (quote !== null && slice !== quote) {
      throw new Error(`${artifact.version_id} ${start}-${end}: stored quote does not match the archived text`);
    }
    for (let i = start; i < end && i < original.length; i += 1) masked[i] = original[i];
  }
  totalCodePoints += original.length;
  keptCodePoints += masked.filter((ch, i) => ch === original[i] && !/\s/u.test(ch)).length;
  artifact.text = masked.join("");
}

const derived = {
  derived_from: {
    label,
    file: basename(source),
    sha256: createHash("sha256").update(raw).digest("hex"),
    dropped_fields: DROPPED,
    text: "Artifact text outside cited spans replaced by U+00B7, whitespace and offsets kept.",
    kept_code_points: keptCodePoints,
    total_code_points: totalCodePoints,
  },
  bundle,
};
await writeFile(output, JSON.stringify(derived) + "\n");
console.log(`${output}: kept ${keptCodePoints} of ${totalCodePoints} code points`);
