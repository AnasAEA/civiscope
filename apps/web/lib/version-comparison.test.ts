import assert from "node:assert/strict";
import { test } from "node:test";

import { compareVersions, reviewerOptions } from "./version-comparison.ts";
import type { VersionRecord } from "./version-record";

function version(id: string, previousId: string | null, revision: number, scores: number[]): VersionRecord {
  return {
    id, previousId, revision, sequence: revision,
    relationshipIds: scores.map((_, i) => `relationship-${i}`),
    dossier: {
      version: {
        artifacts: [],
        chronology: [
          { version_id: "source", title: "A report on what happened" },
          { version_id: "target-a", title: "A statement about the experimental water infrastructure" },
          { version_id: "target-b", title: "A statement about the experimental water equipment" },
        ],
        relationships: scores.map((score, index) => ({
          basis: "machine_inferred", score, source_version_id: "source",
          target_version_id: index ? "target-b" : "target-a",
          relationship_type: "topical_similarity", supporting_spans: [],
        })),
        suppressed_by_correction: [],
      },
    },
    changes: {
      added_artifact_versions: [], removed_artifact_versions: [],
      added_relationships: [], removed_relationships: [],
      changed_relationships: [], other_changes: [],
    },
  } as unknown as VersionRecord;
}

const noHref = () => undefined;

test("score-only updates are grouped after substantive changes", () => {
  const previous = version("one", null, 1, [.1, .2]);
  const current = version("two", "one", 2, [.3, .4]);
  current.changes!.added_artifact_versions.push("new");
  current.changes!.changed_relationships.push(...current.relationshipIds);
  const diff = compareVersions(current, previous, [], noHref);
  assert.deepEqual(diff?.items.map(({ kind }) => kind), ["added"]);
  assert.equal(diff?.recalculated.length, 2);
});

test("inline rationale belongs to the named correction and its applied revision", () => {
  const previous = version("two", null, 2, [.1]);
  const current = version("three", "two", 3, []);
  current.changes!.removed_relationships.push("relationship-0");
  current.dossier.version.suppressed_by_correction = ["relationship-0"];
  const diff = compareVersions(current, previous, [
    { action: "reject", relationshipId: "relationship-0", reason: "The shared terms have different meanings.", revision: 3 },
    { action: "supersede", relationshipId: "relationship-0", reason: "A later rationale", revision: 4 },
  ], noHref);
  assert.equal(diff?.items[0].kind, "suppressed");
  assert.equal(diff?.items[0].detail, "The shared terms have different meanings.");
  assert.equal(compareVersions(current, version("other", null, 2, []), [], noHref), null);
});

test("reviewer options distinguish similar titles within the first 40 characters", () => {
  const options = reviewerOptions(version("one", null, 1, [.1, .3]));
  assert.equal(options.length, 2);
  assert.notEqual(options[0].label.slice(0, 40), options[1].label.slice(0, 40));
  assert.match(options[0].label, /experimental water infrastructure/);
});
