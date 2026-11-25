const UUID = "[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}";
const ARTIFACT = "[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}";
const PUBLIC_REF = "prq_[a-z2-7]{26}";
const CASE = `investigations/${UUID}`;
const VERSION = `${CASE}/versions/${UUID}`;
const READ = new RegExp(
  `^(?:me|me/receipts|public-requests/${PUBLIC_REF}|receipts/${UUID}(?:/artifacts/${ARTIFACT})?|${CASE}(?:/evidence-requests|/recipients|/versions|/corrections)?|${VERSION}(?:/evidence-requests|/artifacts/${ARTIFACT})?)$`,
);
const WRITE = new RegExp(`^(?:reports|${CASE}/(?:contributions|invitations|corrections))$`);
const REVOKE = new RegExp(`^${CASE}/invitations/${UUID}$`);

export function workspacePath(method: string, path: string[], query: URLSearchParams) {
  const joined = path.join("/");
  if (path.some((segment) => !/^[A-Za-z0-9][A-Za-z0-9_.:-]*$/.test(segment))) return null;
  const allowed = method === "GET" ? READ : method === "POST" ? WRITE : REVOKE;
  if (!["GET", "POST", "DELETE"].includes(method) || !allowed.test(joined)) return null;

  const filters = new URLSearchParams();
  for (const [key, value] of query) {
    if (filters.has(key)) return null;
    const receipts = joined === "me/receipts";
    const versions = joined.endsWith("/versions");
    const limit = (receipts || versions) && key === "limit" && /^[1-9][0-9]{0,2}$/.test(value);
    const before = receipts && key === "before" && new RegExp(`^${UUID}$`).test(value);
    const after = versions && key === "after_sequence" && /^[0-9]{1,19}$/.test(value);
    const correctionState = method === "GET" && joined.endsWith("/corrections") && key === "state" && value === "all";
    if (!limit && !before && !after && !correctionState) return null;
    filters.set(key, value);
  }
  const search = filters.toString();
  return `/${joined}${search ? `?${search}` : ""}`;
}
