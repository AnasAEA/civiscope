// Pure tolerant parsers and helpers for L's open citizen participation endpoints:
// - GET /api/live/v1/demo/public/investigations
// - GET /api/live/v1/demo/me/investigations
// - GET /api/live/v1/demo/me/contributions
// Zero value imports so Node's native test runner can execute this file with type stripping.

export type LiveVisibility = "private" | "public_read" | "public_open";

export type PublicLiveInvestigation = {
  id: string;
  visibility: LiveVisibility;
  title: string;
  question: string | null;
  seedUrl: string;
  publisher: string;
  status: string;
  latestVersion: number | null;
  openRequestCount: number;
  claimRequestCount: number;
  storedArticles: number;
  updatedAt: number | null;
  publishedAt: number | null;
};

export type MyLiveInvestigation = PublicLiveInvestigation & {
  role: "owner" | "contributor";
  canContribute: boolean;
};

export type MyLiveContribution = {
  jobId: string;
  evidenceRequestId: string | null;
  submittedUrl: string;
  outcome: string;
  version: number | null;
  submittedAt: number | null;
  updatedAt: number | null;
  accessible: boolean;
};

const VALID_VISIBILITIES = new Set<string>(["private", "public_read", "public_open"]);
const JOB_ID_RE = /^[a-f0-9]{32}$/;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function asNumberOrNull(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function asNonNegInt(value: unknown): number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0 ? value : 0;
}

export function parseLiveVisibility(value: unknown): LiveVisibility {
  return typeof value === "string" && VALID_VISIBILITIES.has(value)
    ? (value as LiveVisibility)
    : "private";
}

export function visibilityMeta(visibility: LiveVisibility): {
  label: string;
  shortLabel: string;
  description: string;
  tone: "neutral" | "info" | "ok";
} {
  if (visibility === "public_open") {
    return {
      label: "Public — open to contributions",
      shortLabel: "Open to contributions",
      description:
        "Listed in the public Investigations directory once V1 is ready. Anyone can read it, and any signed-in citizen can contribute primary sources without an owner grant.",
      tone: "ok",
    };
  }
  if (visibility === "public_read") {
    return {
      label: "Public — read only",
      shortLabel: "Public read-only",
      description:
        "Listed in the public Investigations directory once V1 is ready. Anyone can read the dossier and evidence, while contributions remain restricted to the owner and invited collaborators.",
      tone: "info",
    };
  }
  return {
    label: "Private",
    shortLabel: "Private",
    description:
      "Hidden from the public directory. Only you and collaborators you explicitly grant access to can view or contribute.",
    tone: "neutral",
  };
}

export function formatEpochSeconds(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value) || value <= 0) return "";
  const ms = value > 1e12 ? value : value * 1000;
  const date = new Date(ms);
  if (Number.isNaN(date.getTime())) return "";
  return date.toISOString().replace("T", " ").slice(0, 16) + " UTC";
}

export function parsePublicLiveInvestigation(raw: unknown): PublicLiveInvestigation | null {
  if (!isRecord(raw) || typeof raw.id !== "string" || !JOB_ID_RE.test(raw.id)) {
    return null;
  }
  const seedUrl = typeof raw.seed_url === "string" ? raw.seed_url : "";
  const publisher = typeof raw.publisher === "string" ? raw.publisher : "";
  const title =
    typeof raw.title === "string" && raw.title.trim().length > 0
      ? raw.title.trim()
      : publisher || seedUrl || raw.id;
  return {
    id: raw.id,
    visibility: parseLiveVisibility(raw.visibility),
    title,
    question:
      typeof raw.question === "string" && raw.question.trim().length > 0
        ? raw.question.trim()
        : null,
    seedUrl,
    publisher,
    status: typeof raw.status === "string" ? raw.status : "unknown",
    latestVersion:
      typeof raw.latest_version === "number" && Number.isSafeInteger(raw.latest_version) && raw.latest_version > 0
        ? raw.latest_version
        : null,
    openRequestCount: asNonNegInt(raw.open_request_count),
    claimRequestCount: asNonNegInt(raw.claim_request_count),
    storedArticles: asNonNegInt(raw.stored_articles),
    updatedAt: asNumberOrNull(raw.updated_at),
    publishedAt: asNumberOrNull(raw.published_at),
  };
}

export function parsePublicInvestigationsResponse(raw: unknown): PublicLiveInvestigation[] {
  if (!isRecord(raw) || !Array.isArray(raw.investigations)) return [];
  const items: PublicLiveInvestigation[] = [];
  for (const entry of raw.investigations) {
    const parsed = parsePublicLiveInvestigation(entry);
    if (parsed && parsed.visibility !== "private") {
      items.push(parsed);
    }
  }
  return items;
}

export function parseMyInvestigationsResponse(raw: unknown): MyLiveInvestigation[] {
  if (!isRecord(raw) || !Array.isArray(raw.investigations)) return [];
  const items: MyLiveInvestigation[] = [];
  for (const entry of raw.investigations) {
    if (!isRecord(entry)) continue;
    const base = parsePublicLiveInvestigation(entry);
    if (!base) continue;
    items.push({
      ...base,
      role: entry.role === "owner" ? "owner" : "contributor",
      canContribute: entry.can_contribute === true,
    });
  }
  return items;
}

export function parseMyContributionsResponse(raw: unknown): MyLiveContribution[] {
  if (!isRecord(raw) || !Array.isArray(raw.contributions)) return [];
  const items: MyLiveContribution[] = [];
  for (const entry of raw.contributions) {
    if (!isRecord(entry) || typeof entry.job_id !== "string" || !JOB_ID_RE.test(entry.job_id)) {
      continue;
    }
    items.push({
      jobId: entry.job_id,
      evidenceRequestId:
        typeof entry.evidence_request_id === "string" && entry.evidence_request_id.length > 0
          ? entry.evidence_request_id
          : null,
      submittedUrl: typeof entry.submitted_url === "string" ? entry.submitted_url : "",
      outcome: typeof entry.outcome === "string" ? entry.outcome : "unknown",
      version:
        typeof entry.version === "number" && Number.isSafeInteger(entry.version) && entry.version > 0
          ? entry.version
          : null,
      submittedAt: asNumberOrNull(entry.submitted_at),
      updatedAt: asNumberOrNull(entry.updated_at),
      accessible: entry.accessible === true,
    });
  }
  return items;
}
