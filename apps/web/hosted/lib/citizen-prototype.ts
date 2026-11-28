import type { JobStatus } from "@/lib/receipt-types";
import type { Investigation } from "./catalog-contract";
import type { ReceiptIncorporation } from "./workspace-client";

export type CitizenWork = "real" | "synthetic";
export type CitizenLocale = "en" | "fr";

export type CitizenProfile = {
  id: string;
  displayName: string;
  handle: string;
  email: string;
  emailVerified: boolean;
  locale: CitizenLocale;
  termsVersion: string;
  authProviders: ("password" | "google.com")[];
  memberSince: string;
  locality: string;
  accountTier: "citizen";
  notifications: {
    receiptUpdates: boolean;
    evidenceRequests: boolean;
    versionPublications: boolean;
    correctionOutcomes: boolean;
  };
};

export type PublicCitizenInvestigation = {
  id: string;
  slug: string;
  title: string;
  question: string;
  collectionId: string;
  work: CitizenWork;
  authorHandle: string;
  ownedByCurrentUser: boolean;
  versionNumber: number;
  sourceCount: number;
  openGapCount: number;
  aiSuggestionsPending: number;
  updatedAt: string;
  dataOrigin: "catalog" | "fixture";
};

export type AiSuggestionReviewItem = {
  id: string;
  investigationId: string;
  investigationTitle: string;
  versionSequence: number;
  relationshipKind: "topical_similarity" | "same_assertion" | "opposing_stance";
  fromSourceTitle: string;
  toSourceTitle: string;
  excerpt: string;
  method: string;
  status: "pending" | "rejected" | "confirmed_useful";
  reviewerNote?: string;
  canReviewSelfConflict: boolean;
  source: "fixture";
};

export type CitizenNotification = {
  id: string;
  occurredAt: string;
  kind: "receipt" | "request" | "investigation" | "review";
  title: string;
  body: string;
  read: boolean;
  receiptId?: string;
  source: "fixture";
};

export type CitizenReceipt = {
  receipt_id: string;
  investigation_id: string;
  investigationTitle: string;
  kind: "report" | "contribution";
  status: JobStatus;
  work: CitizenWork;
  collection_id: string;
  submittedUrl: string;
  note: string | null;
  storedSourcesCount: number;
  created_at: string;
  incorporation: ReceiptIncorporation;
  source: "fixture";
};

export type CitizenActivityItem = {
  id: string;
  occurredAt: string;
  category: "report" | "contribution" | "incorporation" | "request" | "review";
  title: string;
  summary: string;
  statusLabel: string;
  statusTone: "info" | "ok" | "warn" | "observed" | "neutral";
  receiptId?: string;
  caseHref?: string;
  source: "fixture";
};

export type DiscoveryEvidenceRequest = {
  id: string;
  publicRef: string | null;
  title: string;
  kind: string;
  gap: "open" | "resolved" | "unknown";
  whyNeeded: string;
  sourceGuidance: string;
  investigationTitle: string;
  investigationSlug: string | null;
  collectionId: string;
  work: CitizenWork;
  dataOrigin: "catalog" | "fixture";
};

export type CitizenCollectionOption = {
  collection_id: string;
  label: string;
  work: CitizenWork;
  policyNote: string;
  exampleUrl: string;
};

export const CURRENT_TERMS_VERSION = "2026-12-01";

export const CITIZEN_COLLECTIONS: readonly CitizenCollectionOption[] = [
  {
    collection_id: "govuk-news",
    label: "GOV.UK news & speeches",
    work: "real",
    policyNote: "Approved public GOV.UK news story and speech URLs.",
    exampleUrl: "https://www.gov.uk/government/news/example-notice",
  },
  {
    collection_id: "public-civic-web",
    label: "Public civic notices (planned)",
    work: "real",
    policyNote: "Planned public-domain civic source policy with bounded collector budgets.",
    exampleUrl: "https://www.service-public.fr/particuliers/actualites/example",
  },
  {
    collection_id: "rehearsal-fixture",
    label: "Synthetic water-notice dossier",
    work: "synthetic",
    policyNote: "Synthetic demonstration corpus; kept visibly separate from live dossiers.",
    exampleUrl: "http://checkpoint.example/water-notice.html",
  },
] as const;

export const FIXTURE_CITIZEN_VERIFIED: CitizenProfile = {
  id: "cit_019a7f10-4b2c-7e81-a910-000000000001",
  displayName: "Camille Laurent",
  handle: "c.laurent",
  email: "Verified email (local fixture)",
  emailVerified: true,
  locale: "en",
  termsVersion: CURRENT_TERMS_VERSION,
  authProviders: ["password", "google.com"],
  memberSince: "2026-11-18T09:15:00Z",
  locality: "Grenoble, France",
  accountTier: "citizen",
  notifications: {
    receiptUpdates: true,
    evidenceRequests: true,
    versionPublications: true,
    correctionOutcomes: true,
  },
};

export const FIXTURE_CITIZEN_UNVERIFIED: CitizenProfile = {
  id: "cit_019a7f10-4b2c-7e81-a910-000000000002",
  displayName: "Nadia Benali",
  handle: "n.benali",
  email: "Unverified email (local fixture)",
  emailVerified: false,
  locale: "fr",
  termsVersion: CURRENT_TERMS_VERSION,
  authProviders: ["password"],
  memberSince: "2026-11-26T13:40:00Z",
  locality: "Lyon, France",
  accountTier: "citizen",
  notifications: {
    receiptUpdates: true,
    evidenceRequests: false,
    versionPublications: false,
    correctionOutcomes: true,
  },
};

export const FIXTURE_INVESTIGATIONS: readonly PublicCitizenInvestigation[] = [
  {
    id: "10000000-0000-4000-8000-000000000101",
    slug: "municipal-water-sampling-notice",
    title: "Municipal water-sampling notice timeline",
    question: "Did the public water notice accurately cite the municipal sampling laboratory protocol and dates?",
    collectionId: "rehearsal-fixture",
    work: "synthetic",
    authorHandle: "c.laurent",
    ownedByCurrentUser: true,
    versionNumber: 2,
    sourceCount: 4,
    openGapCount: 1,
    aiSuggestionsPending: 0,
    updatedAt: "2026-11-24T11:20:00Z",
    dataOrigin: "fixture",
  },
  {
    id: "10000000-0000-4000-8000-000000000102",
    slug: "drought-relief-announcement-followup",
    title: "Drought relief announcement and agency follow-up",
    question: "How do regional reservoir baseline figures compare between the initial statement and agency bulletins?",
    collectionId: "govuk-news",
    work: "real",
    authorHandle: "m.dubois",
    ownedByCurrentUser: false,
    versionNumber: 3,
    sourceCount: 6,
    openGapCount: 1,
    aiSuggestionsPending: 2,
    updatedAt: "2026-11-25T16:45:00Z",
    dataOrigin: "fixture",
  },
  {
    id: "10000000-0000-4000-8000-000000000103",
    slug: "regional-rail-fares-statement",
    title: "Public transit fare adjustment statement",
    question: "Does the regional rail fare press release link back to the original public consultation document?",
    collectionId: "govuk-news",
    work: "real",
    authorHandle: "c.laurent",
    ownedByCurrentUser: true,
    versionNumber: 1,
    sourceCount: 2,
    openGapCount: 1,
    aiSuggestionsPending: 1,
    updatedAt: "2026-11-26T14:05:00Z",
    dataOrigin: "fixture",
  },
  {
    id: "10000000-0000-4000-8000-000000000104",
    slug: "school-air-quality-sensor-rollout",
    title: "Municipal school air-quality sensor procurement timeline",
    question: "Were the published installation counts consistent across city press releases and council minutes?",
    collectionId: "public-civic-web",
    work: "real",
    authorHandle: "s.khelifi",
    ownedByCurrentUser: false,
    versionNumber: 2,
    sourceCount: 5,
    openGapCount: 2,
    aiSuggestionsPending: 1,
    updatedAt: "2026-11-25T09:30:00Z",
    dataOrigin: "fixture",
  },
] as const;

export const FIXTURE_AI_SUGGESTIONS: readonly AiSuggestionReviewItem[] = [
  {
    id: "rel_fixture_0001",
    investigationId: "10000000-0000-4000-8000-000000000102",
    investigationTitle: "Drought relief announcement and agency follow-up",
    versionSequence: 3,
    relationshipKind: "opposing_stance",
    fromSourceTitle: "Regional Drought Relief Press Notice (Nov 2026)",
    toSourceTitle: "Environment Agency Reservoir Bulletin (Oct 2026)",
    excerpt: "Suggested opposing stance between 'storage levels stabilized' and 'southern basins remain below seasonal average'.",
    method: "nli-stance-v1 (machine_inferred)",
    status: "pending",
    canReviewSelfConflict: false,
    source: "fixture",
  },
  {
    id: "rel_fixture_0002",
    investigationId: "10000000-0000-4000-8000-000000000104",
    investigationTitle: "Municipal school air-quality sensor procurement timeline",
    versionSequence: 2,
    relationshipKind: "same_assertion",
    fromSourceTitle: "City Hall Press Brief on Classroom Sensors",
    toSourceTitle: "Regional Education Board Summary",
    excerpt: "Both passages reference 140 classrooms equipped, though the reporting windows differ by one quarter.",
    method: "passage-claim-matcher-v1 (machine_inferred)",
    status: "pending",
    canReviewSelfConflict: false,
    source: "fixture",
  },
  {
    id: "rel_fixture_0003",
    investigationId: "10000000-0000-4000-8000-000000000101",
    investigationTitle: "Municipal water-sampling notice timeline",
    versionSequence: 2,
    relationshipKind: "topical_similarity",
    fromSourceTitle: "Municipal Water Notice",
    toSourceTitle: "Water Supply Denial Statement",
    excerpt: "Self-review guard: you contributed one of the affected inputs in this relationship, so an independent citizen must review it.",
    method: "bm25-lexical-v1 (machine_inferred)",
    status: "pending",
    canReviewSelfConflict: true,
    source: "fixture",
  },
] as const;

export const FIXTURE_NOTIFICATIONS: readonly CitizenNotification[] = [
  {
    id: "notif-01",
    occurredAt: "2026-11-26T14:06:00Z",
    kind: "receipt",
    title: "Collection started for your investigation",
    body: "Bounded collector is fetching sources for 'Public transit fare adjustment statement'.",
    read: false,
    receiptId: "40000000-0000-4000-8000-000000000103",
    source: "fixture",
  },
  {
    id: "notif-02",
    occurredAt: "2026-11-25T17:10:00Z",
    kind: "investigation",
    title: "New AI suggestions ready for citizen review",
    body: "Drought relief announcement (V3) has 2 machine-inferred relationships awaiting independent review.",
    read: false,
    source: "fixture",
  },
  {
    id: "notif-03",
    occurredAt: "2026-11-25T16:48:00Z",
    kind: "receipt",
    title: "Contribution stored (2 sources)",
    body: "Your evidence contribution for 'Drought relief announcement' is waiting for the next investigation update.",
    read: true,
    receiptId: "40000000-0000-4000-8000-000000000102",
    source: "fixture",
  },
  {
    id: "notif-04",
    occurredAt: "2026-11-24T11:25:00Z",
    kind: "review",
    title: "Report included in V2",
    body: "Your synthetic water-notice report was incorporated into V2. Inclusion does not verify claims.",
    read: true,
    receiptId: "40000000-0000-4000-8000-000000000101",
    source: "fixture",
  },
] as const;

export const FIXTURE_RECEIPTS: readonly CitizenReceipt[] = [
  {
    receipt_id: "40000000-0000-4000-8000-000000000101",
    investigation_id: "10000000-0000-4000-8000-000000000101",
    investigationTitle: "Municipal water-sampling notice timeline",
    kind: "report",
    status: "succeeded",
    work: "synthetic",
    collection_id: "rehearsal-fixture",
    submittedUrl: "http://checkpoint.example/water-notice.html",
    note: "Initial public notice cites a sampling lab report without linking to the laboratory methodology page.",
    storedSourcesCount: 4,
    created_at: "2026-11-24T10:12:00Z",
    incorporation: {
      investigation_id: "10000000-0000-4000-8000-000000000101",
      state: "included",
      addresses_request: false,
      reader: null,
    },
    source: "fixture",
  },
  {
    receipt_id: "40000000-0000-4000-8000-000000000102",
    investigation_id: "10000000-0000-4000-8000-000000000102",
    investigationTitle: "Drought relief announcement and agency follow-up",
    kind: "contribution",
    status: "succeeded",
    work: "real",
    collection_id: "govuk-news",
    submittedUrl: "https://www.gov.uk/government/news/drought-response-update-2026",
    note: "Follow-up press notice with the regional reservoir figures referenced in the open request.",
    storedSourcesCount: 2,
    created_at: "2026-11-25T16:45:00Z",
    incorporation: {
      investigation_id: "10000000-0000-4000-8000-000000000102",
      state: "pending",
      addresses_request: true,
      reader: null,
    },
    source: "fixture",
  },
  {
    receipt_id: "40000000-0000-4000-8000-000000000103",
    investigation_id: "10000000-0000-4000-8000-000000000103",
    investigationTitle: "Public transit fare adjustment statement",
    kind: "report",
    status: "running",
    work: "real",
    collection_id: "govuk-news",
    submittedUrl: "https://www.gov.uk/government/news/regional-rail-fares-statement",
    note: "Submitted to check whether the press release links back to the original consultation document.",
    storedSourcesCount: 0,
    created_at: "2026-11-26T14:05:00Z",
    incorporation: {
      investigation_id: "10000000-0000-4000-8000-000000000103",
      state: "collecting",
      addresses_request: false,
      reader: null,
    },
    source: "fixture",
  },
] as const;

export const FIXTURE_ACTIVITY: readonly CitizenActivityItem[] = [
  {
    id: "act-01",
    occurredAt: "2026-11-26T14:05:00Z",
    category: "report",
    title: "Collection started for your new investigation",
    summary: "Bounded collector is fetching the submitted GOV.UK statement within the collection budget.",
    statusLabel: "Collecting",
    statusTone: "info",
    receiptId: "40000000-0000-4000-8000-000000000103",
    source: "fixture",
  },
  {
    id: "act-02",
    occurredAt: "2026-11-25T16:48:00Z",
    category: "contribution",
    title: "Contribution collected and waiting for incorporation",
    summary: "Your follow-up URL was stored (2 sources). Waiting for the next investigation update.",
    statusLabel: "Pending incorporation",
    statusTone: "warn",
    receiptId: "40000000-0000-4000-8000-000000000102",
    source: "fixture",
  },
  {
    id: "act-03",
    occurredAt: "2026-11-24T11:20:00Z",
    category: "incorporation",
    title: "Investigation V2 published with your report",
    summary: "Your synthetic water-notice report was included in the investigation record. Inclusion does not verify claims.",
    statusLabel: "Included",
    statusTone: "ok",
    receiptId: "40000000-0000-4000-8000-000000000101",
    source: "fixture",
  },
  {
    id: "act-04",
    occurredAt: "2026-11-23T09:00:00Z",
    category: "request",
    title: "New open evidence request on a followed investigation",
    summary: "Missing primary sampling method document for the water-notice synthetic dossier.",
    statusLabel: "Gap open",
    statusTone: "warn",
    caseHref: "/cases",
    source: "fixture",
  },
] as const;

export const FIXTURE_EVIDENCE_REQUESTS: readonly DiscoveryEvidenceRequest[] = [
  {
    id: "erq_fixture_sampling_method_01",
    publicRef: "prq_fixture7a2b3c4d5e6f7g2h3j",
    title: "Locate primary laboratory sampling methodology",
    kind: "missing_primary_source",
    gap: "open",
    whyNeeded: "Two collected notices summarize test thresholds without linking to the underlying laboratory protocol or sampling dates.",
    sourceGuidance: "Public agency or municipal lab publication URL within the approved collection policy.",
    investigationTitle: "Municipal water-sampling notice timeline",
    investigationSlug: null,
    collectionId: "rehearsal-fixture",
    work: "synthetic",
    dataOrigin: "fixture",
  },
  {
    id: "erq_fixture_drought_figures_02",
    publicRef: "prq_fixture4k5m6n7p2q3r4s5t6u",
    title: "Corroborate regional reservoir baseline figures",
    kind: "insufficient_independent_corroboration",
    gap: "open",
    whyNeeded: "Current version relies on one publisher's press summary; an independent public agency bulletin is needed to check baseline dates.",
    sourceGuidance: "Official GOV.UK agency bulletin or published environmental monitoring page.",
    investigationTitle: "Drought relief announcement and agency follow-up",
    investigationSlug: null,
    collectionId: "govuk-news",
    work: "real",
    dataOrigin: "fixture",
  },
  {
    id: "erq_fixture_school_sensors_03",
    publicRef: "prq_fixture8h9j2k3m4n5p6q7r8s",
    title: "Verify municipal council minutes for classroom sensor rollout",
    kind: "conflicting_publication_date",
    gap: "open",
    whyNeeded: "Press brief and education board summary cite different quarters for the 140-classroom milestone.",
    sourceGuidance: "Public council minutes or procurement notice URL.",
    investigationTitle: "Municipal school air-quality sensor procurement timeline",
    investigationSlug: null,
    collectionId: "public-civic-web",
    work: "real",
    dataOrigin: "fixture",
  },
  {
    id: "erq_fixture_retraction_date_04",
    publicRef: "prq_fixture9v2w3x4y5z6a7b2c3d",
    title: "Verify archived correction notice publication timestamp",
    kind: "conflicting_publication_date",
    gap: "resolved",
    whyNeeded: "A prior version lacked the publication date of the amended municipal statement.",
    sourceGuidance: "Resolved in the latest version after an archived notice URL was incorporated.",
    investigationTitle: "Municipal water-sampling notice timeline",
    investigationSlug: null,
    collectionId: "rehearsal-fixture",
    work: "synthetic",
    dataOrigin: "fixture",
  },
] as const;

const CATALOG_REQUEST_COPY: Record<
  "missing_primary_source" | "inaccessible_document" | "conflicting_publication_date" | "insufficient_independent_corroboration",
  { title: string; whyNeeded: string }
> = {
  missing_primary_source: {
    title: "Locate missing primary source",
    whyNeeded: "Collected pages reference a primary notice or document that is not yet stored in this version.",
  },
  inaccessible_document: {
    title: "Locate accessible copy of referenced document",
    whyNeeded: "A referenced source could not be collected within the current public acquisition boundary.",
  },
  conflicting_publication_date: {
    title: "Verify conflicting publication dates",
    whyNeeded: "Stored sources disagree on publication timing; an authoritative public record helps clarify the timeline.",
  },
  insufficient_independent_corroboration: {
    title: "Find independent corroborating public source",
    whyNeeded: "Current evidence relies on a narrow set of publishers; an independent public source is needed.",
  },
};

export function catalogToDiscoveryRequests(investigations: Investigation[]): DiscoveryEvidenceRequest[] {
  const items: DiscoveryEvidenceRequest[] = [];
  for (const inv of investigations) {
    const latest = inv.versions[inv.versions.length - 1];
    if (!latest?.requests) continue;
    latest.requests.items.forEach((req, index) => {
      const copy = CATALOG_REQUEST_COPY[req.kind];
      items.push({
        id: req.ref ?? `${inv.slug}-v${latest.number}-${req.kind}-${index + 1}`,
        publicRef: req.ref ?? null,
        title: copy.title,
        kind: req.kind,
        gap: req.gap,
        whyNeeded: copy.whyNeeded,
        sourceGuidance: "Approved public source URL matching the dossier's collection policy.",
        investigationTitle: inv.title,
        investigationSlug: inv.slug,
        collectionId: inv.material === "fictional" ? "rehearsal-fixture" : "govuk-news",
        work: inv.material === "fictional" ? "synthetic" : "real",
        dataOrigin: "catalog",
      });
    });
  }
  return items;
}

export function catalogToPublicInvestigations(investigations: Investigation[]): PublicCitizenInvestigation[] {
  return investigations.map((inv) => {
    const latest = inv.versions[inv.versions.length - 1];
    const openGapCount = latest?.requests?.items.filter((r) => r.gap === "open").length ?? 0;
    const inferredCount = latest?.relationships.filter((r) => r.basis === "machine_inferred").length ?? 0;
    return {
      id: `cat_${inv.slug}`,
      slug: inv.slug,
      title: inv.title,
      question: inv.question,
      collectionId: inv.material === "fictional" ? "rehearsal-fixture" : "govuk-news",
      work: inv.material === "fictional" ? "synthetic" : "real",
      authorHandle: "civiscope.catalog",
      ownedByCurrentUser: false,
      versionNumber: latest?.number ?? 1,
      sourceCount: latest?.sources.length ?? 0,
      openGapCount,
      aiSuggestionsPending: inferredCount,
      updatedAt: latest?.published_at ?? new Date().toISOString(),
      dataOrigin: "catalog",
    };
  });
}

export type PasswordCheck = {
  id: string;
  label: string;
  passed: boolean;
};

export function evaluatePassword(password: string): {
  checks: PasswordCheck[];
  score: number;
  strengthLabel: "Too weak" | "Fair" | "Strong";
} {
  const checks: PasswordCheck[] = [
    { id: "length", label: "At least 12 characters", passed: password.length >= 12 },
    { id: "upper", label: "One uppercase letter", passed: /[A-Z]/.test(password) },
    { id: "lower", label: "One lowercase letter", passed: /[a-z]/.test(password) },
    { id: "number", label: "One number", passed: /\d/.test(password) },
    { id: "symbol", label: "One symbol (e.g. !@#_-)", passed: /[^A-Za-z0-9]/.test(password) },
  ];
  const score = checks.filter((c) => c.passed).length;
  const strengthLabel = score >= 5 ? "Strong" : score >= 3 ? "Fair" : "Too weak";
  return { checks, score, strengthLabel };
}

export const SESSION_STORAGE_KEY = "civiscope_citizen_prototype_session_v2";

export type PrototypeSessionState = {
  profile: CitizenProfile;
  followedSlugs: string[];
  myInvestigations: PublicCitizenInvestigation[];
  aiSuggestions: AiSuggestionReviewItem[];
  notifications: CitizenNotification[];
  receipts: CitizenReceipt[];
  activity: CitizenActivityItem[];
};

export function readPrototypeSession(): PrototypeSessionState | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.sessionStorage.getItem(SESSION_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as PrototypeSessionState;
    if (!parsed?.profile?.email || !Array.isArray(parsed.receipts) || !Array.isArray(parsed.notifications)) {
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

export function writePrototypeSession(state: PrototypeSessionState | null): void {
  if (typeof window === "undefined") return;
  try {
    if (!state) {
      window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
    } else {
      window.sessionStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(state));
    }
  } catch {
    // Ignore storage quota or private-mode errors in local prototype.
  }
}

export function createFixtureSession(preset: "verified" | "unverified"): PrototypeSessionState {
  if (preset === "unverified") {
    return {
      profile: { ...FIXTURE_CITIZEN_UNVERIFIED },
      followedSlugs: [],
      myInvestigations: [],
      aiSuggestions: [...FIXTURE_AI_SUGGESTIONS],
      notifications: [
        {
          id: "notif-unverified-01",
          occurredAt: new Date().toISOString(),
          kind: "investigation",
          title: "Verify your email to unlock citizen participation",
          body: "Confirm your email address to create investigations, contribute evidence, and review AI suggestions.",
          read: false,
          source: "fixture",
        },
      ],
      receipts: [],
      activity: [
        {
          id: "act-unverified-01",
          occurredAt: new Date().toISOString(),
          category: "request",
          title: "Account created (email verification pending)",
          summary: "Verify your email address before creating investigations or submitting evidence.",
          statusLabel: "Action needed",
          statusTone: "warn",
          source: "fixture",
        },
      ],
    };
  }
  return {
    profile: { ...FIXTURE_CITIZEN_VERIFIED },
    followedSlugs: ["municipal-water-sampling-notice", "drought-relief-announcement-followup"],
    myInvestigations: FIXTURE_INVESTIGATIONS.filter((i) => i.ownedByCurrentUser),
    aiSuggestions: [...FIXTURE_AI_SUGGESTIONS],
    notifications: [...FIXTURE_NOTIFICATIONS],
    receipts: [...FIXTURE_RECEIPTS],
    activity: [...FIXTURE_ACTIVITY],
  };
}
