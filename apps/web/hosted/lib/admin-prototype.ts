export type AdminUserRecord = {
  principalId: string;
  handle: string;
  enrollment: "self_service" | "operator";
  emailVerified: boolean;
  role: "citizen" | "moderator" | "admin";
  status: "active" | "suspended";
  reportsCount: number;
  correctionsCount: number;
  createdAt: string;
};

export type ModerationQueueItem = {
  id: string;
  kind: "off_policy_url" | "abusive_note" | "spam_burst" | "display_name";
  severity: "high" | "medium" | "low";
  targetSummary: string;
  submitterHandle: string;
  reason: string;
  reportedAt: string;
  status: "pending" | "approved" | "removed";
};

export type AdminInvestigationRecord = {
  id: string;
  title: string;
  collectionId: string;
  work: "real" | "synthetic";
  version: number;
  contributions: number;
  openGaps: number;
  state: "active" | "paused" | "locked" | "archived";
  updatedAt: string;
};

export type DisputeRecord = {
  id: string;
  investigationTitle: string;
  relationshipId: string;
  summary: string;
  challengerHandle: string;
  challengerReason: string;
  counterReason: string;
  selfReviewCheck: "passed" | "flagged";
  status: "open" | "upheld" | "restored" | "escalated";
  openedAt: string;
};

export type WorkerHealthMetric = {
  component: string;
  status: "healthy" | "degraded" | "paused";
  detail: string;
  metric: string;
};

export type CostUsageItem = {
  category: string;
  currentMonthUsd: number;
  quotaUsagePct: number;
  detail: string;
};

export const ADMIN_PLATFORM_STATS = {
  registeredCitizens: 412,
  verifiedCitizens: 368,
  activeInvestigations: 29,
  openModerationItems: 3,
  openDisputes: 2,
  jobsLast24h: 84,
  collectionSuccessRate: "94.0%",
  hostedAccessMode: "read_write" as const,
};

export const FIXTURE_ADMIN_USERS: readonly AdminUserRecord[] = [
  {
    principalId: "019a7f10-4b2c-7e81-a910-000000000001",
    handle: "c.laurent",
    enrollment: "self_service",
    emailVerified: true,
    role: "citizen",
    status: "active",
    reportsCount: 2,
    correctionsCount: 1,
    createdAt: "2026-11-18T09:15:00Z",
  },
  {
    principalId: "019a7f10-4b2c-7e81-a910-000000000009",
    handle: "m.dubois",
    enrollment: "self_service",
    emailVerified: true,
    role: "citizen",
    status: "active",
    reportsCount: 5,
    correctionsCount: 4,
    createdAt: "2026-11-19T14:22:00Z",
  },
  {
    principalId: "019a7f10-4b2c-7e81-a910-000000000014",
    handle: "s.khelifi",
    enrollment: "operator",
    emailVerified: true,
    role: "moderator",
    status: "active",
    reportsCount: 1,
    correctionsCount: 9,
    createdAt: "2026-11-15T10:00:00Z",
  },
  {
    principalId: "019a7f10-4b2c-7e81-a910-000000000022",
    handle: "rapid.submitter.88",
    enrollment: "self_service",
    emailVerified: true,
    role: "citizen",
    status: "suspended",
    reportsCount: 11,
    correctionsCount: 0,
    createdAt: "2026-11-25T21:05:00Z",
  },
] as const;

export const FIXTURE_MODERATION_QUEUE: readonly ModerationQueueItem[] = [
  {
    id: "mod-101",
    kind: "spam_burst",
    severity: "high",
    targetSummary: "8 rapid report submissions targeting duplicate press releases in 12 minutes",
    submitterHandle: "rapid.submitter.88",
    reason: "Triggered admission rate-limit and duplicate-URL heuristic.",
    reportedAt: "2026-11-26T12:15:00Z",
    status: "pending",
  },
  {
    id: "mod-102",
    kind: "off_policy_url",
    severity: "medium",
    targetSummary: "Contribution URL pointing to private social-media post outside public source allowlist",
    submitterHandle: "j.martin",
    reason: "Rejected by source boundary; queued for policy review.",
    reportedAt: "2026-11-26T10:40:00Z",
    status: "pending",
  },
  {
    id: "mod-103",
    kind: "abusive_note",
    severity: "low",
    targetSummary: "Correction rationale containing personal attack instead of source-grounded reasoning",
    submitterHandle: "anon.watcher",
    reason: "Flagged by another citizen during review inspection.",
    reportedAt: "2026-11-25T19:05:00Z",
    status: "pending",
  },
] as const;

export const FIXTURE_ADMIN_INVESTIGATIONS: readonly AdminInvestigationRecord[] = [
  {
    id: "10000000-0000-4000-8000-000000000102",
    title: "Drought relief announcement and agency follow-up",
    collectionId: "govuk-news",
    work: "real",
    version: 3,
    contributions: 6,
    openGaps: 1,
    state: "active",
    updatedAt: "2026-11-25T16:45:00Z",
  },
  {
    id: "10000000-0000-4000-8000-000000000104",
    title: "Municipal school air-quality sensor procurement timeline",
    collectionId: "public-civic-web",
    work: "real",
    version: 2,
    contributions: 5,
    openGaps: 2,
    state: "active",
    updatedAt: "2026-11-25T09:30:00Z",
  },
  {
    id: "10000000-0000-4000-8000-000000000101",
    title: "Municipal water-sampling notice timeline",
    collectionId: "rehearsal-fixture",
    work: "synthetic",
    version: 2,
    contributions: 4,
    openGaps: 1,
    state: "paused",
    updatedAt: "2026-11-24T11:20:00Z",
  },
] as const;

export const FIXTURE_DISPUTES: readonly DisputeRecord[] = [
  {
    id: "dsp-201",
    investigationTitle: "Drought relief announcement and agency follow-up",
    relationshipId: "rel_fixture_0001",
    summary: "Contested rejection of opposing_stance between press notice and reservoir bulletin",
    challengerHandle: "m.dubois",
    challengerReason: "The two documents measure different calendar months; they do not contradict each other.",
    counterReason: "Second citizen argued the press notice claimed stabilization for the exact same southern basin.",
    selfReviewCheck: "passed",
    status: "open",
    openedAt: "2026-11-26T08:50:00Z",
  },
  {
    id: "dsp-202",
    investigationTitle: "Municipal school air-quality sensor procurement timeline",
    relationshipId: "rel_fixture_0002",
    summary: "Disputed same_assertion claim linking city brief and education board summary",
    challengerHandle: "l.moreau",
    challengerReason: "Education board figures include planned installations, not completed deliveries.",
    counterReason: "Original contributor cited the shared 140-classroom total.",
    selfReviewCheck: "passed",
    status: "open",
    openedAt: "2026-11-25T20:15:00Z",
  },
] as const;

export const FIXTURE_WORKER_HEALTH: readonly WorkerHealthMetric[] = [
  {
    component: "PostgreSQL job queue",
    status: "healthy",
    detail: "2 active leases, 0 stale leases, 0 dead-lettered jobs in last 24h",
    metric: "Queue depth: 3 / 8 max",
  },
  {
    component: "Bounded source collector",
    status: "healthy",
    detail: "Egress restricted to approved public profiles; 20 s per-job timeout enforced",
    metric: "Median fetch: 1.8 s",
  },
  {
    component: "BM25 + retrieval & verification pipeline",
    status: "healthy",
    detail: "Deterministic lexical + multilingual retrieval active; all outputs labeled machine_inferred",
    metric: "P95 reassembly: 4.2 s",
  },
  {
    component: "Hosted identity & Firebase lookup",
    status: "healthy",
    detail: "Projected token refresh timer nominal; workload OIDC verification active",
    metric: "Lookup latency: 92 ms",
  },
] as const;

export const FIXTURE_USAGE_COSTS: readonly CostUsageItem[] = [
  {
    category: "Cloud Run (web + reader services)",
    currentMonthUsd: 18.4,
    quotaUsagePct: 24,
    detail: "europe-west9 managed hosting; scales to zero on idle",
  },
  {
    category: "Private API & PostgreSQL VM",
    currentMonthUsd: 42.0,
    quotaUsagePct: 48,
    detail: "Persistent disk + daily encrypted backups in GCS",
  },
  {
    category: "AI retrieval / verification inference",
    currentMonthUsd: 11.75,
    quotaUsagePct: 19,
    detail: "Bounded per-investigation budget; hard daily cap enforced",
  },
  {
    category: "Firebase Auth & outbound email",
    currentMonthUsd: 0.0,
    quotaUsagePct: 12,
    detail: "Free tier (MAU < 50k); verification/reset rate-limited per IP",
  },
] as const;
