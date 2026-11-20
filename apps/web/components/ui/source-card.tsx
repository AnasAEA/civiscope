import type { ReactNode } from "react";

import { StatusBadge } from "./status-badge";

export type DiscoveryMethod = "seed" | "hyperlink" | "feed" | "search_index" | "unknown";

const DISCOVERY_LABELS: Record<DiscoveryMethod, string> = {
  seed: "Submitted seed",
  hyperlink: "Linked page",
  feed: "From feed",
  search_index: "Search index",
  unknown: "Unknown discovery",
};

export type SourceCardProps = {
  title: string;
  sourceHostPath: string;
  discoveryMethod: DiscoveryMethod;
  depth?: number;
  declaredDate?: string | null;
  collectedAt?: string | null;
  lang?: string;
  action?: ReactNode;
  children?: ReactNode;
};

/**
 * Displays one collected source with human-readable identity (title + host/path),
 * discovery provenance, and separate declared vs. collection dates.
 * Reusable in #36 source lists and evidence drawers.
 */
export function SourceCard({
  title,
  sourceHostPath,
  discoveryMethod,
  depth,
  declaredDate,
  collectedAt,
  lang,
  action,
  children,
}: SourceCardProps) {
  const methodLabel =
    typeof depth === "number" && depth > 0
      ? `${DISCOVERY_LABELS[discoveryMethod]} · depth ${depth}`
      : DISCOVERY_LABELS[discoveryMethod];

  return (
    <article className="cs-source-card">
      <div className="cs-source-card-top">
        <div className="cs-source-card-heading">
          <h3 className="cs-source-title" lang={lang}>
            {title}
          </h3>
          <p className="cs-source-host">{sourceHostPath}</p>
        </div>
        <StatusBadge
          label={methodLabel}
          tone={discoveryMethod === "seed" ? "info" : "neutral"}
        />
      </div>

      <dl className="cs-source-dates">
        <div>
          <dt>Declared date</dt>
          <dd>{declaredDate ?? "No declared date in metadata"}</dd>
        </div>
        {collectedAt ? (
          <div>
            <dt>Collected</dt>
            <dd>{collectedAt}</dd>
          </div>
        ) : null}
      </dl>

      {children}
      {action ? <div className="cs-source-action">{action}</div> : null}
    </article>
  );
}
