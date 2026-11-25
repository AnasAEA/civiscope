import assert from "node:assert/strict";
import test from "node:test";
import { catalogSchema, FIXTURE_POLICY, FIXTURE_SOURCES, SHOWCASE_CONTRACT, showcaseSchema } from "../lib/catalog-contract.ts";
import { publicDiff } from "../lib/diff.ts";

const firstId = "av_" + "1".repeat(30);
const secondId = "av_" + "2".repeat(30);
const stamp = "2026-11-23T08:03:00Z";

function fixture() {
  const sources = [firstId, secondId].map((id, index) => ({
    id,
    url: `https://www.gov.uk/government/publications/test-${index}`,
    title: `Test source ${index}`,
    publisher: "GOV.UK",
    collected_at: stamp,
    declared_at: null,
    policy: "govuk-news@test",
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
  const result = publicDiff(base, changed);
  assert.deepEqual(result.map(({ kind }) => kind), ["removed", "removed", "changed"]);
});

function trainingFixture() {
  const catalog = fixture();
  const investigation = catalog.investigations[0];
  investigation.slug = "fictional-blue-sludge";
  investigation.title = "Blue sludge (fictional)";
  const base = investigation.versions[0];
  const entries = Object.entries(FIXTURE_SOURCES).slice(0, 2);
  base.sources = base.sources.map((source, index) => {
    const [id, fixtureSource] = entries[index];
    return {
      ...source, id, url: fixtureSource.url, text_digest: fixtureSource.textDigest,
      publisher: "Fictional training source", policy: FIXTURE_POLICY,
    };
  });
  base.relationships = [];
  investigation.versions = [1, 2, 3].map((number) => structuredClone({ ...base, number }));
  return { ...catalog, contract: SHOWCASE_CONTRACT, material: "fictional" };
}

test("live and fictional catalogs require different contracts and provenance", () => {
  const showcase = trainingFixture();
  assert(showcaseSchema.safeParse(showcase).success);
  assert(!catalogSchema.safeParse(showcase).success);
  assert(!showcaseSchema.safeParse(fixture()).success);
  const relabeled = { contract: "civiscope-publication-1", investigations: showcase.investigations };
  assert(!catalogSchema.safeParse(relabeled).success);
  for (const version of relabeled.investigations[0].versions) {
    for (const [index, source] of version.sources.entries()) source.url = fixture().investigations[0].versions[0].sources[index].url;
  }
  assert(!catalogSchema.safeParse(relabeled).success, "a GOV.UK URL cannot pass as fixture provenance");
});

test("synthetic provenance fails closed when material, label or any source record differs", () => {
  const valid = trainingFixture();
  assert(!showcaseSchema.safeParse({ ...valid, material: "live" }).success);
  const wrongTitle = trainingFixture();
  wrongTitle.investigations[0].title = "Blue sludge";
  assert(!showcaseSchema.safeParse(wrongTitle).success);
  const wrongVersion = trainingFixture();
  wrongVersion.investigations[0].versions[2].number = 4;
  assert(!showcaseSchema.safeParse(wrongVersion).success);
  const actual = valid.investigations[0].versions[0].sources[0];
  for (const source of [
    fixture().investigations[0].versions[0].sources[0],
    { ...actual, policy: "govuk-news@test" },
    { ...actual, publisher: "GOV.UK" },
    { ...actual, id: "av_" + "3".repeat(30) },
    { ...actual, url: actual.url + "?copy" },
    { ...actual, text_digest: "sha256:" + "0".repeat(64) },
  ]) {
    const mixed = trainingFixture();
    mixed.investigations[0].versions[1].sources[0] = source;
    assert(!showcaseSchema.safeParse(mixed).success);
  }
});
