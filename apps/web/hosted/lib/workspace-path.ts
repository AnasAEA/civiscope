const UUID = "[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}";
const UUID_RE = new RegExp(`^${UUID}$`);
const ARTIFACT = "[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}";
const PUBLIC_REF = "prq_[a-z2-7]{26}";
const CASE = `investigations/${UUID}`;
const VERSION = `${CASE}/versions/${UUID}`;
const CONTROL_KEY = "(?:registration|investigations|contributions|corrections|comments)";

// Invited rehearsal routes (default mode)
const INVITED_READ = new RegExp(
  `^(?:me|me/receipts|public-requests/${PUBLIC_REF}|receipts/${UUID}(?:/artifacts/${ARTIFACT})?|${CASE}(?:/evidence-requests|/recipients|/versions|/corrections)?|${VERSION}(?:/evidence-requests|/artifacts/${ARTIFACT})?)$`,
);
const INVITED_WRITE = new RegExp(`^(?:reports|${CASE}/(?:contributions|invitations|corrections))$`);
const INVITED_DELETE = new RegExp(`^${CASE}/invitations/${UUID}$`);

// Open citizen platform P0 routes (contract 521d74b)
const OPEN_READ = new RegExp(
  `^(?:me|me/(?:follows|receipts|activity|moderation-requests)|public-requests/${PUBLIC_REF}|receipts/${UUID}(?:/artifacts/${ARTIFACT})?|investigations|${CASE}(?:/evidence-requests|/versions|/corrections(?:/${UUID})?|/comments)?|${VERSION}(?:/evidence-requests|/artifacts/${ARTIFACT})?|admin/(?:accounts(?:/${UUID})?|moderation-requests|moderation-actions|audit|controls))$`,
);
const OPEN_POST = new RegExp(
  `^(?:me/(?:registration|sessions/revoke|close)|investigations|${CASE}/(?:contributions|corrections|comments)|comments/${UUID}/retract|moderation-requests|admin/(?:accounts/${UUID}/(?:restrictions|sessions/revoke)|restrictions/${UUID}/lift|moderation-requests/${UUID}/resolve|moderation-actions))$`,
);
const OPEN_PUT = new RegExp(
  `^(?:me/follows/${UUID}|admin/controls/${CONTROL_KEY})$`,
);
const OPEN_DELETE = new RegExp(`^me/follows/${UUID}$`);

export type WorkspacePathMode = "invited" | "open";

const CURSOR_RE = /^[A-Za-z0-9_.:-]{1,256}$/;
const TARGET_ID_RE = /^[A-Za-z0-9_.:-]{1,128}$/;
const HANDLE_RE = /^[a-z0-9-]{1,32}$/;
const ACTOR_RE = /^[A-Za-z0-9_.:-]{1,64}$/;
const AUDIT_ACTION_RE = /^[a-z]+\.[a-z]+$/;

const COMMENT_TARGET_KINDS = new Set(["version", "relationship", "evidence_request", "correction"]);
const MOD_ACTION_TARGET_KINDS = new Set(["investigation", "correction", "comment"]);
const MOD_REQUEST_STATES = new Set(["open", "resolved", "actioned", "dismissed", "upheld", "overturned", "all"]);
const MOD_REQUEST_KINDS = new Set(["flag", "dispute"]);
const ACCOUNT_STATUSES = new Set(["active", "suspended", "closed", "disabled"]);

const PAGINATED_OPEN_LISTS = new Set([
  "me/follows",
  "me/receipts",
  "me/activity",
  "me/moderation-requests",
  "investigations",
  "admin/accounts",
  "admin/moderation-requests",
  "admin/moderation-actions",
  "admin/audit",
]);

function validLimit(value: string, max: number): boolean {
  if (!/^[1-9][0-9]{0,2}$/.test(value)) return false;
  const n = Number(value);
  return n >= 1 && n <= max;
}

function validateOpenQuery(method: string, joined: string, key: string, value: string): boolean {
  if (method !== "GET") return false;

  const isComments = joined.endsWith("/comments");
  const isVersions = joined.endsWith("/versions");
  const isCorrections = joined.endsWith("/corrections");
  const isPaginated = PAGINATED_OPEN_LISTS.has(joined) || isComments;

  if (key === "limit") {
    return (isPaginated || isVersions) && validLimit(value, isVersions ? 100 : 50);
  }
  if (key === "before") {
    if (joined === "me/receipts") return UUID_RE.test(value);
    return isPaginated && CURSOR_RE.test(value);
  }
  if (key === "after_sequence") {
    return isVersions && /^[0-9]{1,19}$/.test(value);
  }
  if (key === "following" || key === "open_requests") {
    return joined === "investigations" && value === "true";
  }
  if (key === "state") {
    if (isCorrections) return value === "all";
    if (joined === "admin/moderation-requests") return MOD_REQUEST_STATES.has(value);
    return false;
  }
  if (key === "target_kind") {
    if (isComments) return COMMENT_TARGET_KINDS.has(value);
    if (joined === "admin/moderation-actions") return MOD_ACTION_TARGET_KINDS.has(value);
    return false;
  }
  if (key === "target_id") {
    return (isComments || joined === "admin/moderation-actions") && TARGET_ID_RE.test(value);
  }
  if (key === "status") {
    return joined === "admin/accounts" && ACCOUNT_STATUSES.has(value);
  }
  if (key === "handle") {
    return joined === "admin/accounts" && HANDLE_RE.test(value);
  }
  if (key === "kind") {
    return joined === "admin/moderation-requests" && MOD_REQUEST_KINDS.has(value);
  }
  if (key === "actor") {
    return joined === "admin/audit" && ACTOR_RE.test(value);
  }
  if (key === "action") {
    return joined === "admin/audit" && AUDIT_ACTION_RE.test(value);
  }
  if (key === "investigation_id") {
    return joined === "admin/audit" && UUID_RE.test(value);
  }
  return false;
}

export function workspacePath(
  method: string,
  path: string[],
  query: URLSearchParams,
  mode: WorkspacePathMode = "invited",
) {
  const joined = path.join("/");
  if (path.some((segment) => !/^[A-Za-z0-9][A-Za-z0-9_.:-]*$/.test(segment))) return null;

  if (mode === "open") {
    const allowed =
      method === "GET" ? OPEN_READ
        : method === "POST" ? OPEN_POST
          : method === "PUT" ? OPEN_PUT
            : method === "DELETE" ? OPEN_DELETE
              : null;
    if (!allowed || !allowed.test(joined)) return null;

    const filters = new URLSearchParams();
    for (const [key, value] of query) {
      if (filters.has(key)) return null;
      if (!validateOpenQuery(method, joined, key, value)) return null;
      filters.set(key, value);
    }
    const search = filters.toString();
    return `/${joined}${search ? `?${search}` : ""}`;
  }

  const allowed = method === "GET" ? INVITED_READ : method === "POST" ? INVITED_WRITE : INVITED_DELETE;
  if (!["GET", "POST", "DELETE"].includes(method) || !allowed.test(joined)) return null;

  const filters = new URLSearchParams();
  for (const [key, value] of query) {
    if (filters.has(key)) return null;
    const receipts = joined === "me/receipts";
    const versions = joined.endsWith("/versions");
    const limit = (receipts || versions) && key === "limit" && /^[1-9][0-9]{0,2}$/.test(value);
    const before = receipts && key === "before" && UUID_RE.test(value);
    const after = versions && key === "after_sequence" && /^[0-9]{1,19}$/.test(value);
    const correctionState = method === "GET" && joined.endsWith("/corrections") && key === "state" && value === "all";
    if (!limit && !before && !after && !correctionState) return null;
    filters.set(key, value);
  }
  const search = filters.toString();
  return `/${joined}${search ? `?${search}` : ""}`;
}
