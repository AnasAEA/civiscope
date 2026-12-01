import type { ReactNode } from "react";

import { StatusBadge } from "./ui/status-badge";

const GAP_STATUS = {
  open: { label: "Gap open", tone: "warn" },
  resolved: { label: "Gap resolved", tone: "ok" },
  unknown: { label: "Gap not evaluated", tone: "neutral" },
} as const;

export function EvidenceRequestCard({
  title,
  gap,
  kind,
  requestId,
  candidateReceived = false,
  heading: Heading = "h3",
  children,
}: {
  title: string;
  gap: keyof typeof GAP_STATUS;
  kind: string;
  requestId?: string;
  candidateReceived?: boolean;
  heading?: "h3" | "h4";
  children: ReactNode;
}) {
  const isClaim = kind === "claim_primary_evidence";
  return (
    <article
      className={isClaim ? "evidence-request-card claim-request-card" : "evidence-request-card"}
      data-request-id={requestId}
      data-request-kind={kind}
    >
      <div className="demo-title">
        <Heading>{title}</Heading>
        <div className="citizen-hero-badges">
          {candidateReceived ? <StatusBadge label="Candidate received" tone="info" /> : null}
          <StatusBadge {...GAP_STATUS[gap]} />
        </div>
      </div>
      {children}
    </article>
  );
}
