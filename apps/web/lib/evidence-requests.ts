type EvidenceSourceView = {
  label: string;
  recordId: string;
  versionId: string;
  span?: { start: number; end: number };
};

export type EvidenceRequestView = {
  id: string;
  typeLabel: string;
  title: string;
  reason: string;
  sources: EvidenceSourceView[];
  limitations?: string[];
  candidate?: { sources: EvidenceSourceView[] };
  gap: "open" | "resolved" | "unknown";
  statusDetail?: string;
};

export type EvidenceRequestsView =
  | { kind: "unavailable" }
  | { kind: "available"; requests: EvidenceRequestView[]; fixture?: true };
