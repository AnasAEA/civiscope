import type { ReactNode } from "react";

import { english } from "@/lib/i18n/english";
import type { Translator } from "@/lib/i18n/translator";
import { StatusBadge } from "./ui/status-badge";

const GAP_STATUS = {
  open: { label: "requests.gap.open", tone: "warn" },
  resolved: { label: "requests.gap.resolved", tone: "ok" },
  unknown: { label: "requests.gap.unknown", tone: "neutral" },
} as const;

export function EvidenceRequestCard({
  title,
  gap,
  kind,
  requestId,
  candidateReceived = false,
  heading: Heading = "h3",
  children,
  tr = english,
}: {
  title: string;
  gap: keyof typeof GAP_STATUS;
  kind: string;
  requestId?: string;
  candidateReceived?: boolean;
  heading?: "h3" | "h4";
  children: ReactNode;
  /** The reader's language; English when omitted (local demo app). */
  tr?: Translator;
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
          {candidateReceived ? <StatusBadge label={tr.t("portal.r.23")} tone="info" /> : null}
          <StatusBadge label={tr.t(GAP_STATUS[gap].label)} tone={GAP_STATUS[gap].tone} />
        </div>
      </div>
      {children}
    </article>
  );
}
