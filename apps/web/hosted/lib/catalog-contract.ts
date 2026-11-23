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

const source = strict({
  id: artifactId,
  url: sourceUrl,
  title: text(250),
  publisher: text(80),
  collected_at: date,
  declared_at: date.nullable(),
  discovery: z.enum(["seed", "hyperlink", "feed", "search_index"]),
  policy: text(100),
  text_digest: z.string().regex(/^sha256:[a-f0-9]{64}$/),
});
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

const version = strict({
  number: z.number().int().positive().max(999),
  published_at: date,
  machine_id: z.string().regex(/^mv_[a-f0-9]{20,64}$/),
  status: z.enum(["complete", "partial"]),
  sources: z.array(source).min(1).max(32),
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

const investigation = strict({
  slug: z.string().regex(/^[a-z0-9][a-z0-9-]{0,63}$/),
  title: text(120),
  question: text(200),
  summary: text(460),
  versions: z.array(version).min(1).max(20),
}).refine(({ versions }) =>
  versions.every((item, index) => index === 0 || item.number > versions[index - 1].number)
);

export const catalogSchema = strict({
  contract: z.literal("civiscope-publication-1"),
  investigations: z.array(investigation).max(24),
}).refine(({ investigations }) =>
  new Set(investigations.map(({ slug }) => slug)).size === investigations.length
);

export type Catalog = z.infer<typeof catalogSchema>;
export type Investigation = Catalog["investigations"][number];
export type Publication = Investigation["versions"][number];
