"use client";

import {
  BookOpen,
  Calendar,
  ExternalLink,
  Eye,
  GitBranch,
  Layers,
  ShieldAlert,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

import { ComparisonProfileNotice } from "@/components/claim-comparison-panel";
import { StatusBadge } from "@/components/ui/status-badge";
import { comparisonProfileKind } from "@/lib/claim-comparison";
import { backendText } from "@/lib/i18n/backend";
import { useI18n } from "@/lib/i18n/react";
import type { Translator } from "@/lib/i18n/translator";
import type { EvidenceSourceView } from "@/lib/evidence-requests";
import {
  formatUtc,
  hostAndPath,
  partitionRelationships,
} from "@/lib/investigation";
import type { ParsedLiveBundle } from "@/lib/live-bundle";
import type { EvidenceSpan } from "@/lib/receipt-types";
import {
  buildCitizenFindings,
  sourceResolver,
  type SourceRole,
} from "../../lib/citizen-findings";
import {
  buildEvidenceGraphModel,
  buildInvestigationOverviewStats,
  buildOpenQuestions,
  fetchStatusText,
  groupAndPrioritizeEvidenceRequests,
  placeClaimComparisons,
} from "../../lib/investigation-view-model";
import { EvidenceGraph } from "./evidence-graph";
import { FindingsView } from "./findings-view";
import { GroupedEvidenceRequests } from "./grouped-evidence-requests";
import { InvestigationOverview } from "./investigation-overview";
import { contributionAccessNote, type ContributionAccess } from "./open-questions";
import { QuestionFindingsView } from "./question-findings-view";

export type InvestigationTabId = "findings" | "evidence" | "sources" | "connections" | "methodology";

function roleLabel(tr: Translator, role: SourceRole, discoveryMethod: string | null | undefined): string {
  if (role === "submitted") return tr.t("dossier.discovery.submittedArticle");
  if (role === "contributed") return tr.t("dossier.discovery.contributed");
  if (discoveryMethod === "hyperlink") return tr.t("dossier.discovery.hyperlink");
  if (discoveryMethod === "feed") return tr.t("dossier.discovery.feed");
  if (discoveryMethod === "search_index") return tr.t("dossier.discovery.search");
  return tr.t("dossier.discovery.saved");
}

function enumText(tr: Translator, group: "stopReason" | "runStatus", value: string): string {
  return tr.maybe(`${group}.${value}`) ?? value.replaceAll("_", " ");
}

function spanSource(span: EvidenceSpan, label: string): EvidenceSourceView {
  return {
    label,
    recordId: "",
    versionId: span.artifact_version_id,
    span: { start: span.start, end: span.end },
    quote: span.quote,
  };
}

export function DossierWorkspace({
  bundle,
  citizenQuestion,
  access,
  defaultTab = "findings",
  contributionPanel,
  contributionRequestId,
  onOpenArtifact,
  onSelectSource,
  onContributeRequest,
}: {
  bundle: ParsedLiveBundle;
  citizenQuestion: string | null;
  access: ContributionAccess;
  defaultTab?: InvestigationTabId;
  contributionPanel?: ReactNode;
  contributionRequestId?: string | null;
  onOpenArtifact: (versionId: string) => void;
  onSelectSource: (source: EvidenceSourceView) => void;
  onContributeRequest: (requestId: string) => void;
}) {
  const tr = useI18n();
  const { t } = tr;
  const [activeTab, setActiveTab] = useState<InvestigationTabId>(defaultTab);
  const tabRefs = useRef<Partial<Record<InvestigationTabId, HTMLButtonElement | null>>>({});

  useEffect(() => {
    if (typeof window === "undefined") return;
    if (window.location.hash === "#evidence-requests") {
      void Promise.resolve().then(() => setActiveTab("evidence"));
    }
  }, []);

  const canContribute = access.allowed;
  const focused = bundle.questionFindings !== undefined;
  const focusedRequests = useMemo(() => {
    if (!bundle.questionFindings || bundle.evidenceRequests?.kind !== "available") return [];
    const open = new Map(bundle.evidenceRequests.requests.filter((request) => request.gap === "open").map((request) => [request.id, request]));
    return [...new Set(bundle.questionFindings.actionable_request_ids)].flatMap((id) => {
      const request = open.get(id);
      return request ? [request] : [];
    });
  }, [bundle]);
  const evidenceRequests = useMemo(() => {
    const requests = bundle.evidenceRequests;
    return focused && requests?.kind === "available" ? { ...requests, requests: focusedRequests } : requests;
  }, [bundle, focused, focusedRequests]);
  const grouped = useMemo(() => groupAndPrioritizeEvidenceRequests(evidenceRequests, tr, 2), [evidenceRequests, tr]);
  const graph = useMemo(() => buildEvidenceGraphModel(bundle, grouped, tr), [bundle, grouped, tr]);
  const stats = buildInvestigationOverviewStats(bundle, graph);
  const findings = useMemo(() => buildCitizenFindings({ ...bundle, evidenceRequests }, tr), [bundle, evidenceRequests, tr]);
  const questions = useMemo(() => buildOpenQuestions(grouped, tr), [grouped, tr]);
  const resolveSource = useMemo(() => sourceResolver(bundle), [bundle]);
  const artifacts = Object.values(bundle.artifactsById);
  const accessNote = contributionAccessNote(access, tr);
  const partitioned = bundle.investigation
    ? partitionRelationships(
        bundle.investigation.version.relationships,
        stats.seedVersionId
      )
    : null;

  const tabs: Array<{ id: InvestigationTabId; label: string; count?: number }> = [
    { id: "findings", label: t("dossier.tab.findings") },
    { id: "evidence", label: t("dossier.tab.evidence"), count: grouped.totalOpen },
    { id: "sources", label: t("dossier.tab.sources"), count: artifacts.length },
    {
      id: "connections",
      label: t("dossier.tab.connections"),
      count: partitioned ? partitioned.observed.length + partitioned.inferred.length : 0,
    },
    { id: "methodology", label: t("dossier.tab.methodology") },
  ];

  const comparisonPlacement = placeClaimComparisons(bundle.claimComparisons, grouped);

  // WAI-ARIA tabs with automatic activation: arrows move and select, Home/End jump, Tab leaves.
  function handleTabKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let next: number | null = null;
    if (event.key === "ArrowRight") next = (index + 1) % tabs.length;
    else if (event.key === "ArrowLeft") next = (index - 1 + tabs.length) % tabs.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = tabs.length - 1;
    if (next === null) return;
    event.preventDefault();
    const target = tabs[next].id;
    setActiveTab(target);
    tabRefs.current[target]?.focus();
  }

  function handleContributeFromAnyTab(requestId: string) {
    setActiveTab("evidence");
    onContributeRequest(requestId);
  }

  function handleSelectSpan(span: EvidenceSpan) {
    onSelectSource(spanSource(span, resolveSource(span.artifact_version_id).title));
  }

  return (
    <div
      className="space-y-6"
      data-section="dossier-workspace"
      data-version-record-id={bundle.versionRecordId ?? undefined}
    >
      {/* Accessible tab bar */}
      <div
        role="tablist"
        aria-label={t("dossier.sections")}
        className="flex flex-wrap gap-1.5 border-b border-line pb-3"
      >
        {tabs.map((tab, index) => {
          const selected = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              ref={(node) => {
                tabRefs.current[tab.id] = node;
              }}
              id={`dossier-tab-${tab.id}`}
              type="button"
              role="tab"
              aria-selected={selected}
              aria-controls={selected ? `dossier-panel-${tab.id}` : undefined}
              tabIndex={selected ? 0 : -1}
              onClick={() => setActiveTab(tab.id)}
              onKeyDown={(event) => handleTabKeyDown(event, index)}
              className={`inline-flex min-h-10 items-center gap-2 rounded-lg border px-3.5 py-2 text-[14px] font-medium transition-colors ${
                selected
                  ? "border-accent-strong bg-band/60 text-accent-deep shadow-xs"
                  : "border-transparent bg-transparent text-fg-2 hover:bg-muted/70 hover:text-fg"
              }`}
            >
              <span>{tab.label}</span>
              {typeof tab.count === "number" ? (
                <span
                  className={`rounded-full px-2 py-0.5 text-[12px] tabular-nums ${
                    selected ? "bg-accent-strong text-white" : "bg-muted text-fg-2"
                  }`}
                >
                  {tab.count}
                </span>
              ) : null}
            </button>
          );
        })}
      </div>

      <div
        role="tabpanel"
        id={`dossier-panel-${activeTab}`}
        aria-labelledby={`dossier-tab-${activeTab}`}
        tabIndex={0}
        className="rounded-lg focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-accent-strong"
      >
        {/* Findings: what the saved evidence says about each compared claim */}
        {activeTab === "findings" ? (
          <FindingsView
            findings={findings}
            questions={questions}
            questionContext={
              <QuestionFindingsView
                question={citizenQuestion}
                bundle={bundle}
                requests={focusedRequests}
                access={access}
                onSelectSpan={handleSelectSpan}
                onContributeRequest={handleContributeFromAnyTab}
                onOpenDiagnostics={() => setActiveTab("methodology")}
              />
            }
            focused={focused}
            access={access}
            onSelectSpan={handleSelectSpan}
            onContributeRequest={handleContributeFromAnyTab}
            onOpenTab={setActiveTab}
          />
        ) : null}

        {/* Help investigate: contribution form, guidance and every evidence request */}
        {activeTab === "evidence" ? (
          <div className="space-y-6">
            {!focused || focusedRequests.some((request) => request.id === contributionRequestId) ? contributionPanel : null}
            <section
              className="space-y-3 rounded-2xl border border-line bg-card p-5 shadow-xs"
              aria-labelledby="help-guidance-heading"
              data-section="help-guidance"
            >
              <h2 id="help-guidance-heading" className="text-[18px] font-semibold text-fg">
                {t("dossier.help.title")}
              </h2>
              <ul className="list-disc space-y-1.5 pl-5 text-[14px] leading-relaxed text-fg-2">
                <li>
                  {t("dossier.help.pick")}
                </li>
                <li>
                  {t("dossier.help.compare")}
                </li>
                <li>
                  {t("dossier.help.received")}
                </li>
              </ul>
              {accessNote ? (
                <p className="text-[13.5px] font-medium text-fg" data-field="contribution-access">
                  {accessNote}
                </p>
              ) : null}
            </section>
            <GroupedEvidenceRequests
              grouped={grouped}
              claimComparisons={bundle.claimComparisons}
              comparisonProfile={bundle.comparisonProfile}
              discoveryMethodFor={(versionId) => bundle.artifactsById[versionId]?.provenance.discovery_method ?? null}
              canContribute={canContribute}
              onSelectSource={onSelectSource}
              onContribute={onContributeRequest}
            />
          </div>
        ) : null}

        {/* Sources: every saved page and its role */}
        {activeTab === "sources" ? (
          <section className="space-y-4" aria-label={t("dossier.sources.region")} data-section="saved-sources">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <div>
                <h2 className="text-[20px] font-semibold text-fg">
                  {t("dossier.sources.title", { count: artifacts.length })}
                </h2>
                <p className="text-[14px] text-fg-2">{t("dossier.sources.intro")}</p>
              </div>
            </div>

            <ul className="grid gap-4 md:grid-cols-2">
              {artifacts.map((art) => {
                const declared = art.declared;
                const role = resolveSource(art.version_id).role;
                const isSeed = role === "submitted";
                return (
                  <li
                    key={art.version_id}
                    className="flex flex-col justify-between gap-3 rounded-xl border border-line bg-card p-5 shadow-xs"
                  >
                    <div className="space-y-2.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <StatusBadge
                          label={roleLabel(tr, role, art.provenance.discovery_method)}
                          tone={isSeed ? "ok" : role === "contributed" ? "warn" : "info"}
                        />
                        {art.provenance.collected_at ? (
                          <StatusBadge
                            label={t("dossier.sources.saved", { date: formatUtc(art.provenance.collected_at) })}
                            tone="neutral"
                          />
                        ) : null}
                      </div>
                      <h3 lang={art.language ?? ""} dir="auto" className="text-[16.5px] font-semibold leading-snug text-fg">
                        {art.title ?? hostAndPath(art.source_url)}
                      </h3>
                      <p className="break-all text-[13px] text-fg-3">
                        <code>{hostAndPath(art.source_url)}</code>
                      </p>
                      <p className="flex items-center gap-1.5 text-[13px] text-fg-2">
                        <Calendar aria-hidden className="size-3.5 text-fg-3" />
                        <span>
                          {declared.kind === "declared"
                            ? t("dossier.sources.declared", {
                                date: declared.value.parsed ? formatUtc(declared.value.parsed) : declared.value.raw,
                              })
                            : t(declared.kind === "unreadable" ? "dossier.sources.unreadable" : "dossier.sources.noDate")}
                        </span>
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-3 pt-1">
                      <button
                        type="button"
                        className="button-secondary inline-flex items-center gap-1.5"
                        onClick={() => onOpenArtifact(art.version_id)}
                      >
                        <Eye aria-hidden className="size-3.5" />
                        {t("dossier.sources.read")}
                      </button>
                      <a
                        href={art.source_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="link inline-flex items-center gap-1 text-[13px] font-medium"
                      >
                        {t("dossier.sources.original")} <ExternalLink aria-hidden className="size-3" />
                      </a>
                    </div>
                  </li>
                );
              })}
            </ul>
          </section>
        ) : null}

        {/* Connections: process metrics, the graph, observed links and model suggestions */}
        {activeTab === "connections" ? (
          <div className="space-y-6">
            <InvestigationOverview stats={stats} onJumpToTab={setActiveTab} />
            <EvidenceGraph
              graph={graph}
              canContribute={canContribute}
              onOpenArtifact={onOpenArtifact}
              onContributeRequest={handleContributeFromAnyTab}
            />
            <div className="grid gap-6 lg:grid-cols-2" data-section="connections-panel">
              <section className="rounded-2xl border border-line bg-card p-5 shadow-xs space-y-3">
                <div className="flex items-center gap-2">
                  <GitBranch aria-hidden className="size-4 text-accent-deep" />
                  <h2 className="text-[18px] font-semibold text-fg">{t("dossier.observed.title")}</h2>
                </div>
                <p className="text-[13.5px] text-fg-2">
                  {t("dossier.observed.intro")}
                </p>
                {partitioned && partitioned.observed.length > 0 ? (
                  <ul className="space-y-2.5">
                    {partitioned.observed.map((entry, idx) => {
                      const fromId = entry.relationship.source_version_id;
                      const toId = entry.relationship.target_version_id;
                      const fromArt = bundle.artifactsById[fromId];
                      const toArt = bundle.artifactsById[toId];
                      return (
                        <li
                          key={`${entry.kind}-${fromId}-${toId}-${idx}`}
                          className="rounded-lg border border-line bg-surface/60 p-3 space-y-1"
                        >
                          <StatusBadge
                            label={t(entry.kind === "explicit_hyperlink" ? "dossier.observed.hyperlink" : "dossier.observed.shared")}
                            tone="observed"
                          />
                          <p className="text-[14px] text-fg">
                            <strong>{fromArt?.title ?? fromId}</strong> →{" "}
                            <strong>{toArt?.title ?? toId}</strong>
                          </p>
                        </li>
                      );
                    })}
                  </ul>
                ) : (
                  <p className="text-[14px] text-fg-3">
                    {t("dossier.observed.none")}
                  </p>
                )}
              </section>

              <section className="rounded-2xl border border-dashed border-line-2 bg-card p-5 shadow-xs space-y-3">
                <div className="flex items-center gap-2">
                  <BookOpen aria-hidden className="size-4 text-fg-2" />
                  <h2 className="text-[18px] font-semibold text-fg">{t("dossier.suggested.title")}</h2>
                </div>
                <p className="text-[13.5px] text-fg-2">
                  {t("dossier.suggested.intro")}
                </p>
                {partitioned && partitioned.inferred.length > 0 ? (
                  <ul className="space-y-2.5">
                    {partitioned.inferred.map((entry, idx) => {
                      const fromId = entry.relationship.source_version_id;
                      const toId = entry.relationship.target_version_id;
                      const fromArt = bundle.artifactsById[fromId];
                      const toArt = bundle.artifactsById[toId];
                      return (
                        <li
                          key={`${entry.relationship.relationship_type}-${fromId}-${toId}-${idx}`}
                          className="rounded-lg border border-dashed border-line-2 bg-surface/50 p-3 space-y-1"
                        >
                          <StatusBadge label={t("dossier.suggested.badge")} tone="inferred" />
                          <p className="text-[14px] text-fg">
                            {fromArt?.title ?? fromId} ↔ {toArt?.title ?? toId}
                          </p>
                        </li>
                      );
                    })}
                  </ul>
                ) : (
                  <p className="text-[14px] text-fg-3">{t("dossier.suggested.none")}</p>
                )}
              </section>
            </div>
          </div>
        ) : null}

        {/* Methodology: collection log, comparison profile, how findings are read, limitations */}
        {activeTab === "methodology" ? (
          <section
            className="rounded-2xl border border-line bg-card p-5 shadow-xs space-y-5"
            aria-label={t("dossier.method.region")}
            data-section="methodology-panel"
          >
            <div className="flex items-center gap-2">
              <Layers aria-hidden className="size-5 text-accent-deep" />
              <h2 className="text-[18px] font-semibold text-fg">
                {t("dossier.method.title")}
              </h2>
            </div>

            <dl className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 text-[13.5px]">
              <div className="rounded-lg border border-line bg-surface/60 p-3">
                <dt className="text-fg-3">{t("dossier.method.runStatus")}</dt>
                <dd className="mt-1 font-medium text-fg">{enumText(tr, "runStatus", bundle.runStatus)}</dd>
              </div>
              <div className="rounded-lg border border-line bg-surface/60 p-3">
                <dt className="text-fg-3">{t("dossier.method.stopReason")}</dt>
                <dd className="mt-1 font-medium text-fg">{enumText(tr, "stopReason", bundle.stopReason)}</dd>
              </div>
              <div className="rounded-lg border border-line bg-surface/60 p-3">
                <dt className="text-fg-3">{t("dossier.method.connector")}</dt>
                <dd className="mt-1 font-medium text-fg">
                  <code>{bundle.connector ?? "public"}</code>
                </dd>
              </div>
              <div className="rounded-lg border border-line bg-surface/60 p-3">
                <dt className="text-fg-3">{t("dossier.method.versionRecord")}</dt>
                <dd className="mt-1 truncate font-medium text-fg">
                  <code>{bundle.versionRecordId ?? "n/a"}</code>
                </dd>
              </div>
            </dl>

            <div className="space-y-2" data-section="methodology-findings">
              <h3 className="text-[15px] font-semibold text-fg">{t("dossier.method.reading")}</h3>
              <ul className="list-disc space-y-1 pl-5 text-[13.5px] text-fg-2">
                <li>{t("dossier.method.support")}</li>
                <li>{t("dossier.method.model")}</li>
                <li>{t("dossier.method.independence")}</li>
                <li>{t("dossier.method.repeated")}</li>
                <li>{t("dossier.method.unresolved")}</li>
              </ul>
              <p className="text-[13.5px] text-fg-2" data-field="coverage-summary">
                {t("dossier.method.coverage", { reached: findings.coverage.reached, attempted: findings.coverage.attempted })}
                {findings.coverage.notReached.length > 0
                  ? ` (${findings.coverage.notReached.map((gap) => gap.label).join(", ")})`
                  : ""}
                .{findings.coverage.stopNote ? ` ${findings.coverage.stopNote}` : ""} {t("dossier.method.contributed")}{" "}<q>{t("dossier.discovery.contributed")}</q>.
              </p>
            </div>

            {bundle.claimComparisons || bundle.comparisonProfile ? (
              <div className="space-y-2" data-section="methodology-comparison">
                <h3 className="text-[15px] font-semibold text-fg">{t("dossier.method.comparison")}</h3>
                <ComparisonProfileNotice
                  profile={bundle.comparisonProfile}
                  method={bundle.claimComparisons?.method ?? null}
                  tr={tr}
                />
                {bundle.claimComparisons ? (
                  <>
                    <p className="text-[13.5px] text-fg-2">
                      {t(`comparison.summary.${comparisonProfileKind(bundle.claimComparisons.method, bundle.comparisonProfile)}`)}
                    </p>
                    <p className="text-[13.5px] text-fg-2">
                      {t("dossier.method.methodLabel")} <code>{bundle.claimComparisons.method.name}</code> v{bundle.claimComparisons.method.version}.{" "}
                      {tr.plural("dossier.method.compared", comparisonPlacement.total, {
                        onRequests: comparisonPlacement.total - comparisonPlacement.standalone.length,
                        standalone: comparisonPlacement.standalone.length,
                      })}
                    </p>
                  </>
                ) : null}
              </div>
            ) : null}

            {bundle.acquisitions.length > 0 ? (
              <div className="space-y-2">
                <h3 className="text-[15px] font-semibold text-fg">
                  {t(focused ? "dossier.method.focusedAcquisitions" : "dossier.method.acquisitions", { count: bundle.acquisitions.length })}
                </h3>
                <ul className="divide-y divide-line rounded-xl border border-line bg-surface/50 text-[13.5px]">
                  {bundle.acquisitions.map((acq, idx) => (
                    <li
                      key={`${acq.requestedUrl}-${idx}`}
                      className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5"
                    >
                      <span className="min-w-0 break-all text-fg">
                        <code>{acq.requestedUrl}</code>
                      </span>
                      <StatusBadge
                        label={fetchStatusText(tr, acq.fetchStatus)}
                        tone={acq.fetchStatus === "fetched" ? "ok" : "warn"}
                      />
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            {bundle.investigation &&
            (bundle.investigation.version.coverage_limitations.length > 0 ||
              bundle.investigation.version.analysis_limitations.length > 0) ? (
              <div className="space-y-2">
                <h3 className="flex items-center gap-1.5 text-[15px] font-semibold text-fg">
                  <ShieldAlert aria-hidden className="size-4 text-amber-700" />
                  {t("dossier.method.limitations")}
                </h3>
                <ul className="list-disc space-y-1 pl-5 text-[13.5px] text-fg-2">
                  {[
                    ...bundle.investigation.version.coverage_limitations,
                    ...bundle.investigation.version.analysis_limitations,
                  ].map((lim, idx) => (
                    <li key={idx}>{backendText(tr, typeof lim === "string" ? lim : lim.detail)}</li>
                  ))}
                </ul>
              </div>
            ) : null}
          </section>
        ) : null}
      </div>
    </div>
  );
}
