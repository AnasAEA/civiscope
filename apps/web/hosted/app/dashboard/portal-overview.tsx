"use client";

import Link from "next/link";

import { StatePanel } from "@/components/ui/state-panel";
import { StatusBadge } from "@/hosted/components/status-badge";
import type {
  LiveVisibility,
  MyLiveContribution,
  MyLiveInvestigation,
  PublicLiveInvestigation,
} from "@/lib/live-participation";
import { PortalContributionCard } from "./portal-contribution-card";
import { useI18n } from "@/lib/i18n/react";
import { describeMyInvestigationsBadge } from "./portal-helpers";
import { PortalInvestigationCard } from "./portal-investigation-card";

export type LoadStatus = "idle" | "loading" | "ready" | "error";

export function PortalOverview({
  unifiedLiveEnabled,
  backendAvailable,
  livePublicStatus,
  liveMineStatus,
  livePublicError,
  liveMineError,
  liveOpenInvestigations,
  myLiveInvestigations,
  myLiveContributions,
  titleByJobId,
  needsEvidenceCount,
  myInvestigationsCount,
  followsCount,
  activityCount,
  onRetryLive,
  onChangeVisibility,
  onExploreOpenRequests,
  onViewMyInvestigations,
  onOpenRequests,
  onOpenActivity,
}: {
  unifiedLiveEnabled: boolean;
  backendAvailable: boolean;
  livePublicStatus: LoadStatus;
  liveMineStatus: LoadStatus;
  livePublicError: string;
  liveMineError: string;
  liveOpenInvestigations: PublicLiveInvestigation[];
  myLiveInvestigations: MyLiveInvestigation[];
  myLiveContributions: MyLiveContribution[];
  titleByJobId: Map<string, string>;
  needsEvidenceCount: number;
  myInvestigationsCount: number;
  followsCount: number;
  activityCount: number;
  onRetryLive: () => void;
  onChangeVisibility: (jobId: string, nextVisibility: LiveVisibility) => Promise<void>;
  onExploreOpenRequests: () => void;
  onViewMyInvestigations: () => void;
  onOpenRequests: () => void;
  onOpenActivity: () => void;
}) {
  // Prioritize open investigations started by other citizens so the citizen discovers new ways to help first.
  const myOwnedIds = new Set(myLiveInvestigations.filter((i) => i.role === "owner").map((i) => i.id));
  const sortedOpportunities = [...liveOpenInvestigations].sort((a, b) => {
    const aOwned = myOwnedIds.has(a.id) ? 1 : 0;
    const bOwned = myOwnedIds.has(b.id) ? 1 : 0;
    if (aOwned !== bOwned) return aOwned - bOwned;
    return b.openRequestCount - a.openRequestCount;
  });
  const featuredOpportunities = sortedOpportunities.slice(0, 3);

  const tr = useI18n();
  const { t } = tr;
  const myBadge = describeMyInvestigationsBadge(myLiveInvestigations, tr);
  const publicUnavailable = unifiedLiveEnabled && livePublicStatus === "error";
  const mineUnavailable = unifiedLiveEnabled && liveMineStatus === "error";

  return (
    <section className="citizen-stack" aria-labelledby="overview-heading">
      <div className="portal-intent-grid" data-section="portal-summary-cards">
        <div className="portal-intent-card portal-intent-card--discover">
          <div className="portal-intent-top">
            <span className="portal-intent-kicker">{t("portal.portaloverview.2")}</span>
            <StatusBadge
              label={
                publicUnavailable
                  ? t("portal.portaloverview.3")
                  : livePublicStatus === "loading"
                    ? t("portal.portaloverview.4")
                    : t("portal.overviewCount.open", { count: needsEvidenceCount })
              }
              tone={publicUnavailable ? "warn" : needsEvidenceCount > 0 ? "ok" : "neutral"}
            />
          </div>
          <p className="portal-intent-stat">
            {publicUnavailable ? "—" : livePublicStatus === "loading" ? "..." : needsEvidenceCount}
          </p>
          <p className="hosted-subnote">
            {publicUnavailable
              ? t("portal.portaloverview.5")
              : t("portal.portaloverview.6")}
          </p>
          <button
            type="button"
            className="link mt-auto w-fit text-left text-[14px] font-medium"
            onClick={onExploreOpenRequests}
          >
            {t("portal.portaloverview.7")}
          </button>
        </div>

        <div className="portal-intent-card">
          <div className="portal-intent-top">
            <span className="portal-intent-kicker">{t("portal.portaloverview.8")}</span>
            <StatusBadge
              label={
                mineUnavailable
                  ? t("portal.portaloverview.3")
                  : liveMineStatus === "loading"
                    ? t("portal.portaloverview.4")
                    : unifiedLiveEnabled
                      ? myBadge.label
                      : t("portal.overviewCount.started", { count: myInvestigationsCount })
              }
              tone={mineUnavailable ? "warn" : myBadge.inProgress > 0 ? "info" : "neutral"}
            />
          </div>
          <p className="portal-intent-stat">
            {mineUnavailable
              ? "—"
              : liveMineStatus === "loading"
                ? "..."
                : unifiedLiveEnabled
                  ? myInvestigationsCount
                  : myInvestigationsCount + followsCount}
          </p>
          <p className="hosted-subnote">
            {mineUnavailable
              ? t("portal.portaloverview.9")
              : unifiedLiveEnabled
                ? t("portal.portaloverview.10")
                : t("portal.portaloverview.11")}
          </p>
          <button
            type="button"
            className="link mt-auto w-fit text-left text-[14px] font-medium"
            onClick={onViewMyInvestigations}
          >
            {unifiedLiveEnabled ? t("portal.portaloverview.12") : t("portal.portaloverview.13")}
          </button>
        </div>

        <div className="portal-intent-card">
          <div className="portal-intent-top">
            <span className="portal-intent-kicker">{t("portal.portaloverview.14")}</span>
            <StatusBadge
              label={
                mineUnavailable
                  ? t("portal.portaloverview.3")
                  : liveMineStatus === "loading"
                    ? t("portal.portaloverview.4")
                    : t("portal.overviewCount.recorded", { count: unifiedLiveEnabled ? myLiveContributions.length : activityCount })
              }
              tone={mineUnavailable ? "warn" : "neutral"}
            />
          </div>
          <p className="portal-intent-stat">
            {mineUnavailable
              ? "—"
              : liveMineStatus === "loading"
                ? "..."
                : unifiedLiveEnabled
                  ? myLiveContributions.length
                  : activityCount}
          </p>
          <p className="hosted-subnote">
            {mineUnavailable
              ? t("portal.portaloverview.15")
              : t("portal.portaloverview.16")}
          </p>
          <button
            type="button"
            className="link mt-auto w-fit text-left text-[14px] font-medium"
            onClick={unifiedLiveEnabled ? onOpenRequests : onOpenActivity}
          >
            {unifiedLiveEnabled ? t("portal.portaloverview.17") : t("portal.portaloverview.18")}
          </button>
        </div>
      </div>

      {unifiedLiveEnabled ? (
        <>
          {/* Intention 1: Discover investigations & meaningful opportunities to help */}
          <section className="portal-section-block" data-section="portal-discover-opportunities" aria-labelledby="overview-heading">
            <div className="portal-section-head">
              <div>
                <h2 id="overview-heading">{t("portal.portaloverview.19")}</h2>
                <p className="hosted-subnote">
                  {t("portal.portaloverview.20")}
                </p>
              </div>
              <button type="button" className="button-secondary" onClick={onOpenRequests}>
                {t("portal.portaloverview.21")}
              </button>
            </div>

            {livePublicStatus === "loading" ? (
              <div className="portal-loading-row" role="status">
                <span className="spinner" aria-hidden="true" />
                <span>{t("portal.portaloverview.22")}</span>
              </div>
            ) : livePublicStatus === "error" ? (
              <div className="portal-error-box" role="alert">
                <p>
                  <strong>{t("portal.portaloverview.23")}</strong> {livePublicError}
                </p>
                <button type="button" className="button-secondary" onClick={onRetryLive}>
                  {t("common.retry")}
                </button>
              </div>
            ) : featuredOpportunities.length > 0 ? (
              <ul className="published-list">
                {featuredOpportunities.map((item) => (
                  <li key={item.id}>
                    <PortalInvestigationCard item={item} variant="opportunity" />
                  </li>
                ))}
              </ul>
            ) : (
              <StatePanel
                kind="empty"
                title={t("portal.portaloverview.24")}
                description={t("portal.portaloverview.25")}
              />
            )}
          </section>

          {/* Intention 2 & 3 side-by-side on desktop: My investigations & My contributions */}
          <div className="portal-two-col">
            <section className="portal-section-block" data-section="portal-my-investigations" aria-labelledby="my-inv-heading">
              <div className="portal-section-head">
                <div>
                  <h2 id="my-inv-heading">{t("portal.portaloverview.26")}</h2>
                  <p className="hosted-subnote">
                    {t("portal.portaloverview.27")}
                  </p>
                </div>
                <Link href="/investigations/new" className="button-secondary">
                  {t("portal.portaloverview.28")}
                </Link>
              </div>

              {liveMineStatus === "loading" ? (
                <div className="portal-loading-row" role="status">
                  <span className="spinner" aria-hidden="true" />
                  <span>{t("portal.portaloverview.29")}</span>
                </div>
              ) : liveMineStatus === "error" ? (
                <div className="portal-error-box" role="alert">
                  <p>
                    <strong>{t("portal.portaloverview.30")}</strong> {liveMineError}
                  </p>
                  <button type="button" className="button-secondary" onClick={onRetryLive}>
                    {t("common.retry")}
                  </button>
                </div>
              ) : myLiveInvestigations.length > 0 ? (
                <ul className="published-list">
                  {myLiveInvestigations.map((item) => (
                    <li key={item.id}>
                      <PortalInvestigationCard
                        item={item}
                        variant="owned"
                        onChangeVisibility={onChangeVisibility}
                      />
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="space-y-3">
                  <StatePanel
                    kind="empty"
                    title={t("portal.portaloverview.31")}
                    description={t("portal.portaloverview.32")}
                  />
                  <Link href="/investigations/new" className="button-primary w-fit">
                    {t("portal.portaloverview.33")}
                  </Link>
                </div>
              )}
            </section>

            <section className="portal-section-block" data-section="portal-my-contributions" aria-labelledby="my-contrib-heading">
              <div className="portal-section-head">
                <div>
                  <h2 id="my-contrib-heading">{t("portal.portaloverview.34")}</h2>
                  <p className="hosted-subnote">
                    {t("portal.portaloverview.35")}
                  </p>
                </div>
                {backendAvailable ? (
                  <button type="button" className="button-secondary" onClick={onOpenActivity}>
                    Activity &amp; receipts
                  </button>
                ) : null}
              </div>

              {liveMineStatus === "loading" ? (
                <div className="portal-loading-row" role="status">
                  <span className="spinner" aria-hidden="true" />
                  <span>{t("portal.portaloverview.36")}</span>
                </div>
              ) : liveMineStatus === "error" ? (
                <div className="portal-error-box" role="alert">
                  <p>
                    <strong>{t("portal.portaloverview.37")}</strong> {liveMineError}
                  </p>
                  <button type="button" className="button-secondary" onClick={onRetryLive}>
                    {t("common.retry")}
                  </button>
                </div>
              ) : myLiveContributions.length > 0 ? (
                <ul className="published-list">
                  {myLiveContributions.map((item, idx) => (
                    <li key={`${item.jobId}-${item.submittedAt ?? idx}-${idx}`}>
                      <PortalContributionCard
                        item={item}
                        investigationTitle={titleByJobId.get(item.jobId)}
                      />
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="space-y-3">
                  <StatePanel
                    kind="empty"
                    title={t("portal.portaloverview.38")}
                    description={t("portal.portaloverview.39")}
                  />
                  <button type="button" className="button-secondary" onClick={onOpenRequests}>
                    {t("portal.portaloverview.40")}
                  </button>
                </div>
              )}
            </section>
          </div>
        </>
      ) : (
        <section className="portal-section-block" aria-labelledby="overview-heading">
          <div className="portal-section-head">
            <div>
              <h2 id="overview-heading">{t("portal.portaloverview.41")}</h2>
              <p className="hosted-subnote">
                {t("portal.portaloverview.42")}
              </p>
            </div>
            <button type="button" className="button-primary" onClick={onExploreOpenRequests}>
              {t("portal.portaloverview.43")}
            </button>
          </div>
          {!backendAvailable ? (
            <StatePanel
              kind="empty"
              title={t("portal.portaloverview.44")}
              description={t("portal.portaloverview.45")}
            />
          ) : null}
        </section>
      )}
    </section>
  );
}
