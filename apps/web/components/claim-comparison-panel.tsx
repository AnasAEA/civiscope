import Link from "next/link";

import {
  classifyComparisonOrigin,
  classifyEvidenceFinding,
  comparisonProfileKind,
  isSemanticComparisonMethod,
  isSemanticFallback,
  type ClaimComparisonEntry,
  type ClaimComparisonEvidence,
  type ComparisonOrigin,
  type ComparisonProfile,
  type EvidenceFindingOrigin,
} from "@/lib/claim-comparison";
import { backendText } from "@/lib/i18n/backend";
import { english } from "@/lib/i18n/english";
import type { MessageKey } from "@/lib/i18n/en";
import type { Translator } from "@/lib/i18n/translator";
import type { EvidenceSpan } from "@/lib/receipt-types";

import { StatusBadge, type BadgeTone } from "./ui/status-badge";

/** A reason or independence code in words when the dictionary has it, else the code spelled out. */
function formatCode(tr: Translator, code: string): string {
  return tr.maybe(`comparison.code.${code}`) ?? code.replaceAll("_", " ");
}

function comparisonStatusMeta(
  tr: Translator,
  status: ClaimComparisonEntry["status"],
  origin: ComparisonOrigin
): { label: string; tone: BadgeTone } {
  if (status === "abstains" || origin === "abstention") {
    return { label: tr.t("comparison.status.abstained"), tone: "neutral" };
  }
  const tone: BadgeTone = status === "supports" ? "ok" : "danger";
  const verdictless = status === "supports" ? "supports" : "contradicts";
  const prefix = origin === "model_assisted" ? "model" : origin === "mixed_rule_and_model" ? "mixed" : "rule";
  return { label: tr.t(`comparison.status.${prefix}.${verdictless}` as MessageKey), tone };
}

function evidenceBadgeMeta(
  tr: Translator,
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
        label: tr.t(item.relationship === "supports" ? "comparison.item.supportsModel" : "comparison.item.contradictsModel"),
        tone: item.relationship === "supports" ? "ok" : "danger",
      },
      originBadge: { label: tr.t("comparison.modelAssisted"), tone: "inferred" },
      itemClassName: "claim-comparison-item claim-comparison-item--model",
    };
  }
  if (findingOrigin === "rule_derived") {
    return {
      primary: {
        label: tr.t(item.relationship === "supports" ? "comparison.item.supportsRule" : "comparison.item.contradictsRule"),
        tone: item.relationship === "supports" ? "ok" : "danger",
      },
      originBadge: { label: tr.t("comparison.ruleDerived"), tone: "observed" },
      itemClassName: "claim-comparison-item claim-comparison-item--rule",
    };
  }
  if (findingOrigin === "repeated") {
    return {
      primary: {
        label: tr.t(item.sourceIndependence === "same_story" ? "comparison.item.repeatedStory" : "comparison.item.repeatedWording"),
        tone: "observed",
      },
      originBadge: null,
      itemClassName: "claim-comparison-item",
    };
  }
  return {
    primary: { label: tr.t("comparison.item.abstained"), tone: "neutral" },
    originBadge: null,
    itemClassName: "claim-comparison-item claim-comparison-item--abstention",
  };
}

export function ComparisonProfileNotice({
  profile,
  method,
  tr = english,
}: {
  profile?: ComparisonProfile | null;
  method?: { name: string; version: string } | null;
  /** The reader's language; English when omitted (local demo app). */
  tr?: Translator;
}) {
  const { t } = tr;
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
          <StatusBadge label={t("comparison.notice.fallbackBadge")} tone="warn" />
        ) : (
          <StatusBadge label={t("comparison.notice.semanticBadge")} tone="inferred" />
        )}
        {method ? <StatusBadge label={`${method.name} v${method.version}`} tone="neutral" /> : null}
      </div>
      {fallback ? (
        <p className="field-hint">
          {t(profile?.fallback ? "comparison.notice.fallbackWithReason" : "comparison.notice.fallback", {
            reason: profile?.fallback ?? "",
          })}
        </p>
      ) : (
        <p className="field-hint">
          {t("comparison.notice.semantic")}
        </p>
      )}
      {semanticActive && profile && profile.models.length > 0 ? (
        <details className="comparison-models-disclosure">
          <summary>{t("comparison.notice.models", { count: profile.models.length })}</summary>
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
  tr = english,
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
  /** The reader's language; English when omitted (local demo app). */
  tr?: Translator;
}) {
  const { t } = tr;
  const origin = classifyComparisonOrigin(comparison);
  const statusMeta = comparisonStatusMeta(tr, comparison.status, origin);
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
      {showProfileNotice ? <ComparisonProfileNotice profile={profile} method={method} tr={tr} /> : null}
      <div className="claim-comparison-head">
        <div className="citizen-hero-badges">
          <StatusBadge label={statusMeta.label} tone={statusMeta.tone} />
          {origin === "model_assisted" || origin === "mixed_rule_and_model" ? (
            <StatusBadge label={t("comparison.modelAssisted")} tone="inferred" />
          ) : null}
          {fallback ? <StatusBadge label={t("comparison.fallback")} tone="warn" /> : null}
          <StatusBadge label={t("comparison.reason", { reason: formatCode(tr, comparison.reason) })} tone="neutral" />
          <StatusBadge label={`${method.name} v${method.version}`} tone="inferred" />
        </div>
        <p className="field-hint">{t(`comparison.summary.${comparisonProfileKind(method, profile)}`)}</p>
      </div>

      {showClaimText ? (
        <p className="claim-comparison-claim">
          <strong>{t("comparison.claim")}</strong> “{comparison.claimText}”
        </p>
      ) : null}

      {comparison.evidence.length > 0 ? (
        <ul className="claim-comparison-list">
          {comparison.evidence.map((item, idx) => {
            const findingOrigin = classifyEvidenceFinding(item);
            const { primary, originBadge, itemClassName } = evidenceBadgeMeta(tr, item, findingOrigin);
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
                  {foundBySearch ? <StatusBadge label={t("dossier.discovery.search")} tone="neutral" /> : null}
                  {item.sourceIndependence === "same_story" && item.reason === "repeated_story" ? null : (
                    <>
                      <StatusBadge label={formatCode(tr, item.reason)} tone="neutral" />
                      <StatusBadge
                        label={
                          item.sourceIndependence === "reported_claim"
                            ? t("comparison.independence.reported")
                            : item.sourceIndependence === "shared_wording"
                              ? t("comparison.independence.shared")
                              : t("comparison.independence.other", { value: formatCode(tr, item.sourceIndependence) })
                        }
                        tone={["reported_claim", "shared_wording"].includes(item.sourceIndependence) ? "warn" : "neutral"}
                      />
                    </>
                  )}
                </div>
                <p className="text-[14px] text-fg">{backendText(tr, item.detail)}</p>
                {foundBySearch ? (
                  <p className="field-hint" data-field="search-discovery-note">
                    {t("comparison.searchNote")}
                    {item.relationship === "supports" && item.sourceIndependence !== "independent"
                      ? ` ${t("comparison.searchNoteSupports")}`
                      : ""}
                  </p>
                ) : null}
                {item.uncertainty ? (
                  <p className="field-hint">{t("comparison.uncertainty", { text: backendText(tr, item.uncertainty) })}</p>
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
                      {t("comparison.inspect", { start: item.span.start, end: item.span.end })}
                    </a>
                  ) : (
                    <Link href={href} className="quote-link">
                      {t("comparison.inspect", { start: item.span.start, end: item.span.end })}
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
