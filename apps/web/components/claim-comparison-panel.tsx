import Link from "next/link";

import type { ClaimComparisonEntry } from "@/lib/claim-comparison";
import type { EvidenceSpan } from "@/lib/receipt-types";

import { StatusBadge, type BadgeTone } from "./ui/status-badge";

const STATUS_META: Record<
  ClaimComparisonEntry["status"],
  { label: string; tone: BadgeTone }
> = {
  supports: { label: "Bounded rule: supports", tone: "ok" },
  contradicts: { label: "Bounded rule: contradicts", tone: "danger" },
  abstains: { label: "Bounded rule: abstains", tone: "neutral" },
};

const RELATIONSHIP_META: Record<string, { label: string; tone: BadgeTone }> = {
  supports: { label: "Supports (rule)", tone: "ok" },
  contradicts: { label: "Contradicts (rule)", tone: "danger" },
  insufficient: { label: "Insufficient", tone: "neutral" },
  repeated: { label: "Repeated wording", tone: "observed" },
};

function formatCode(code: string): string {
  return code.replaceAll("_", " ");
}

export function ClaimComparisonPanel({
  comparison,
  method,
  showClaimText = false,
  spanHref,
  onSelectSpan,
}: {
  comparison: ClaimComparisonEntry;
  method: { name: string; version: string };
  showClaimText?: boolean;
  spanHref: (span: EvidenceSpan) => string;
  onSelectSpan?: (span: EvidenceSpan) => void;
}) {
  const statusMeta = STATUS_META[comparison.status];
  return (
    <div className="claim-comparison-panel" data-section="bounded-claim-comparison">
      <div className="claim-comparison-head">
        <div className="citizen-hero-badges">
          <StatusBadge label={statusMeta.label} tone={statusMeta.tone} />
          <StatusBadge label={`Reason: ${formatCode(comparison.reason)}`} tone="neutral" />
          <StatusBadge label={`${method.name} v${method.version}`} tone="inferred" />
        </div>
        <p className="field-hint">
          Bounded rule comparison over stored passages — distinct from lexical relevance. Claim gaps stay open for human review.
        </p>
      </div>

      {showClaimText ? (
        <p className="claim-comparison-claim">
          <strong>Compared claim:</strong> “{comparison.claimText}”
        </p>
      ) : null}

      {comparison.evidence.length > 0 ? (
        <ul className="claim-comparison-list">
          {comparison.evidence.map((item, idx) => {
            const relMeta = RELATIONSHIP_META[item.relationship] ?? {
              label: formatCode(item.relationship),
              tone: "neutral" as BadgeTone,
            };
            const href = spanHref(item.span);
            return (
              <li
                key={`${item.span.artifact_version_id}:${item.span.start}:${item.span.end}:${idx}`}
                className="claim-comparison-item"
              >
                <div className="citizen-hero-badges">
                  <StatusBadge label={relMeta.label} tone={relMeta.tone} />
                  <StatusBadge label={formatCode(item.reason)} tone="neutral" />
                  <StatusBadge
                    label={
                      item.sourceIndependence === "shared_wording"
                        ? "Shared wording (not independent)"
                        : `Independence: ${formatCode(item.sourceIndependence)}`
                    }
                    tone={item.sourceIndependence === "shared_wording" ? "warn" : "neutral"}
                  />
                </div>
                <p className="text-[14px] text-fg">{item.detail}</p>
                {item.uncertainty ? (
                  <p className="field-hint">Uncertainty: {item.uncertainty}</p>
                ) : null}
                <blockquote className="dossier-quote-block">“{item.span.quote}”</blockquote>
                <div className="claim-source-row">
                  {onSelectSpan ? (
                    <a
                      href={href}
                      className="quote-link"
                      onClick={(event) => {
                        event.preventDefault();
                        onSelectSpan(item.span);
                      }}
                    >
                      Inspect exact passage ({item.span.start}–{item.span.end})
                    </a>
                  ) : (
                    <Link href={href} className="quote-link">
                      Inspect exact passage ({item.span.start}–{item.span.end})
                    </Link>
                  )}
                  <code className="text-[12px]">{item.span.artifact_version_id}</code>
                </div>
              </li>
            );
          })}
        </ul>
      ) : null}
    </div>
  );
}
