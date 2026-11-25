import assert from "node:assert/strict";
import { test } from "node:test";
import { workspacePath } from "../lib/workspace-path.ts";

const id = "8cfe424a-f9e2-49ba-a8d9-73237524aebb";

test("proxies the explicit private routes with their supported filters", () => {
  assert.equal(workspacePath("GET", ["me"], new URLSearchParams()), "/me");
  assert.equal(workspacePath("GET", ["me", "receipts"], new URLSearchParams({ before: id })),
    `/me/receipts?before=${id}`);
  assert.equal(workspacePath("GET", ["investigations", id, "versions"], new URLSearchParams({ after_sequence: "2" })),
    `/investigations/${id}/versions?after_sequence=2`);
  assert.equal(workspacePath("POST", ["investigations", id, "contributions"], new URLSearchParams()),
    `/investigations/${id}/contributions`);
});

test("rejects other private routes, methods and caller-controlled path syntax", () => {
  const cases: [string, string[], string][] = [
    ["GET", ["openapi.json"], ""],
    ["GET", ["me", "receipts"], "limit=1&limit=2"],
    ["GET", ["me", "receipts"], "token=value"],
    ["POST", ["reports"], "url=override"],
    ["GET", ["reports"], ""],
    ["DELETE", ["me"], ""],
    ["GET", ["investigations", id, "versions", id, "artifacts", ".."], ""],
    ["GET", ["investigations", id, "versions", id, "artifacts", "other%2Fpath"], ""],
    ["GET", ["investigations", id, "versions", id, "artifacts", "other/path"], ""],
  ];
  for (const [method, path, filters] of cases) {
    assert.equal(workspacePath(method, path, new URLSearchParams(filters)), null);
  }
});

test("review rationale reads forward only the documented correction filter", () => {
  const route = ["investigations", id, "corrections"];
  assert.equal(workspacePath("GET", route, new URLSearchParams("state=all")),
    `/investigations/${id}/corrections?state=all`);
  assert.equal(workspacePath("POST", route, new URLSearchParams("state=all")), null);
  assert.equal(workspacePath("GET", route, new URLSearchParams("state=other")), null);
});

test("public references only address the authenticated read endpoint", () => {
  const ref = "prq_aaaaaaaaaaaaaaaaaaaaaaaaaa";
  assert.equal(workspacePath("GET", ["public-requests", ref], new URLSearchParams()), `/public-requests/${ref}`);
  assert.equal(workspacePath("POST", ["public-requests", ref], new URLSearchParams()), null);
  assert.equal(workspacePath("GET", ["public-requests", "erq_" + "0".repeat(32)], new URLSearchParams()), null);
});
