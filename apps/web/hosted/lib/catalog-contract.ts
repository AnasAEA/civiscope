import { z } from "zod";

export const MAX_CATALOG_BYTES = 512 * 1024;
const text = (max: number) => z.string().trim().min(1).max(max);
const date = z.iso.datetime({ offset: true });
const artifactId = z.string().regex(/^av_[a-f0-9]{20,64}$/);
const relationId = z.string().regex(/^rel_[a-f0-9]{20,64}$/);
const strict = z.strictObject;

const sourceUrl = z.string().max(300).refine((value) => {
  try {
    const url = new URL(value);
    return url.origin === "https://www.gov.uk" && !url.username && !url.password &&
      !url.search && !url.hash && url.pathname.startsWith("/government/") &&
      url.href === value;
  } catch {
    return false;
  }
});

const sourceFields = {
  id: artifactId,
  url: z.string().max(300),
  title: text(250),
  publisher: text(80),
  collected_at: date,
  declared_at: date.nullable(),
  discovery: z.enum(["seed", "hyperlink", "feed", "search_index"]),
  policy: text(100),
  text_digest: z.string().regex(/^sha256:[a-f0-9]{64}$/),
};
const source = strict({ ...sourceFields, url: sourceUrl }).refine(({ policy, publisher }) =>
  /^govuk-drought-demo@\S+$/.test(policy) && publisher === "Environment Agency" ||
  /^govuk-news@\S+$/.test(policy) && publisher === "GOV.UK"
);
const citation = strict({
  source: artifactId,
  start: z.number().int().nonnegative(),
  end: z.number().int().positive(),
  quote: z.string().min(1).max(2000),
}).refine(({ start, end, quote }) => Array.from(quote).length === end - start);

const relationship = strict({
  id: relationId,
  from: artifactId,
  to: artifactId,
  kind: z.enum(["explicit_hyperlink", "shared_text", "topical_similarity", "same_assertion", "opposing_stance"]),
  basis: z.enum(["observed", "machine_inferred"]),
  method: text(160),
  citations: z.array(citation).min(1).max(12),
});

const request = strict({
  kind: z.enum(["missing_primary_source", "inaccessible_document", "conflicting_publication_date", "insufficient_independent_corroboration"]),
  gap: z.enum(["open", "resolved", "unknown"]),
  sources: z.array(artifactId).max(32),
  candidates: z.array(artifactId).max(32),
});

function versionWithSource(validateSource: typeof source) {
  return strict({
    number: z.number().int().positive().max(999),
    published_at: date,
    machine_id: z.string().regex(/^mv_[a-f0-9]{20,64}$/),
    status: z.enum(["complete", "partial"]),
    sources: z.array(validateSource).min(1).max(32),
    relationships: z.array(relationship).max(128),
    limitations: z.array(text(380)).min(1).max(20),
    corrections: z.array(strict({
      action: z.enum(["reject", "supersede", "withdraw"]),
      state: z.enum(["included", "recorded"]),
      at: date,
      target: z.number().int().positive(),
      note: text(260).optional(),
    })).max(32),
    requests: strict({
      contract: z.literal("evidence-request-1"),
      items: z.array(request).max(30),
    }).nullable(),
  }).refine((version) => {
    const ids = new Set(version.sources.map(({ id }) => id));
    const relationIds = new Set(version.relationships.map(({ id }) => id));
    return ids.size === version.sources.length && relationIds.size === version.relationships.length &&
      version.relationships.every((relation) =>
        ids.has(relation.from) && ids.has(relation.to) && relation.from !== relation.to &&
        (relation.basis === "observed") === ["explicit_hyperlink", "shared_text"].includes(relation.kind) &&
        relation.citations.every(({ source }) => source === relation.from || source === relation.to)
      ) && (version.requests?.items ?? []).every(({ sources, candidates }) =>
        [...sources, ...candidates].every((id) => ids.has(id))
      );
  }, "References must resolve within the same public version");
}

function investigationWithSource(validateSource: typeof source) {
  return strict({
    slug: z.string().regex(/^[a-z0-9][a-z0-9-]{0,63}$/),
    title: text(120),
    question: text(200),
    summary: text(460),
    versions: z.array(versionWithSource(validateSource)).min(1).max(20),
  }).refine(({ versions }) =>
    versions.every((item, index) => index === 0 || item.number > versions[index - 1].number)
  );
}

export const catalogSchema = strict({
  contract: z.literal("civiscope-publication-1"),
  investigations: z.array(investigationWithSource(source)).max(24),
}).refine(({ investigations }) =>
  new Set(investigations.map(({ slug }) => slug)).size === investigations.length
);

export type Catalog = z.infer<typeof catalogSchema>;
export type Investigation = Catalog["investigations"][number];
export type Publication = Investigation["versions"][number];

export const SHOWCASE_CONTRACT = "civiscope-fictional-showcase-1";
export const SHOWCASE_SLUG = "fictional-blue-sludge";
export const FIXTURE_POLICY = "corpus-boue_bleue_toxique@2026-11-16";

// Exact records from the approved training family, identified by stored artifact, URL and digest.
export const FIXTURE_SOURCES = {
  "av_689f096158ca617f41e40035ea324ba7": {
    url: "http://eco-lanceur.example/scandale_boue_bleue.html",
    textDigest: "sha256:7e37086a7f03adea8241e7871bebe013f67678c7abe78188aeb85b8db9988cf2",
  },
  "av_8c44fdae1c9d972a83b820eddaf7ab7c": {
    url: "http://info-region.example/copie_exacte.html",
    textDigest: "sha256:070c180cb6978502b01b17e08571571ec6010f404cac4b90f64d8ebc0432d438",
  },
  "av_2eed1d6b2efac4cf21b96975ecec2fdf": {
    url: "http://archives.eco-lanceur.example/date_contradictoire.html",
    textDigest: "sha256:ed6fb93bdb8287c3df1e33e2cf91f208ec1c49c9be7370466f4c60ee83a95fc7",
  },
  "av_443045c9b2ca3383241344d07851e359": {
    url: "http://chem-industrie.example/dementi_officiel.html",
    textDigest: "sha256:d75af127ddcd8f772648e3f4503d37e309a7c0d4d6c3e1ebe4acfac7dbae28d9",
  },
  "av_0be464ae527f54315943cd8cb4e8efd6": {
    url: "http://terre-en-colere.example/rumeur_radioactive.html",
    textDigest: "sha256:bc5203f7cf2615c123d8a3f172cab3585e784b55bde115d1e8e8b96ebab2b3f3",
  },
  "av_a75d41bd4be05000c7014748960c7490": {
    url: "http://green-watch.example/english_different_spill.html",
    textDigest: "sha256:56cf74f53525d48b3f7e159544b3102209050cd10f99a42b7e8182d1b2760643",
  },
  "av_5e3f7fcba2e4df1ccee9e52fa6833b30": {
    url: "http://global-eco.example/english_paraphrase.html",
    textDigest: "sha256:1903047c5111fc2f0b6a81242f927002d334b2a3bb5505e119788b61eec9d70c",
  },
} as const;

const fixtureSource = z.strictObject(sourceFields).refine((source) => {
  if (!Object.hasOwn(FIXTURE_SOURCES, source.id)) return false;
  const expected = FIXTURE_SOURCES[source.id as keyof typeof FIXTURE_SOURCES];
  return source.url === expected.url && source.text_digest === expected.textDigest
    && source.publisher === "Fictional training source" && source.policy === FIXTURE_POLICY;
});

const showcaseInvestigation = investigationWithSource(fixtureSource).refine(
  (investigation) => investigation.slug === SHOWCASE_SLUG
    && investigation.title.endsWith(" (fictional)")
    && investigation.versions.length === 3
    && investigation.versions.every(({ number }, index) => number === index + 1),
);

export const showcaseSchema = z.strictObject({
  contract: z.literal(SHOWCASE_CONTRACT),
  material: z.literal("fictional"),
  investigations: z.tuple([showcaseInvestigation]),
});
