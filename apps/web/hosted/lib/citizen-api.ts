import { z } from "zod";

// Strict CSP in hosted mode disallows dynamic evaluation.
if (typeof window !== "undefined") z.config({ jitless: true });

const uuid = z.uuid();
const datetime = z.iso.datetime({ offset: true });
const handleRef = z.object({ handle: z.string() });
const work = z.enum(["real", "synthetic"]);

export const citizenLocaleSchema = z.enum(["fr", "en"]);
export type CitizenLocale = z.infer<typeof citizenLocaleSchema>;
export const DEFAULT_CITIZEN_LOCALE: CitizenLocale = "en";

export function resolveCitizenLocale(locale: CitizenLocale | null): CitizenLocale {
  return locale ?? DEFAULT_CITIZEN_LOCALE;
}

export const adminPermissionSchema = z.enum([
  "admin:accounts",
  "admin:moderation",
  "admin:investigations",
  "admin:audit",
  "admin:config",
]);
export type AdminPermission = z.infer<typeof adminPermissionSchema>;

export const platformControlsSchema = z.object({
  registration: z.boolean(),
  investigations: z.boolean(),
  contributions: z.boolean(),
  corrections: z.boolean(),
  comments: z.boolean(),
});
export type PlatformControls = z.infer<typeof platformControlsSchema>;
export type PlatformControlKey = keyof PlatformControls;

export const limitBucketSchema = z.object({
  used: z.number().int().nonnegative(),
  limit: z.number().int().nonnegative(),
  resets_at: datetime.nullable(),
});

export const restrictionSummarySchema = z.object({
  kind: z.literal("suspended"),
  reason_code: z.string(),
  ends_at: datetime.nullable(),
});

export const citizenMeSchema = z.object({
  principal_id: uuid,
  handle: z.string(),
  locale: citizenLocaleSchema.nullable(),
  account_type: z.enum(["citizen", "administrator"]),
  admin_permissions: z.array(adminPermissionSchema),
  status: z.enum(["active", "suspended"]),
  restriction: restrictionSummarySchema.nullable(),
  trust: z.enum(["new", "standard"]),
  access_mode: z.enum(["read_only", "read_write"]),
  stage: z.enum(["rehearsal", "release"]),
  controls: platformControlsSchema,
  limits: z.object({
    investigations: limitBucketSchema,
    contributions: limitBucketSchema,
    corrections: limitBucketSchema,
    comments: limitBucketSchema,
    moderation_requests: limitBucketSchema,
  }),
  collections: z.array(z.object({ collection_id: z.string(), work })),
});
export type CitizenMe = z.infer<typeof citizenMeSchema>;

export const registrationResponseSchema = z.object({
  principal_id: uuid,
  handle: z.string(),
});
export type RegistrationResponse = z.infer<typeof registrationResponseSchema>;

export const followItemSchema = z.object({
  investigation_id: uuid,
  title: z.string(),
  created_at: datetime,
});
export const followsPageSchema = z.object({
  items: z.array(followItemSchema),
  next_before: z.string().nullable(),
});
export type FollowsPage = z.infer<typeof followsPageSchema>;

export const activityItemSchema = z.object({
  kind: z.enum(["investigation", "contribution", "correction", "comment", "moderation_request"]),
  id: z.string(),
  investigation_id: uuid.nullable(),
  title: z.string().nullable(),
  created_at: datetime,
  receipt_id: uuid.nullable(),
  state: z.string().nullable(),
  moderation_action_id: uuid.nullable().default(null),
});
export type ActivityItem = z.infer<typeof activityItemSchema>;
export const activityPageSchema = z.object({
  items: z.array(activityItemSchema),
  next_before: z.string().nullable(),
});
export type ActivityPage = z.infer<typeof activityPageSchema>;

export const citizenInvestigationDetailSchema = z.object({
  investigation_id: uuid,
  revision: z.number().int().nonnegative(),
  applied_revision: z.number().int().nonnegative(),
  update_pending: z.boolean(),
  current_version: z.object({
    version_record_id: uuid,
    sequence: z.number().int().positive(),
    created_at: datetime,
    investigation_id: uuid.optional(),
    machine_version_id: z.string().optional(),
    previous_version_record_id: uuid.nullable().optional(),
    input_revision: z.number().int().nonnegative().optional(),
    version: z.unknown().optional(),
    relationship_refs: z.array(z.object({
      relationship_id: z.string(),
      content_fingerprint: z.string(),
      relationship_index: z.number().int().nonnegative(),
    })).optional(),
  }).nullable(),
  active_correction_ids: z.array(uuid),
  title: z.string().nullable().default(null),
  created_by: handleRef.nullable().default(null),
  locked: z.boolean().default(false),
  lock_action_id: uuid.nullable().default(null),
  following: z.boolean().default(false),
});
export type CitizenInvestigationDetail = z.infer<typeof citizenInvestigationDetailSchema>;

const receiptJobStatus = z.enum(["queued", "running", "succeeded", "partial", "blocked", "failed"]);

export const citizenReceiptSummarySchema = z.object({
  receipt_id: uuid,
  investigation_id: uuid,
  kind: z.enum(["report", "contribution"]),
  status: receiptJobStatus,
  work,
  created_at: datetime,
});
export type CitizenReceiptSummary = z.infer<typeof citizenReceiptSummarySchema>;

export const citizenReceiptsPageSchema = z.object({
  items: z.array(citizenReceiptSummarySchema),
  next_before: uuid.nullable(),
});
export type CitizenReceiptsPage = z.infer<typeof citizenReceiptsPageSchema>;

export const citizenReceiptIncorporationSchema = z.object({
  investigation_id: uuid,
  state: z.enum(["collecting", "nothing_to_add", "pending", "included", "unknown"]),
  addresses_request: z.boolean(),
  reader: z.object({
    state: z.enum([
      "collecting",
      "nothing_to_add",
      "update_queued",
      "update_running",
      "included",
      "update_failed",
      "unknown",
    ]),
    version: z.object({ version_record_id: uuid, sequence: z.number().int().positive() }).nullable(),
    evidence_request_id: z.string().nullable(),
  }).nullable(),
});
export type CitizenReceiptIncorporation = z.infer<typeof citizenReceiptIncorporationSchema>;

export const citizenInvestigationItemSchema = z.object({
  investigation_id: uuid,
  title: z.string(),
  collection_id: z.string(),
  work,
  created_at: datetime,
  created_by: handleRef,
  current_version: z.object({
    version_record_id: uuid,
    sequence: z.number().int().positive(),
    created_at: datetime,
  }).nullable(),
  open_requests: z.number().int().nonnegative(),
  locked: z.boolean(),
  following: z.boolean(),
});
export type CitizenInvestigationItem = z.infer<typeof citizenInvestigationItemSchema>;

export const investigationsPageSchema = z.object({
  items: z.array(citizenInvestigationItemSchema),
  next_before: z.string().nullable(),
});
export type InvestigationsPage = z.infer<typeof investigationsPageSchema>;

export const createInvestigationResponseSchema = z.object({
  receipt_id: uuid,
  investigation_id: uuid,
  created: z.boolean(),
});
export type CreateInvestigationResponse = z.infer<typeof createInvestigationResponseSchema>;

export const contributionResponseSchema = z.object({
  contribution_id: uuid,
  investigation_id: uuid,
  receipt_id: uuid,
  accepted_revision: z.number().int().positive(),
});
export type ContributionResponse = z.infer<typeof contributionResponseSchema>;

export const citizenCorrectionSchema = z.object({
  correction_id: uuid,
  investigation_id: uuid,
  action: z.enum(["reject", "withdraw", "supersede"]),
  target_version_record_id: uuid,
  relationship_id: z.string(),
  prior_correction_id: uuid.nullable(),
  reason: z.string(),
  author: handleRef,
  authority: z.enum(["citizen", "admin_upheld"]),
  disputed: z.boolean(),
  created_at: datetime,
  accepted_revision: z.number().int().positive(),
  active: z.boolean(),
  successor_id: uuid.nullable(),
});
export type CitizenCorrection = z.infer<typeof citizenCorrectionSchema>;

export const correctionSubmissionResponseSchema = z.object({
  correction: z
    .object({
      correction_id: uuid,
      accepted_revision: z.number().int().positive().optional(),
    })
    .passthrough(),
  update_pending: z.boolean().optional(),
});
export type CorrectionSubmissionResponse = z.infer<typeof correctionSubmissionResponseSchema>;

export const commentTargetSchema = z.object({
  kind: z.enum(["version", "relationship", "evidence_request", "correction"]),
  version_record_id: uuid.optional().nullable(),
  id: z.string().optional().nullable(),
});
export const commentSchema = z.object({
  comment_id: uuid,
  author: handleRef,
  target: commentTargetSchema,
  reply_to: uuid.nullable(),
  stance: z.enum(["supports", "disputes", "context", "question"]),
  body: z.string(),
  created_at: datetime,
  state: z.enum(["visible", "retracted"]),
});
export type CitizenComment = z.infer<typeof commentSchema>;

export const commentsPageSchema = z.object({
  items: z.array(commentSchema),
  next_before: z.string().nullable(),
});

export const moderationReasonSchema = z.enum([
  "spam",
  "abuse",
  "personal_data",
  "misleading",
  "wrong_correction",
  "other",
]);
export type ModerationReasonCode = z.infer<typeof moderationReasonSchema>;

export const moderationRequestStateSchema = z.enum([
  "open",
  "actioned",
  "dismissed",
  "upheld",
  "overturned",
]);

// Replay of POST /moderation-requests always returns state "open" (state when filed);
// read the current request state from GET /me/moderation-requests.
export const moderationRequestCreatedSchema = z.object({
  request_id: uuid,
  state: z.literal("open"),
});

export const myModerationRequestItemSchema = z.object({
  request_id: uuid,
  kind: z.enum(["flag", "dispute"]),
  target: z.object({
    kind: z.enum(["investigation", "contribution", "correction", "comment", "moderation_action"]),
    id: uuid,
  }),
  investigation_id: uuid.nullable(),
  reason_code: moderationReasonSchema,
  note: z.string().nullable(),
  state: moderationRequestStateSchema,
  resolution_note: z.string().nullable(),
  resolved_at: datetime.nullable(),
  created_at: datetime,
});
export type MyModerationRequestItem = z.infer<typeof myModerationRequestItemSchema>;
export const myModerationRequestsPageSchema = z.object({
  items: z.array(myModerationRequestItemSchema),
  next_before: uuid.nullable(),
});
export type MyModerationRequestsPage = z.infer<typeof myModerationRequestsPageSchema>;

// Admin P0 schemas (aligned with P3 backend models)
export const adminAccountStatusSchema = z.enum(["active", "suspended", "closed", "disabled"]);
export type AdminAccountStatus = z.infer<typeof adminAccountStatusSchema>;

export const adminQueueStateFilterSchema = z.enum([
  "open",
  "resolved",
  "actioned",
  "dismissed",
  "upheld",
  "overturned",
  "all",
]);
export type AdminQueueStateFilter = z.infer<typeof adminQueueStateFilterSchema>;

export const adminAccountItemSchema = z.object({
  principal_id: uuid,
  handle: z.string(),
  account_type: z.enum(["citizen", "administrator"]),
  enrollment: z.enum(["operator", "self_service"]),
  status: adminAccountStatusSchema,
  created_at: datetime,
  open_requests: z.number().int().nonnegative(),
});
export type AdminAccountItem = z.infer<typeof adminAccountItemSchema>;

export const adminAccountsPageSchema = z.object({
  items: z.array(adminAccountItemSchema),
  next_before: uuid.nullable(),
});

export const adminRestrictionItemSchema = z.object({
  restriction_id: uuid,
  kind: z.enum(["suspended", "restricted"]),
  reason_code: z.string(),
  note: z.string(),
  ends_at: datetime.nullable(),
  actor: handleRef,
  created_at: datetime,
  lifted_at: datetime.nullable(),
  lifted_by: handleRef.nullable(),
});
export type AdminRestrictionItem = z.infer<typeof adminRestrictionItemSchema>;

export const adminAccountActivityCountsSchema = z.object({
  investigations: z.number().int().nonnegative(),
  contributions: z.number().int().nonnegative(),
  corrections: z.number().int().nonnegative(),
  comments: z.number().int().nonnegative(),
  moderation_requests: z.number().int().nonnegative(),
});
export type AdminAccountActivityCounts = z.infer<typeof adminAccountActivityCountsSchema>;

export const adminAccountDetailSchema = adminAccountItemSchema.extend({
  restrictions: z.array(adminRestrictionItemSchema),
  activity_counts: adminAccountActivityCountsSchema,
});
export type AdminAccountDetail = z.infer<typeof adminAccountDetailSchema>;

export const adminTargetSummarySchema = z.object({
  title: z.string().nullable().default(null),
  excerpt: z.string().nullable().default(null),
  author: handleRef.nullable().default(null),
  hidden: z.boolean().default(false),
  locked: z.boolean().default(false),
});
export type AdminTargetSummary = z.infer<typeof adminTargetSummarySchema>;

export const adminResolutionInfoSchema = z.object({
  outcome: z.enum(["actioned", "dismissed", "upheld", "overturned"]),
  note: z.string(),
  resolved_by: handleRef,
  resolved_at: datetime,
});
export type AdminResolutionInfo = z.infer<typeof adminResolutionInfoSchema>;

export const adminModerationRequestItemSchema = z.object({
  request_id: uuid,
  kind: z.enum(["flag", "dispute"]),
  target: z.object({
    kind: z.enum(["investigation", "contribution", "correction", "comment", "moderation_action"]),
    id: uuid,
  }),
  investigation_id: uuid.nullable(),
  reason_code: moderationReasonSchema,
  note: z.string().nullable(),
  reporter: handleRef,
  state: moderationRequestStateSchema,
  resolution: adminResolutionInfoSchema.nullable(),
  target_summary: adminTargetSummarySchema,
  created_at: datetime,
});
export type AdminModerationRequestItem = z.infer<typeof adminModerationRequestItemSchema>;

export const adminModerationRequestsPageSchema = z.object({
  items: z.array(adminModerationRequestItemSchema),
  next_before: uuid.nullable(),
});

export const adminModerationActionItemSchema = z.object({
  action_id: uuid,
  target: z.object({
    kind: z.enum(["investigation", "correction", "comment"]),
    id: uuid,
  }),
  investigation_id: uuid,
  action: z.enum(["hide", "restore", "lock", "unlock"]),
  reason_code: z.string(),
  note: z.string(),
  actor: handleRef,
  request_id: uuid.nullable(),
  created_at: datetime,
  target_summary: adminTargetSummarySchema,
});
export type AdminModerationActionItem = z.infer<typeof adminModerationActionItemSchema>;

export const adminModerationActionsPageSchema = z.object({
  items: z.array(adminModerationActionItemSchema),
  next_before: uuid.nullable(),
});

export const adminAuditActorSchema = z.union([z.literal("operator"), handleRef]);
export type AdminAuditActor = z.infer<typeof adminAuditActorSchema>;

export const adminAuditRowSchema = z.object({
  event_id: uuid,
  occurred_at: datetime,
  actor: adminAuditActorSchema,
  action: z.string(),
  investigation_id: uuid.nullable(),
  object_id: uuid.nullable(),
  detail: z.record(z.string(), z.unknown()),
});
export type AdminAuditRow = z.infer<typeof adminAuditRowSchema>;

export const adminAuditPageSchema = z.object({
  items: z.array(adminAuditRowSchema),
  next_before: uuid.nullable(),
});

export class CitizenApiError extends Error {
  status: number;
  detail: string;
  retryAfter?: string;

  constructor(status: number, detail: string, retryAfter?: string) {
    super(detail);
    this.status = status;
    this.detail = detail;
    this.retryAfter = retryAfter;
  }
}

export function createIdempotencyKey(prefix = "civ"): string {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return `${prefix}_${hex}`;
}

// The API answers "Registration is closed" for both its deployment switch and the
// administrators' pause, so the copy doesn't say which one it was.
export const REGISTRATION_CLOSED_MESSAGE =
  "Registration is closed right now, so Civiscope can't create new citizen accounts. Public investigations stay readable without an account.";

export function mapCitizenApiError(error: unknown): string {
  if (!(error instanceof CitizenApiError)) {
    return "The platform could not complete this request. Try again shortly.";
  }
  const { status, detail, retryAfter } = error;
  if (status === 401) return "Your session ended. Sign in again.";
  if (status === 429) {
    return retryAfter
      ? `Admission limit reached. Try again in ${retryAfter} seconds.`
      : "Admission limit reached. Check your remaining quota and try again later.";
  }
  switch (detail) {
    case "Email verification required":
      return "Verify your email address first, then refresh your session.";
    case "Registration required":
      return "Complete your citizen registration before using this feature.";
    case "Registration is closed":
      return REGISTRATION_CLOSED_MESSAGE;
    case "Sign-in methods need review":
      return "Your sign-in methods need operator review. Please contact us; do not link accounts manually.";
    case "Account suspended":
      return "This account is currently suspended. You can still inspect your account status or sign out everywhere.";
    case "Account closed":
      return "This Civiscope account is closed.";
    case "Account closure needs the operator":
      return "Operator-enrolled and administrator accounts must be closed by the platform operator.";
    case "Recent sign-in required":
      return "Please confirm your sign-in again to complete this action.";
    case "Administrator access required":
      return "Administrator permissions are required for this view.";
    case "Administrator accounts are managed by the operator":
      return "Administrator accounts can only be modified by the infrastructure operator.";
    case "Paused by administrators":
      return "This action is currently paused by administrators.";
    case "Self-review is not permitted":
      return "You cannot reject a relationship supported by your own submitted evidence.";
    case "Affected input attribution is unknown":
      return "Attribution for this relationship could not be verified yet. Try later or flag it.";
    case "Correction author or moderator required":
      return "Only the correction author or a moderator can perform this action.";
    case "Only the comment author can retract a comment":
      return "Only the author of a comment can retract it.";
    case "Hosted access is read-only":
      return "The platform is currently in read-only mode. Writes and admin actions are temporarily disabled.";
    case "Terms changed":
      return "The terms version has been updated. Review and accept the current terms to register.";
    case "Investigation is locked":
      return "This investigation is locked and currently read-only.";
    case "Evidence request is not open":
      return "This evidence request is no longer open. Reload the list to see current requests.";
    case "Correction is still active":
      return "Withdraw the active correction first before resolving this dispute as overturned.";
    case "Moderation action was superseded":
      return "This moderation action was already superseded by a later action and cannot be automatically reversed. Review the action history before resolving the dispute.";
    case "Moderation request is already resolved":
      return "This moderation request has already been resolved. Reload the queue to see the latest state.";
    case "Restriction is already lifted":
      return "This account restriction has already been lifted.";
    case "Only machine suggestions can be rejected":
      return "Only machine-inferred relationships can be rejected.";
    case "URL is outside the collection's source profile":
      return "That URL is outside the selected collection's allowed source profile.";
    case "Follow limit reached":
      return "You have reached the maximum of 200 followed investigations.";
    case "Moderation request does not match target":
      return "The selected moderation request does not match this target.";
    case "Withdrawal corrections cannot be disputed":
      return "Withdrawal corrections are final and cannot be disputed. You can still flag abusive or misleading text.";
    case "Workspace temporarily unavailable":
      return "Backend citizen API is currently unavailable.";
    default:
      return detail;
  }
}

export type TokenProvider = (forceRefresh?: boolean) => Promise<string>;
export type FetchLike = typeof fetch;

function buildQuery(params: Record<string, string | number | boolean | undefined | null>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const encoded = search.toString();
  return encoded ? `?${encoded}` : "";
}

export function createCitizenApiClient(getToken: TokenProvider, fetchImpl: FetchLike = fetch) {
  async function request<T>(
    method: "GET" | "POST" | "PUT" | "DELETE",
    path: string,
    options?: {
      body?: unknown;
      schema?: z.ZodType<T>;
      signal?: AbortSignal;
      forceRefresh?: boolean;
    },
  ): Promise<T> {
    let token: string;
    try {
      token = await getToken(options?.forceRefresh);
    } catch (err) {
      const code = err && typeof err === "object" && "code" in err ? err.code : null;
      // A session refused by the Google-only check (session-provider.ts): it is signed out
      // already, and its message says why.
      if (code === "civiscope/session-not-allowed" && err instanceof Error) {
        throw new CitizenApiError(401, err.message);
      }
      if (code === "auth/user-disabled") throw new CitizenApiError(403, "Account suspended");
      if (code === "auth/user-token-expired" || code === "auth/invalid-user-token") {
        throw new CitizenApiError(401, "Valid sign-in required");
      }
      throw new CitizenApiError(503, "Workspace temporarily unavailable");
    }

    const headers = new Headers({
      Authorization: `Bearer ${token}`,
      Accept: "application/json",
    });
    let serialized: string | undefined;
    if (options?.body !== undefined) {
      headers.set("Content-Type", "application/json");
      serialized = JSON.stringify(options.body);
    }

    let response: Response;
    try {
      response = await fetchImpl(`/api/workspace${path}`, {
        method,
        headers,
        body: serialized,
        cache: "no-store",
        credentials: "omit",
        redirect: "error",
        signal: options?.signal,
      });
    } catch {
      throw new CitizenApiError(503, "Workspace temporarily unavailable");
    }

    if (response.status === 204) {
      return undefined as T;
    }

    const payload: unknown = await response.json().catch(() => null);
    if (!response.ok) {
      const detail =
        payload && typeof payload === "object" && "detail" in payload && typeof payload.detail === "string"
          ? payload.detail
          : "Workspace temporarily unavailable";
      throw new CitizenApiError(response.status, detail, response.headers.get("Retry-After") ?? undefined);
    }

    return options?.schema ? options.schema.parse(payload) : (payload as T);
  }

  return {
    // Account
    register(input: { terms_version: string; locale: CitizenLocale }) {
      return request("POST", "/me/registration", {
        body: input,
        schema: registrationResponseSchema,
        forceRefresh: true,
      });
    },
    getMe(signal?: AbortSignal, forceRefresh = false) {
      return request("GET", "/me", { schema: citizenMeSchema, signal, forceRefresh });
    },
    revokeSessions() {
      return request<void>("POST", "/me/sessions/revoke");
    },
    closeAccount() {
      return request<void>("POST", "/me/close", {
        body: { confirm: "close" },
        forceRefresh: true,
      });
    },
    listFollows(params: { before?: string; limit?: number } = {}, signal?: AbortSignal) {
      return request("GET", `/me/follows${buildQuery(params)}`, { schema: followsPageSchema, signal });
    },
    followInvestigation(investigationId: string) {
      return request<void>("PUT", `/me/follows/${investigationId}`);
    },
    unfollowInvestigation(investigationId: string) {
      return request<void>("DELETE", `/me/follows/${investigationId}`);
    },
    listActivity(params: { before?: string; limit?: number } = {}, signal?: AbortSignal) {
      return request("GET", `/me/activity${buildQuery(params)}`, { schema: activityPageSchema, signal });
    },
    listMyModerationRequests(params: { before?: string; limit?: number } = {}, signal?: AbortSignal) {
      return request("GET", `/me/moderation-requests${buildQuery(params)}`, {
        schema: myModerationRequestsPageSchema,
        signal,
      });
    },
    listMyReceipts(params: { before?: string; limit?: number } = {}, signal?: AbortSignal) {
      return request("GET", `/me/receipts${buildQuery(params)}`, {
        schema: citizenReceiptsPageSchema,
        signal,
      });
    },
    getReceipt(receiptId: string, signal?: AbortSignal) {
      return request<unknown>("GET", `/receipts/${receiptId}`, { signal });
    },

    // Investigations & participation
    listInvestigations(
      params: { before?: string; limit?: number; following?: true; open_requests?: true } = {},
      signal?: AbortSignal,
    ) {
      return request("GET", `/investigations${buildQuery(params)}`, {
        schema: investigationsPageSchema,
        signal,
      });
    },
    getInvestigation(investigationId: string, signal?: AbortSignal) {
      return request("GET", `/investigations/${investigationId}`, {
        schema: citizenInvestigationDetailSchema,
        signal,
      });
    },
    listInvestigationVersions(
      investigationId: string,
      params: { after_sequence?: number; limit?: number } = {},
      signal?: AbortSignal,
    ) {
      return request<unknown>("GET", `/investigations/${investigationId}/versions${buildQuery(params)}`, { signal });
    },
    getInvestigationVersion(investigationId: string, versionRecordId: string, signal?: AbortSignal) {
      return request<unknown>("GET", `/investigations/${investigationId}/versions/${versionRecordId}`, { signal });
    },
    getVersionArtifact(
      investigationId: string,
      versionRecordId: string,
      artifactId: string,
      signal?: AbortSignal,
    ) {
      return request<unknown>(
        "GET",
        `/investigations/${investigationId}/versions/${versionRecordId}/artifacts/${encodeURIComponent(artifactId)}`,
        { signal },
      );
    },
    getInvestigationEvidenceRequests(
      investigationId: string,
      versionRecordId?: string,
      signal?: AbortSignal,
    ) {
      const path = versionRecordId
        ? `/investigations/${investigationId}/versions/${versionRecordId}/evidence-requests`
        : `/investigations/${investigationId}/evidence-requests`;
      return request<unknown>("GET", path, { signal });
    },
    createInvestigation(input: {
      collection_id: string;
      submitted_url: string;
      title: string;
      note?: string;
      idempotency_key?: string;
    }) {
      return request("POST", "/investigations", {
        body: {
          ...input,
          idempotency_key: input.idempotency_key ?? createIdempotencyKey("inv"),
        },
        schema: createInvestigationResponseSchema,
      });
    },
    addContribution(
      investigationId: string,
      input: {
        submitted_url: string;
        evidence_request_id: string | null;
        note?: string;
        idempotency_key?: string;
      },
    ) {
      // Open mode: no Civiscope-Invitation header.
      return request("POST", `/investigations/${investigationId}/contributions`, {
        body: {
          ...input,
          idempotency_key: input.idempotency_key ?? createIdempotencyKey("ctr"),
        },
        schema: contributionResponseSchema,
      });
    },
    listCorrections(investigationId: string, stateAll = false, signal?: AbortSignal) {
      const q = stateAll ? "?state=all" : "";
      return request("GET", `/investigations/${investigationId}/corrections${q}`, {
        schema: z.object({ items: z.array(citizenCorrectionSchema) }),
        signal,
      });
    },
    submitCorrection(
      investigationId: string,
      input: {
        action: "reject" | "withdraw" | "supersede";
        target_version_record_id: string;
        relationship_id: string;
        prior_correction_id?: string | null;
        reason: string;
        expected_machine_version_id: string;
        expected_revision: number;
        idempotency_key?: string;
      },
    ) {
      return request("POST", `/investigations/${investigationId}/corrections`, {
        body: {
          ...input,
          idempotency_key: input.idempotency_key ?? createIdempotencyKey("cor"),
        },
        schema: correctionSubmissionResponseSchema,
      });
    },
    listComments(
      investigationId: string,
      params: { target_kind?: string; target_id?: string; before?: string; limit?: number } = {},
      signal?: AbortSignal,
    ) {
      return request("GET", `/investigations/${investigationId}/comments${buildQuery(params)}`, {
        schema: commentsPageSchema,
        signal,
      });
    },
    createComment(
      investigationId: string,
      input: {
        target: {
          kind: "version" | "relationship" | "evidence_request" | "correction";
          version_record_id?: string;
          id?: string;
        };
        reply_to: string | null;
        stance: "supports" | "disputes" | "context" | "question";
        body: string;
        idempotency_key?: string;
      },
    ) {
      return request("POST", `/investigations/${investigationId}/comments`, {
        body: {
          ...input,
          idempotency_key: input.idempotency_key ?? createIdempotencyKey("cmt"),
        },
        schema: commentSchema,
      });
    },
    retractComment(commentId: string) {
      return request<void>("POST", `/comments/${commentId}/retract`);
    },
    createModerationRequest(input: {
      kind: "flag" | "dispute";
      target: {
        kind: "investigation" | "contribution" | "correction" | "comment" | "moderation_action";
        id: string;
      };
      reason_code: ModerationReasonCode;
      note?: string;
      idempotency_key?: string;
    }) {
      return request("POST", "/moderation-requests", {
        body: {
          ...input,
          idempotency_key: input.idempotency_key ?? createIdempotencyKey("mod"),
        },
        schema: moderationRequestCreatedSchema,
      });
    },

    // Admin P0
    adminListAccounts(params: { status?: AdminAccountStatus; handle?: string; before?: string; limit?: number } = {}, signal?: AbortSignal) {
      return request("GET", `/admin/accounts${buildQuery(params)}`, {
        schema: adminAccountsPageSchema,
        signal,
      });
    },
    adminGetAccount(principalId: string, signal?: AbortSignal) {
      return request("GET", `/admin/accounts/${principalId}`, {
        schema: adminAccountDetailSchema,
        signal,
      });
    },
    adminSuspendAccount(
      principalId: string,
      input: { reason_code: string; note: string; ends_at: string | null },
    ) {
      // P0 restrictions are suspended only.
      return request("POST", `/admin/accounts/${principalId}/restrictions`, {
        body: { kind: "suspended", ...input },
        schema: z.object({ restriction_id: uuid }),
      });
    },
    adminLiftRestriction(restrictionId: string, note: string) {
      return request<void>("POST", `/admin/restrictions/${restrictionId}/lift`, {
        body: { note },
      });
    },
    adminRevokeSessions(principalId: string) {
      return request<void>("POST", `/admin/accounts/${principalId}/sessions/revoke`);
    },
    adminListModerationRequests(
      params: { state?: AdminQueueStateFilter; kind?: "flag" | "dispute"; before?: string; limit?: number } = {},
      signal?: AbortSignal,
    ) {
      return request("GET", `/admin/moderation-requests${buildQuery(params)}`, {
        schema: adminModerationRequestsPageSchema,
        signal,
      });
    },
    adminResolveModerationRequest(
      requestId: string,
      input: { outcome: "actioned" | "dismissed" | "upheld" | "overturned"; note: string },
    ) {
      return request<void>("POST", `/admin/moderation-requests/${requestId}/resolve`, {
        body: input,
      });
    },
    adminCreateModerationAction(input: {
      target: { kind: "investigation" | "correction" | "comment"; id: string };
      action: "hide" | "restore" | "lock" | "unlock";
      reason_code: string;
      note: string;
      request_id: string | null;
    }) {
      return request("POST", "/admin/moderation-actions", {
        body: input,
        schema: z.object({ action_id: uuid }),
      });
    },
    adminListModerationActions(
      params: { target_kind?: "investigation" | "correction" | "comment"; target_id?: string; before?: string; limit?: number } = {},
      signal?: AbortSignal,
    ) {
      return request("GET", `/admin/moderation-actions${buildQuery(params)}`, {
        schema: adminModerationActionsPageSchema,
        signal,
      });
    },
    adminListAudit(
      params: { actor?: string; action?: string; investigation_id?: string; before?: string; limit?: number } = {},
      signal?: AbortSignal,
    ) {
      return request("GET", `/admin/audit${buildQuery(params)}`, {
        schema: adminAuditPageSchema,
        signal,
      });
    },
    adminGetControls(signal?: AbortSignal) {
      return request("GET", "/admin/controls", {
        schema: platformControlsSchema,
        signal,
      });
    },
    adminSetControl(key: PlatformControlKey, enabled: boolean) {
      return request<void>("PUT", `/admin/controls/${key}`, {
        body: { enabled },
      });
    },
  };
}

export type CitizenApiClient = ReturnType<typeof createCitizenApiClient>;

/**
 * Contract rule: on `403 Recent sign-in required`, reauthenticate once and retry once.
 */
export async function withRecentSignInRetry<T>(
  operation: () => Promise<T>,
  reauthenticate: () => Promise<void>,
): Promise<T> {
  try {
    return await operation();
  } catch (error) {
    if (error instanceof CitizenApiError && error.status === 403 && error.detail === "Recent sign-in required") {
      await reauthenticate();
      return await operation();
    }
    throw error;
  }
}

// After a verification on Firebase's own page, the SDK reloads the user on the next page load
// but keeps the stored ID token, whose email_verified claim is still false. One retry with a
// forced refresh fixes that. The refresh goes through the client, so a failed one is mapped like
// any other token error (401, Account suspended, 503) instead of escaping as a Firebase error.
export async function withVerifiedEmailTokenRetry<T>(
  operation: (forceRefresh: boolean) => Promise<T>,
  emailVerified: () => boolean,
): Promise<T> {
  try {
    return await operation(false);
  } catch (error) {
    if (
      error instanceof CitizenApiError &&
      error.status === 403 &&
      error.detail === "Email verification required" &&
      emailVerified()
    ) {
      return await operation(true);
    }
    throw error;
  }
}

export type ModerationActionSource = "activity" | "investigation";

export type DisputableModerationAction = {
  actionId: string;
  source: ModerationActionSource;
  targetLabel: string;
  decisionKind: "hide" | "lock";
  investigationId: string | null;
};

export type DisputeSubmissionResult =
  | { outcome: "submitted"; requestId: string; message: string }
  | { outcome: "stale"; message: string }
  | { outcome: "error"; message: string };

const DISPUTABLE_ACTIVITY_KINDS = new Set<ActivityItem["kind"]>([
  "investigation",
  "correction",
  "comment",
]);

/**
 * Eligible moderation request kinds for a visible correction event (amendment 16).
 * Withdrawal events (`action === "withdraw"`) are final and cannot be disputed,
 * while remaining eligible for flags.
 */
export function correctionModerationOptions(
  correction: Pick<CitizenCorrection, "action">,
): { canDispute: boolean; canFlag: boolean } {
  return {
    canDispute: correction.action !== "withdraw",
    canFlag: true,
  };
}

export function formatCorrectionAction(action: CitizenCorrection["action"]): string {
  switch (action) {
    case "reject":
      return "Rejection";
    case "withdraw":
      return "Withdrawal";
    case "supersede":
      return "Replacement";
  }
}

/**
 * Submit a citizen flag or dispute against a visible correction through
 * POST /moderation-requests.
 *
 * A 404 response means the correction or its investigation is no longer
 * available. Return a neutral stale outcome so the UI closes the form and
 * refreshes without leaking hidden state.
 */
export async function submitCorrectionModerationRequest(
  api: Pick<CitizenApiClient, "createModerationRequest">,
  input: {
    correctionId: string;
    kind: "flag" | "dispute";
    reasonCode: ModerationReasonCode;
    note?: string;
    idempotencyKey?: string;
  },
): Promise<DisputeSubmissionResult> {
  const trimmedNote = input.note?.trim();
  try {
    const res = await api.createModerationRequest({
      kind: input.kind,
      target: {
        kind: "correction",
        id: input.correctionId,
      },
      reason_code: input.reasonCode,
      note: trimmedNote ? trimmedNote : undefined,
      idempotency_key: input.idempotencyKey ?? createIdempotencyKey("mod"),
    });
    const label = input.kind === "dispute" ? "Dispute" : "Flag";
    return {
      outcome: "submitted",
      requestId: res.request_id,
      message: `${label} submitted (${res.request_id.slice(0, 8)}). Track status in Your moderation requests.`,
    };
  } catch (err) {
    if (err instanceof CitizenApiError && err.status === 404) {
      return {
        outcome: "stale",
        message:
          input.kind === "dispute"
            ? "This correction is no longer available to dispute. Refreshing the investigation."
            : "This correction is no longer available to flag. Refreshing the investigation.",
      };
    }
    return {
      outcome: "error",
      message: mapCitizenApiError(err),
    };
  }
}

/**
 * Derive an eligible moderation action from an owner-only GET /me/activity item.
 * Exposes no administrator handle, reason code, or internal note.
 *
 * For investigations, `state` is the job status rather than moderation status;
 * hidden investigations carry `title === null`, while visible locked ones carry
 * a non-null `title`.
 */
export function activityDisputableAction(item: ActivityItem): DisputableModerationAction | null {
  if (!item.moderation_action_id) return null;
  if (!DISPUTABLE_ACTIVITY_KINDS.has(item.kind)) return null;

  const decisionKind: "hide" | "lock" =
    item.kind === "investigation" && item.title !== null ? "lock" : "hide";
  const targetLabel = item.title ?? `Hidden ${item.kind}`;

  return {
    actionId: item.moderation_action_id,
    source: "activity",
    targetLabel,
    decisionKind,
    investigationId: item.investigation_id,
  };
}

/**
 * Derive an eligible lock action from a visible GET /investigations/{id} payload.
 * Requires both locked === true and a non-null lock_action_id.
 */
export function investigationLockDisputableAction(
  detail: CitizenInvestigationDetail,
): DisputableModerationAction | null {
  if (!detail.locked || !detail.lock_action_id) return null;

  return {
    actionId: detail.lock_action_id,
    source: "investigation",
    targetLabel: detail.title ?? `Investigation ${detail.investigation_id.slice(0, 8)}`,
    decisionKind: "lock",
    investigationId: detail.investigation_id,
  };
}

/**
 * Submit a citizen dispute against an active moderation action through
 * POST /moderation-requests.
 *
 * A 404 response means the action is no longer active (restored, unlocked,
 * superseded, hidden, or unauthorized). Treat it as stale without leaking
 * the underlying reason.
 */
export async function submitModerationActionDispute(
  api: Pick<CitizenApiClient, "createModerationRequest">,
  action: DisputableModerationAction,
  input: {
    reasonCode: ModerationReasonCode;
    note?: string;
    idempotencyKey?: string;
  },
): Promise<DisputeSubmissionResult> {
  const trimmedNote = input.note?.trim();
  try {
    const res = await api.createModerationRequest({
      kind: "dispute",
      target: {
        kind: "moderation_action",
        id: action.actionId,
      },
      reason_code: input.reasonCode,
      note: trimmedNote ? trimmedNote : undefined,
      idempotency_key: input.idempotencyKey ?? createIdempotencyKey("dsp"),
    });
    return {
      outcome: "submitted",
      requestId: res.request_id,
      message: `Dispute submitted (${res.request_id.slice(0, 8)}). An administrator will review this decision.`,
    };
  } catch (err) {
    if (err instanceof CitizenApiError && err.status === 404) {
      return {
        outcome: "stale",
        message: "This moderation decision is no longer active or cannot be disputed. Refreshing the latest status.",
      };
    }
    return {
      outcome: "error",
      message: mapCitizenApiError(err),
    };
  }
}
