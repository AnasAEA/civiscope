import assert from "node:assert/strict";
import test from "node:test";

import {
  countOpenRequests,
  describeContributionOutcome,
  describeEvidenceOpportunity,
  describeInvestigationProgress,
  describeMyInvestigationsBadge,
  formatUrlDisplay,
  VISIBILITY_OPTIONS,
} from "../app/dashboard/portal-helpers.ts";

test("describeContributionOutcome maps published, failed, pending and unknown states clearly", () => {
  const pub = describeContributionOutcome("published", 2);
  assert.equal(pub.label, "Published in V2");
  assert.equal(pub.tone, "ok");
  assert.match(pub.explanation, /V2/);
  assert.equal(pub.actionLabel, "Inspect V2");

  const failed = describeContributionOutcome("failed", null);
  assert.equal(failed.label, "Could not be archived");
  assert.equal(failed.tone, "danger");
  assert.match(failed.explanation, /reachable public page/);

  const running = describeContributionOutcome("running", null);
  assert.equal(running.label, "In progress");
  assert.equal(running.tone, "info");

  const custom = describeContributionOutcome("queued_manual", null);
  assert.equal(custom.label, "queued_manual");
  assert.equal(custom.tone, "neutral");
});

test("describeInvestigationProgress distinguishes private, public_open and public_read", () => {
  const base = {
    id: "11111111111111111111111111111111",
    title: "Alpine Rail Budget",
    question: "Was funding allocated?",
    seedUrl: "https://transport.example.gov/budget",
    publisher: "transport.example.gov",
    status: "complete",
    latestVersion: 2,
    openRequestCount: 2,
    claimRequestCount: 1,
    storedArticles: 3,
    updatedAt: 1796210000,
    publishedAt: 1796210000,
  };

  assert.match(
    describeInvestigationProgress({ ...base, visibility: "private" }),
    /Private draft.*Only visible to you/i,
  );
  assert.match(
    describeInvestigationProgress({ ...base, visibility: "public_open" }),
    /Open for any signed-in citizen/i,
  );
  assert.match(
    describeInvestigationProgress({ ...base, visibility: "public_read", openRequestCount: 0 }),
    /read-only/i,
  );
});

test("describeEvidenceOpportunity explains what is missing, why it matters and how to help", () => {
  const brief = describeEvidenceOpportunity({
    id: "11111111111111111111111111111111",
    visibility: "public_open",
    title: "Alpine Rail Budget",
    question: "Was funding allocated?",
    seedUrl: "https://transport.example.gov/budget",
    publisher: "transport.example.gov",
    status: "complete",
    latestVersion: 2,
    openRequestCount: 2,
    claimRequestCount: 1,
    storedArticles: 3,
    updatedAt: 1796210000,
    publishedAt: 1796210000,
  });

  assert.match(brief.missing, /2 open evidence requests/);
  assert.match(brief.missing, /1 tied directly to specific claims/);
  assert.match(brief.whyItMatters, /transport\.example\.gov/);
  assert.match(brief.howToHelp, /dated copy/);
});

test("formatUrlDisplay compacts long paths without breaking invalid URLs", () => {
  assert.equal(
    formatUrlDisplay("https://transport.example.gov/budget-2026/annex-b.pdf"),
    "transport.example.gov/budget-2026/annex-b.pdf",
  );
  const longUrl =
    "https://transport.example.gov/very/long/nested/directory/structure/2026/regional-annex-final-signed.pdf";
  const formatted = formatUrlDisplay(longUrl);
  assert.ok(formatted.startsWith("transport.example.gov/"));
  assert.ok(formatted.includes("..."));
  assert.equal(formatUrlDisplay("not-a-url"), "not-a-url");
  assert.equal(VISIBILITY_OPTIONS.length, 3);
});

test("My investigations badge never counts finished jobs as active", () => {
  const finished = ["complete", "partial", "failed", "cancelled"].map((status) => ({ status }));
  assert.deepEqual(describeMyInvestigationsBadge(finished), { label: "None in progress", inProgress: 0 });
  assert.deepEqual(describeMyInvestigationsBadge([...finished, { status: "running" }, { status: "cancelling" }]), {
    label: "2 in progress",
    inProgress: 2,
  });
  assert.deepEqual(describeMyInvestigationsBadge([]), { label: "None yet", inProgress: 0 });
});

test("countOpenRequests sums requests, not investigations", () => {
  assert.equal(countOpenRequests([{ openRequestCount: 2 }, { openRequestCount: 1 }]), 3);
  assert.equal(countOpenRequests([]), 0);
});
