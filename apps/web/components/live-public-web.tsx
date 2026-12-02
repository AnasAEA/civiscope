"use client";

import Link from "next/link";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { BrandLogo } from "@/app/brand-logo";
import { ClaimComparisonPanel, ComparisonProfileNotice } from "@/components/claim-comparison-panel";
import { EvidenceNeeded } from "@/components/evidence-needed";
import { EvidenceReaderContent } from "@/components/evidence-reader-content";
import { InvestigationDossier } from "@/components/investigation-dossier";
import {
  LiveGoogleSignInButton,
  signOutLiveSession,
  type LiveFirebaseClientConfig,
} from "@/components/live-google-auth";
import {
  LiveAuthPromptCard,
  LiveDirectoryPanel,
  LivePortalPanel,
  LiveVisibilityPanel,
} from "@/components/live-participation-views";
import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import {
  comparisonProfileSummary,
  parseClaimComparisonSidecar,
  parseComparisonProfile,
} from "@/lib/claim-comparison";
import { parseEvidenceRequests } from "@/lib/evidence-requests";
import {
  classifyLiveBundleProvenance,
  formatUtc,
  type EvidenceProvenance,
} from "@/lib/investigation";
import {
  LIVE_SEED_PRESETS,
  parseLiveAnalysisBundle,
  validateLiveSeedUrl,
  type ParsedLiveBundle,
} from "@/lib/live-bundle";
import {
  parseLiveVisibility,
  parseMyContributionsResponse,
  parseMyInvestigationsResponse,
  parsePublicInvestigationsResponse,
  visibilityMeta,
  type LiveVisibility,
  type MyLiveContribution,
  type MyLiveInvestigation,
  type PublicLiveInvestigation,
} from "@/lib/live-participation";
import { parseArtifact, parseInvestigation } from "@/lib/receipt-parse";
import type { EvidenceSpan } from "@/lib/receipt-types";

const runner = process.env.NEXT_PUBLIC_DEMO_RUNNER_ORIGIN ?? "http://127.0.0.1:8765";
const hostedLive = runner === "/api/live";
const PUBLIC_WEB_ORIGIN = "https://civiscope-citizen-web-667190067067.europe-west9.run.app";
const jobsPath = "/v1/demo/jobs";

const PARSERS = {
  parseArtifact,
  parseInvestigation,
  parseEvidenceRequests,
  parseClaimComparisonSidecar,
  parseComparisonProfile,
};

export type PublishedVersionSummary = {
  version: number;
  version_record_id: string;
  machine_version_id: string;
  evidence_request_id?: string | null;
  submitted_url?: string | null;
};

export type RunnerJob = {
  id: string;
  mode: "live" | "replay" | "contribute";
  state: "running" | "cancelling" | "complete" | "partial" | "failed" | "cancelled";
  phase: "queued" | "collecting" | "analyzing" | "finished";
  progress: number;
  elapsed_seconds: number;
  timings?: Record<string, number>;
  has_result: boolean;
  error: string | null;
  slot_held: boolean;
  visibility?: LiveVisibility;
  can_manage_access?: boolean;
  can_manage_visibility?: boolean;
  can_contribute?: boolean;
  can_cancel?: boolean;
  max_versions?: number;
  max_contributors?: number;
  contributors?: string[];
  directory?: {
    title?: string;
    question?: string | null;
    publisher?: string;
    open_request_count?: number;
  };
  latest_version?: number | null;
  versions?: PublishedVersionSummary[];
};

const isActiveJob = (job: RunnerJob | null) =>
  job?.state === "running" || job?.state === "cancelling";

const STAGE_ORDER: Record<RunnerJob["phase"], number> = {
  queued: 0,
  collecting: 1,
  analyzing: 2,
  finished: 3,
};

function stagesForMode(mode: RunnerJob["mode"]) {
  if (mode === "replay") {
    return [
      { phase: "queued" as const, marker: 0, label: "Investigation queued" },
      { phase: "analyzing" as const, marker: 75, label: "Examining claims & saved evidence" },
      { phase: "finished" as const, marker: 100, label: "Investigation ready" },
    ];
  }
  if (mode === "contribute") {
    return [
      { phase: "queued" as const, marker: 0, label: "Source submitted" },
      { phase: "collecting" as const, marker: 25, label: "Retrieving the source" },
      { phase: "analyzing" as const, marker: 75, label: "Examining the evidence & updating the investigation" },
      { phase: "finished" as const, marker: 100, label: "Source incorporated (review open gaps below)" },
    ];
  }
  return [
    { phase: "queued" as const, marker: 0, label: "Investigation queued" },
    { phase: "collecting" as const, marker: 25, label: "Collecting linked public pages" },
    { phase: "analyzing" as const, marker: 75, label: "Examining claims & evidence" },
    { phase: "finished" as const, marker: 100, label: "Investigation ready" },
  ];
}

const FETCH_OUTCOME_TONE: Record<string, BadgeTone> = {
  fetched: "ok",
  blocked_by_robots: "warn",
  http_error: "danger",
  network_error: "danger",
  timeout: "warn",
  redirect_blocked: "warn",
};

const JOB_STATE_TONE: Record<RunnerJob["state"], BadgeTone> = {
  running: "info",
  cancelling: "warn",
  complete: "ok",
  partial: "info",
  failed: "danger",
  cancelled: "neutral",
};

function isIntentionalBudgetCap(job: RunnerJob, bundle: ParsedLiveBundle): boolean {
  return (
    job.state === "partial" &&
    (bundle.stopReason === "page_budget_exhausted" ||
      bundle.stopReason === "time_budget_exhausted")
  );
}

class RunnerError extends Error {
  code: string | null;
  status: number;
  retryAfter: string | null;

  constructor(message: string, code: string | null, status: number, retryAfter: string | null = null) {
    super(message);
    this.name = "RunnerError";
    this.code = code;
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

function runnerErrorMessage(code: string | null | undefined, retryAfter?: string | null): string {
  const retryHint = retryAfter && /^\d+$/.test(retryAfter) ? ` Retry after ${retryAfter} s.` : "";
  const labels: Record<string, string> = {
    actor_rate_limit: `Rate limit reached for your session.${retryHint || " Wait before trying again."}`,
    live_sign_in_required: "Your invitation session has expired. Reload the page and enter your invitation code.",
    live_window_closed: "The hosted live investigation window has closed.",
    run_budget_exhausted: "The hosted live investigation run quota has been reached for this window.",
    request_budget_exhausted: "The hosted live reader has reached its request quota for this window.",
    download_budget_exhausted: "The hosted live reader has reached its evidence download quota for this window.",
    stale_version: "A newer version was published by another collaborator. Load the latest version before contributing.",
    source_already_present: "That URL is already stored in this investigation.",
    owner_required: "Only the investigation owner can grant or revoke contributor access.",
    cannot_cancel: "Only the investigation owner or the participant running the active task can cancel it.",
    participant_limit: "This investigation has reached its contributor limit.",
    invalid_participant: "Enter a valid 32-character lowercase hexadecimal participant ID.",
    state_busy: "The investigation state store is busy. Try again in a moment.",
    live_backend_unavailable: "The hosted investigation backend is temporarily unavailable. Try again shortly.",
    capacity: "The demo runner is busy (429 capacity). Cancel the current job or wait for a slot.",
    invalid_public_url: "Enter a canonical public HTTPS article URL without a query or fragment.",
    seed_unavailable: "The requested article could not be collected. Any previously published versions remain intact.",
    collecting_timeout: "Collection exceeded its 32 s watchdog limit.",
    analyzing_timeout: "Offline analysis exceeded its 12 s watchdog limit.",
    collecting_failed: "The isolated collector could not complete its run. Any previously published versions remain intact.",
    analyzing_failed: "The offline analyzer could not complete its run. Any previously published versions remain intact.",
    analyzing_invalid_output: "The offline analyzer returned an invalid format-1 bundle.",
    cleanup_unverified: "Docker cleanup could not be verified. Retry cleanup to release the slot.",
    unknown_job: hostedLive
      ? "This investigation was not found or you do not have access to it."
      : "This job is no longer available in runner memory. Start a new run.",
    unknown_version: "That published version is not available for this investigation.",
    unknown_replay: "The requested offline replay is not configured on the runner.",
    unknown_evidence_request: "That evidence request ID was not found on the current version.",
    evidence_request_not_open: "That evidence request is no longer open for contributions.",
    contributions_closed: "This public investigation is currently read-only and does not accept open contributions.",
    invalid_visibility: "Choose Private, Public — read only, or Public — open to contributions.",
    job_not_ready: "Wait for the active job to finish before submitting a source or publishing.",
    no_published_version: "No published version is available to contribute against.",
  };
  return (code && labels[code]) || "The investigation service could not complete the request.";
}

async function runnerRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(runner + path, {
    ...init,
    cache: "no-store",
    signal: AbortSignal.timeout(hostedLive ? 20_000 : 8000),
  });
  const body = (await response.json().catch(() => ({}))) as { detail?: string };
  if (!response.ok) {
    const code = typeof body.detail === "string" ? body.detail : null;
    const retryAfter = response.headers.get("retry-after");
    throw new RunnerError(runnerErrorMessage(code, retryAfter), code, response.status, retryAfter);
  }
  return body as T;
}

function syncBrowserUrl(
  jobId: string | null,
  version: number | null,
  extra?: { view?: "directory" | "start" | "portal" | null; contribute?: string | null }
) {
  if (typeof window === "undefined") return;
  const params = new URLSearchParams();
  if (jobId) params.set("job", jobId);
  if (jobId && version !== null) params.set("v", String(version));
  if (extra?.view && !jobId) params.set("view", extra.view);
  if (jobId && extra?.contribute) params.set("contribute", extra.contribute);
  const next = params.toString() ? `/live-demo?${params.toString()}` : "/live-demo";
  if (window.location.pathname + window.location.search !== next) {
    window.history.replaceState(null, "", next);
  }
}

function artifactHref(
  jobId: string,
  versionId: string,
  span?: { start: number; end: number },
  version?: number | null
): string {
  const base = `/live-demo/${jobId}/artifacts/${encodeURIComponent(versionId)}`;
  const params = new URLSearchParams();
  if (span) {
    params.set("start", String(span.start));
    params.set("end", String(span.end));
  }
  if (version !== null && version !== undefined) {
    params.set("v", String(version));
  }
  const qs = params.toString();
  return qs ? `${base}?${qs}` : base;
}

function LiveResultView({
  bundle,
  job,
  activeVersion,
  versions,
  canContribute,
  versionCapReached,
  contributingRequestId,
  contribUrl,
  contribBusy,
  contribNotice,
  contribError,
  contribStale,
  onSelectVersion,
  onReloadLatest,
  onStartContribute,
  onChangeContribUrl,
  onSubmitContribute,
  onCancelContribute,
}: {
  bundle: ParsedLiveBundle;
  job: RunnerJob;
  activeVersion: number;
  versions: PublishedVersionSummary[];
  canContribute: boolean;
  versionCapReached: boolean;
  contributingRequestId: string | null;
  contribUrl: string;
  contribBusy: boolean;
  contribNotice: string;
  contribError: string;
  contribStale: boolean;
  onSelectVersion: (version: number) => void;
  onReloadLatest: () => void;
  onStartContribute: (requestId: string) => void;
  onChangeContribUrl: (value: string) => void;
  onSubmitContribute: (event: FormEvent<HTMLFormElement>) => void;
  onCancelContribute: () => void;
}) {
  const isReplay = job.mode === "replay";
  const evidenceProvenance = classifyLiveBundleProvenance({
    connector: bundle.connector,
    artifactConnectors: Object.values(bundle.artifactsById).map(
      (artifact) => artifact.provenance.connector
    ),
    jobMode: job.mode,
  });
  const budgetCapped = isIntentionalBudgetCap(job, bundle);
  const latestVersion = versions.length > 0 ? versions[versions.length - 1]!.version : activeVersion;
  const viewingHistorical = versions.length > 1 && activeVersion < latestVersion;
  const activeVersionMeta = versions.find((item) => item.version === activeVersion) ?? null;

  const standaloneComparisons =
    bundle.claimComparisons?.comparisons.filter((entry) => entry.requestId === null) ?? [];

  const spanHref = (span: EvidenceSpan) =>
    artifactHref(job.id, span.artifact_version_id, { start: span.start, end: span.end }, activeVersion);

  const contributingRequest =
    contributingRequestId && bundle.evidenceRequests?.kind === "available"
      ? bundle.evidenceRequests.requests.find((req) => req.id === contributingRequestId) ?? null
      : null;

  const provenanceToneClass =
    job.state === "failed"
      ? "live-panel--danger"
      : budgetCapped
        ? "live-panel--info"
        : job.state === "partial" || isReplay
          ? "live-panel--warn"
          : "live-panel--ok";

  return (
    <div className="live-results-stack">
      {versions.length > 0 ? (
        <section className="live-panel" aria-label="Investigation versions">
          <div className="live-panel-head">
            <div className="live-badge-row">
              <strong>Published versions</strong>
              <StatusBadge
                label={
                  hostedLive && job.max_versions
                    ? `Viewing V${activeVersion} of ${latestVersion} (max ${job.max_versions})`
                    : `Viewing V${activeVersion} of ${latestVersion}`
                }
                tone="info"
              />
              {activeVersionMeta?.submitted_url ? (
                <StatusBadge label="Includes contributed source" tone="ok" />
              ) : null}
              {versionCapReached ? (
                <StatusBadge label={`Version limit reached (${job.max_versions}/${job.max_versions})`} tone="warn" />
              ) : null}
            </div>
            <div className="live-version-bar" role="group" aria-label="Version selector">
              {versions.map((ver) => (
                <button
                  key={ver.version}
                  type="button"
                  className={
                    ver.version === activeVersion
                      ? "live-btn live-btn--primary"
                      : "live-btn live-btn--secondary"
                  }
                  aria-pressed={ver.version === activeVersion}
                  onClick={() => onSelectVersion(ver.version)}
                >
                  Open V{ver.version}
                </button>
              ))}
              {viewingHistorical ? (
                <button
                  type="button"
                  className="live-btn live-btn--secondary"
                  onClick={() => onSelectVersion(latestVersion)}
                >
                  Back to latest (V{latestVersion})
                </button>
              ) : null}
            </div>
          </div>
          {viewingHistorical ? (
            <p className="field-hint" role="note">
              You are viewing historical V{activeVersion}. Contributions are disabled on earlier versions; switch back to V{latestVersion} to submit a primary source.
            </p>
          ) : versionCapReached ? (
            <p className="field-hint" role="note">
              This hosted investigation has reached its {job.max_versions}-version limit. All published versions remain readable.
            </p>
          ) : null}
        </section>
      ) : null}

      {contribNotice ? (
        <p role="status" className="live-notice live-notice--ok">
          {contribNotice}
        </p>
      ) : null}

      {contribError && !contributingRequestId ? (
        <div role="alert" className="live-alert live-alert-row">
          <span>{contribError}</span>
          {contribStale ? (
            <button
              type="button"
              className="live-btn live-btn--secondary"
              onClick={onReloadLatest}
            >
              Load latest version
            </button>
          ) : null}
        </div>
      ) : null}

      <section
        className={`live-panel ${provenanceToneClass}`}
        aria-label="Run provenance"
        data-live-mode={isReplay ? "offline_replay" : "live_acquisition"}
        data-evidence-provenance={evidenceProvenance}
        data-job-state={job.state}
        data-stop-reason={bundle.stopReason}
      >
        <div className="live-panel-head">
          <div className="live-badge-row">
            <StatusBadge
              label={
                evidenceProvenance === "synthetic"
                  ? "Synthetic fixture data"
                  : evidenceProvenance === "replay"
                    ? "Offline replay (saved snapshot)"
                    : evidenceProvenance === "cached"
                      ? "Cached public-web capture"
                      : "Live public-web acquisition"
              }
              tone={
                evidenceProvenance === "live"
                  ? "ok"
                  : evidenceProvenance === "cached"
                    ? "info"
                    : "warn"
              }
            />
            {budgetCapped ? (
              <StatusBadge label="Budget limit reached (intentional cap)" tone="info" />
            ) : (
              <StatusBadge
                label={`Job ${job.state}`}
                tone={JOB_STATE_TONE[job.state]}
              />
            )}
            <StatusBadge label={`Version V${activeVersion}`} tone="neutral" />
          </div>
          {bundle.finishedAt ? (
            <span className="field-hint">
              Captured{" "}
              <time dateTime={bundle.finishedAt}>{formatUtc(bundle.finishedAt)}</time>
            </span>
          ) : null}
        </div>
        <p className="live-subnote">
          Seed URL: <code>{bundle.seedUrl}</code>
        </p>
        <p className="field-hint">
          {job.state === "failed"
            ? runnerErrorMessage(job.error)
            : budgetCapped
              ? "Collection stopped intentionally at the demo budget (5 fetches / 5 origins / 22 s). This is a planned safety bound, not a collection failure."
              : job.state === "partial"
                ? "Collection finished partially within publisher limits. Inspect acquisition outcomes and coverage limitations below."
                : isReplay
                  ? "Replayed offline through the network-disabled analyzer from a saved capture. Original collection timestamps are preserved."
                  : hostedLive
                    ? "Collected live in an isolated Cloud Run task and analyzed in a network-disabled analyzer service."
                    : "Collected live in a network-fenced Docker container and analyzed offline with network access disabled."}
        </p>
      </section>

      <section aria-label="Collection summary" className="live-metrics-grid">
        <div className="live-metric-card">
          <span className="live-metric-label">Stored articles</span>
          <span className="live-metric-value">
            {Object.keys(bundle.artifactsById).length}
          </span>
        </div>
        <div className="live-metric-card">
          <span className="live-metric-label">Discovered publishers</span>
          <span className="live-metric-value">{bundle.publishers.length}</span>
        </div>
        <div className="live-metric-card">
          <span className="live-metric-label">Acquisition attempts</span>
          <span className="live-metric-value">{bundle.acquisitions.length}</span>
        </div>
        <div className="live-metric-card">
          <span className="live-metric-label">Offline analysis</span>
          <span className="live-metric-value">
            {bundle.analysisSeconds !== null
              ? `${Math.round(bundle.analysisSeconds * 1000)} ms`
              : "—"}
          </span>
        </div>
      </section>

      {contributingRequestId ? (
        <section
          className="live-panel live-contribute-card"
          aria-label="Submit primary source contribution"
          data-section="live-contribution-form"
        >
          <div className="live-panel-head">
            <h2>Submit primary source for claim request</h2>
            <code>{contributingRequestId}</code>
          </div>
          {contributingRequest ? (
            <div className="live-contribute-guide">
              <p className="live-subnote">
                <strong>What is needed:</strong> {contributingRequest.action}
              </p>
              <p className="field-hint">
                <strong>Why:</strong> {contributingRequest.reason}
              </p>
              <p className="field-hint">
                <strong>What happens next:</strong> Civiscope collects and stores a dated copy of the submitted URL,
                attaches it as candidate evidence, and publishes V{latestVersion + 1} while preserving V{latestVersion}.
                Receiving a source never verifies a claim automatically — <em>Candidate received</em> and{" "}
                <em>Gap open</em> remain visible together for review.
              </p>
            </div>
          ) : null}
          <form className="live-form-section" onSubmit={onSubmitContribute}>
            <label className="live-label" htmlFor="live-contrib-url">
              Primary source URL (canonical HTTPS, no query string)
            </label>
            <div className="live-url-row">
              <input
                id="live-contrib-url"
                type="url"
                className="live-input"
                value={contribUrl}
                disabled={contribBusy}
                onChange={(event) => onChangeContribUrl(event.target.value)}
                placeholder="https://climate.copernicus.eu/..."
                required
              />
              <button
                type="submit"
                className="live-btn live-btn--primary"
                disabled={contribBusy}
              >
                {contribBusy ? "Submitting..." : "Collect source & create next version"}
              </button>
            </div>
            {contribError ? (
              <div role="alert" className="live-alert live-alert-row">
                <span>{contribError}</span>
                {contribStale ? (
                  <button
                    type="button"
                    className="live-btn live-btn--secondary"
                    onClick={onReloadLatest}
                  >
                    Load latest version
                  </button>
                ) : null}
              </div>
            ) : null}
            <div className="live-badge-row">
              <button
                type="button"
                className="live-btn live-btn--secondary"
                disabled={contribBusy}
                onClick={onCancelContribute}
              >
                Cancel
              </button>
              <span className="field-hint">
                {hostedLive
                  ? `Collects the submitted page in an isolated task and reassembles V${latestVersion + 1} while preserving V${latestVersion}.`
                  : `Fetches the submitted page in an isolated container and reassembles V${latestVersion + 1} while preserving V${latestVersion}.`}
              </span>
            </div>
          </form>
        </section>
      ) : null}

      {bundle.evidenceRequests ? (
        <section className="live-panel" aria-label="Evidence requests">
          <h2>Evidence requests</h2>
          <ComparisonProfileNotice
            profile={bundle.comparisonProfile}
            method={bundle.claimComparisons?.method}
          />
          <EvidenceNeeded
            sequence={activeVersion}
            hasPreviousVersion={activeVersion > 1}
            state={bundle.evidenceRequests}
            claimComparisons={bundle.claimComparisons}
            comparisonProfile={bundle.comparisonProfile}
            sourceHref={(source) =>
              artifactHref(job.id, source.versionId, source.span, activeVersion)
            }
            onContribute={
              canContribute && !viewingHistorical
                ? (requestId) => onStartContribute(requestId)
                : undefined
            }
          />
        </section>
      ) : null}

      {bundle.claimComparisons && standaloneComparisons.length > 0 ? (
        <section className="live-panel" aria-label="Bounded claim comparisons">
          <h2>Bounded claim comparison</h2>
          <p className="field-hint">
            {comparisonProfileSummary(bundle.claimComparisons.method, bundle.comparisonProfile)}
          </p>
          {!bundle.evidenceRequests ? (
            <ComparisonProfileNotice
              profile={bundle.comparisonProfile}
              method={bundle.claimComparisons.method}
            />
          ) : null}
          <div className="live-results-stack">
            {standaloneComparisons.map((entry) => (
              <ClaimComparisonPanel
                key={entry.claimId}
                comparison={entry}
                method={bundle.claimComparisons!.method}
                profile={bundle.comparisonProfile}
                showClaimText
                spanHref={spanHref}
              />
            ))}
          </div>
        </section>
      ) : null}

      <section
        className="live-panel"
        aria-label="Discovered publishers and acquisition outcomes"
      >
        <div className="live-panel-head">
          <h2>Discovered publishers &amp; acquisition outcomes</h2>
          <span className="field-hint">
            Stop reason: {bundle.stopReason.replaceAll("_", " ")}
          </span>
        </div>
        <div className="live-table-wrap">
          <table className="live-table">
            <thead>
              <tr>
                <th scope="col">Publisher</th>
                <th scope="col">Outcome</th>
                <th scope="col">URL</th>
                <th scope="col">Discovered from</th>
              </tr>
            </thead>
            <tbody>
              {bundle.acquisitions.map((item, idx) => (
                <tr key={`${item.requestedUrl}-${idx}`}>
                  <td data-label="Publisher">
                    <code>{item.publisher}</code>
                  </td>
                  <td data-label="Outcome">
                    <StatusBadge
                      label={item.fetchStatus.replaceAll("_", " ")}
                      tone={FETCH_OUTCOME_TONE[item.fetchStatus] ?? "neutral"}
                    />
                  </td>
                  <td data-label="URL">
                    <a
                      href={item.finalUrl ?? item.requestedUrl}
                      target="_blank"
                      rel="noreferrer"
                      className="quote-link"
                    >
                      {item.finalUrl ?? item.requestedUrl}
                    </a>
                  </td>
                  <td data-label="Discovered from">
                    {item.discoveryParentUrl ? (
                      <code>{item.discoveryParentUrl}</code>
                    ) : (
                      <span>Seed article</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {bundle.reviewSpans.length > 0 || bundle.sourceOverlap.length > 0 ? (
        <section className="live-two-col" aria-label="Anchored passages and source overlap">
          {bundle.reviewSpans.length > 0 ? (
            <div className="live-panel" data-section="review-spans">
              <h3>Verified review passages</h3>
              <p className="field-hint">
                Exact quotes anchored by Unicode code-point offsets in the captured snapshots.
              </p>
              <ul className="live-list">
                {bundle.reviewSpans.map((item, idx) => (
                  <li
                    key={`${item.span.artifact_version_id}-${idx}`}
                    className="live-quote-block"
                  >
                    <blockquote className="live-quote">“{item.span.quote}”</blockquote>
                    <div className="live-quote-meta">
                      <code>{item.sourceUrl}</code>
                      <Link href={spanHref(item.span)} className="quote-link">
                        Inspect passage ({item.span.start}–{item.span.end})
                      </Link>
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {bundle.sourceOverlap.length > 0 ? (
            <div className="live-panel" data-section="source-overlap">
              <h3>Observed source overlap</h3>
              <p className="field-hint">
                Shared outbound links and repeated passages observed across captured pages. Multiple publisher names do not by themselves establish independent reporting.
              </p>
              <ul className="live-list">
                {bundle.sourceOverlap.map((item, idx) => (
                  <li key={`${item.kind}-${idx}`} className="live-overlap-item">
                    <div className="live-badge-row">
                      <StatusBadge
                        label={item.kind.replaceAll("_", " ")}
                        tone="observed"
                      />
                      <span className="field-hint">
                        {item.versionIds.length} captured pages
                      </span>
                    </div>
                    {item.url ? <code>{item.url}</code> : null}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </section>
      ) : null}

      {bundle.investigation ? (
        <section className="live-panel" aria-label="Assembled format-1 dossier">
          <InvestigationDossier
            readerBaseHref={`/live-demo/${job.id}/artifacts`}
            version={bundle.investigation.version}
            dropped={bundle.investigation.dropped}
            machineVersion={null}
            artifactTexts={bundle.artifactTexts}
            historyAvailable={versions.length > 1}
            provenance={evidenceProvenance}
          />
        </section>
      ) : (
        <section className="live-panel" role="status">
          <h2>No machine dossier produced</h2>
          <p className="live-subnote">
            The seed acquisition did not yield readable article text (status: {bundle.runStatus}, stop reason: {bundle.stopReason}). Inspect the acquisition outcomes above for the publisher refusal.
          </p>
        </section>
      )}
    </div>
  );
}

export function LivePublicWeb({
  initialJobId = null,
  initialVersion = null,
  participant = null,
  openParticipation = false,
  firebaseAuth = null,
  initialView = null,
  initialContributeRequestId = null,
  initialInvalidInvite = false,
}: {
  initialJobId?: string | null;
  initialVersion?: number | null;
  participant?: string | null;
  openParticipation?: boolean;
  firebaseAuth?: LiveFirebaseClientConfig | null;
  initialView?: "directory" | "start" | "portal" | null;
  initialContributeRequestId?: string | null;
  initialInvalidInvite?: boolean;
}) {
  const [activeParticipant, setActiveParticipant] = useState<string | null>(participant);
  const [activeView, setActiveView] = useState<"directory" | "start" | "portal">(
    openParticipation ? (initialView ?? (initialJobId ? "start" : "directory")) : "start"
  );
  const [url, setUrl] = useState<string>(LIVE_SEED_PRESETS[0].url);
  const [startTitle, setStartTitle] = useState("");
  const [startQuestion, setStartQuestion] = useState("");
  const [startVisibility, setStartVisibility] = useState<LiveVisibility>("private");
  const [replays, setReplays] = useState<string[]>([]);
  const [replay, setReplay] = useState("");
  const [job, setJob] = useState<RunnerJob | null>(null);
  const [bundle, setBundle] = useState<ParsedLiveBundle | null>(null);
  const [selectedVersion, setSelectedVersion] = useState<number>(initialVersion ?? 1);
  const [error, setError] = useState("");
  const [errorCode, setErrorCode] = useState<string | null>(null);
  const [runnerOffline, setRunnerOffline] = useState(!openParticipation);
  const [submitting, setSubmitting] = useState(false);

  // Open participation directory & personal portal state
  const [dirItems, setDirItems] = useState<PublicLiveInvestigation[]>([]);
  const [dirLoading, setDirLoading] = useState(false);
  const [dirError, setDirError] = useState("");
  const [dirOpenOnly, setDirOpenOnly] = useState(false);
  const [dirSearch, setDirSearch] = useState("");
  const [myInvestigations, setMyInvestigations] = useState<MyLiveInvestigation[]>([]);
  const [myContributions, setMyContributions] = useState<MyLiveContribution[]>([]);
  const [portalLoading, setPortalLoading] = useState(false);
  const [portalError, setPortalError] = useState("");
  const [visibilityBusy, setVisibilityBusy] = useState(false);
  const [visibilityError, setVisibilityError] = useState("");
  const [visibilityNotice, setVisibilityNotice] = useState("");
  const [pendingContributeRequestId, setPendingContributeRequestId] = useState<string | null>(
    initialContributeRequestId
  );
  const [authPromptMode, setAuthPromptMode] = useState<"contribute" | "start" | null>(null);
  const [signOutBusy, setSignOutBusy] = useState(false);

  // Contribution state
  const [contributingRequestId, setContributingRequestId] = useState<string | null>(null);
  const [contribUrl, setContribUrl] = useState("");
  const [contribBusy, setContribBusy] = useState(false);
  const [contribNotice, setContribNotice] = useState("");
  const [contribError, setContribError] = useState("");
  const [contribStale, setContribStale] = useState(false);
  const [preContribVersionCount, setPreContribVersionCount] = useState<number>(0);

  // Hosted collaboration & access state
  const [member, setMember] = useState("");
  const [accessNotice, setAccessNotice] = useState("");
  const [accessError, setAccessError] = useState("");
  const [accessBusy, setAccessBusy] = useState(false);
  const [copiedId, setCopiedId] = useState(false);
  const [copiedShare, setCopiedShare] = useState(false);
  const [accessDeniedJobId, setAccessDeniedJobId] = useState<string | null>(null);

  const active = isActiveJob(job) || (hostedLive && Boolean(job?.slot_held));
  const running = isActiveJob(job);
  const slotHeld = Boolean(job?.slot_held);
  const releasingSlot = hostedLive && !running && slotHeld;
  const jobId = job?.id;
  const versions = job?.versions ?? [];
  const contributors = job?.can_manage_access ? job.contributors ?? null : null;
  const versionCapReached = hostedLive && job?.max_versions !== undefined
    && versions.length >= job.max_versions;

  const setRunnerFailure = useCallback((err: unknown, fallback: string) => {
    if (err instanceof RunnerError) {
      setError(err.message);
      setErrorCode(err.code);
    } else {
      setError(err instanceof Error ? err.message : fallback);
      setErrorCode(null);
    }
  }, []);

  const loadVersionBundle = useCallback(async (targetJobId: string, versionNumber: number | null) => {
    const path =
      versionNumber !== null
        ? `${jobsPath}/${targetJobId}/versions/${versionNumber}`
        : `${jobsPath}/${targetJobId}/result`;
    const rawResult = await runnerRequest<unknown>(path);
    const parsed = parseLiveAnalysisBundle(rawResult, PARSERS);
    if (!parsed) {
      throw new Error("The investigation service returned an unreadable format-1 bundle.");
    }
    return parsed;
  }, []);

  const restoreJob = useCallback(
    async (targetJobId: string, preferredVersion: number | null) => {
      try {
        const status = await runnerRequest<RunnerJob>(`${jobsPath}/${targetJobId}`);
        setError("");
        setErrorCode(null);
        setAccessDeniedJobId(null);
        setJob(status);
        const availableVersions = status.versions ?? [];
        const desiredVersion =
          preferredVersion && availableVersions.some((v) => v.version === preferredVersion)
            ? preferredVersion
            : (status.latest_version ?? 1);
        setSelectedVersion(desiredVersion);
        if (status.has_result) {
          const parsed = await loadVersionBundle(
            status.id,
            availableVersions.length > 0 ? desiredVersion : null
          );
          setBundle(parsed);
          setUrl(parsed.seedUrl);
          syncBrowserUrl(status.id, availableVersions.length > 0 ? desiredVersion : null);
        }
      } catch (err) {
        if (hostedLive && err instanceof RunnerError && err.code === "unknown_job") {
          setError("");
          setErrorCode(null);
          setAccessDeniedJobId(targetJobId);
          setJob(null);
          setBundle(null);
        } else {
          setAccessDeniedJobId(null);
          setRunnerFailure(err, "Could not restore saved job.");
        }
      }
    },
    [loadVersionBundle, setRunnerFailure]
  );

  const loadPublicDirectory = useCallback(async (openOnlyFlag: boolean) => {
    setDirLoading(true);
    setDirError("");
    try {
      const qs = openOnlyFlag ? "?open_only=true" : "";
      const raw = await runnerRequest<unknown>(`/v1/demo/public/investigations${qs}`);
      setDirItems(parsePublicInvestigationsResponse(raw));
      setRunnerOffline(false);
    } catch (err) {
      setDirError(err instanceof Error ? err.message : "Could not load public investigations.");
    } finally {
      setDirLoading(false);
    }
  }, []);

  const loadPersonalPortal = useCallback(async () => {
    if (!activeParticipant) {
      setMyInvestigations([]);
      setMyContributions([]);
      return;
    }
    setPortalLoading(true);
    setPortalError("");
    try {
      const [invRaw, contribRaw] = await Promise.all([
        runnerRequest<unknown>("/v1/demo/me/investigations"),
        runnerRequest<unknown>("/v1/demo/me/contributions"),
      ]);
      setMyInvestigations(parseMyInvestigationsResponse(invRaw));
      setMyContributions(parseMyContributionsResponse(contribRaw));
    } catch (err) {
      setPortalError(err instanceof Error ? err.message : "Could not load your Citizen Portal history.");
    } finally {
      setPortalLoading(false);
    }
  }, [activeParticipant]);

  // Initial load: fetch replays (when authenticated or local), public directory (when open), and restore ?job=...&v=...
  useEffect(() => {
    let disposed = false;
    if (!openParticipation || activeParticipant) {
      runnerRequest<{ replays: string[] }>("/v1/demo/replays")
        .then(({ replays: list }) => {
          if (disposed) return;
          setRunnerOffline(false);
          setReplays(list);
          setReplay(list[0] ?? "");
        })
        .catch((err) => {
          if (disposed) return;
          setRunnerOffline(true);
          if (hostedLive && err instanceof RunnerError) {
            setError(err.message);
            setErrorCode(err.code);
          } else {
            setError(
              hostedLive
                ? "The live investigation service is unavailable. Reload the page to try again."
                : "Start the loopback runner to investigate a public article or replay a saved capture."
            );
          }
        });
    }

    if (openParticipation) {
      const qs = dirOpenOnly ? "?open_only=true" : "";
      runnerRequest<unknown>(`/v1/demo/public/investigations${qs}`)
        .then((raw) => {
          if (disposed) return;
          setDirItems(parsePublicInvestigationsResponse(raw));
          setDirError("");
          setRunnerOffline(false);
        })
        .catch((err) => {
          if (disposed) return;
          setDirError(err instanceof Error ? err.message : "Could not load public investigations.");
        });
      if (activeParticipant) {
        Promise.all([
          runnerRequest<unknown>("/v1/demo/me/investigations"),
          runnerRequest<unknown>("/v1/demo/me/contributions"),
        ])
          .then(([invRaw, contribRaw]) => {
            if (disposed) return;
            setMyInvestigations(parseMyInvestigationsResponse(invRaw));
            setMyContributions(parseMyContributionsResponse(contribRaw));
            setPortalError("");
          })
          .catch((err) => {
            if (disposed) return;
            setPortalError(err instanceof Error ? err.message : "Could not load your Citizen Portal history.");
          });
      }
    }

    if (initialJobId) {
      runnerRequest<RunnerJob>(`${jobsPath}/${initialJobId}`)
        .then(async (status) => {
          if (disposed) return;
          setError("");
          setErrorCode(null);
          setAccessDeniedJobId(null);
          setJob(status);
          const availableVersions = status.versions ?? [];
          const desiredVersion =
            initialVersion && availableVersions.some((v) => v.version === initialVersion)
              ? initialVersion
              : (status.latest_version ?? 1);
          setSelectedVersion(desiredVersion);
          if (status.has_result) {
            const parsed = await loadVersionBundle(
              status.id,
              availableVersions.length > 0 ? desiredVersion : null
            );
            if (!disposed) {
              setBundle(parsed);
              setUrl(parsed.seedUrl);
              syncBrowserUrl(status.id, availableVersions.length > 0 ? desiredVersion : null);
            }
          }
        })
        .catch((err) => {
          if (disposed) return;
          if (hostedLive && err instanceof RunnerError && err.code === "unknown_job") {
            setError("");
            setErrorCode(null);
            setAccessDeniedJobId(initialJobId);
            setJob(null);
            setBundle(null);
          } else {
            setAccessDeniedJobId(null);
            setRunnerFailure(err, "Could not restore saved job.");
          }
        });
    }

    return () => {
      disposed = true;
    };
  }, [activeParticipant, dirOpenOnly, initialJobId, initialVersion, loadVersionBundle, openParticipation, setRunnerFailure]);

  // Poll active job (initial collection, replay, or contribution)
  useEffect(() => {
    if (!jobId || !active) return;
    let disposed = false;
    let timer: ReturnType<typeof setTimeout>;
    let consecutiveFailures = 0;
    let loadedVersion: number | undefined;
    const deadline = Date.now() + (hostedLive ? 130_000 : 70_000);

    async function poll() {
      try {
        const status = await runnerRequest<RunnerJob>(`${jobsPath}/${jobId}`);
        if (disposed) return;
        consecutiveFailures = 0;
        const latestVer = status.latest_version ?? 1;
        const isFinished = !isActiveJob(status) && !(hostedLive && status.slot_held);

        if (status.has_result && loadedVersion !== latestVer) {
          const parsed = await loadVersionBundle(status.id, null);
          if (disposed) return;
          setBundle(parsed);
          setSelectedVersion(latestVer);
          syncBrowserUrl(status.id, status.versions && status.versions.length > 0 ? latestVer : null);
          loadedVersion = latestVer;
        }
        setJob(status);
        if (isFinished) {
          if (status.mode === "contribute") {
            setError("");
            setErrorCode(null);
            const nextCount = status.versions?.length ?? 0;
            if (nextCount > preContribVersionCount) {
              const latestMeta = status.versions?.[nextCount - 1];
              setContribNotice(
                `Contribution incorporated into V${latestMeta?.version ?? latestVer}${
                  latestMeta?.submitted_url ? ` (${latestMeta.submitted_url})` : ""
                }. Candidate received and Gap open remain visible together for review.`
              );
              setContributingRequestId(null);
              setContribUrl("");
              setContribError("");
            } else if (status.state === "cancelled") {
              setContribError("Contribution cancelled. Previous version remains intact.");
            } else if (status.error) {
              setContribError(runnerErrorMessage(status.error));
            }
          } else if (status.error) {
            setError(runnerErrorMessage(status.error));
            setErrorCode(status.error);
          }
          return;
        }
      } catch (err) {
        if (disposed) return;
        consecutiveFailures += 1;
        if (
          (err instanceof RunnerError && (err.status === 401 || err.status === 404 || err.status === 429 || err.status === 503)) ||
          consecutiveFailures >= 5 ||
          Date.now() > deadline
        ) {
          setRunnerFailure(err, "Lost connection to the investigation service.");
          return;
        }
      }
      if (Date.now() > deadline) {
        setError("Polling timed out waiting for the investigation service.");
        setErrorCode(null);
        return;
      }
      timer = setTimeout(() => void poll(), hostedLive ? 2000 : 450);
    }

    timer = setTimeout(() => void poll(), 200);
    return () => {
      disposed = true;
      clearTimeout(timer);
    };
  }, [active, jobId, loadVersionBundle, preContribVersionCount, setRunnerFailure]);

  async function submitJob(
    payload:
      | {
          mode: "live";
          url: string;
          visibility?: LiveVisibility;
          title?: string;
          question?: string;
        }
      | { mode: "replay"; replay: string }
  ) {
    setError("");
    setErrorCode(null);
    setAccessDeniedJobId(null);
    setContribNotice("");
    setContribError("");
    setContribStale(false);
    setContributingRequestId(null);
    setAccessNotice("");
    setAccessError("");
    setSubmitting(true);
    try {
      const started = await runnerRequest<RunnerJob>(jobsPath, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      setBundle(null);
      setSelectedVersion(started.latest_version ?? 1);
      setJob(started);
      syncBrowserUrl(started.id, started.versions && started.versions.length > 0 ? (started.latest_version ?? 1) : null);
      if (started.has_result && !isActiveJob(started) && !(hostedLive && started.slot_held)) {
        const parsed = await loadVersionBundle(started.id, null);
        setBundle(parsed);
      }
    } catch (err) {
      setRunnerFailure(err, "Could not start investigation.");
    } finally {
      setSubmitting(false);
    }
  }

  function handleLiveSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (openParticipation && !activeParticipant) {
      setAuthPromptMode("start");
      return;
    }
    const checked = validateLiveSeedUrl(url);
    if (!checked.ok) {
      setError(checked.error);
      setErrorCode(null);
      return;
    }
    const payload: {
      mode: "live";
      url: string;
      visibility?: LiveVisibility;
      title?: string;
      question?: string;
    } = { mode: "live", url: checked.url };
    if (openParticipation) {
      payload.visibility = startVisibility;
      if (startTitle.trim()) payload.title = startTitle.trim();
      if (startQuestion.trim()) payload.question = startQuestion.trim();
    }
    void submitJob(payload);
  }

  async function handleSaveVisibility(payload: {
    visibility: LiveVisibility;
    title?: string;
    question?: string;
  }) {
    if (!jobId) return;
    setVisibilityBusy(true);
    setVisibilityError("");
    setVisibilityNotice("");
    try {
      const updated = await runnerRequest<RunnerJob>(`${jobsPath}/${jobId}/visibility`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      setJob(updated);
      setVisibilityNotice(
        `Visibility updated to ${visibilityMeta(parseLiveVisibility(updated.visibility)).label}.`
      );
      if (openParticipation) {
        void loadPublicDirectory(dirOpenOnly);
        void loadPersonalPortal();
      }
    } catch (err) {
      setVisibilityError(err instanceof Error ? err.message : "Could not update visibility.");
    } finally {
      setVisibilityBusy(false);
    }
  }

  async function handleSignedIn(actor: string) {
    setActiveParticipant(actor);
    setAuthPromptMode(null);
    setAccessDeniedJobId(null);
    setError("");
    setErrorCode(null);
    const pendingReq = pendingContributeRequestId;
    if (jobId) {
      await restoreJob(jobId, selectedVersion);
      if (pendingReq) {
        setContributingRequestId(pendingReq);
        setPendingContributeRequestId(null);
        syncBrowserUrl(jobId, versions.length > 0 ? selectedVersion : null);
      }
    }
    if (openParticipation) {
      void loadPublicDirectory(dirOpenOnly);
      void loadPersonalPortal();
    }
  }

  async function handleSignOut() {
    setSignOutBusy(true);
    try {
      await signOutLiveSession(firebaseAuth);
      setActiveParticipant(null);
      setMyInvestigations([]);
      setMyContributions([]);
      setContributingRequestId(null);
      setPendingContributeRequestId(null);
      if (job?.visibility === "private") {
        setJob(null);
        setBundle(null);
        syncBrowserUrl(null, null, { view: "directory" });
        setActiveView("directory");
      } else if (jobId) {
        await restoreJob(jobId, selectedVersion);
      }
    } finally {
      setSignOutBusy(false);
    }
  }

  function handleReplaySubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!replay) {
      setError("Select a configured saved capture to replay.");
      setErrorCode(null);
      return;
    }
    void submitJob({ mode: "replay", replay });
  }

  async function handleCancel() {
    if (!jobId) return;
    setError("");
    setErrorCode(null);
    try {
      const updated = await runnerRequest<RunnerJob>(`${jobsPath}/${jobId}`, {
        method: "DELETE",
      });
      setJob(updated);
    } catch (err) {
      setRunnerFailure(err, "Could not cancel active job.");
    }
  }

  async function handleSelectVersion(versionNumber: number) {
    if (!jobId) return;
    setError("");
    setErrorCode(null);
    try {
      const parsed = await loadVersionBundle(jobId, versionNumber);
      setBundle(parsed);
      setSelectedVersion(versionNumber);
      setContributingRequestId(null);
      setContribStale(false);
      syncBrowserUrl(jobId, versionNumber);
    } catch (err) {
      setRunnerFailure(err, "Could not load selected version.");
    }
  }

  async function handleSubmitContribute(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!jobId || !contributingRequestId) return;
    setError("");
    setErrorCode(null);
    setContribError("");
    setContribNotice("");
    setContribStale(false);
    const checked = validateLiveSeedUrl(contribUrl);
    if (!checked.ok) {
      setContribError(checked.error);
      return;
    }
    setContribBusy(true);
    setPreContribVersionCount(versions.length);
    try {
      const started = await runnerRequest<RunnerJob>(`${jobsPath}/${jobId}/contribute`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: checked.url,
          evidence_request_id: contributingRequestId,
          ...(hostedLive
            ? {
                version_record_id: versions.find((version) => version.version === selectedVersion)
                  ?.version_record_id,
              }
            : {}),
        }),
      });
      setJob(started);
      if (!isActiveJob(started) && !(hostedLive && started.slot_held)) {
        if (started.has_result) {
          const parsed = await loadVersionBundle(started.id, null);
          const latestVer = started.latest_version ?? versions.length;
          setBundle(parsed);
          setSelectedVersion(latestVer);
          syncBrowserUrl(started.id, started.versions && started.versions.length > 0 ? latestVer : null);
        }
        const nextCount = started.versions?.length ?? 0;
        if (nextCount > versions.length) {
          const latestMeta = started.versions?.[nextCount - 1];
          setContribNotice(
            `Contribution incorporated into V${latestMeta?.version ?? nextCount}${
              latestMeta?.submitted_url ? ` (${latestMeta.submitted_url})` : ""
            }. Candidate received and Gap open remain visible together for review.`
          );
          setContributingRequestId(null);
          setContribUrl("");
          setContribError("");
        } else if (started.error) {
          setContribError(runnerErrorMessage(started.error));
        }
      }
    } catch (err) {
      if (err instanceof RunnerError && err.code === "stale_version") {
        setContribStale(true);
      }
      setContribError(err instanceof Error ? err.message : "Could not submit contribution.");
    } finally {
      setContribBusy(false);
    }
  }

  async function applyAccessChange(targetParticipant: string, action: "grant" | "revoke") {
    if (!jobId) return;
    const trimmed = targetParticipant.trim();
    if (!/^[a-f0-9]{32}$/.test(trimmed)) {
      setAccessError(runnerErrorMessage("invalid_participant"));
      setAccessNotice("");
      return;
    }
    setAccessBusy(true);
    setAccessNotice("");
    setAccessError("");
    try {
      const updated = await runnerRequest<{ contributors?: string[] }>(`${jobsPath}/${jobId}/access`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ participant: trimmed, action }),
      });
      if (Array.isArray(updated.contributors)) {
        setJob((current) => current?.id === jobId
          ? { ...current, contributors: updated.contributors }
          : current);
      }
      setAccessNotice(
        action === "grant"
          ? `Access granted to ${trimmed}. Share the investigation link so they can collaborate.`
          : `Access revoked for ${trimmed}.`
      );
      if (action === "grant") setMember("");
    } catch (err) {
      setAccessError(err instanceof Error ? err.message : "Could not update investigation access.");
    } finally {
      setAccessBusy(false);
    }
  }

  async function changeAccess(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const action =
      (event.nativeEvent as SubmitEvent).submitter?.getAttribute("value") === "revoke"
        ? "revoke"
        : "grant";
    await applyAccessChange(member, action);
  }

  async function copyToClipboard(text: string, which: "id" | "share") {
    try {
      await navigator.clipboard.writeText(text);
      if (which === "id") {
        setCopiedId(true);
        setTimeout(() => setCopiedId(false), 2000);
      } else {
        setCopiedShare(true);
        setTimeout(() => setCopiedShare(false), 2000);
      }
    } catch {
      // Clipboard API may be unavailable in restricted contexts; value stays visible in <code>.
    }
  }

  const visibleStages = job ? stagesForMode(job.mode) : [];
  const shareUrl =
    typeof window !== "undefined" && job
      ? `${window.location.origin}/live-demo?job=${job.id}${versions.length > 0 ? `&v=${selectedVersion}` : ""}`
      : job
        ? `/live-demo?job=${job.id}`
        : "";

  return (
    <div className="live-page-root">
      <section className="live-hero" aria-labelledby="live-hero-title">
        <div className="live-hero-inner">
          <div className="live-topbar">
            <BrandLogo linked />
            {openParticipation ? (
              <nav className="live-nav" aria-label="Primary">
                <button
                  type="button"
                  className={activeView === "directory" && !job ? "live-nav-link live-nav-link--active" : "live-nav-link"}
                  aria-current={activeView === "directory" && !job ? "page" : undefined}
                  onClick={() => {
                    setJob(null);
                    setBundle(null);
                    setAccessDeniedJobId(null);
                    setAuthPromptMode(null);
                    setActiveView("directory");
                    syncBrowserUrl(null, null, { view: "directory" });
                    void loadPublicDirectory(dirOpenOnly);
                  }}
                >
                  Investigations
                </button>
                <button
                  type="button"
                  className={activeView === "start" && !job ? "live-nav-link live-nav-link--active" : "live-nav-link"}
                  aria-current={activeView === "start" && !job ? "page" : undefined}
                  onClick={() => {
                    setJob(null);
                    setBundle(null);
                    setAccessDeniedJobId(null);
                    setActiveView("start");
                    syncBrowserUrl(null, null, { view: "start" });
                  }}
                >
                  Start investigation
                </button>
                <button
                  type="button"
                  className={activeView === "portal" ? "live-nav-link live-nav-link--active" : "live-nav-link"}
                  aria-current={activeView === "portal" ? "page" : undefined}
                  onClick={() => {
                    setJob(null);
                    setBundle(null);
                    setAccessDeniedJobId(null);
                    setAuthPromptMode(null);
                    setActiveView("portal");
                    syncBrowserUrl(null, null, { view: "portal" });
                    if (activeParticipant) void loadPersonalPortal();
                  }}
                >
                  Citizen Portal
                </button>
                <a href={`${PUBLIC_WEB_ORIGIN}/method`} className="live-nav-link">
                  Method
                </a>
                <a href={`${PUBLIC_WEB_ORIGIN}/mission`} className="live-nav-link">
                  About
                </a>
              </nav>
            ) : null}
            <div className="live-topbar-actions">
              {activeParticipant ? (
                <div className="live-session-pill" data-section="hosted-session-pill">
                  <span>{openParticipation ? "Signed in" : "Participant"}</span>
                  <code>{activeParticipant}</code>
                  <button
                    type="button"
                    className="live-pill-btn"
                    onClick={() => void copyToClipboard(activeParticipant, "id")}
                  >
                    {copiedId ? "Copied" : "Copy ID"}
                  </button>
                  {openParticipation ? (
                    <button
                      type="button"
                      className="live-pill-btn"
                      disabled={signOutBusy}
                      onClick={() => void handleSignOut()}
                    >
                      {signOutBusy ? "Signing out..." : "Sign out"}
                    </button>
                  ) : null}
                </div>
              ) : openParticipation && firebaseAuth ? (
                <LiveGoogleSignInButton
                  config={firebaseAuth}
                  className="live-btn live-btn--primary"
                  onSignedIn={(actor) => void handleSignedIn(actor)}
                  onError={(msg) => setError(msg)}
                />
              ) : null}
              {hostedLive ? (
                <a href={PUBLIC_WEB_ORIGIN} className="live-hero-back">
                  ← Back to Civiscope
                </a>
              ) : (
                <Link href="/" className="live-hero-back">
                  ← Civiscope
                </Link>
              )}
            </div>
          </div>
          <p className="live-hero-kicker">
            {openParticipation
              ? "Open citizen investigations"
              : hostedLive
                ? "Hosted live investigation · Isolated service"
                : "Local investigation demo"}
          </p>
          <h1 id="live-hero-title">
            {openParticipation && activeView === "directory" && !job
              ? "Public investigations"
              : openParticipation && activeView === "portal"
                ? "Citizen Portal"
                : "Investigate a public article"}
          </h1>
          <p className="live-hero-lead">
            {openParticipation && activeView === "directory" && !job
              ? "Explore published public-web investigations, inspect exact claims and saved pages, or contribute primary sources where evidence is still missing."
              : openParticipation && activeView === "portal"
                ? "Track the investigations you started or contributed to, manage publishing visibility, and follow submitted primary sources across versions."
                : "Start with a public HTTPS article. Follow its source links, inspect exact claims and submit primary evidence for the next version."}
          </p>

          {!openParticipation || (activeView === "start" && !job) ? (
          <div className="live-form-card">
            {openParticipation && !activeParticipant ? (
              <LiveAuthPromptCard
                title="Sign in to start an investigation"
                description="Anyone can read published investigations anonymously. Sign in with Google to start a new public-web investigation or contribute primary sources."
                firebaseAuth={firebaseAuth}
                requestedJob={null}
                version={null}
                initialInvalidInvite={initialInvalidInvite}
                onSignedIn={(actor) => void handleSignedIn(actor)}
              />
            ) : (
            <form className="live-form-section" onSubmit={handleLiveSubmit}>
              <label className="live-label" htmlFor="live-seed-url">
                Public article URL
              </label>
              <div className="live-url-row">
                <input
                  id="live-seed-url"
                  type="url"
                  className="live-input"
                  value={url}
                  disabled={submitting || runnerOffline || slotHeld}
                  onChange={(event) => setUrl(event.target.value)}
                  placeholder="https://public.wmo.int/media/news/..."
                  required
                />
                <button
                  type="submit"
                  className="live-btn live-btn--primary"
                  disabled={submitting || runnerOffline || slotHeld}
                >
                  {submitting ? "Submitting..." : openParticipation ? "Start investigation" : "Investigate live"}
                </button>
              </div>
              <p className="field-hint">
                Each initial run can fetch up to five pages across five origins, with a 22-second collection limit.
              </p>

              {openParticipation ? (
                <div className="live-start-options">
                  <div className="live-two-col">
                    <div>
                      <label className="live-label" htmlFor="live-start-title">
                        Investigation title (optional)
                      </label>
                      <input
                        id="live-start-title"
                        type="text"
                        className="live-input"
                        maxLength={160}
                        value={startTitle}
                        disabled={submitting}
                        onChange={(event) => setStartTitle(event.target.value)}
                        placeholder="e.g. 2024 global temperature records"
                      />
                    </div>
                    <div>
                      <label className="live-label" htmlFor="live-start-question">
                        Question to examine (optional)
                      </label>
                      <input
                        id="live-start-question"
                        type="text"
                        className="live-input"
                        maxLength={280}
                        value={startQuestion}
                        disabled={submitting}
                        onChange={(event) => setStartQuestion(event.target.value)}
                        placeholder="e.g. Did all six datasets exceed 1.5°C?"
                      />
                    </div>
                  </div>
                  <div>
                    <label className="live-label" htmlFor="live-start-visibility">
                      Initial visibility
                    </label>
                    <select
                      id="live-start-visibility"
                      className="live-input"
                      value={startVisibility}
                      disabled={submitting}
                      onChange={(event) => setStartVisibility(event.target.value as LiveVisibility)}
                    >
                      <option value="private">Private (default — only you and invited collaborators)</option>
                      <option value="public_read">Public — read only (listed in directory once V1 finishes)</option>
                      <option value="public_open">Public — open to contributions (listed once V1 finishes)</option>
                    </select>
                    <p className="field-hint">
                      {visibilityMeta(startVisibility).description}
                    </p>
                  </div>
                </div>
              ) : null}

              <div className="live-seed-pills" role="group" aria-label="Example article URLs">
                {LIVE_SEED_PRESETS.map((preset) => (
                  <button
                    key={preset.id}
                    type="button"
                    className="live-seed-pill"
                    disabled={submitting}
                    onClick={() => {
                      setUrl(preset.url);
                      setError("");
                      setErrorCode(null);
                    }}
                  >
                    {preset.label}
                  </button>
                ))}
              </div>
            </form>
            )}

            {replays.length > 0 ? (
              <form className="live-replay-row" onSubmit={handleReplaySubmit}>
                <label className="live-label" htmlFor="live-replay-select">
                  Saved capture
                </label>
                <div className="live-url-row">
                  <select
                    id="live-replay-select"
                    className="live-input"
                    value={replay}
                    disabled={submitting || runnerOffline || slotHeld}
                    onChange={(event) => setReplay(event.target.value)}
                  >
                    {replays.map((name) => (
                      <option key={name} value={name}>
                        {name}
                      </option>
                    ))}
                  </select>
                  <button
                    type="submit"
                    className="live-btn live-btn--secondary"
                    disabled={submitting || runnerOffline || slotHeld || !replay}
                  >
                    Replay offline
                  </button>
                </div>
              </form>
            ) : null}

            {error ? (
              <div role="alert" className="live-alert live-alert-row" data-error-code={errorCode ?? undefined}>
                <span>{error}</span>
                {errorCode === "live_sign_in_required" ? (
                  <button
                    type="button"
                    className="live-btn live-btn--secondary"
                    onClick={() => window.location.reload()}
                  >
                    Reload to sign in
                  </button>
                ) : null}
              </div>
            ) : null}
          </div>
          ) : null}
        </div>
      </section>

      <div className="live-body-frame">
        {openParticipation && activeView === "directory" && !job && !accessDeniedJobId ? (
          <LiveDirectoryPanel
            items={dirItems}
            loading={dirLoading}
            error={dirError}
            openOnly={dirOpenOnly}
            search={dirSearch}
            onToggleOpenOnly={(next) => {
              setDirOpenOnly(next);
              void loadPublicDirectory(next);
            }}
            onChangeSearch={setDirSearch}
            onRefresh={() => void loadPublicDirectory(dirOpenOnly)}
            onOpenInvestigation={(targetId, ver) => {
              setActiveView("start");
              void restoreJob(targetId, ver);
            }}
            onContributeInvestigation={(targetId, ver) => {
              setActiveView("start");
              void restoreJob(targetId, ver);
            }}
            onStartNew={() => {
              setJob(null);
              setBundle(null);
              setActiveView("start");
              syncBrowserUrl(null, null, { view: "start" });
            }}
          />
        ) : null}

        {openParticipation && activeView === "portal" ? (
          <LivePortalPanel
            participant={activeParticipant}
            investigations={myInvestigations}
            contributions={myContributions}
            loading={portalLoading}
            error={portalError}
            firebaseAuth={firebaseAuth}
            onSignedIn={(actor) => void handleSignedIn(actor)}
            onRefresh={() => void loadPersonalPortal()}
            onOpenInvestigation={(targetId, ver) => {
              setActiveView("start");
              void restoreJob(targetId, ver);
            }}
            onStartNew={() => {
              setJob(null);
              setBundle(null);
              setActiveView("start");
              syncBrowserUrl(null, null, { view: "start" });
            }}
          />
        ) : null}

        {accessDeniedJobId && !activeParticipant && openParticipation ? (
          <section
            className="live-panel live-panel--warn"
            aria-label="Private or unavailable investigation"
            data-section="hosted-private-denied"
          >
            <div className="live-panel-head">
              <h2>Private or unavailable investigation</h2>
              <StatusBadge label="Access restricted" tone="warn" />
            </div>
            <p className="live-subnote">
              Investigation <code>{accessDeniedJobId}</code> is either private or does not exist. Private investigations are accessible only to their owner and authorized collaborators.
            </p>
            <LiveAuthPromptCard
              title="Sign in if you have access"
              description="Sign in with Google or enter an invitation code if you started this investigation or were granted access."
              firebaseAuth={firebaseAuth}
              requestedJob={accessDeniedJobId}
              version={initialVersion}
              initialInvalidInvite={initialInvalidInvite}
              onSignedIn={(actor) => void handleSignedIn(actor)}
            />
            <div className="live-badge-row">
              <button
                type="button"
                className="live-btn live-btn--secondary"
                onClick={() => {
                  setAccessDeniedJobId(null);
                  setActiveView("directory");
                  syncBrowserUrl(null, null, { view: "directory" });
                }}
              >
                Browse public investigations
              </button>
            </div>
          </section>
        ) : null}

        {accessDeniedJobId && activeParticipant ? (
          <section
            className="live-panel live-panel--warn"
            aria-label="Investigation access required"
            data-section="hosted-access-required"
          >
            <div className="live-panel-head">
              <h2>Access required for this investigation</h2>
              <StatusBadge label="Not authorized" tone="warn" />
            </div>
            <p className="live-subnote">
              Investigation <code>{accessDeniedJobId}</code> was not found or has not been shared with your participant ID yet.
            </p>
            <p className="field-hint">
              Share your participant ID <code>{activeParticipant}</code> with the investigation owner so they can grant you contributor access, then check again.
            </p>
            <div className="live-badge-row">
              <button
                type="button"
                className="live-btn live-btn--primary"
                onClick={() => void restoreJob(accessDeniedJobId, initialVersion)}
              >
                Check access again
              </button>
              <button
                type="button"
                className="live-btn live-btn--secondary"
                onClick={() => void copyToClipboard(activeParticipant, "id")}
              >
                {copiedId ? "Participant ID copied" : "Copy participant ID"}
              </button>
            </div>
          </section>
        ) : null}

        {openParticipation && job && job.can_manage_visibility ? (
          <LiveVisibilityPanel
            key={`${job.id}:${job.visibility ?? "private"}`}
            currentVisibility={parseLiveVisibility(job.visibility)}
            currentTitle={job.directory?.title ?? ""}
            currentQuestion={job.directory?.question ?? ""}
            hasPublishedVersion={versions.length > 0}
            busy={visibilityBusy}
            error={visibilityError}
            notice={visibilityNotice}
            onSave={(payload) => void handleSaveVisibility(payload)}
          />
        ) : null}

        {authPromptMode === "contribute" && !activeParticipant && job ? (
          <LiveAuthPromptCard
            title="Sign in to contribute primary evidence"
            description="Sign in with Google to submit a primary source for this open evidence request. You will return directly to this request right after signing in."
            firebaseAuth={firebaseAuth}
            requestedJob={job.id}
            version={selectedVersion}
            initialInvalidInvite={initialInvalidInvite}
            onSignedIn={(actor) => void handleSignedIn(actor)}
          />
        ) : null}

        {activeParticipant && job ? (
          <section
            className="live-panel"
            aria-label="Investigation access and collaboration"
            data-section="hosted-access-panel"
          >
            <div className="live-panel-head">
              <div className="live-badge-row">
                <strong>Investigation access</strong>
                {job.can_manage_access ? (
                  <StatusBadge label="Investigation owner" tone="ok" />
                ) : (
                  <StatusBadge label="Invited contributor" tone="info" />
                )}
                {contributors !== null ? (
                  <StatusBadge
                    label={job.max_contributors
                      ? `${contributors.length} / ${job.max_contributors} contributors`
                      : `${contributors.length} contributors`}
                    tone="neutral"
                  />
                ) : null}
              </div>
              {shareUrl ? (
                <button
                  type="button"
                  className="live-btn live-btn--secondary"
                  onClick={() => void copyToClipboard(shareUrl, "share")}
                >
                  {copiedShare ? "Share link copied" : "Copy share link"}
                </button>
              ) : null}
            </div>

            {job.can_manage_access ? (
              <div className="live-form-section">
                <p className="field-hint">
                  Grant access to another invited citizen by pasting their 32-character participant ID, then send them the investigation link. {job.max_contributors ? `Up to ${job.max_contributors} contributors can collaborate.` : null}
                </p>
                <form className="live-form-section" onSubmit={changeAccess}>
                  <label className="live-label" htmlFor="live-member">
                    Contributor participant ID
                  </label>
                  <div className="live-access-row">
                    <input
                      className="live-input"
                      id="live-member"
                      value={member}
                      onChange={(event) => setMember(event.target.value)}
                      autoComplete="off"
                      placeholder="32-character participant ID"
                      pattern="[a-f0-9]{32}"
                      required
                    />
                    <button
                      type="submit"
                      className="live-btn live-btn--primary"
                      value="grant"
                      disabled={accessBusy}
                    >
                      Grant access
                    </button>
                    <button
                      type="submit"
                      className="live-btn live-btn--secondary"
                      value="revoke"
                      disabled={accessBusy}
                    >
                      Revoke access
                    </button>
                  </div>
                </form>
                {accessError ? (
                  <p role="alert" className="live-alert">
                    {accessError}
                  </p>
                ) : null}
                {accessNotice ? (
                  <p role="status" className="live-notice live-notice--ok">
                    {accessNotice}
                  </p>
                ) : null}
                {contributors && contributors.length > 0 ? (
                  <ul className="live-contributor-list" aria-label="Authorized contributors">
                    {contributors.map((memberId) => (
                      <li key={memberId} className="live-contributor-item">
                        <code>{memberId}</code>
                        <button
                          type="button"
                          className="live-btn live-btn--secondary"
                          disabled={accessBusy}
                          onClick={() => void applyAccessChange(memberId, "revoke")}
                        >
                          Revoke
                        </button>
                      </li>
                    ))}
                  </ul>
                ) : null}
              </div>
            ) : (
              <p className="field-hint">
                You have contributor access to this shared investigation. You can inspect all published versions and submit primary sources for open claim requests. Only the investigation owner can manage access.
              </p>
            )}
          </section>
        ) : null}

        {job ? (
          <section
            className="live-panel"
            aria-label="Runner job status"
            role="status"
            data-job-id={job.id}
            data-job-phase={job.phase}
            data-job-state={job.state}
          >
            <div className="live-panel-head">
              <div className="live-badge-row">
                <StatusBadge
                  label={
                    job.mode === "live"
                      ? "Live investigation"
                      : job.mode === "contribute"
                        ? "Evidence contribution"
                        : "Saved replay"
                  }
                  tone={job.mode === "replay" ? "warn" : "ok"}
                />
                <StatusBadge label={job.state === "complete" ? "Ready" : job.state === "running" ? "In progress" : `Status: ${job.state}`} tone={JOB_STATE_TONE[job.state]} />
                {releasingSlot ? (
                  <StatusBadge label="Finishing up..." tone="info" />
                ) : null}
              </div>
              <div className="live-badge-row">
                <span className="field-hint">
                  Elapsed: {job.elapsed_seconds.toFixed(1)} s
                </span>
                {running && (!hostedLive || job.can_cancel !== false) ? (
                  <button
                    type="button"
                    className="live-btn live-btn--danger"
                    disabled={job.state === "cancelling"}
                    onClick={() => void handleCancel()}
                  >
                    {job.state === "cancelling" ? "Cancelling..." : "Cancel investigation"}
                  </button>
                ) : !hostedLive && slotHeld ? (
                  <button
                    type="button"
                    className="live-btn live-btn--danger"
                    onClick={() => void handleCancel()}
                  >
                    Retry cleanup
                  </button>
                ) : null}
              </div>
            </div>

            {running || !bundle ? (
              <ol className="live-progress-list">
                {visibleStages.map((stage) => {
                  const currentIdx = STAGE_ORDER[job.phase];
                  const stageIdx = STAGE_ORDER[stage.phase];
                  const stepState =
                    job.state === "cancelled" || job.state === "failed"
                      ? stageIdx < currentIdx
                        ? "done"
                        : stageIdx === currentIdx
                          ? "stopped"
                          : "pending"
                      : stageIdx < currentIdx || (job.phase === "finished" && stageIdx === currentIdx)
                        ? "done"
                        : stageIdx === currentIdx
                          ? "active"
                          : "pending";
                  return (
                    <li key={stage.phase} className="live-progress-step" data-state={stepState}>
                      <span>{stage.label}</span>
                    </li>
                  );
                })}
              </ol>
            ) : (
              <details className="live-diagnostics-disclosure">
                <summary>Technical run diagnostics ({visibleStages.length} stages · {job.elapsed_seconds.toFixed(1)} s)</summary>
                <p className="field-hint">
                  Job ID: <code>{job.id}</code> · Phase: <code>{job.phase}</code> · Progress marker: <code>{job.progress}</code> · Bundle format: <code>{bundle.format}</code>
                </p>
                <ol className="live-progress-list">
                  {visibleStages.map((stage) => {
                    const currentIdx = STAGE_ORDER[job.phase];
                    const stageIdx = STAGE_ORDER[stage.phase];
                    const stepState =
                      job.state === "cancelled" || job.state === "failed"
                        ? stageIdx < currentIdx
                          ? "done"
                          : stageIdx === currentIdx
                            ? "stopped"
                            : "pending"
                        : stageIdx < currentIdx || (job.phase === "finished" && stageIdx === currentIdx)
                          ? "done"
                          : stageIdx === currentIdx
                            ? "active"
                            : "pending";
                    return (
                      <li key={stage.phase} className="live-progress-step" data-state={stepState}>
                        <span>{stage.label}</span>
                      </li>
                    );
                  })}
                </ol>
              </details>
            )}

            {job.state === "cancelled" ? (
              <p className="field-hint">
                {hostedLive
                  ? "Operation cancelled. The collection task has been stopped and prior published versions remain intact."
                  : "Operation cancelled. Collector container and disposable network have been removed."}
              </p>
            ) : null}
          </section>
        ) : null}

        {bundle && job ? (
          <LiveResultView
            bundle={bundle}
            job={job}
            activeVersion={selectedVersion}
            versions={versions}
            canContribute={
              !active &&
              !slotHeld &&
              versions.length > 0 &&
              !versionCapReached &&
              (!openParticipation ||
                job.can_contribute === true ||
                (!activeParticipant && job.visibility === "public_open"))
            }
            versionCapReached={versionCapReached}
            contributingRequestId={contributingRequestId}
            contribUrl={contribUrl}
            contribBusy={contribBusy || (active && job.mode === "contribute")}
            contribNotice={contribNotice}
            contribError={contribError}
            contribStale={contribStale}
            onSelectVersion={(ver) => void handleSelectVersion(ver)}
            onReloadLatest={() => {
              if (jobId) {
                setContribStale(false);
                setContribError("");
                setContributingRequestId(null);
                void restoreJob(jobId, null);
              }
            }}
            onStartContribute={(reqId) => {
              if (openParticipation && !activeParticipant) {
                setPendingContributeRequestId(reqId);
                setAuthPromptMode("contribute");
                syncBrowserUrl(job.id, selectedVersion, { contribute: reqId });
                return;
              }
              setContributingRequestId(reqId);
              setContribError("");
              setContribStale(false);
              setContribNotice("");
            }}
            onChangeContribUrl={setContribUrl}
            onSubmitContribute={(event) => void handleSubmitContribute(event)}
            onCancelContribute={() => {
              setContributingRequestId(null);
              setContribError("");
              setContribStale(false);
            }}
          />
        ) : !job && !accessDeniedJobId && !openParticipation ? (
          <section className="live-panel" aria-label="Getting started">
            <h2>Start with the WMO 2024 temperature investigation</h2>
            <p className="live-subnote">
              {hostedLive
                ? "Click Investigate live to run an isolated public-web collection for the WMO 2024 article, or paste any canonical public HTTPS article URL above. Once V1 publishes, you can invite another participant to contribute primary evidence for later versions."
                : "Click Investigate live to run a real network-fenced collection for the WMO 2024 article, or choose Replay offline to analyze a saved capture without network access."}
            </p>
          </section>
        ) : null}
      </div>
    </div>
  );
}

export function LiveArtifact({
  jobId,
  versionId,
  start,
  end,
  version = null,
}: {
  jobId: string;
  versionId: string;
  start: number | null;
  end: number | null;
  version?: number | null;
}) {
  const [artifact, setArtifact] = useState<ReturnType<typeof parseArtifact>>(null);
  const [artifactProvenance, setArtifactProvenance] = useState<EvidenceProvenance | undefined>(undefined);
  const [error, setError] = useState("");

  const backHref =
    version !== null ? `/live-demo?job=${jobId}&v=${version}` : `/live-demo?job=${jobId}`;

  useEffect(() => {
    let disposed = false;
    const endpoint =
      version !== null
        ? `${jobsPath}/${jobId}/versions/${version}`
        : `${jobsPath}/${jobId}/result`;
    // A loopback replay keeps the original capture connector. Read the job to identify the replay.
    const job = hostedLive
      ? Promise.resolve(null)
      : runnerRequest<RunnerJob>(`${jobsPath}/${jobId}`).catch(() => null);
    Promise.all([runnerRequest<unknown>(endpoint), job])
      .then(([raw, status]) => {
        if (disposed) return;
        const parsed = parseLiveAnalysisBundle(raw, PARSERS);
        const found = parsed?.artifactsById[versionId] ?? null;
        if (!found) {
          setError("Stored source not found in this runner job.");
          return;
        }
        setArtifact(found);
        setArtifactProvenance(
          classifyLiveBundleProvenance({
            connector: parsed?.connector,
            artifactConnectors: [found.provenance.connector],
            jobMode: status?.mode,
          })
        );
      })
      .catch((err) => {
        if (!disposed) {
          setError(err instanceof Error ? err.message : "Could not load stored source.");
        }
      });
    return () => {
      disposed = true;
    };
  }, [jobId, version, versionId]);

  if (error) {
    return (
      <div className="live-body-frame">
        <p role="alert" className="live-alert">
          {error}
        </p>
        <Link href={backHref} className="quote-link">
          ← Back to live investigation
        </Link>
      </div>
    );
  }
  if (!artifact) {
    return (
      <div className="live-body-frame">
        <p className="field-hint">Loading stored source…</p>
      </div>
    );
  }
  const span =
    start !== null && end !== null && start >= 0 && start < end ? { start, end } : null;
  return (
    <div className="live-body-frame">
      <p>
        <Link href={backHref} className="quote-link">
          ← Back to live investigation
        </Link>
      </p>
      <EvidenceReaderContent
        artifact={artifact}
        baseReaderHref={artifactHref(jobId, versionId, undefined, version)}
        span={span}
        requested={start !== null || end !== null}
        provenance={artifactProvenance}
      />
    </div>
  );
}
