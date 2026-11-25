import type { ReactNode } from "react";

import { StatusBadge } from "./ui/status-badge";

const GAP_STATUS = {
  open: { label: "Gap open", tone: "warn" },
  resolved: { label: "Gap resolved", tone: "ok" },
  unknown: { label: "Gap not evaluated", tone: "neutral" },
} as const;

export function EvidenceRequestCard({ title, gap, kind, requestId, heading: Heading = "h3", children }: {
  title: string;
  gap: keyof typeof GAP_STATUS;
  kind: string;
  requestId?: string;
  heading?: "h3" | "h4";
  children: ReactNode;
}) {
  return (
    <article className="evidence-request-card" data-request-id={requestId} data-request-kind={kind}>
      <div className="demo-title">
        <Heading>{title}</Heading>
        <StatusBadge {...GAP_STATUS[gap]} />
      </div>
      {children}
    </article>
  );
}
