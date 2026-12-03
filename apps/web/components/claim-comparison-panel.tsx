import Link from "next/link";

import {
  classifyComparisonOrigin,
  classifyEvidenceFinding,
  comparisonProfileSummary,
  isSemanticComparisonMethod,
  isSemanticFallback,
  type ClaimComparisonEntry,
  type ClaimComparisonEvidence,
  type ComparisonOrigin,
  type ComparisonProfile,
  type EvidenceFindingOrigin,
} from "@/lib/claim-comparison";
import type { EvidenceSpan } from "@/lib/receipt-types";

import { StatusBadge, type BadgeTone } from "./ui/status-badge";

function formatCode(code: string): string {
  return code.replaceAll("_", " ");
}

function comparisonStatusMeta(
  status: ClaimComparisonEntry["status"],
  origin: ComparisonOrigin
): { label: string; tone: BadgeTone } {
  if (status === "abstains" || origin === "abstention") {
    return { label: "Abstained: insufficient evidence", tone: "neutral" };
  }
  const tone: BadgeTone = status === "supports" ? "ok" : "danger";
  if (origin === "model_assisted") {
    return {
      label: status === "supports" ? "Model-assisted: supports" : "Model-assisted: contradicts",
      tone,
    };
  }
  if (origin === "mixed_rule_and_model") {
    return {
      label: status === "supports" ? "Rule + model: supports" : "Rule + model: contradicts",
      tone,
    };
  }
  return {
    label: status === "supports" ? "Bounded rule: supports" : "Bounded rule: contradicts",
    tone,
  };
}

function evidenceBadgeMeta(
  item: ClaimComparisonEvidence,
  findingOrigin: EvidenceFindingOrigin
): {
  primary: { label: string; tone: BadgeTone };
  originBadge: { label: string; tone: BadgeTone } | null;
  itemClassName: string;
} {
  if (findingOrigin === "model_assisted") {
    return {
      primary: {
        label:
          item.relationship === "supports"
            ? "Supports (model-assisted)"
            : "Contradicts (model-assisted)",
        tone: item.relationship === "supports" ? "ok" : "danger",
      },
      originBadge: { label: "Model-assisted", tone: "inferred" },
      itemClassName: "claim-comparison-item claim-comparison-item--model",
    };
  }
  if (findingOrigin === "rule_derived") {
    return {
      primary: {
        label: item.relationship === "supports" ? "Supports (rule)" : "Contradicts (rule)",
        tone: item.relationship === "supports" ? "ok" : "danger",
      },
      originBadge: { label: "Rule-derived", tone: "observed" },
      itemClassName: "claim-comparison-item claim-comparison-item--rule",
    };
  }
  if (findingOrigin === "repeated") {
    return {
      primary: {
        label: item.sourceIndependence === "same_story" ? "Repeated story" : "Repeated wording",
        tone: "observed",
      },
      originBadge: null,
      itemClassName: "claim-comparison-item",
    };
  }
  return {
    primary: { label: "Abstained", tone: "neutral" },
    originBadge: null,
    itemClassName: "claim-comparison-item claim-comparison-item--abstention",
  };
}

export function ComparisonProfileNotice({
  profile,
  method,
}: {
  profile?: ComparisonProfile | null;
  method?: { name: string; version: string } | null;
}) {
  const fallback = isSemanticFallback(profile);
  const semanticActive =
    !fallback && (profile?.used === "semantic" || (method ? isSemanticComparisonMethod(method) : false));

  if (!fallback && !semanticActive) {
    return null;
  }

  return (
    <div
      className={fallback ? "claim-comparison-fallback" : "claim-comparison-profile-bar"}
      data-section={fallback ? "comparison-fallback-notice" : "comparison-semantic-notice"}
      role={fallback ? "status" : undefined}
    >
      <div className="citizen-hero-badges">
        {fallback ? (
          <StatusBadge label="Deterministic fallback active" tone="warn" />
        ) : (
          <StatusBadge label="Semantic comparison profile" tone="inferred" />
        )}
        {method ? <StatusBadge label={`${method.name} v${method.version}`} tone="neutral" /> : null}
      </div>
      {fallback ? (
        <p className="field-hint">
          Semantic comparison was requested but fell back to deterministic rules
          {profile?.fallback ? ` (${profile.fallback})` : ""}. Findings below are rule-derived only.
        </p>
      ) : (
        <p className="field-hint">
          Deterministic rules check the selected passages first. A gated semantic verifier reads passages the rules leave unaddressed. Model-assisted findings are bounded passage checks, not factual probabilities or verdicts.
        </p>
      )}
      {semanticActive && profile && profile.models.length > 0 ? (
        <details className="comparison-models-disclosure">
          <summary>Pinned semantic models ({profile.models.length})</summary>
          <ul className="comparison-models-list">
            {profile.models.map((m) => (
              <li key={`${m.repository}@${m.revision}:${m.file}`}>
                <code>{m.repository}</code> · <code>{m.file}</code> · rev <code>{m.revision.slice(0, 12)}</code>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </div>
  );
}

export function ClaimComparisonPanel({
  comparison,
  method,
  profile,
  versionRecordId,
  discoveryMethodFor,
  showClaimText = false,
  showProfileNotice = false,
  spanHref,
  onSelectSpan,
}: {
  comparison: ClaimComparisonEntry;
  method: { name: string; version: string };
  profile?: ComparisonProfile | null;
  versionRecordId?: string;
  // How the cited saved page was found (provenance.discovery_method), when the caller knows it.
  discoveryMethodFor?: (artifactVersionId: string) => string | null;
  showClaimText?: boolean;
  showProfileNotice?: boolean;
  spanHref: (span: EvidenceSpan) => string;
  onSelectSpan?: (span: EvidenceSpan) => void;
}) {
  const origin = classifyComparisonOrigin(comparison);
  const statusMeta = comparisonStatusMeta(comparison.status, origin);
  const fallback = isSemanticFallback(profile);

  return (
    <div
      className="claim-comparison-panel"
      data-section="bounded-claim-comparison"
      data-claim-id={comparison.claimId}
      data-version-record-id={versionRecordId}
      data-comparison-origin={origin}
      data-comparison-profile={fallback ? "deterministic_fallback" : profile?.used ?? (isSemanticComparisonMethod(method) ? "semantic" : "deterministic")}
    >
      {showProfileNotice ? <ComparisonProfileNotice profile={profile} method={method} /> : null}
      <div className="claim-comparison-head">
        <div className="citizen-hero-badges">
          <StatusBadge label={statusMeta.label} tone={statusMeta.tone} />
          {origin === "model_assisted" || origin === "mixed_rule_and_model" ? (
            <StatusBadge label="Model-assisted" tone="inferred" />
          ) : null}
          {fallback ? <StatusBadge label="Deterministic fallback" tone="warn" /> : null}
          <StatusBadge label={`Reason: ${formatCode(comparison.reason)}`} tone="neutral" />
          <StatusBadge label={`${method.name} v${method.version}`} tone="inferred" />
        </div>
        <p className="field-hint">{comparisonProfileSummary(method, profile)}</p>
      </div>

      {showClaimText ? (
        <p className="claim-comparison-claim">
          <strong>Compared claim:</strong> “{comparison.claimText}”
        </p>
      ) : null}

      {comparison.evidence.length > 0 ? (
        <ul className="claim-comparison-list">
          {comparison.evidence.map((item, idx) => {
            const findingOrigin = classifyEvidenceFinding(item);
            const { primary, originBadge, itemClassName } = evidenceBadgeMeta(item, findingOrigin);
            const href = spanHref(item.span);
            // A page found by search is a lead, not a second witness: the bundle records how it
            // was found, and source_independence says whether independence was checked.
            const foundBySearch = discoveryMethodFor?.(item.span.artifact_version_id) === "search_index";
            return (
              <li
                key={`${item.span.artifact_version_id}:${item.span.start}:${item.span.end}:${idx}`}
                className={itemClassName}
                data-finding-origin={findingOrigin}
                data-discovery-method={foundBySearch ? "search_index" : undefined}
              >
                <div className="citizen-hero-badges">
                  <StatusBadge label={primary.label} tone={primary.tone} />
                  {originBadge ? (
                    <StatusBadge label={originBadge.label} tone={originBadge.tone} />
                  ) : null}
                  {foundBySearch ? <StatusBadge label="Found via search" tone="neutral" /> : null}
                  {item.sourceIndependence === "same_story" && item.reason === "repeated_story" ? null : (
                    <>
                      <StatusBadge label={formatCode(item.reason)} tone="neutral" />
                      <StatusBadge
                        label={
                          item.sourceIndependence === "reported_claim"
                            ? "Report of the claim"
                            : item.sourceIndependence === "shared_wording"
                              ? "Shared wording (not independent)"
                              : `Independence: ${formatCode(item.sourceIndependence)}`
                        }
                        tone={["reported_claim", "shared_wording"].includes(item.sourceIndependence) ? "warn" : "neutral"}
                      />
                    </>
                  )}
                </div>
                <p className="text-[14px] text-fg">{item.detail}</p>
                {foundBySearch ? (
                  <p className="field-hint" data-field="search-discovery-note">
                    Found by search, not through links from the submitted page.
                    {item.relationship === "supports" && item.sourceIndependence !== "independent"
                      ? " It supports the claim, but Civiscope has not checked whether this source is independent of the submitted page."
                      : ""}
                  </p>
                ) : null}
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
