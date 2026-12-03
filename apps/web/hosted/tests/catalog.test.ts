import assert from "node:assert/strict";
import test from "node:test";
import { catalogSchema } from "../lib/catalog-contract.ts";
import { en } from "../../lib/i18n/en.ts";
import { createTranslator } from "../../lib/i18n/translator.ts";
import { publicDiff } from "../lib/diff.ts";

const english = createTranslator("en", en);

const firstId = "av_" + "1".repeat(30);
const secondId = "av_" + "2".repeat(30);
const stamp = "2026-11-23T08:03:00Z";

function fixture() {
  const sources = [firstId, secondId].map((id, index) => ({
    id,
    url: `https://www.gov.uk/government/publications/test-${index}`,
    title: `Test source ${index}`,
    publisher: "Test publisher",
    collected_at: stamp,
    declared_at: null,
    policy: "test",
    discovery: "hyperlink",
    text_digest: "sha256:" + "0".repeat(64),
  }));
  return {
    contract: "civiscope-publication-1",
    investigations: [{
      slug: "test-publication",
      title: "Test publication",
      question: "Does the projection preserve a quotation?",
      summary: "Browser contract fixture.",
      versions: [{
        number: 1,
        published_at: stamp,
        machine_id: "mv_" + "0".repeat(30),
        status: "complete",
        sources,
        relationships: [{
          id: "rel_" + "0".repeat(30),
          from: firstId,
          to: secondId,
          kind: "explicit_hyperlink",
          basis: "observed",
          method: "test",
          citations: [{ source: firstId, start: 0, end: 2, quote: "𐐀B" }],
        }],
        limitations: ["One publisher."],
        corrections: [],
        requests: null,
      }],
    }],
  };
}

test("a public quotation uses stored code-point offsets", () => {
  const catalog = fixture();
  assert(catalogSchema.safeParse(catalog).success);
  catalog.investigations[0].versions[0].relationships[0].citations[0].end = 3;
  assert(!catalogSchema.safeParse(catalog).success);
});

test("the reader refuses raw fields, cross-version references and unsafe URLs", () => {
  const catalog = fixture();
  const version = catalog.investigations[0].versions[0];
  Object.assign(version.sources[0], { contribution_note: "private" });
  assert(!catalogSchema.safeParse(catalog).success);

  const cross = fixture();
  cross.investigations[0].versions[0].relationships[0].to = "av_" + "3".repeat(30);
  assert(!catalogSchema.safeParse(cross).success);

  const wrongBasis = fixture();
  wrongBasis.investigations[0].versions[0].relationships[0].basis = "machine_inferred";
  assert(!catalogSchema.safeParse(wrongBasis).success);

  for (const url of [`https://www.gov.uk${"@"}other.example/government/a`,
    "https://www.gov.uk/government/a?private_token=example", "javascript:alert(1)"]) {
    const unsafe = fixture();
    unsafe.investigations[0].versions[0].sources[0].url = url;
    assert(!catalogSchema.safeParse(unsafe).success);
  }
});

test("the diff uses only the released versions", () => {
  const base = catalogSchema.parse(fixture()).investigations[0].versions[0];
  const changed = {
    ...base,
    number: 3,
    sources: base.sources.slice(0, 1),
    relationships: [],
    limitations: ["Partial test coverage."],
  };
  const result = publicDiff(base, changed, english);
  assert.deepEqual(result.map(({ kind }) => kind), ["removed", "removed", "changed"]);
});

test("a missing public request list does not imply that evidence requests changed", () => {
  const base = catalogSchema.parse(fixture()).investigations[0].versions[0];
  const available = { ...base, requests: { contract: "evidence-request-1" as const, items: [] } };
  assert.deepEqual(publicDiff(base, available, english), []);
  assert.deepEqual(publicDiff(available, base, english), []);
});

test("a published reviewer rationale accompanies the new correction in the comparison", () => {
  const previous = catalogSchema.parse(fixture()).investigations[0].versions[0];
  const current = {
    ...previous,
    number: 2,
    corrections: [{
      action: "reject" as const,
      state: "included" as const,
      at: previous.published_at,
      target: 1,
      note: "The saved passages concern separate events.",
    }],
  };
  assert.deepEqual(publicDiff(previous, current, english), [{
    kind: "suppressed",
    summary: "Reviewer rejected a finding from V1.",
    detail: "The saved passages concern separate events.",
  }]);
});

test("external public sources with license metadata pass and link_only sources cannot be quoted", () => {
  const catalog = fixture();
  const version = catalog.investigations[0].versions[0];
  version.sources[0] = {
    ...version.sources[0],
    url: "https://digital-strategy.ec.europa.eu/en/news/commission-fines-x-eu120-million-under-digital-services-act",
    publisher: "European Commission (DG CNECT)",
    source_type: "institutional",
    jurisdiction: "EU",
    license_name: "Creative Commons Attribution 4.0 International (CC BY 4.0)",
    license_url: "https://commission.europa.eu/legal-notice_en",
    redistribution: "excerpts_allowed",
  };
  version.sources[1] = {
    ...version.sources[1],
    url: "https://euperspectives.eu/2026/02/social-platform-x-challenges-e120m-eu-fine/",
    publisher: "EU Perspectives",
    source_type: "journalistic",
    jurisdiction: "EU",
    redistribution: "link_only",
  };
  // Citation only quotes sources[0] (excerpts_allowed): passes.
  assert(catalogSchema.safeParse(catalog).success);

  // Quoting sources[1] (link_only): refused.
  const quotedLinkOnly = structuredClone(catalog);
  quotedLinkOnly.investigations[0].versions[0].relationships[0].citations[0].source = secondId;
  assert(!catalogSchema.safeParse(quotedLinkOnly).success);

  // Private/IP/reserved hosts and trailing-dot FQDNs stay refused for source.url and license_url.
  const badUrls = [
    "https://127.0.0.1/doc",
    "https://[::1]/doc",
    "https://internal.local/doc",
    "https://foo.local./doc",
    "https://eco-lanceur.example/doc",
    "https://sub.example.com/doc",
    "https://a.b.example.net/doc",
    "https://news.example.org/doc",
    "https://service.test/doc",
    "https://home.arpa/status",
    "https://router.home.arpa/status",
    "https://www.gov.uk./government/news/x",
    "https://creativecommons.org:8443/licenses/by/4.0/",
    "https://creativecommons.org/licenses/by/4.0/?v=4",
  ];
  for (const badUrl of badUrls) {
    const badSource = structuredClone(catalog);
    badSource.investigations[0].versions[0].sources[0].url = badUrl;
    assert(!catalogSchema.safeParse(badSource).success, `expected source.url to fail: ${badUrl}`);

    const badLicense = structuredClone(catalog);
    badLicense.investigations[0].versions[0].sources[0].license_url = badUrl;
    assert(!catalogSchema.safeParse(badLicense).success, `expected license_url to fail: ${badUrl}`);
  }
});
