import assert from "node:assert/strict";
import { test } from "node:test";
import { citizenEvidenceSource } from "../lib/citizen-evidence.ts";

const id = "av_stored";
const source = {
  version_id: id,
  source_url: "https://www.gov.uk/government/news/example",
  provenance: {
    requested_url: "https://www.gov.uk/government/news/old-address",
    connector: "public",
    source_policy: { policy_id: "govuk-news-hosted", version: "2026-11-24" },
  },
};

function visible(overrides: Record<string, unknown> = {}) {
  const result = citizenEvidenceSource({ ...source, ...overrides }, id);
  assert(result && result.kind !== "restricted");
  return result;
}

test("uses the final GOV.UK page and the canonical OGL notice for hosted news and speeches", () => {
  for (const address of [source.source_url, "https://www.gov.uk/government/speeches/example"]) {
    const result = visible({ source_url: address });
    assert.equal(result.href, address);
    assert.equal(result.govukAttribution, true);
    assert.deepEqual(result.licence, {
      name: "Open Government Licence v3.0",
      href: "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/",
    });
  }
});

test("the final URL and collector provenance must both be in scope", () => {
  for (const url of [
    "https://publisher.com/government/news/example",
    "https://www.gov.uk.publisher.com/government/news/example",
    "http://www.gov.uk/government/news/example",
    "https://www.gov.uk:8443/government/news/example",
    "https://www.gov.uk/government/publications/example",
    "https://www.gov.uk/government/newsroom/example",
    "https://www.gov.uk/government/news/",
  ]) {
    assert.equal(visible({ source_url: url }).licence, null, url);
  }
  for (const provenance of [
    undefined,
    { source_policy: source.provenance.source_policy },
    { ...source.provenance, source_policy: { policy_id: "external-public-web", version: "1" } },
    { ...source.provenance, source_policy: { policy_id: "govuk-news-hosted" } },
  ]) {
    assert.equal(visible({ provenance }).licence, null);
  }
});

test("explicit licence metadata takes precedence, including an explicit absence", () => {
  const name = "Creative Commons Attribution 4.0";
  const href = "https://creativecommons.org/licenses/by/4.0/";
  const explicit = visible({ license_name: name, license_url: href });
  assert.deepEqual(explicit.licence, { name, href });
  assert.equal(explicit.govukAttribution, false);
  assert.deepEqual(visible({ license_name: name }).licence, { name, href: null });
  assert.deepEqual(visible({ license_name: name, license_url: "javascript:alert(0)" }).licence, { name, href: null });
  assert.equal(visible({ license_name: null }).licence, null);
  assert.equal(visible({ license_url: null }).licence, null);
  assert.equal(visible({ license_url: href }).licence, null);
});

test("link-only and restricted responses cannot fall back to OGL", () => {
  const linkOnly = visible({ redistribution: "link_only" });
  assert.equal(linkOnly.kind, "link_only");
  assert.equal(linkOnly.href, source.source_url);
  assert.equal(linkOnly.licence, null);
  assert.equal(visible({ redistribution: "excerpts_allowed" }).licence, null);
  assert.deepEqual(citizenEvidenceSource({ ...source, redistribution: "restricted" }, id), { kind: "restricted" });
  assert.equal(citizenEvidenceSource(source, "av_other"), null);
});

test("fictional or unsafe addresses stay as text", () => {
  const fixture = visible({ provenance: { ...source.provenance, connector: "fixture" }, license_name: "Fixture licence" });
  assert.equal(fixture.fictional, true);
  assert.equal(fixture.href, null);
  assert.equal(fixture.licence, null);
  assert.equal(visible({ source_url: "https://fictional.example/report" }).href, null);
  assert.equal(visible({ source_url: "javascript:alert(0)" }).href, null);
  const credentials = new URL(source.source_url);
  credentials.username = "user";
  credentials.password = "password";
  assert.equal(visible({ source_url: credentials.href }).href, null);
});
