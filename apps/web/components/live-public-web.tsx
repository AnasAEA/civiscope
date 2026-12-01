"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";

import { ClaimComparisonPanel } from "@/components/claim-comparison-panel";
import { EvidenceNeeded } from "@/components/evidence-needed";
import { EvidenceReaderContent } from "@/components/evidence-reader-content";
import { InvestigationDossier } from "@/components/investigation-dossier";
import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import { parseClaimComparisonSidecar } from "@/lib/claim-comparison";
import { parseEvidenceRequests } from "@/lib/evidence-requests";
import { formatUtc } from "@/lib/investigation";
import {
  LIVE_SEED_PRESETS,
  parseLiveAnalysisBundle,
  validateLiveSeedUrl,
  type ParsedLiveBundle,
} from "@/lib/live-bundle";
import { parseArtifact, parseInvestigation } from "@/lib/receipt-parse";
import type { EvidenceSpan } from "@/lib/receipt-types";

const runner = process.env.NEXT_PUBLIC_DEMO_RUNNER_ORIGIN ?? "http://127.0.0.1:8765";
const jobsPath = "/v1/demo/jobs";

const PARSERS = {
  parseArtifact,
  parseInvestigation,
  parseEvidenceRequests,
  parseClaimComparisonSidecar,
};

export type RunnerJob = {
  id: string;
  mode: "live" | "replay";
  state: "running" | "cancelling" | "complete" | "partial" | "failed" | "cancelled";
  phase: "queued" | "collecting" | "analyzing" | "finished";
  progress: number;
  elapsed_seconds: number;
  timings?: Record<string, number>;
  has_result: boolean;
  error: string | null;
  // The runner keeps the slot until it has verified the job's containers are gone.
  slot_held: boolean;
};

const isActiveJob = (job: RunnerJob | null) =>
  job?.state === "running" || job?.state === "cancelling";

const RUNNER_STAGES: readonly {
  phase: RunnerJob["phase"];
  marker: number;
  label: string;
  liveOnly?: boolean;
}[] = [
  { phase: "queued", marker: 0, label: "Queued (stage 0)" },
  { phase: "collecting", marker: 25, label: "Collecting public links (stage 25)", liveOnly: true },
  { phase: "analyzing", marker: 75, label: "Offline BM25 & gap analysis (stage 75)" },
  { phase: "finished", marker: 100, label: "Finished (stage 100)" },
];

const STAGE_ORDER: Record<RunnerJob["phase"], number> = {
  queued: 0,
  collecting: 1,
  analyzing: 2,
  finished: 3,
};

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
  partial: "warn",
  failed: "danger",
  cancelled: "neutral",
};

function runnerErrorMessage(code: string | null | undefined): string {
  const labels: Record<string, string> = {
    capacity: "The demo runner is busy (429 capacity). Cancel the current job or wait for a slot.",
    invalid_public_url: "Enter a canonical public HTTPS article URL without a query or fragment.",
    seed_unavailable: "The original article could not be collected. Inspect the acquisition outcomes below.",
    collecting_timeout: "Collection exceeded its 32 s watchdog limit.",
    analyzing_timeout: "Offline analysis exceeded its 12 s watchdog limit.",
    collecting_failed: "The isolated collector could not complete its run.",
    analyzing_failed: "The offline analyzer could not complete its run.",
    cleanup_unverified: "Docker cleanup could not be verified. Retry cleanup to release the slot.",
    unknown_job: "This job is no longer available in runner memory. Start a new run.",
    unknown_replay: "The requested offline replay is not configured on the runner.",
  };
  return (code && labels[code]) || "The local demo runner could not complete the request.";
}

async function runnerRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(runner + path, {
    ...init,
    cache: "no-store",
    signal: AbortSignal.timeout(8000),
  });
  const body = (await response.json().catch(() => ({}))) as { detail?: string };
  if (!response.ok) {
    throw new Error(runnerErrorMessage(body.detail));
  }
  return body as T;
}

function artifactHref(jobId: string, versionId: string, span?: { start: number; end: number }): string {
  const base = `/live-demo/${jobId}/artifacts/${encodeURIComponent(versionId)}`;
  return span ? `${base}?start=${span.start}&end=${span.end}` : base;
}

function LiveResultView({
  bundle,
  job,
}: {
  bundle: ParsedLiveBundle;
  job: RunnerJob;
}) {
  const isReplay = job.mode === "replay";
  const standaloneComparisons =
    bundle.claimComparisons?.comparisons.filter((entry) => entry.requestId === null) ?? [];

  const spanHref = (span: EvidenceSpan) =>
    artifactHref(job.id, span.artifact_version_id, { start: span.start, end: span.end });

  return (
    <div className="live-results-stack">
      <section
        className={`live-panel ${
          job.state === "failed"
            ? "live-panel--danger"
            : job.state === "partial"
              ? "live-panel--warn"
              : isReplay
                ? "live-panel--warn"
                : "live-panel--ok"
        }`}
        aria-label="Run provenance"
        data-live-mode={isReplay ? "offline_replay" : "live_acquisition"}
        data-job-state={job.state}
      >
        <div className="live-panel-head">
          <div className="live-badge-row">
            <StatusBadge
              label={
                isReplay ? "Offline replay (saved snapshot)" : "Live public-web acquisition"
              }
              tone={isReplay ? "warn" : "ok"}
            />
            <StatusBadge
              label={`Job ${job.state}`}
              tone={JOB_STATE_TONE[job.state]}
            />
            <StatusBadge label={`Run ${bundle.runStatus}`} tone="neutral" />
            <StatusBadge label={`Format ${bundle.format}`} tone="neutral" />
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
          {job.state === "partial"
            ? "Collection finished partially within budget or publisher limits. Inspect acquisition outcomes and coverage limitations below."
            : job.state === "failed"
              ? runnerErrorMessage(job.error)
              : isReplay
                ? "Replayed offline through the network-disabled analyzer from a saved capture. Original collection timestamps are preserved."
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
                  <td>
                    <code>{item.publisher}</code>
                  </td>
                  <td>
                    <StatusBadge
                      label={item.fetchStatus.replaceAll("_", " ")}
                      tone={FETCH_OUTCOME_TONE[item.fetchStatus] ?? "neutral"}
                    />
                  </td>
                  <td>
                    <a
                      href={item.finalUrl ?? item.requestedUrl}
                      target="_blank"
                      rel="noreferrer"
                      className="quote-link"
                    >
                      {item.finalUrl ?? item.requestedUrl}
                    </a>
                  </td>
                  <td>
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
                      <Link
                        href={spanHref(item.span)}
                        className="quote-link"
                      >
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

      {bundle.claimComparisons && standaloneComparisons.length > 0 ? (
        <section className="live-panel" aria-label="Bounded claim comparisons">
          <h2>Bounded claim comparison</h2>
          <p className="field-hint">
            Explicit rule-based comparison over stored spans, separate from lexical relevance.
          </p>
          <div className="live-results-stack">
            {standaloneComparisons.map((entry) => (
              <ClaimComparisonPanel
                key={entry.claimId}
                comparison={entry}
                method={bundle.claimComparisons!.method}
                showClaimText
                spanHref={spanHref}
              />
            ))}
          </div>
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
            historyAvailable={false}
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

      {bundle.evidenceRequests ? (
        <section className="live-panel" aria-label="Evidence requests">
          <h2>Evidence requests</h2>
          <EvidenceNeeded
            sequence={1}
            hasPreviousVersion={false}
            state={bundle.evidenceRequests}
            claimComparisons={bundle.claimComparisons}
            sourceHref={(source) => artifactHref(job.id, source.versionId, source.span)}
          />
        </section>
      ) : null}
    </div>
  );
}

export function LivePublicWeb() {
  const [url, setUrl] = useState<string>(LIVE_SEED_PRESETS[0].url);
  const [replays, setReplays] = useState<string[]>([]);
  const [replay, setReplay] = useState("");
  const [job, setJob] = useState<RunnerJob | null>(null);
  const [bundle, setBundle] = useState<ParsedLiveBundle | null>(null);
  const [error, setError] = useState("");
  const [runnerOffline, setRunnerOffline] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const active = isActiveJob(job);
  const slotHeld = Boolean(job?.slot_held);
  const jobId = job?.id;

  useEffect(() => {
    runnerRequest<{ replays: string[] }>("/v1/demo/replays")
      .then(({ replays: list }) => {
        setRunnerOffline(false);
        setReplays(list);
        setReplay(list[0] ?? "");
      })
      .catch(() => {
        setRunnerOffline(true);
        setError(
          "Start J's loopback demo runner (public_web_runner.py) to run live public-web acquisition or replay a saved capture."
        );
      });
  }, []);

  useEffect(() => {
    if (!jobId || !active) return;
    let disposed = false;
    let timer: ReturnType<typeof setTimeout>;
    let consecutiveFailures = 0;
    let resultLoaded = false;
    const deadline = Date.now() + 70_000;

    async function poll() {
      try {
        const status = await runnerRequest<RunnerJob>(`${jobsPath}/${jobId}`);
        if (disposed) return;
        consecutiveFailures = 0;
        if (status.has_result && !resultLoaded) {
          const rawResult = await runnerRequest<unknown>(`${jobsPath}/${jobId}/result`);
          if (disposed) return;
          const parsed = parseLiveAnalysisBundle(rawResult, PARSERS);
          if (!parsed) {
            setError("The demo runner returned an unreadable format-1 bundle.");
          } else {
            setBundle(parsed);
          }
          resultLoaded = true;
        }
        setJob(status);
        // The result can arrive before the runner has verified cleanup, so keep polling
        // until the job ends: it may still end as cleanup_unverified with the slot held.
        if (!isActiveJob(status)) {
          if (status.error) {
            setError(runnerErrorMessage(status.error));
          }
          return;
        }
      } catch (err) {
        if (disposed) return;
        consecutiveFailures += 1;
        if (consecutiveFailures >= 5 || Date.now() > deadline) {
          setError(
            err instanceof Error ? err.message : "Lost connection to the local demo runner."
          );
          return;
        }
      }
      if (Date.now() > deadline) {
        setError("Polling timed out waiting for the local demo runner.");
        return;
      }
      timer = setTimeout(() => void poll(), 450);
    }

    timer = setTimeout(() => void poll(), 200);
    return () => {
      disposed = true;
      clearTimeout(timer);
    };
  }, [active, jobId]);

  async function submitJob(payload: { mode: "live"; url: string } | { mode: "replay"; replay: string }) {
    setError("");
    setSubmitting(true);
    try {
      const started = await runnerRequest<RunnerJob>(jobsPath, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      setBundle(null);
      setJob(started);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start demo job.");
    } finally {
      setSubmitting(false);
    }
  }

  function handleLiveSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const checked = validateLiveSeedUrl(url);
    if (!checked.ok) {
      setError(checked.error);
      return;
    }
    void submitJob({ mode: "live", url: checked.url });
  }

  function handleReplaySubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!replay) {
      setError("Select a configured saved capture to replay.");
      return;
    }
    void submitJob({ mode: "replay", replay });
  }

  async function handleCancel() {
    if (!jobId) return;
    setError("");
    try {
      const updated = await runnerRequest<RunnerJob>(`${jobsPath}/${jobId}`, {
        method: "DELETE",
      });
      setJob(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not cancel active job.");
    }
  }

  const visibleStages =
    job?.mode === "replay"
      ? RUNNER_STAGES.filter((stage) => !stage.liveOnly)
      : RUNNER_STAGES;

  return (
    <div className="live-page-root">
      <section className="live-hero" aria-labelledby="live-hero-title">
        <div className="live-hero-inner">
          <p className="live-hero-kicker">
            Isolated live demonstration · Loopback Docker runner · Separate from citizen store
          </p>
          <h1 id="live-hero-title">Investigate a public article</h1>
          <p className="live-hero-lead">
            Submit a canonical public HTTPS article URL to J&apos;s loopback Docker runner for network-fenced link acquisition and offline BM25 analysis, or replay a saved format-1 capture offline.
          </p>

          <div className="live-form-card">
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
                  disabled={submitting || runnerOffline}
                  onChange={(event) => setUrl(event.target.value)}
                  placeholder="https://public.wmo.int/media/news/..."
                  required
                />
                <button
                  type="submit"
                  className="live-btn live-btn--primary"
                  disabled={submitting || runnerOffline || slotHeld}
                >
                  {submitting ? "Submitting..." : "Investigate live"}
                </button>
              </div>
              <p className="field-hint">
                Budget: 5 fetches, 5 origins, depth 2, 22 s inner wall budget, zero retries. Analyzer runs with <code>--network none</code>.
              </p>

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
                    }}
                  >
                    {preset.label}
                  </button>
                ))}
              </div>
            </form>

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
                    disabled={submitting || runnerOffline}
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
              <p role="alert" className="live-alert">
                {error}
              </p>
            ) : null}
          </div>
        </div>
      </section>

      <div className="live-body-frame">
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
                  label={job.mode === "live" ? "Live mode" : "Offline replay mode"}
                  tone={job.mode === "live" ? "ok" : "warn"}
                />
                <StatusBadge label={`State: ${job.state}`} tone={JOB_STATE_TONE[job.state]} />
                <StatusBadge label={`Phase: ${job.phase}`} tone="neutral" />
                <StatusBadge label={`Stage marker ${job.progress}`} tone="neutral" />
              </div>
              <div className="live-badge-row">
                <span className="field-hint">
                  Elapsed: {job.elapsed_seconds.toFixed(1)} s
                </span>
                {active ? (
                  <button
                    type="button"
                    className="live-btn live-btn--danger"
                    disabled={job.state === "cancelling"}
                    onClick={() => void handleCancel()}
                  >
                    {job.state === "cancelling" ? "Cancelling..." : "Cancel investigation"}
                  </button>
                ) : null}
                {!active && slotHeld ? (
                  // A DELETE on a finished job that still holds its slot retries the cleanup.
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

            {job.state === "cancelled" ? (
              <p className="field-hint">
                Investigation cancelled. Collector container and disposable network have been removed.
              </p>
            ) : null}
          </section>
        ) : null}

        {bundle && job ? (
          <LiveResultView bundle={bundle} job={job} />
        ) : !job ? (
          <section className="live-panel" aria-label="Getting started">
            <h2>Start with the WMO 2024 temperature investigation</h2>
            <p className="live-subnote">
              Click <strong>Investigate live</strong> to run a real network-fenced collection for the WMO 2024 article, or choose <strong>Replay offline</strong> to analyze a saved capture without network access.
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
}: {
  jobId: string;
  versionId: string;
  start: number | null;
  end: number | null;
}) {
  const [artifact, setArtifact] = useState<ReturnType<typeof parseArtifact>>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let disposed = false;
    runnerRequest<unknown>(`${jobsPath}/${jobId}/result`)
      .then((raw) => {
        if (disposed) return;
        const parsed = parseLiveAnalysisBundle(raw, PARSERS);
        const found = parsed?.artifactsById[versionId] ?? null;
        if (!found) {
          setError("Stored source not found in this runner job.");
          return;
        }
        setArtifact(found);
      })
      .catch((err) => {
        if (!disposed) {
          setError(err instanceof Error ? err.message : "Could not load stored source.");
        }
      });
    return () => {
      disposed = true;
    };
  }, [jobId, versionId]);

  if (error) {
    return (
      <div className="live-body-frame">
        <p role="alert" className="live-alert">
          {error}
        </p>
        <Link href="/live-demo" className="quote-link">
          Back to live investigation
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
        <Link href="/live-demo" className="quote-link">
          ← Back to live investigation
        </Link>
      </p>
      <EvidenceReaderContent
        artifact={artifact}
        baseReaderHref={`/live-demo/${jobId}/artifacts/${encodeURIComponent(versionId)}`}
        span={span}
        requested={start !== null || end !== null}
      />
    </div>
  );
}
