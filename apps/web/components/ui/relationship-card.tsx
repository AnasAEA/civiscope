import type { ReactNode } from "react";

import { StatusBadge } from "./status-badge";

export type RelationshipBasis = "observed" | "machine_inferred";

export type RelationshipCardProps = {
  basis: RelationshipBasis;
  typeLabel: string;
  sourceLabel: string;
  targetLabel: string;
  methodLabel?: string;
  rankLabel?: string;
  limitation?: string;
  children?: ReactNode;
  actions?: ReactNode;
};

/**
 * Separates observed links (explicit hyperlinks, shared wording) from
 * machine-inferred suggestions (BM25 / encoder) with visible limitations.
 */
export function RelationshipCard({
  basis,
  typeLabel,
  sourceLabel,
  targetLabel,
  methodLabel,
  rankLabel,
  limitation,
  children,
  actions,
}: RelationshipCardProps) {
  const isObserved = basis === "observed";
  const basisLabel = isObserved ? "Observed" : "Machine suggestion";

  return (
    <article
      className={`cs-relation-card cs-relation-card--${isObserved ? "observed" : "inferred"}`}
    >
      <div className="cs-relation-header">
        <div className="cs-relation-badges">
          <StatusBadge label={basisLabel} tone={isObserved ? "observed" : "inferred"} />
          <span className="cs-relation-type">{typeLabel}</span>
          {rankLabel ? <span className="cs-relation-meta">{rankLabel}</span> : null}
        </div>
        {methodLabel ? <span className="cs-relation-method">{methodLabel}</span> : null}
      </div>

      <p className="cs-relation-pair">
        <span>{sourceLabel}</span>
        <span className="cs-relation-arrow" aria-hidden="true">
          &rarr;
        </span>
        <span>{targetLabel}</span>
      </p>

      {children ? <div className="cs-relation-body">{children}</div> : null}

      {limitation ? <p className="cs-relation-limitation">{limitation}</p> : null}

      {actions ? <div className="cs-relation-actions">{actions}</div> : null}
    </article>
  );
}
