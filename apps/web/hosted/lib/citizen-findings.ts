// What the saved evidence says about each claim Civiscope compared, for a citizen reading the
// dossier. Pure and deterministic, derived from one ParsedLiveBundle (and, for version changes,
// the bundle of the version before it). Zero value imports so Node's test runner can load it.
//
// Rules the wording follows:
// - Never a verdict on the article. The page reports what saved passages say about each claim.
// - Independence is never established: claim-comparison-1 has no value for an independent
//   source. "unknown" means nobody checked, so a supporting passage is not corroboration.
// - Copies of the story, repeated wording and reports of someone making the claim are repetition,
//   not support, and a passage from the article itself never counts.
// - Model-assisted findings stay labelled as such, even when a rule agrees on another passage.
// - A source received for an evidence request is not a verification of the claim.

import type {
  ClaimComparisonEntry,
  ClaimComparisonEvidence,
  ComparisonStatus,
} from "@/lib/claim-comparison";
import type { EvidenceRequestView, EvidenceRequestsView } from "@/lib/evidence-requests";
import type { LiveAcquisitionItem, ParsedLiveBundle } from "@/lib/live-bundle";
import type { ArtifactVersion, EvidenceSpan } from "@/lib/receipt-types";

export const CITIZEN_FINDINGS_METHOD = { name: "civiscope-citizen-findings", version: "1" } as const;

/** Kept in step with classifyEvidenceFinding in lib/claim-comparison.ts (a test checks it). */
const MODEL_REASONS = new Set(["semantic_entailment", "semantic_contradiction"]);
const COPY_OF_STORY = new Set(["same_story"]);
const REPEATED_WORDING = new Set(["shared_wording"]);
const REPORTS_CLAIM = new Set(["reported_claim"]);
/** Stop reasons that mean collection ended before it ran out of links to follow (from #185). */
const EARLY_STOPS = new Set(["page_budget_exhausted", "time_budget_exhausted", "cancelled"]);

export type SourceRole = "submitted" | "contributed" | "linked" | "search" | "feed" | "other";

export type FindingSource = {
  versionId: string;
  title: string;
  host: string;
  url: string | null;
  role: SourceRole;
  samePublisherAsArticle: boolean;
};

/**
 * How the passage relates to the article. There is deliberately no "independent" value:
 * nothing in the bundle establishes it.
 */
export type FindingIndependence =
  | "not_checked"
  | "copy_of_story"
  | "repeated_wording"
  | "reports_claim"
  | "from_article";

export type FindingOrigin = "rule" | "model";

export type FindingPassage = {
  /** "disagrees": a passage whose own statements disagree, which makes the comparison abstain. */
  relationship: "supports" | "contradicts" | "repeats" | "disagrees";
  origin: FindingOrigin | null;
  reason: string;
  detail: string;
  uncertainty: string | null;
  independence: FindingIndependence;
  span: EvidenceSpan;
  source: FindingSource;
};

export type ClaimStance = "conflicting" | "mixed" | "supporting" | "repeated_only" | "unresolved";
export type FindingBasis = "rules" | "model" | "rules_and_model";

export type ClaimRequestState = {
  id: string;
  gap: EvidenceRequestView["gap"];
  /** In this version's request list, so the ID can be contributed against. */
  listed: boolean;
  candidateSources: FindingSource[];
  candidateNotCollected: number;
};

export type ClaimFinding = {
  claimId: string;
  claimText: string;
  claimSpan: EvidenceSpan | null;
  comparisonStatus: ComparisonStatus;
  comparisonReason: string;
  stance: ClaimStance;
  /** Who found the support or conflict. Null when there is none. */
  basis: FindingBasis | null;
  supporting: FindingPassage[];
  conflicting: FindingPassage[];
  repeated: FindingPassage[];
  /** Passages whose own statements disagree. Shown so an abstention can be read, never a finding. */
  disagreeing: FindingPassage[];
  /** Passages the comparison read without drawing a finding. */
  passagesReadWithoutFinding: number;
  /** Of those, passages on pages that are not copies of the story or the article itself. */
  otherPagesReadWithoutFinding: number;
  interpretation: string;
  request: ClaimRequestState | null;
};

export type CoverageGap = { fetchStatus: string; count: number; label: string };

export type FindingsCoverage = {
  attempted: number;
  reached: number;
  notReached: CoverageGap[];
  stoppedEarly: boolean;
  stopReason: string;
  stopNote: string | null;
  savedPages: number;
  otherSavedPages: number;
  publishers: string[];
  singlePublisher: boolean;
};

export type FindingsProfile = "deterministic" | "semantic" | "semantic_fallback" | "none";

/**
 * - unavailable: the version has no machine analysis at all.
 * - not_compared: analysis exists but no claim was compared.
 * - insufficient: claims were compared and no saved passage supports or contradicts any of them.
 * - findings: at least one claim has a supporting or conflicting passage.
 */
export type FindingsState = "unavailable" | "not_compared" | "insufficient" | "findings";

export type FindingsCounts = {
  compared: number;
  conflicting: number;
  mixed: number;
  supporting: number;
  /** Claims whose support or conflict comes only from the language model. */
  modelOnly: number;
  repeatedOnly: number;
  unresolved: number;
  /** Of the unresolved claims, those the comparison left open because their passages disagree. */
  passagesDisagree: number;
};

export type CitizenFindings = {
  method: typeof CITIZEN_FINDINGS_METHOD;
  state: FindingsState;
  article: { title: string; host: string; url: string; versionId: string | null };
  counts: FindingsCounts;
  headline: string;
  /** Conflicting and mixed first, then supporting, then repeated only, then unresolved. */
  claims: ClaimFinding[];
  coverage: FindingsCoverage;
  profile: FindingsProfile;
  caveats: string[];
};

export const FINDING_STANCE_LABELS: Record<ClaimStance, string> = {
  conflicting: "Conflicting passage found",
  mixed: "Saved pages disagree",
  supporting: "Supporting passage found",
  repeated_only: "Only in copies or reports",
  unresolved: "Not settled by the evidence",
};

export const INDEPENDENCE_LABELS: Record<FindingIndependence, string> = {
  not_checked: "Independence not checked",
  copy_of_story: "Copy of the same story",
  repeated_wording: "Repeats the article's wording",
  reports_claim: "Reports someone making the claim",
  from_article: "From the article itself",
};

export const SOURCE_ROLE_LABELS: Record<SourceRole, string> = {
  submitted: "The article",
  contributed: "Added by a contributor",
  linked: "Linked from a saved page",
  search: "Found via search",
  feed: "Found via feed",
  other: "Saved page",
};

const FETCH_STATUS_LABELS: Record<string, string> = {
  blocked_by_policy: "outside the collection policy",
  blocked_by_robots: "blocked by the site's robots rules",
  blocked_destination: "blocked for network safety",
  login_required: "behind a login",
  http_error: "returned an error",
  timeout: "timed out",
  network_error: "unreachable",
  response_too_large: "too large to save",
  unsupported_content: "not a readable page",
  access_check: "behind an access check",
};

export const STOP_REASON_NOTES: Record<string, string> = {
  page_budget_exhausted: "Collection stopped at its page limit, so some linked pages were not read.",
  time_budget_exhausted: "Collection stopped at its time limit, so some linked pages were not read.",
  cancelled: "Collection was cancelled before it finished.",
};

const CONFLICTING_WITHIN_PASSAGE =
  "A saved passage holds statements that disagree with each other, so the comparison drew no finding.";

export function coverageGapLabel(gap: Pick<CoverageGap, "count" | "fetchStatus">): string {
  return `${gap.count} ${FETCH_STATUS_LABELS[gap.fetchStatus] ?? "not saved"}`;
}

export function hostOf(rawUrl: string | null | undefined): string {
  if (!rawUrl) return "";
  try {
    return new URL(rawUrl).hostname.toLowerCase();
  } catch {
    return rawUrl;
  }
}

function publisherKey(host: string): string {
  return host.replace(/^www\./, "");
}

function plural(count: number, one: string, many = `${one}s`): string {
  return `${count} ${count === 1 ? one : many}`;
}

function listHosts(hosts: readonly string[]): string {
  const unique = [...new Set(hosts)];
  if (unique.length <= 1) return unique[0] ?? "";
  if (unique.length === 2) return `${unique[0]} and ${unique[1]}`;
  return `${unique.slice(0, -1).join(", ")} and ${unique[unique.length - 1]}`;
}

/** The submitted article, by the same rule as the dossier's graph and overview. */
export function findSubmittedArtifact(
  bundle: Pick<ParsedLiveBundle, "artifactsById" | "seedUrl">
): ArtifactVersion | null {
  return (
    Object.values(bundle.artifactsById).find((artifact) => {
      const method = artifact.provenance.discovery_method;
      return (
        (method === "seed" || method === null) &&
        (artifact.provenance.requested_url === bundle.seedUrl || artifact.source_url === bundle.seedUrl)
      );
    }) ?? null
  );
}

function candidateArtifactIds(requests: readonly EvidenceRequestView[]): Set<string> {
  const ids = new Set<string>();
  for (const request of requests) {
    for (const source of request.candidate?.sources ?? []) ids.add(source.versionId);
  }
  return ids;
}

function availableRequests(bundle: Pick<ParsedLiveBundle, "evidenceRequests">): EvidenceRequestView[] {
  return bundle.evidenceRequests?.kind === "available" ? bundle.evidenceRequests.requests : [];
}

export type SourceResolver = (versionId: string) => FindingSource;

/** Title, host and role (article, contributed, linked, search...) of each saved page. */
export function sourceResolver(bundle: ParsedLiveBundle): SourceResolver {
  const submitted = findSubmittedArtifact(bundle);
  const articleHost = publisherKey(hostOf(submitted?.source_url ?? bundle.seedUrl));
  const contributedIds = candidateArtifactIds(availableRequests(bundle));
  const chronologyTitles = new Map(
    (bundle.investigation?.version.chronology ?? []).map((entry) => [entry.version_id, entry.title])
  );
  const cache = new Map<string, FindingSource>();
  return (versionId) => {
    const cached = cache.get(versionId);
    if (cached) return cached;
    const artifact = bundle.artifactsById[versionId] ?? null;
    const url = artifact?.source_url ?? null;
    const host = hostOf(url) || versionId;
    const method = artifact?.provenance.discovery_method ?? null;
    let role: SourceRole = "other";
    if (submitted && versionId === submitted.version_id) role = "submitted";
    else if (contributedIds.has(versionId) || method === "seed") role = "contributed";
    else if (method === "search_index") role = "search";
    else if (method === "feed") role = "feed";
    else if (method === "hyperlink") role = "linked";
    const source: FindingSource = {
      versionId,
      title: artifact?.title ?? chronologyTitles.get(versionId) ?? host,
      host,
      url,
      role,
      samePublisherAsArticle: Boolean(url) && publisherKey(host) === articleHost,
    };
    cache.set(versionId, source);
    return source;
  };
}

function independenceOf(item: ClaimComparisonEvidence, claimPage: string | null): FindingIndependence {
  if (claimPage && item.span.artifact_version_id === claimPage) return "from_article";
  if (COPY_OF_STORY.has(item.sourceIndependence)) return "copy_of_story";
  if (REPEATED_WORDING.has(item.sourceIndependence)) return "repeated_wording";
  if (REPORTS_CLAIM.has(item.sourceIndependence)) return "reports_claim";
  // "unknown", and any value this reader does not know, stays unchecked.
  return "not_checked";
}

function passageFor(
  item: ClaimComparisonEvidence,
  claimPage: string | null,
  resolve: SourceResolver
): FindingPassage | null {
  const independence = independenceOf(item, claimPage);
  if (item.relationship === "insufficient") {
    if (item.reason !== "conflicting_evidence") return null;
    return {
      relationship: "disagrees",
      origin: null,
      reason: item.reason,
      detail: item.detail,
      uncertainty: item.uncertainty,
      independence,
      span: item.span,
      source: resolve(item.span.artifact_version_id),
    };
  }
  const decisive =
    (item.relationship === "supports" || item.relationship === "contradicts") && independence === "not_checked";
  return {
    relationship: decisive ? (item.relationship as "supports" | "contradicts") : "repeats",
    origin:
      item.relationship === "supports" || item.relationship === "contradicts"
        ? MODEL_REASONS.has(item.reason)
          ? "model"
          : "rule"
        : null,
    reason: item.reason,
    detail: item.detail,
    uncertainty: item.uncertainty,
    independence,
    span: item.span,
    source: resolve(item.span.artifact_version_id),
  };
}

function basisOf(passages: readonly FindingPassage[]): FindingBasis | null {
  const rule = passages.some((item) => item.origin === "rule");
  const model = passages.some((item) => item.origin === "model");
  if (rule && model) return "rules_and_model";
  if (rule) return "rules";
  if (model) return "model";
  return null;
}

function sourcesPhrase(passages: readonly FindingPassage[]): { phrase: string; count: number } {
  const pages = new Map<string, FindingSource>();
  for (const item of passages) pages.set(item.source.versionId, item.source);
  const sources = [...pages.values()];
  if (sources.length === 1) {
    const source = sources[0];
    const kind = source.role === "contributed" ? "a contributed page" : "a saved page";
    const where = source.samePublisherAsArticle ? `${source.host}, the article's own site` : source.host;
    return { phrase: `${kind} from ${where}`, count: 1 };
  }
  return { phrase: `${sources.length} other saved pages (${listHosts(sources.map((source) => source.host))})`, count: sources.length };
}

/** Unchecked independence, worded for what it limits: a confirmation, or which side of a conflict is right. */
function independenceSentence(passages: readonly FindingPassage[], direction: "supports" | "contradicts"): string {
  const one = new Set(passages.map((item) => item.source.versionId)).size === 1;
  if (direction === "contradicts") {
    return one
      ? "Civiscope has not checked where that page got its information, so the conflict alone does not show which one is right."
      : "Civiscope has not checked where these pages got their information, so the conflict alone does not show which side is right.";
  }
  return one
    ? "Civiscope has not checked whether that page is independent of the article, so this is not independent confirmation."
    : "Civiscope has not checked whether these pages are independent of the article or of each other, so this is not independent confirmation.";
}

function capitalize(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** "{who} states the same thing", attributed to the rules or to the model up front. */
function matchSentence(basis: FindingBasis | null, who: string, count: number, verb: { one: string; many: string }): string {
  const does = count === 1 ? verb.one : verb.many;
  if (basis === "model") {
    return `According to a language model, ${who} ${does}. No exact rule made this match, so read the passage before relying on it.`;
  }
  if (basis === "rules_and_model") {
    return `${capitalize(who)} ${does}. Civiscope's exact rules matched some of these passages and a language model the others, which are marked Model-assisted.`;
  }
  return `${capitalize(who)} ${does}, matched by Civiscope's exact comparison rules.`;
}

function copiesPhrase(repeated: readonly FindingPassage[]): string {
  const kinds = new Set(repeated.map((item) => item.independence));
  const parts: string[] = [];
  if (kinds.has("copy_of_story")) parts.push("pages that carry the same story");
  if (kinds.has("repeated_wording")) parts.push("pages that repeat its wording");
  if (kinds.has("reports_claim")) parts.push("pages that report someone making the claim");
  if (kinds.has("from_article")) parts.push("the article itself");
  return parts.length > 0 ? listHosts(parts) : "pages that carry the same story";
}

/**
 * The comparison abstained but kept passages that point somewhere: support and contradiction
 * together, or a passage whose own statements disagree. Say why and show every side.
 */
function abstainedInterpretation(passages: {
  supporting: readonly FindingPassage[];
  conflicting: readonly FindingPassage[];
  repeated: readonly FindingPassage[];
  disagreeing: readonly FindingPassage[];
}): string {
  const { supporting, conflicting, repeated, disagreeing } = passages;
  const why =
    disagreeing.length > 0
      ? "A saved passage holds statements that disagree with each other"
      : "Saved passages point in different directions";
  const shown: string[] = [];
  if (supporting.length > 0) {
    shown.push(`${plural(supporting.length, "passage")} that ${supporting.length === 1 ? "states" : "state"} the same thing`);
  }
  if (conflicting.length > 0) {
    shown.push(`${plural(conflicting.length, "passage")} that ${conflicting.length === 1 ? "contradicts" : "contradict"} it`);
  }
  if (disagreeing.length > 0) {
    shown.push(disagreeing.length === 1 ? "the passage whose statements disagree" : "the passages whose statements disagree");
  }
  const model = [...supporting, ...conflicting].some((item) => item.origin === "model")
    ? " Matches marked Model-assisted were made by a language model."
    : "";
  const copies = repeated.length > 0 ? ` Related passages on ${copiesPhrase(repeated)} do not count.` : "";
  const count = supporting.length + conflicting.length + disagreeing.length;
  const read = count === 1 ? "Read it before relying on this claim." : "Read them together before relying on any of them.";
  return `${why}, so the comparison left this claim unsettled. The card shows ${listHosts(shown)}. ${read}${model}${copies}`;
}

function interpret(
  stance: ClaimStance,
  basis: FindingBasis | null,
  passages: {
    supporting: readonly FindingPassage[];
    conflicting: readonly FindingPassage[];
    repeated: readonly FindingPassage[];
    disagreeing: readonly FindingPassage[];
  },
  readElsewhere: number,
  comparisonReason: string
): string {
  const { supporting, conflicting, repeated, disagreeing } = passages;
  if (stance === "unresolved" && supporting.length + conflicting.length + disagreeing.length > 0) {
    return abstainedInterpretation(passages);
  }
  if (stance === "mixed") {
    return [
      `Saved pages disagree: ${plural(supporting.length, "passage")} support this claim and ${plural(conflicting.length, "passage")} contradict it.`,
      basis === "model"
        ? "A language model made these matches, not an exact rule."
        : basis === "rules_and_model"
          ? "Exact rules made some of these matches and a language model the others, which are marked Model-assisted."
          : "Civiscope's exact comparison rules made these matches.",
      "Read both sides: a disagreement can come from a different date, scope or definition.",
    ].join(" ");
  }
  if (stance === "conflicting") {
    const { phrase, count } = sourcesPhrase(conflicting);
    return [
      matchSentence(basis, phrase, count, { one: "says something incompatible with this claim", many: "say something incompatible with this claim" }),
      "A conflict can also mean the two passages measure different things, so compare them yourself.",
      independenceSentence(conflicting, "contradicts"),
    ].join(" ");
  }
  if (stance === "supporting") {
    const { phrase, count } = sourcesPhrase(supporting);
    return [
      matchSentence(basis, phrase, count, { one: "states the same thing", many: "state the same thing" }),
      independenceSentence(supporting, "supports"),
    ].join(" ");
  }
  if (stance === "repeated_only") {
    return `The only related passages Civiscope found are on ${copiesPhrase(repeated)}. They cannot confirm or contradict it, and no other saved page was read for it.`;
  }
  if (comparisonReason === "conflicting_evidence") return CONFLICTING_WITHIN_PASSAGE;
  if (readElsewhere === 0) {
    return "Civiscope found no passage on another saved page close enough to compare with this claim.";
  }
  const copies = repeated.length > 0 ? ` Related passages on ${copiesPhrase(repeated)} do not count.` : "";
  return `Civiscope read ${plural(readElsewhere, "passage")} on other saved pages, but none was close enough to support or contradict this claim.${copies}`;
}

const STANCE_ORDER: Record<ClaimStance, number> = {
  conflicting: 0,
  mixed: 1,
  supporting: 2,
  repeated_only: 3,
  unresolved: 4,
};

/** Stances that count as a finding in the tiles and the headline. */
const SETTLED: ReadonlySet<ClaimStance> = new Set(["conflicting", "mixed", "supporting"]);

const BASIS_ORDER: Record<string, number> = { rules: 0, rules_and_model: 1, model: 2, none: 3 };

export function buildClaimFinding(
  entry: ClaimComparisonEntry,
  resolve: SourceResolver,
  requestsById: ReadonlyMap<string, EvidenceRequestView>
): ClaimFinding {
  const claimPage = entry.claimSpan?.artifact_version_id ?? null;
  const supporting: FindingPassage[] = [];
  const conflicting: FindingPassage[] = [];
  const repeated: FindingPassage[] = [];
  const disagreeing: FindingPassage[] = [];
  let readWithoutFinding = 0;
  let readElsewhere = 0;
  for (const item of entry.evidence) {
    if (item.relationship === "insufficient") {
      readWithoutFinding += 1;
      if (independenceOf(item, claimPage) === "not_checked") readElsewhere += 1;
    }
    const passage = passageFor(item, claimPage, resolve);
    if (!passage) continue;
    if (passage.relationship === "supports") supporting.push(passage);
    else if (passage.relationship === "contradicts") conflicting.push(passage);
    else if (passage.relationship === "disagrees") disagreeing.push(passage);
    else repeated.push(passage);
  }

  // The row's status decides first: when the comparison abstains, the claim is not settled
  // even if some passages point one way. The passages stay on the card so both sides can be read.
  // "Repeated only" means copies were all there was: once another page was read for the claim
  // without a finding, the claim is unresolved rather than merely repeated.
  const decided = entry.status !== "abstains";
  let stance: ClaimStance;
  if (decided && supporting.length > 0 && conflicting.length > 0) stance = "mixed";
  else if (decided && conflicting.length > 0) stance = "conflicting";
  else if (decided && supporting.length > 0) stance = "supporting";
  else if (
    repeated.length > 0 &&
    supporting.length + conflicting.length + disagreeing.length === 0 &&
    readElsewhere === 0 &&
    entry.reason !== "conflicting_evidence"
  ) {
    stance = "repeated_only";
  } else stance = "unresolved";

  const basis = basisOf([...supporting, ...conflicting]);
  const listed = entry.requestId ? requestsById.get(entry.requestId) ?? null : null;
  const request: ClaimRequestState | null = entry.requestId
    ? {
        id: entry.requestId,
        gap: listed?.gap ?? "unknown",
        listed: Boolean(listed),
        candidateSources: (listed?.candidate?.sources ?? []).map((source) => resolve(source.versionId)),
        candidateNotCollected: listed?.candidate?.notCollectedCount ?? 0,
      }
    : null;

  return {
    claimId: entry.claimId,
    claimText: entry.claimText,
    claimSpan: entry.claimSpan,
    comparisonStatus: entry.status,
    comparisonReason: entry.reason,
    stance,
    basis,
    supporting,
    conflicting,
    repeated,
    disagreeing,
    passagesReadWithoutFinding: readWithoutFinding,
    otherPagesReadWithoutFinding: readElsewhere,
    interpretation: interpret(stance, basis, { supporting, conflicting, repeated, disagreeing }, readElsewhere, entry.reason),
    request,
  };
}

function profileOf(bundle: Pick<ParsedLiveBundle, "comparisonProfile" | "claimComparisons">): FindingsProfile {
  const profile = bundle.comparisonProfile;
  if (profile?.requested === "semantic" && profile.used === "deterministic") return "semantic_fallback";
  if (profile?.used === "semantic") return "semantic";
  if (bundle.claimComparisons?.method.name === "civiscope-semantic-claim-comparison") return "semantic";
  if (bundle.claimComparisons) return "deterministic";
  return "none";
}

/** Pages reached out of pages tried, grouped by why the rest were not (adapted from #185). */
export function buildFindingsCoverage(
  bundle: Pick<ParsedLiveBundle, "acquisitions" | "stopReason" | "artifactsById" | "seedUrl">
): FindingsCoverage {
  const gaps = new Map<string, number>();
  for (const item of bundle.acquisitions as readonly LiveAcquisitionItem[]) {
    if (item.fetchStatus !== "fetched") gaps.set(item.fetchStatus, (gaps.get(item.fetchStatus) ?? 0) + 1);
  }
  const notReached = [...gaps]
    .map(([fetchStatus, count]) => ({ fetchStatus, count, label: coverageGapLabel({ fetchStatus, count }) }))
    .sort((a, b) => b.count - a.count || a.fetchStatus.localeCompare(b.fetchStatus));
  const artifacts = Object.values(bundle.artifactsById);
  const publishers = [...new Set(artifacts.map((artifact) => hostOf(artifact.source_url)))].sort();
  const submitted = findSubmittedArtifact(bundle);
  return {
    attempted: bundle.acquisitions.length,
    reached: bundle.acquisitions.length - notReached.reduce((sum, gap) => sum + gap.count, 0),
    notReached,
    stoppedEarly: EARLY_STOPS.has(bundle.stopReason),
    stopReason: bundle.stopReason,
    stopNote: STOP_REASON_NOTES[bundle.stopReason] ?? null,
    savedPages: artifacts.length,
    otherSavedPages: artifacts.length - (submitted ? 1 : 0),
    publishers,
    singlePublisher: artifacts.length > 1 && publishers.length === 1,
  };
}

function caveatsFor(coverage: FindingsCoverage, profile: FindingsProfile, modelMatches: boolean, includeCollection: boolean): string[] {
  const caveats: string[] = [];
  if (includeCollection) {
    if (coverage.stopNote) caveats.push(coverage.stopNote);
    const missing = coverage.notReached.reduce((sum, gap) => sum + gap.count, 0);
    if (missing > 0) {
      caveats.push(
        `${plural(missing, "linked page")} could not be saved (${coverage.notReached.map((gap) => gap.label).join(", ")}).`
      );
    }
  }
  if (coverage.singlePublisher) {
    caveats.push(
      `All ${coverage.savedPages} saved pages come from one publisher (${coverage.publishers[0]}). Pages from one publisher do not confirm each other.`
    );
  }
  if (profile === "semantic_fallback") {
    caveats.push("The language-model reader was unavailable for this version, so only exact rules compared the claims.");
  } else if (profile === "semantic" && modelMatches) {
    caveats.push("Some matches were made by a language model. They are marked Model-assisted and can be wrong.");
  }
  return caveats;
}

function headlineFor(state: FindingsState, counts: FindingsCounts, coverage: FindingsCoverage): string {
  if (state === "unavailable") {
    return "Civiscope could not analyse this version, so it has nothing to report about the article's claims yet.";
  }
  if (state === "not_compared") {
    return "Civiscope saved pages for this version but did not compare any of the article's claims with them.";
  }
  const pages = plural(coverage.otherSavedPages, "other saved page");
  if (state === "insufficient") {
    const settled =
      counts.passagesDisagree > 0
        ? `None of them is settled by the saved passages yet: for ${plural(counts.passagesDisagree, "claim")} they point in different directions, and both sides are shown.`
        : "None of them is supported or contradicted by a saved passage yet.";
    return `Civiscope compared ${plural(counts.compared, "claim")} from this article with ${pages}. ${settled} That is not a sign the article is right or wrong: the evidence collected so far does not settle it.`;
  }
  const parts: string[] = [];
  if (counts.conflicting + counts.mixed > 0) {
    parts.push(`${plural(counts.conflicting + counts.mixed, "claim")} with a conflicting passage`);
  }
  if (counts.supporting > 0) parts.push(`${plural(counts.supporting, "claim")} with a supporting passage`);
  const unsettled = counts.repeatedOnly + counts.unresolved;
  if (unsettled > 0) {
    parts.push(
      counts.passagesDisagree > 0
        ? `${unsettled} not settled (${counts.passagesDisagree} where the saved passages disagree)`
        : `${unsettled} not settled`
    );
  }
  return `Civiscope compared ${plural(counts.compared, "claim")} from this article with ${pages}: ${listHosts(parts)}. These are findings about individual claims, not a verdict on the article, and no source's independence has been checked.`;
}

export function buildCitizenFindings(bundle: ParsedLiveBundle): CitizenFindings {
  const resolve = sourceResolver(bundle);
  const requestsById = new Map(availableRequests(bundle).map((request) => [request.id, request]));
  const comparisons = bundle.claimComparisons?.comparisons ?? [];
  const indexed = comparisons.map((entry, index) => ({ finding: buildClaimFinding(entry, resolve, requestsById), index }));
  indexed.sort(
    (a, b) =>
      STANCE_ORDER[a.finding.stance] - STANCE_ORDER[b.finding.stance] ||
      BASIS_ORDER[a.finding.basis ?? "none"] - BASIS_ORDER[b.finding.basis ?? "none"] ||
      a.index - b.index
  );
  const claims = indexed.map((item) => item.finding);

  const counts: FindingsCounts = {
    compared: claims.length,
    conflicting: claims.filter((claim) => claim.stance === "conflicting").length,
    mixed: claims.filter((claim) => claim.stance === "mixed").length,
    supporting: claims.filter((claim) => claim.stance === "supporting").length,
    modelOnly: claims.filter((claim) => claim.basis === "model" && SETTLED.has(claim.stance)).length,
    repeatedOnly: claims.filter((claim) => claim.stance === "repeated_only").length,
    unresolved: claims.filter((claim) => claim.stance === "unresolved").length,
    passagesDisagree: claims.filter(
      (claim) => claim.stance === "unresolved" && claim.supporting.length + claim.conflicting.length + claim.disagreeing.length > 0
    ).length,
  };

  const state: FindingsState = !bundle.investigation
    ? "unavailable"
    : claims.length === 0
      ? "not_compared"
      : counts.conflicting + counts.mixed + counts.supporting === 0
        ? "insufficient"
        : "findings";

  const coverage = buildFindingsCoverage(bundle);
  const profile = profileOf(bundle);
  const submitted = findSubmittedArtifact(bundle);

  return {
    method: CITIZEN_FINDINGS_METHOD,
    state,
    article: {
      title: submitted?.title ?? hostOf(bundle.seedUrl),
      host: hostOf(submitted?.source_url ?? bundle.seedUrl),
      url: submitted?.source_url ?? bundle.seedUrl,
      versionId: submitted?.version_id ?? null,
    },
    counts,
    headline: headlineFor(state, counts, coverage),
    claims,
    coverage,
    profile,
    caveats: caveatsFor(
      coverage,
      profile,
      claims.some((claim) => [...claim.supporting, ...claim.conflicting].some((item) => item.origin === "model")),
      bundle.questionFindings === undefined
    ),
  };
}

// ---------------------------------------------------------------------------------------------
// What changed between two published versions.

type RequestComparison = NonNullable<Extract<EvidenceRequestsView, { kind: "available" }>["comparison"]>;
export type RequestChange = RequestComparison["transitions"][number]["change"];

export const REQUEST_CHANGE_LABELS: Record<RequestChange, string> = {
  opened: "New open question",
  unchanged: "Unchanged",
  evidence_changed: "Related saved material changed",
  candidate_received: "Source received, not a verification",
  resolved: "Closed by Civiscope's rules",
  reopened: "Reopened",
  state_changed: "Status changed",
  withdrawn: "No longer asked",
  not_comparable: "Could not be compared",
};

const NOTABLE_CHANGES = new Set<RequestChange>([
  "resolved",
  "reopened",
  "candidate_received",
  "withdrawn",
  "evidence_changed",
  "state_changed",
]);

export type PublishedVersionMeta = {
  submitted_url?: string | null;
  evidence_request_id?: string | null;
  contributed_by?: string | null;
};

export type ClaimStanceChange = {
  claimId: string;
  claimText: string;
  before: ClaimStance | "not_compared";
  after: ClaimStance | "not_compared";
};

export type ContributedSourceOutcome = {
  url: string;
  host: string;
  /** The saved copy in this version, when the source was stored. */
  source: FindingSource | null;
  supports: Array<{ claimId: string; claimText: string; origin: FindingOrigin | null }>;
  contradicts: Array<{ claimId: string; claimText: string; origin: FindingOrigin | null }>;
  /** Claims that quote the page but that the comparison left unsettled (it abstained). */
  unsettled: Array<{ claimId: string; claimText: string }>;
  repeats: number;
  readWithoutFinding: number;
};

export type VersionChanges = {
  version: number;
  previousVersion: number | null;
  /** Whether the previous version's bundle was available for a claim-level comparison. */
  previousCompared: boolean;
  trigger: "initial" | "contribution" | "update";
  contributedBy: string | null;
  submitted: ContributedSourceOutcome | null;
  targetRequest: {
    id: string;
    title: string | null;
    gap: EvidenceRequestView["gap"] | null;
    candidateReceived: boolean;
  } | null;
  addedSources: FindingSource[];
  removedSourceCount: number;
  claimChanges: ClaimStanceChange[];
  requests: {
    comparable: boolean | null;
    notComparableDetail: string | null;
    counts: Partial<Record<RequestChange, number>>;
    notable: Array<{ requestId: string; title: string; change: RequestChange; detail: string }>;
    /** Requests that received a source in this version and are still not closed. */
    receivedStillOpen: string[];
  };
  /** True when nothing a citizen would notice changed in the claims or the questions. */
  noSubstantiveChange: boolean;
};

function findSubmittedSource(bundle: ParsedLiveBundle, url: string): ArtifactVersion | null {
  return (
    Object.values(bundle.artifactsById).find(
      (artifact) => artifact.provenance.requested_url === url || artifact.source_url === url
    ) ?? null
  );
}

function contributedOutcome(
  bundle: ParsedLiveBundle,
  findings: CitizenFindings,
  url: string
): ContributedSourceOutcome {
  const artifact = findSubmittedSource(bundle, url);
  const resolve = sourceResolver(bundle);
  const outcome: ContributedSourceOutcome = {
    url,
    host: hostOf(url),
    source: artifact ? resolve(artifact.version_id) : null,
    supports: [],
    contradicts: [],
    unsettled: [],
    repeats: 0,
    readWithoutFinding: 0,
  };
  if (!artifact) return outcome;
  for (const claim of findings.claims) {
    const on = (items: readonly FindingPassage[]) => items.filter((item) => item.source.versionId === artifact.version_id);
    const supports = on(claim.supporting);
    const contradicts = on(claim.conflicting);
    outcome.repeats += on(claim.repeated).length;
    if (!SETTLED.has(claim.stance)) {
      if (supports.length + contradicts.length + on(claim.disagreeing).length > 0) {
        outcome.unsettled.push({ claimId: claim.claimId, claimText: claim.claimText });
      }
      continue;
    }
    if (supports.length > 0) {
      outcome.supports.push({ claimId: claim.claimId, claimText: claim.claimText, origin: basisOrigin(supports) });
    }
    if (contradicts.length > 0) {
      outcome.contradicts.push({ claimId: claim.claimId, claimText: claim.claimText, origin: basisOrigin(contradicts) });
    }
  }
  for (const entry of bundle.claimComparisons?.comparisons ?? []) {
    outcome.readWithoutFinding += entry.evidence.filter(
      (item) => item.relationship === "insufficient" && item.span.artifact_version_id === artifact.version_id
    ).length;
  }
  return outcome;
}

function basisOrigin(passages: readonly FindingPassage[]): FindingOrigin | null {
  if (passages.some((item) => item.origin === "rule")) return "rule";
  if (passages.some((item) => item.origin === "model")) return "model";
  return null;
}

export function buildVersionChanges(input: {
  version: number;
  current: ParsedLiveBundle;
  previous: ParsedLiveBundle | null;
  published: PublishedVersionMeta | null;
}): VersionChanges {
  const { version, current, previous, published } = input;
  const currentFindings = buildCitizenFindings(current);
  const previousFindings = previous ? buildCitizenFindings(previous) : null;
  const currentRequests = availableRequests(current);
  const previousRequests = previous ? availableRequests(previous) : [];
  const titleOf = (id: string) =>
    currentRequests.find((request) => request.id === id)?.title ??
    previousRequests.find((request) => request.id === id)?.title ??
    null;

  const submittedUrl = published?.submitted_url ?? null;
  const requestId = published?.evidence_request_id ?? null;
  const trigger: VersionChanges["trigger"] = version <= 1 && !submittedUrl ? "initial" : submittedUrl ? "contribution" : "update";

  const targetListed = requestId ? currentRequests.find((request) => request.id === requestId) ?? null : null;

  const addedSources: FindingSource[] = [];
  let removedSourceCount = 0;
  const claimChanges: ClaimStanceChange[] = [];
  if (previous && previousFindings) {
    const resolve = sourceResolver(current);
    for (const id of Object.keys(current.artifactsById)) {
      if (!previous.artifactsById[id]) addedSources.push(resolve(id));
    }
    removedSourceCount = Object.keys(previous.artifactsById).filter((id) => !current.artifactsById[id]).length;
    const before = new Map(previousFindings.claims.map((claim) => [claim.claimId, claim]));
    const after = new Map(currentFindings.claims.map((claim) => [claim.claimId, claim]));
    for (const claim of currentFindings.claims) {
      const older = before.get(claim.claimId);
      if (!older) {
        claimChanges.push({ claimId: claim.claimId, claimText: claim.claimText, before: "not_compared", after: claim.stance });
      } else if (older.stance !== claim.stance) {
        claimChanges.push({ claimId: claim.claimId, claimText: claim.claimText, before: older.stance, after: claim.stance });
      }
    }
    for (const claim of previousFindings.claims) {
      if (!after.has(claim.claimId)) {
        claimChanges.push({ claimId: claim.claimId, claimText: claim.claimText, before: claim.stance, after: "not_compared" });
      }
    }
    claimChanges.sort((a, b) => stanceRank(a.after) - stanceRank(b.after));
  }

  const comparison = current.evidenceRequests?.kind === "available" ? current.evidenceRequests.comparison : null;
  const counts: Partial<Record<RequestChange, number>> = {};
  const notable: VersionChanges["requests"]["notable"] = [];
  let notComparableDetail: string | null = null;
  for (const transition of comparison?.transitions ?? []) {
    counts[transition.change] = (counts[transition.change] ?? 0) + 1;
    if (transition.change === "not_comparable") notComparableDetail ??= transition.detail;
    if (NOTABLE_CHANGES.has(transition.change)) {
      notable.push({
        requestId: transition.id,
        title: titleOf(transition.id) ?? transition.kind.replaceAll("_", " "),
        change: transition.change,
        detail: transition.detail,
      });
    }
  }

  // Candidate receipt is read from the request lists themselves, so it is reported even when the
  // engine could not compare the two request lists.
  const receivedStillOpen: string[] = [];
  for (const request of currentRequests) {
    if (!request.candidate || request.gap === "resolved") continue;
    const older = previousRequests.find((item) => item.id === request.id);
    const newlyReceived = previous
      ? !older?.candidate || older.candidate.sources.length < request.candidate.sources.length
      : comparison?.transitions.some((item) => item.id === request.id && item.change === "candidate_received") ?? false;
    if (newlyReceived) receivedStillOpen.push(request.id);
  }

  const submitted = submittedUrl ? contributedOutcome(current, currentFindings, submittedUrl) : null;
  const substantive =
    addedSources.length > 0 ||
    removedSourceCount > 0 ||
    claimChanges.length > 0 ||
    notable.length > 0 ||
    (counts.opened ?? 0) > 0 ||
    receivedStillOpen.length > 0;

  return {
    version,
    previousVersion: version > 1 ? version - 1 : null,
    previousCompared: Boolean(previous),
    trigger,
    contributedBy: published?.contributed_by ?? null,
    submitted,
    targetRequest: requestId
      ? {
          id: requestId,
          title: titleOf(requestId),
          gap: targetListed?.gap ?? null,
          candidateReceived: Boolean(targetListed?.candidate),
        }
      : null,
    addedSources,
    removedSourceCount,
    claimChanges,
    requests: {
      comparable: comparison ? comparison.comparable : null,
      notComparableDetail: comparison && !comparison.comparable ? notComparableDetail : null,
      counts,
      notable,
      receivedStillOpen,
    },
    noSubstantiveChange: version > 1 && Boolean(previous) && !substantive,
  };
}

function stanceRank(stance: ClaimStance | "not_compared"): number {
  return stance === "not_compared" ? 5 : STANCE_ORDER[stance];
}

export const STANCE_CHANGE_LABELS: Record<ClaimStance | "not_compared", string> = {
  ...FINDING_STANCE_LABELS,
  not_compared: "Not compared",
};
