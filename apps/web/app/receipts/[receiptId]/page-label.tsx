import Link from "next/link";

import { formatUtc, type ResolvedPage } from "@/lib/investigation";

type PageLabelProps = {
  page: ResolvedPage;
  receiptId: string;
  compact?: boolean;
};

function formatDiscoveryBadge(page: ResolvedPage): string | null {
  if (page.discovery.kind === "unknown") {
    return "Discovery unknown";
  }
  const { method, depth } = page.discovery;
  if (method === "seed") {
    return page.isSubmitted ? null : `Found via seed, depth ${depth}`;
  }
  if (method === "hyperlink") {
    return `Found via link, depth ${depth}`;
  }
  if (method === "feed") {
    return `Found via feed, depth ${depth}`;
  }
  if (method === "search_index") {
    return "Found via search index";
  }
  return method;
}

function formatDeclaredBadge(page: ResolvedPage): string {
  const { declared } = page;
  if (declared.kind === "exact") {
    return `Declared ${formatUtc(declared.iso)}`;
  }
  if (declared.kind === "notExact") {
    return `Declared “${declared.raw}” (no exact time)`;
  }
  if (declared.kind === "none") {
    return "No declared date";
  }
  return "Declared date unknown";
}

export function PageLabel({ page, receiptId, compact = false }: PageLabelProps) {
  const displayTitle = page.title ?? page.hostAndPath;
  const readerHref = `/receipts/${receiptId}/artifacts/${encodeURIComponent(page.versionId)}`;
  const discoveryText = !compact ? formatDiscoveryBadge(page) : null;
  const declaredText = !compact ? formatDeclaredBadge(page) : null;

  return (
    <div className={compact ? "page-label page-label-compact" : "page-label"}>
      <p className="page-label-title-row">
        {page.isUnknown ? (
          <span className="page-label-unknown">{displayTitle}</span>
        ) : (
          <Link href={readerHref} className="page-label-link">
            {displayTitle}
          </Link>
        )}
      </p>

      <p className="page-label-address-row">
        <code className="page-label-address">{page.hostAndPath}</code>
      </p>

      {!compact ? (
        <p className="page-label-badges">
          {page.isSubmitted ? (
            <span className="meta-badge meta-badge-submitted">Submitted page</span>
          ) : null}
          {discoveryText ? <span className="meta-badge">{discoveryText}</span> : null}
          {declaredText ? <span className="meta-badge">{declaredText}</span> : null}
        </p>
      ) : null}
    </div>
  );
}
