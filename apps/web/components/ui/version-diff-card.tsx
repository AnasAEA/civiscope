import Link from "next/link";

import { StatusBadge } from "./status-badge";

export type VersionDiffItem = {
  kind: "added" | "removed" | "suppressed" | "changed";
  summary: string;
  href?: string;
  detail?: string;
};

export type VersionDiffCardProps = {
  versionLabel: string;
  previousLabel?: string | null;
  statusLabel?: string;
  items: readonly VersionDiffItem[];
  emptyMessage?: string;
  recalculated?: readonly string[];
};

const DIFF_PREFIX: Record<VersionDiffItem["kind"], string> = {
  added: "+",
  removed: "-",
  suppressed: "×",
  changed: "·",
};

/**
 * Displays an immutable machine version summary and its structured diff
 * against the prior version. Designed for #38 version history and #43 corrections.
 */
export function VersionDiffCard({
  versionLabel,
  previousLabel,
  statusLabel = "Unendorsed machine version",
  items,
  emptyMessage = "No content changes from the previous version.",
  recalculated = [],
}: VersionDiffCardProps) {
  return (
    <section className="cs-version-card" aria-label={`Version ${versionLabel} summary`}>
      <div className="cs-version-header">
        <div>
          <strong className="cs-version-label">{versionLabel}</strong>
          {previousLabel ? (
            <span className="cs-version-prev"> compared to {previousLabel}</span>
          ) : null}
        </div>
        <StatusBadge label={statusLabel} tone="neutral" />
      </div>

      {items.length > 0 ? (
        <ul className="cs-diff-list">
          {items.map((item, idx) => (
            <li key={`${item.kind}-${idx}`} className={`cs-diff-item cs-diff-item--${item.kind}`}>
              <span className="cs-diff-marker" aria-hidden="true">
                {DIFF_PREFIX[item.kind]}
              </span>
              <div>
                {item.href ? <Link className="quote-link" href={item.href}>{item.summary}</Link> : <span>{item.summary}</span>}
                {item.detail ? <p>{item.detail}</p> : null}
              </div>
            </li>
          ))}
        </ul>
      ) : !recalculated.length ? (
        <p className="cs-diff-empty">{emptyMessage}</p>
      ) : null}
      {recalculated.length ? (
        <details className="cs-diff-empty">
          <summary>{recalculated.length} suggestion {recalculated.length === 1 ? "score" : "scores"} recalculated</summary>
          <ul>{recalculated.map((label, index) => <li key={index}>{label}</li>)}</ul>
        </details>
      ) : null}
    </section>
  );
}
