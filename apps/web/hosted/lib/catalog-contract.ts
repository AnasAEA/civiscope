import { z } from "zod";

export const MAX_CATALOG_BYTES = 512 * 1024;
const text = (max: number) => z.string().trim().min(1).max(max);
const date = z.iso.datetime({ offset: true });
const artifactId = z.string().regex(/^av_[a-f0-9]{20,64}$/);
const relationId = z.string().regex(/^rel_[a-f0-9]{20,64}$/);
const strict = z.strictObject;

const RESERVED_DOMAINS = [
  "localhost",
  "local",
  "internal",
  "invalid",
  "example",
  "test",
  "home.arpa",
  "example.com",
  "example.net",
  "example.org",
];

function isIpLiteral(host: string): boolean {
  return /^\d{1,3}(\.\d{1,3}){3}$/.test(host) || host.includes(":");
}

function isReservedHost(host: string): boolean {
  const clean = host.replace(/\.+$/, "");
  return RESERVED_DOMAINS.some((domain) => clean === domain || clean.endsWith(`.${domain}`));
}

function isPublicHttpsUrl(value: string): boolean {
  try {
    const url = new URL(value);
    const host = url.hostname.toLowerCase();
    if (
      url.protocol !== "https:" ||
      url.username !== "" ||
      url.password !== "" ||
      url.search !== "" ||
      url.hash !== "" ||
      url.port !== "" ||
      !host ||
      host.endsWith(".") ||
      host.includes("..") ||
      !host.includes(".") ||
      isIpLiteral(host) ||
      isReservedHost(host) ||
      url.href !== value
    ) {
      return false;
    }
    const labels = host.split(".");
    if (labels.some((label) => !label || label.startsWith("-") || label.endsWith("-"))) {
      return false;
    }
    return /[a-z]/.test(labels[labels.length - 1]);
  } catch {
    return false;
  }
}

const sourceUrl = z.string().max(300).refine(isPublicHttpsUrl);
const licenseUrl = z.string().max(300).refine(isPublicHttpsUrl);

const source = strict({
  id: artifactId,
  url: sourceUrl,
  title: text(250),
  publisher: text(80),
  source_type: z.enum([
    "institutional", "journalistic", "scientific", "open_data",
    "civil_society", "legal_record", "other",
  ]).optional(),
  jurisdiction: text(60).optional(),
  license_name: text(120).nullable().optional(),
  license_url: licenseUrl.nullable().optional(),
  redistribution: z.enum(["excerpts_allowed", "link_only"]).optional(),
  collected_at: date,
  declared_at: date.nullable(),
  discovery: z.enum(["seed", "hyperlink", "feed", "search_index"]),
  policy: text(100),
  text_digest: z.string().regex(/^sha256:[a-f0-9]{64}$/),
});
const fictionalOrigins = new Set([
  "http://archives.eco-lanceur.example", "http://chem-industrie.example",
  "http://eco-lanceur.example", "http://global-eco.example", "http://green-watch.example",
  "http://info-region.example", "http://terre-en-colere.example",
]);
const fictionalSource = source.extend({
  url: z.string().max(300).refine((value) => {
    try {
      const url = new URL(value);
      return fictionalOrigins.has(url.origin) && url.href === value &&
        !url.username && !url.password && !url.search && !url.hash;
    } catch {
      return false;
    }
  }),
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

export const PUBLIC_REQUEST_REF = /^prq_[a-z2-7]{26}$/;

const request = strict({
  kind: z.enum(["missing_primary_source", "inaccessible_document", "conflicting_publication_date", "insufficient_independent_corroboration"]),
  gap: z.enum(["open", "resolved", "unknown"]),
  sources: z.array(artifactId).max(32),
  candidates: z.array(artifactId).max(32),
});

function publication(sourceSchema: typeof source, requestSchema: typeof liveRequest) {
  return strict({
    number: z.number().int().positive().max(999),
    published_at: date,
    machine_id: z.string().regex(/^mv_[a-f0-9]{20,64}$/),
    status: z.enum(["complete", "partial"]),
    sources: z.array(sourceSchema).min(1).max(32),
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
      items: z.array(requestSchema).max(30),
    }).nullable(),
  }).refine((version) => {
    const ids = new Set(version.sources.map(({ id }) => id));
    const linkOnlyIds = new Set(
      version.sources.filter(({ redistribution }) => redistribution === "link_only").map(({ id }) => id)
    );
    const relationIds = new Set(version.relationships.map(({ id }) => id));
    return ids.size === version.sources.length && relationIds.size === version.relationships.length &&
      version.relationships.every((relation) =>
        ids.has(relation.from) && ids.has(relation.to) && relation.from !== relation.to &&
        (relation.basis === "observed") === ["explicit_hyperlink", "shared_text"].includes(relation.kind) &&
        relation.citations.every(({ source }) =>
          (source === relation.from || source === relation.to) && !linkOnlyIds.has(source)
        )
      ) && (version.requests?.items ?? []).every(({ sources, candidates }) =>
        [...sources, ...candidates].every((id) => ids.has(id))
      );
  }, "References must resolve within the same public version and never quote link_only sources");
}

const liveRequest = request.extend({ ref: z.string().regex(PUBLIC_REQUEST_REF).optional() });
const fictionalRequest = liveRequest.refine(({ ref }) => ref === undefined);
const version = publication(source, liveRequest);

function investigationFor(versionSchema: typeof version) {
  return strict({
    slug: z.string().regex(/^[a-z0-9][a-z0-9-]{0,63}$/),
    title: text(120),
    question: text(200),
    summary: text(460),
    versions: z.array(versionSchema).min(1).max(20),
  }).refine(({ versions }) =>
    versions.every((item, index) => index === 0 || item.number > versions[index - 1].number)
  );
}

const investigation = investigationFor(version);
const fictionalInvestigation = investigationFor(publication(fictionalSource, fictionalRequest));
export const fictionalShowcaseSchema = strict({
  contract: z.literal("civiscope-fictional-showcase-1"),
  material: z.literal("fictional"),
  investigations: z.array(fictionalInvestigation).length(1),
});

export const catalogSchema = strict({
  contract: z.literal("civiscope-publication-1"),
  investigations: z.array(investigation).max(24),
}).refine(({ investigations }) => {
  const owners = new Map<string, string>();
  const slugs = new Set<string>();
  for (const item of investigations) {
    if (slugs.has(item.slug)) return false;
    slugs.add(item.slug);
    for (const version of item.versions) {
      const local = new Set<string>();
      for (const { ref } of version.requests?.items ?? []) {
        if (!ref) continue;
        const owner = owners.get(ref);
        if (local.has(ref) || (owner !== undefined && owner !== item.slug)) return false;
        local.add(ref);
        owners.set(ref, item.slug);
      }
    }
  }
  return true;
}, "Case slugs and public request references must resolve unambiguously");

export type Catalog = z.infer<typeof catalogSchema>;
export type Investigation = Catalog["investigations"][number] & { material: "live" | "fictional" };
export type Publication = Investigation["versions"][number];
