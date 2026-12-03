import assert from "node:assert/strict";
import { test } from "node:test";

import {
  formatEpochSeconds,
  parseMyContributionsResponse,
  parseMyInvestigationsResponse,
  parsePublicInvestigationsResponse,
  visibilityMeta,
} from "./live-participation.ts";

const JOB_A = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
const JOB_B = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";

test("parsePublicInvestigationsResponse filters private records and parses open counts", () => {
  const parsed = parsePublicInvestigationsResponse({
    investigations: [
      {
        id: JOB_A,
        visibility: "public_open",
        title: "WMO 2024 temperature report",
        question: "Did all six datasets exceed 1.5°C?",
        seed_url: "https://public.wmo.int/report",
        publisher: "public.wmo.int",
        status: "complete",
        latest_version: 2,
        open_request_count: 3,
        claim_request_count: 2,
        stored_articles: 5,
        updated_at: 1735689600,
        published_at: 1735689000,
      },
      {
        id: JOB_B,
        visibility: "private",
        title: "Should be filtered out",
        seed_url: "https://example.org/private",
      },
    ],
  });
  assert.equal(parsed.length, 1);
  assert.equal(parsed[0]?.id, JOB_A);
  assert.equal(parsed[0]?.visibility, "public_open");
  assert.equal(parsed[0]?.openRequestCount, 3);
  assert.equal(parsed[0]?.latestVersion, 2);
  assert.equal(formatEpochSeconds(parsed[0]?.updatedAt), "2025-01-01 00:00 UTC");
});

test("parseMyInvestigationsResponse and parseMyContributionsResponse parse personal portal payloads", () => {
  const mine = parseMyInvestigationsResponse({
    investigations: [
      {
        id: JOB_A,
        visibility: "private",
        title: "Private draft",
        seed_url: "https://public.wmo.int/report",
        publisher: "public.wmo.int",
        status: "complete",
        latest_version: 1,
        open_request_count: 1,
        claim_request_count: 1,
        stored_articles: 2,
        role: "owner",
        can_contribute: true,
      },
    ],
  });
  assert.equal(mine.length, 1);
  assert.equal(mine[0]?.role, "owner");
  assert.equal(mine[0]?.canContribute, true);
  assert.equal(visibilityMeta("private").label, "Private");
  assert.equal(visibilityMeta("public_open").label, "Public — open to contributions");

  const contribs = parseMyContributionsResponse({
    contributions: [
      {
        job_id: JOB_A,
        evidence_request_id: "erq_1234",
        submitted_url: "https://climate.copernicus.eu/2024",
        outcome: "incorporated",
        version: 2,
        submitted_at: 1735689600,
        updated_at: 1735689700,
        accessible: true,
      },
    ],
  });
  assert.equal(contribs.length, 1);
  assert.equal(contribs[0]?.outcome, "incorporated");
  assert.equal(contribs[0]?.version, 2);
  assert.equal(contribs[0]?.accessible, true);
});
