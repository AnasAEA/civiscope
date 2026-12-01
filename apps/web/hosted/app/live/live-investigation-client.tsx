"use client";

import { useEffect, useRef, useState, type FormEvent, type MouseEvent } from "react";

import { EvidenceNeeded } from "@/components/evidence-needed";
import { EvidenceReaderContent } from "@/components/evidence-reader-content";
import { InvestigationDossier } from "@/components/investigation-dossier";
import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import { parseEvidenceRequests } from "@/lib/evidence-requests";
import { formatUtc, parseSpanQuery, type SpanRange } from "@/lib/investigation";
import { parseArtifact, parseInvestigation } from "@/lib/receipt-parse";
import {
  LIVE_SEED_PRESETS,
  parseLiveAnalysisBundle,
  validateLiveSeedUrl,
  type ParsedLiveBundle,
} from "../../lib/live-bundle";

const PARSERS = { parseArtifact, parseInvestigation, parseEvidenceRequests };

type LiveReplaySummary = {
  id: string;
  label: string;
};

type LoadedRun = {
  mode: "live_acquisition" | "offline_replay";
  replayLabel?: string;
  bundle: ParsedLiveBundle;
};

type SelectedEvidence = {
  versionId: string;
  span: SpanRange | null;
  requested: boolean;
};

const FETCH_OUTCOME_TONE: Record<string, BadgeTone> = {
  fetched: "ok",
  blocked_by_robots: "warn",
  http_error: "danger",
  network_error: "danger",
  timeout: "warn",
  redirect_blocked: "warn",
};

function outcomeTone(status: string): BadgeTone {
  return FETCH_OUTCOME_TONE[status] ?? "neutral";
}

function formatOutcome(status: string): string {
  return status.replaceAll("_", " ");
}

function parseEvidenceAnchor(href: string): SelectedEvidence | null {
  const hashIndex = href.indexOf("#live-evidence/artifacts/");
  if (hashIndex === -1) return null;
  const tail = href.slice(hashIndex + "#live-evidence/artifacts/".length);
  const [rawId, rawQuery] = tail.split("?");
  if (!rawId) return null;
  const versionId = decodeURIComponent(rawId);
  if (!rawQuery) {
    return { versionId, span: null, requested: false };
  }
  const params = new URLSearchParams(rawQuery);
  const startParam = params.get("start") ?? undefined;
  const endParam = params.get("end") ?? undefined;
  const spanParam = params.get("span");
  const [fallbackStart, fallbackEnd] = spanParam ? spanParam.split("-") : [undefined, undefined];
  const parsed = parseSpanQuery(startParam ?? fallbackStart, endParam ?? fallbackEnd);
  return {
    versionId,
    span: parsed.span,
    requested: parsed.requested,
  };
}

const PROGRESS_STEPS = [
  "Validate canonical HTTPS URL",
  "Fetch seed & public links (fenced Docker)",
  "Run offline BM25 & gap analysis",
  "Render verified dossier",
] as const;

export function LiveInvestigationClient({
  liveRunnerAvailable,
  replays,
}: {
  liveRunnerAvailable: boolean;
  replays: LiveReplaySummary[];
}) {
  const [urlInput, setUrlInput] = useState<string>(LIVE_SEED_PRESETS[0].url);
  const [busyMode, setBusyMode] = useState<"live" | "replay" | null>(null);
  const [progressStep, setProgressStep] = useState<number>(0);
  const [error, setError] = useState<string>("");
  const [loaded, setLoaded] = useState<LoadedRun | null>(null);
  const [selectedEvidence, setSelectedEvidence] = useState<SelectedEvidence | null>(null);
  const readerRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (busyMode !== "live") return;
    const t1 = setTimeout(() => setProgressStep((step) => Math.max(step, 1)), 400);
    const t2 = setTimeout(() => setProgressStep((step) => Math.max(step, 2)), 4500);
    return () => {
      clearTimeout(t1);
      clearTimeout(t2);
    };
  }, [busyMode]);

  function openArtifact(selection: SelectedEvidence) {
    setSelectedEvidence(selection);
    requestAnimationFrame(() => {
      readerRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  }

  function handleDossierClick(event: MouseEvent<HTMLDivElement>) {
    const target = event.target;
    if (!(target instanceof Element)) return;
    const anchor = target.closest("a[href]");
    if (!anchor) return;
    const href = anchor.getAttribute("href") ?? "";
    const parsed = parseEvidenceAnchor(href);
    if (!parsed) return;
    event.preventDefault();
    openArtifact(parsed);
  }

  async function handleLiveSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const check = validateLiveSeedUrl(urlInput);
    if (!check.ok) {
      setError(check.error);
      return;
    }
    setBusyMode("live");
    setProgressStep(0);
    setSelectedEvidence(null);
    try {
      const response = await fetch("/api/live/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: check.url }),
      });
      const data: unknown = await response.json().catch(() => null);
      if (!response.ok) {
        const msg =
          typeof data === "object" && data !== null && "error" in data && typeof data.error === "string"
            ? data.error
            : `Live collection failed (HTTP ${response.status}).`;
        throw new Error(msg);
      }
      const rawBundle =
        typeof data === "object" && data !== null && "bundle" in data ? data.bundle : null;
      const parsed = parseLiveAnalysisBundle(rawBundle, PARSERS);
      if (!parsed) {
        throw new Error("Live runner returned an unreadable format-1 analysis bundle.");
      }
      setProgressStep(3);
      setLoaded({ mode: "live_acquisition", bundle: parsed });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Live collection failed.");
    } finally {
      setBusyMode(null);
    }
  }

  async function handleLoadReplay(replay: LiveReplaySummary) {
    setError("");
    setBusyMode("replay");
    setSelectedEvidence(null);
    try {
      const response = await fetch(`/api/live/replays/${encodeURIComponent(replay.id)}`);
      const data: unknown = await response.json().catch(() => null);
      if (!response.ok) {
        const msg =
          typeof data === "object" && data !== null && "error" in data && typeof data.error === "string"
            ? data.error
            : `Could not load offline replay (HTTP ${response.status}).`;
        throw new Error(msg);
      }
      const rawBundle =
        typeof data === "object" && data !== null && "bundle" in data ? data.bundle : null;
      const parsed = parseLiveAnalysisBundle(rawBundle, PARSERS);
      if (!parsed) {
        throw new Error("Offline replay bundle could not be parsed as format-1.");
      }
      setUrlInput(parsed.seedUrl);
      setLoaded({ mode: "offline_replay", replayLabel: replay.label, bundle: parsed });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load offline replay.");
    } finally {
      setBusyMode(null);
    }
  }

  const activeArtifact =
    loaded && selectedEvidence
      ? loaded.bundle.artifactsById[selectedEvidence.versionId] ?? null
      : null;

  return (
    <main id="main" tabIndex={-1} className="pb-24">
      <section className="live-hero" aria-labelledby="live-hero-title">
        <div className="live-hero-inner">
          <p className="live-hero-kicker">
            Isolated live demonstration · Separate from production citizen store
          </p>
          <h1 id="live-hero-title">Trace a public article across the web</h1>
          <p className="live-hero-lead">
            Collect a canonical public HTTPS article in a network-fenced container, follow relevant publisher links, and run offline BM25 and gap analysis without touching the citizen store.
          </p>

          <form className="live-form-card" onSubmit={handleLiveSubmit}>
            <div className="field-group">
              <label className="field-label" htmlFor="live-seed-url">
                Public article URL (canonical HTTPS, no query string)
              </label>
              <div className="live-url-row">
                <input
                  id="live-seed-url"
                  type="url"
                  className="field-input"
                  value={urlInput}
                  disabled={busyMode !== null}
                  onChange={(event) => setUrlInput(event.target.value)}
                  placeholder="https://public.wmo.int/media/news/..."
                  required
                />
                <button
                  type="submit"
                  className="button-primary"
                  disabled={busyMode !== null || !liveRunnerAvailable}
                >
                  {busyMode === "live" ? "Collecting live..." : "Run live collection"}
                </button>
              </div>
              {!liveRunnerAvailable ? (
                <p className="field-hint">
                  Live Docker acquisition is not enabled on this host. Use an explicitly labelled offline replay below.
                </p>
              ) : (
                <p className="field-hint">
                  Budget: up to 5 document fetches across up to 5 origins, depth 2, 22 s wall limit, zero retries.
                </p>
              )}
            </div>

            <div className="field-group">
              <span className="field-label">Real-world examples</span>
              <div className="live-seed-pills" role="group" aria-label="Example article URLs">
                {LIVE_SEED_PRESETS.map((preset) => (
                  <button
                    key={preset.id}
                    type="button"
                    className="live-seed-pill"
                    disabled={busyMode !== null}
                    onClick={() => {
                      setUrlInput(preset.url);
                      setError("");
                    }}
                  >
                    {preset.label}
                  </button>
                ))}
              </div>
            </div>

            {replays.length > 0 ? (
              <div className="field-group">
                <span className="field-label">Explicit offline replay (saved format-1 snapshots)</span>
                <div className="workspace-toolbar">
                  {replays.map((replay) => (
                    <button
                      key={replay.id}
                      type="button"
                      className="button-secondary"
                      disabled={busyMode !== null}
                      onClick={() => void handleLoadReplay(replay)}
                    >
                      {busyMode === "replay" ? "Loading replay..." : `Load ${replay.label}`}
                    </button>
                  ))}
                </div>
              </div>
            ) : null}

            {error ? (
              <p role="alert" className="form-alert">
                {error}
              </p>
            ) : null}
          </form>
        </div>
      </section>

      <div className="frame mt-8 grid grid-cols-[minmax(0,1fr)] gap-8">
        {busyMode === "live" ? (
          <section className="hosted-panel" aria-label="Collection progress" role="status">
            <div className="citizen-card-head">
              <h2>Running fenced public-web collection</h2>
              <div className="spinner" aria-hidden="true" />
            </div>
            <ol className="live-progress-list list-none pl-0">
              {PROGRESS_STEPS.map((label, idx) => {
                const state =
                  idx < progressStep ? "done" : idx === progressStep ? "active" : "pending";
                return (
                  <li key={label} className="live-progress-step" data-state={state}>
                    <span>{idx + 1}.</span>
                    <span>{label}</span>
                  </li>
                );
              })}
            </ol>
          </section>
        ) : null}

        {loaded ? (
          <>
            <section
              className={
                loaded.mode === "offline_replay"
                  ? "hosted-panel border-amber-300/80 bg-amber-50/50"
                  : "hosted-panel border-emerald-600/30 bg-emerald-50/40"
              }
              aria-label="Run provenance"
              data-live-mode={loaded.mode}
            >
              <div className="citizen-card-head">
                <div className="citizen-hero-badges">
                  <StatusBadge
                    label={
                      loaded.mode === "live_acquisition"
                        ? "Live public-web acquisition"
                        : "Offline replay (saved snapshot)"
                    }
                    tone={loaded.mode === "live_acquisition" ? "ok" : "warn"}
                  />
                  <StatusBadge label={`Run ${loaded.bundle.runStatus}`} tone="neutral" />
                  <StatusBadge label={`Format ${loaded.bundle.format}`} tone="neutral" />
                </div>
                {loaded.bundle.finishedAt ? (
                  <span className="field-hint">
                    Captured <time dateTime={loaded.bundle.finishedAt}>{formatUtc(loaded.bundle.finishedAt)}</time>
                  </span>
                ) : null}
              </div>
              <p className="hosted-subnote">
                Seed URL: <code>{loaded.bundle.seedUrl}</code>
              </p>
              <p className="field-hint">
                {loaded.mode === "offline_replay"
                  ? "This view is rendering a previously saved format-1 analysis bundle offline. No live network requests were made."
                  : "Collected live in a network-fenced container and analyzed offline with network access disabled."}
              </p>
            </section>

            <section aria-label="Collection summary" className="live-metrics-grid">
              <div className="live-metric-card">
                <span className="live-metric-label">Stored articles</span>
                <span className="live-metric-value">
                  {Object.keys(loaded.bundle.artifactsById).length}
                </span>
              </div>
              <div className="live-metric-card">
                <span className="live-metric-label">Discovered publishers</span>
                <span className="live-metric-value">{loaded.bundle.publishers.length}</span>
              </div>
              <div className="live-metric-card">
                <span className="live-metric-label">Acquisition attempts</span>
                <span className="live-metric-value">{loaded.bundle.acquisitions.length}</span>
              </div>
              <div className="live-metric-card">
                <span className="live-metric-label">Offline analysis</span>
                <span className="live-metric-value">
                  {loaded.bundle.analysisSeconds !== null
                    ? `${Math.round(loaded.bundle.analysisSeconds * 1000)} ms`
                    : "—"}
                </span>
              </div>
            </section>

            <section className="hosted-panel" aria-label="Discovered publishers and acquisition outcomes">
              <div className="citizen-card-head">
                <h2>Discovered publishers &amp; acquisition outcomes</h2>
                <span className="field-hint">
                  Stop reason: {loaded.bundle.stopReason.replaceAll("_", " ")}
                </span>
              </div>
              <div className="admin-table-wrap">
                <table className="admin-table">
                  <thead>
                    <tr>
                      <th scope="col">Publisher</th>
                      <th scope="col">Outcome</th>
                      <th scope="col">URL</th>
                      <th scope="col">Discovered from</th>
                    </tr>
                  </thead>
                  <tbody>
                    {loaded.bundle.acquisitions.map((item, idx) => (
                      <tr key={`${item.requestedUrl}-${idx}`}>
                        <td>
                          <code>{item.publisher}</code>
                        </td>
                        <td>
                          <StatusBadge
                            label={formatOutcome(item.fetchStatus)}
                            tone={outcomeTone(item.fetchStatus)}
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
                        <td className="text-fg-2">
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

            {loaded.bundle.reviewSpans.length > 0 || loaded.bundle.sourceOverlap.length > 0 ? (
              <section className="claim-evidence-grid" aria-label="Anchored passages and source overlap">
                {loaded.bundle.reviewSpans.length > 0 ? (
                  <div className="hosted-panel" data-section="review-spans">
                    <h3>Verified review passages</h3>
                    <p className="field-hint">
                      Exact quotes anchored by Unicode code-point offsets in the captured snapshots.
                    </p>
                    <ul className="claim-source-list">
                      {loaded.bundle.reviewSpans.map((item, idx) => (
                        <li key={`${item.span.artifact_version_id}-${idx}`} className="claim-quote-block">
                          <blockquote className="claim-quote text-[16px]">
                            “{item.span.quote}”
                          </blockquote>
                          <div className="claim-quote-attribution">
                            <code>{item.sourceUrl}</code>
                            <button
                              type="button"
                              className="button-secondary"
                              onClick={() =>
                                openArtifact({
                                  versionId: item.span.artifact_version_id,
                                  span: { start: item.span.start, end: item.span.end },
                                  requested: true,
                                })
                              }
                            >
                              Inspect passage ({item.span.start}–{item.span.end})
                            </button>
                          </div>
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}

                {loaded.bundle.sourceOverlap.length > 0 ? (
                  <div className="hosted-panel" data-section="source-overlap">
                    <h3>Observed source overlap</h3>
                    <p className="field-hint">
                      Shared outbound links and repeated passages observed across captured pages. Multiple publisher names do not by themselves establish independent reporting.
                    </p>
                    <ul className="claim-source-list">
                      {loaded.bundle.sourceOverlap.map((item, idx) => (
                        <li key={`${item.kind}-${idx}`} className="claim-source-item">
                          <div className="claim-source-row">
                            <StatusBadge
                              label={item.kind.replaceAll("_", " ")}
                              tone="observed"
                            />
                            <span className="field-hint">
                              {item.versionIds.length} captured pages
                            </span>
                          </div>
                          {item.url ? (
                            <code className="text-[13px]">{item.url}</code>
                          ) : null}
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </section>
            ) : null}

            {activeArtifact ? (
              <section
                ref={readerRef}
                className="live-reader-drawer"
                aria-label="Stored source evidence reader"
                data-section="live-evidence-reader"
              >
                <div className="citizen-card-head">
                  <h2>Stored source evidence</h2>
                  <button
                    type="button"
                    className="button-secondary"
                    onClick={() => setSelectedEvidence(null)}
                  >
                    Close reader
                  </button>
                </div>
                <EvidenceReaderContent
                  artifact={activeArtifact}
                  baseReaderHref={`#live-evidence/artifacts/${encodeURIComponent(activeArtifact.version_id)}`}
                  span={selectedEvidence?.span ?? null}
                  requested={selectedEvidence?.requested ?? false}
                />
              </section>
            ) : null}

            {loaded.bundle.evidenceRequests ? (
              <section className="hosted-panel" aria-label="Evidence requests">
                <EvidenceNeeded
                  sequence={1}
                  hasPreviousVersion={false}
                  state={loaded.bundle.evidenceRequests}
                  sourceHref={(source) =>
                    source.span
                      ? `#live-evidence/artifacts/${encodeURIComponent(source.versionId)}?span=${source.span.start}-${source.span.end}`
                      : `#live-evidence/artifacts/${encodeURIComponent(source.versionId)}`
                  }
                  onSelectSource={(source) =>
                    openArtifact({
                      versionId: source.versionId,
                      span: source.span ?? null,
                      requested: Boolean(source.span),
                    })
                  }
                />
              </section>
            ) : null}

            {loaded.bundle.investigation ? (
              <section
                className="hosted-panel"
                aria-label="Assembled format-1 dossier"
                onClick={handleDossierClick}
              >
                <InvestigationDossier
                  readerBaseHref="#live-evidence"
                  version={loaded.bundle.investigation.version}
                  dropped={loaded.bundle.investigation.dropped}
                  machineVersion={null}
                  artifactTexts={loaded.bundle.artifactTexts}
                  historyAvailable={false}
                />
              </section>
            ) : (
              <section className="hosted-panel" role="status">
                <h2>No machine dossier produced</h2>
                <p className="hosted-subnote">
                  The seed acquisition did not yield readable article text (status: {loaded.bundle.runStatus}, stop reason: {loaded.bundle.stopReason}). Inspect the acquisition outcomes above for the publisher refusal.
                </p>
              </section>
            )}
          </>
        ) : (
          <section className="hosted-panel" aria-label="Getting started">
            <h2>Start with the WMO 2024 temperature investigation</h2>
            <p className="hosted-subnote">
              Run a live public-web collection above or load the explicitly labelled WMO 2024 offline replay to inspect discovered publishers (WMO, Copernicus, UK Met Office), robots and HTTP refusals, exact code-point passage highlights, and evidence requests.
            </p>
          </section>
        )}
      </div>
    </main>
  );
}
