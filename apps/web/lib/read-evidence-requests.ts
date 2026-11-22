import type { DemoVersion } from "./demo-api";
import type { EvidenceRequestsView } from "./evidence-requests";

// The version API does not publish evidence requests yet.
export const readEvidenceRequests: (record: DemoVersion) => EvidenceRequestsView =
  () => ({ kind: "unavailable" });
