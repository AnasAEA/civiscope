import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const [web, report] = process.argv.slice(2);
assert(web && report, "provide the redesigned apps/web directory and an analysis bundle");
const load = (name) => import(pathToFileURL(resolve(web, "lib", name)).href);
const { parseArtifact, parseInvestigation } = await load("receipt-parse.ts");
const { parseEvidenceRequests } = await load("evidence-requests.ts");
const bundle = JSON.parse(await readFile(report, "utf8"));
const parsed = parseInvestigation(bundle.machine_version);
assert.equal(parsed.kind, "ok");
assert(Object.values(parsed.dropped).every((count) => count === 0));
const artifacts = new Map(
  bundle.run_result.artifacts.map((raw) => {
    const artifact = parseArtifact(raw);
    assert(artifact);
    return [artifact.version_id, Array.from(artifact.text)];
  })
);
const spans = parsed.version.relationships.flatMap((relationship) => relationship.supporting_spans);
spans.push(...bundle.review_spans.map((review) => review.span));
for (const span of spans) {
  const text = artifacts.get(span.artifact_version_id);
  assert(text);
  assert.equal(text.slice(span.start, span.end).join(""), span.quote);
}
const requests = parseEvidenceRequests(bundle.evidence_requests, {
  version: parsed.version,
  recordId: bundle.version_record_id,
});
assert.equal(requests?.kind, "available");
console.log(`${artifacts.size} artifacts, ${spans.length} exact spans, ${requests.requests.length} evidence requests`);
