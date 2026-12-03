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

  const myBadge = describeMyInvestigationsBadge(myLiveInvestigations);
  const publicUnavailable = unifiedLiveEnabled && livePublicStatus === "error";
  const mineUnavailable = unifiedLiveEnabled && liveMineStatus === "error";

  return (
    <section className="citizen-stack" aria-labelledby="overview-heading">
      <div className="portal-intent-grid" data-section="portal-summary-cards">
        <div className="portal-intent-card portal-intent-card--discover">
          <div className="portal-intent-top">
            <span className="portal-intent-kicker">1. Discover &amp; help</span>
            <StatusBadge
              label={
                publicUnavailable
                  ? "Unavailable"
                  : livePublicStatus === "loading"
                    ? "Loading"
                    : `${needsEvidenceCount} open`
              }
              tone={publicUnavailable ? "warn" : needsEvidenceCount > 0 ? "ok" : "neutral"}
            />
          </div>
          <p className="portal-intent-stat">
            {publicUnavailable ? "—" : livePublicStatus === "loading" ? "..." : needsEvidenceCount}
          </p>
          <p className="hosted-subnote">
            {publicUnavailable
              ? "Live public directory could not be reached right now."
              : "Open investigations looking for primary public sources."}
          </p>
          <button
            type="button"
            className="link mt-auto w-fit text-left text-[14px] font-medium"
            onClick={onExploreOpenRequests}
          >
            Explore open requests
          </button>
        </div>

        <div className="portal-intent-card">
          <div className="portal-intent-top">
            <span className="portal-intent-kicker">2. My investigations</span>
            <StatusBadge
              label={
                mineUnavailable
                  ? "Unavailable"
                  : liveMineStatus === "loading"
                    ? "Loading"
                    : unifiedLiveEnabled
                      ? myBadge.label
                      : `${myInvestigationsCount} started`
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
              ? "Personal investigation history is temporarily unavailable."
              : unifiedLiveEnabled
                ? "Track your drafts, published versions, and visibility settings."
                : "Investigations you started or follow."}
          </p>
          <button
            type="button"
            className="link mt-auto w-fit text-left text-[14px] font-medium"
            onClick={onViewMyInvestigations}
          >
            {unifiedLiveEnabled ? "View my investigations" : "View followed cases"}
          </button>
        </div>

        <div className="portal-intent-card">
          <div className="portal-intent-top">
            <span className="portal-intent-kicker">3. My contributions</span>
            <StatusBadge
              label={
                mineUnavailable
                  ? "Unavailable"
                  : liveMineStatus === "loading"
                    ? "Loading"
                    : `${unifiedLiveEnabled ? myLiveContributions.length : activityCount} recorded`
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
              ? "Contribution outcomes could not be loaded right now."
              : "Check whether submitted sources were archived or need another link."}
          </p>
          <button
            type="button"
            className="link mt-auto w-fit text-left text-[14px] font-medium"
            onClick={unifiedLiveEnabled ? onOpenRequests : onOpenActivity}
          >
            {unifiedLiveEnabled ? "Browse evidence requests" : "Open activity & receipts"}
          </button>
        </div>
      </div>

      {unifiedLiveEnabled ? (
        <>
          {/* Intention 1: Discover investigations & meaningful opportunities to help */}
          <section className="portal-section-block" data-section="portal-discover-opportunities" aria-labelledby="overview-heading">
            <div className="portal-section-head">
              <div>
                <h2 id="overview-heading">Opportunities to help verify claims</h2>
                <p className="hosted-subnote">
                  Public investigations with open evidence requests where any signed-in citizen can submit primary sources.
                </p>
              </div>
              <button type="button" className="button-secondary" onClick={onOpenRequests}>
                All evidence requests
              </button>
            </div>

            {livePublicStatus === "loading" ? (
              <div className="portal-loading-row" role="status">
                <span className="spinner" aria-hidden="true" />
                <span>Loading open public investigations...</span>
              </div>
            ) : livePublicStatus === "error" ? (
              <div className="portal-error-box" role="alert">
                <p>
                  <strong>Open investigations are temporarily unavailable:</strong> {livePublicError}
                </p>
                <button type="button" className="button-secondary" onClick={onRetryLive}>
                  Retry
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
                title="No open evidence requests right now"
                description="All listed public investigations have no open evidence gaps at the moment. You can browse published dossiers or start a new investigation."
              />
            )}
          </section>

          {/* Intention 2 & 3 side-by-side on desktop: My investigations & My contributions */}
          <div className="portal-two-col">
            <section className="portal-section-block" data-section="portal-my-investigations" aria-labelledby="my-inv-heading">
              <div className="portal-section-head">
                <div>
                  <h2 id="my-inv-heading">My investigations</h2>
                  <p className="hosted-subnote">
                    Private drafts stay visible only to you until you publish them.
                  </p>
                </div>
                <Link href="/investigations/new" className="button-secondary">
                  Start investigation
                </Link>
              </div>

              {liveMineStatus === "loading" ? (
                <div className="portal-loading-row" role="status">
                  <span className="spinner" aria-hidden="true" />
                  <span>Loading your investigations...</span>
                </div>
              ) : liveMineStatus === "error" ? (
                <div className="portal-error-box" role="alert">
                  <p>
                    <strong>Your investigations could not be loaded:</strong> {liveMineError}
                  </p>
                  <button type="button" className="button-secondary" onClick={onRetryLive}>
                    Retry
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
                    title="You have not started an investigation yet"
                    description="Start from a public report URL to extract claims, identify evidence gaps, and decide whether to keep it private or open it to citizen contributions."
                  />
                  <Link href="/investigations/new" className="button-primary w-fit">
                    Start your first investigation
                  </Link>
                </div>
              )}
            </section>

            <section className="portal-section-block" data-section="portal-my-contributions" aria-labelledby="my-contrib-heading">
              <div className="portal-section-head">
                <div>
                  <h2 id="my-contrib-heading">My contributions &amp; outcomes</h2>
                  <p className="hosted-subnote">
                    Track whether your submitted sources were archived into a new version or need a different link.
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
                  <span>Loading your contributions...</span>
                </div>
              ) : liveMineStatus === "error" ? (
                <div className="portal-error-box" role="alert">
                  <p>
                    <strong>Your contributions could not be loaded:</strong> {liveMineError}
                  </p>
                  <button type="button" className="button-secondary" onClick={onRetryLive}>
                    Retry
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
                    title="No evidence contributions yet"
                    description="When you submit a primary public source to an open investigation, its archival outcome and resulting version appear here."
                  />
                  <button type="button" className="button-secondary" onClick={onOpenRequests}>
                    Find an open evidence request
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
              <h2 id="overview-heading">Your participation overview</h2>
              <p className="hosted-subnote">
                Explore active investigations, review citizen corrections, or submit primary sources for open evidence gaps.
              </p>
            </div>
            <button type="button" className="button-primary" onClick={onExploreOpenRequests}>
              Explore investigations
            </button>
          </div>
          {!backendAvailable ? (
            <StatePanel
              kind="empty"
              title="Citizen service unavailable"
              description="You are signed in. As soon as the citizen service answers, your investigations, followed cases, and activity appear here."
            />
          ) : null}
        </section>
      )}
    </section>
  );
}
