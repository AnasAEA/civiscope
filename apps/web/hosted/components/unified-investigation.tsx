"use client";

import type { User } from "firebase/auth";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { ComparisonProfileNotice } from "@/components/claim-comparison-panel";
import { EvidenceNeeded } from "@/components/evidence-needed";
import { EvidenceReaderContent } from "@/components/evidence-reader-content";
import { InvestigationDossier } from "@/components/investigation-dossier";
import { StatusBadge } from "@/components/ui/status-badge";
import {
  parseClaimComparisonSidecar,
  parseComparisonProfile,
} from "@/lib/claim-comparison";
import { parseEvidenceRequests, type EvidenceSourceView } from "@/lib/evidence-requests";
import {
  classifyLiveBundleProvenance,
  EVIDENCE_PROVENANCE_BADGE,
  type SpanRange,
} from "@/lib/investigation";
import {
  parseLiveAnalysisBundle,
  validateLiveSeedUrl,
  type ParsedLiveBundle,
} from "@/lib/live-bundle";
import {
  formatEpochSeconds,
  visibilityMeta,
  type LiveVisibility,
} from "@/lib/live-participation";
import { parseArtifact, parseInvestigation } from "@/lib/receipt-parse";
import {
  citizenIdToken,
  mapFirebaseAuthError,
  signInCitizenWithGoogle,
  subscribeCitizenSession,
} from "../lib/citizen-auth";
import type { CitizenClientConfig } from "../lib/citizen-config";
import {
  fetchLiveJob,
  fetchLiveJobResult,
  LiveApiError,
  startLiveInvestigation,
  submitLiveContribution,
  updateLiveVisibility,
  type LiveJobSummary,
} from "../lib/live-api-client";
import { GoogleMark } from "./google-mark";

const PARSERS = {
  parseArtifact,
  parseInvestigation,
  parseEvidenceRequests,
  parseClaimComparisonSidecar,
  parseComparisonProfile,
};

const VISIBILITY_OPTIONS: Array<{
  value: LiveVisibility;
  label: string;
  description: string;
}> = [
  {
    value: "private",
    label: "Private",
    description: "Only visible to you in your Citizen Portal. Never listed in the public directory.",
  },
  {
    value: "public_read",
    label: "Public — read only",
    description: "Anyone can read the saved pages, citations, and versions. Only you can add sources.",
  },
  {
    value: "public_open",
    label: "Public — open to contributions",
    description: "Listed publicly and accepts primary-source contributions from signed-in citizens.",
  },
];

function stageLabel(phase: LiveJobSummary["phase"], mode: LiveJobSummary["mode"]): string {
  if (phase === "queued") return mode === "contribute" ? "Source submitted" : "Investigation queued";
  if (phase === "collecting") {
    return mode === "contribute" ? "Retrieving the submitted source" : "Collecting linked public pages";
  }
  if (phase === "analyzing") return "Examining claims, citations, and saved evidence";
  return "Investigation ready";
}

function isActiveJob(job: LiveJobSummary | null): boolean {
  return job?.state === "running" || job?.state === "cancelling";
}

export function UnifiedInvestigation({
  mode,
  jobId,
  initialVersion = null,
  initialContributeId = null,
  citizenConfig,
}: {
  mode: "start" | "detail";
  jobId?: string;
  initialVersion?: number | null;
  initialContributeId?: string | null;
  citizenConfig: CitizenClientConfig | null;
}) {
  const router = useRouter();
  const [authReady, setAuthReady] = useState(!citizenConfig);
  const [user, setUser] = useState<User | null>(null);
  const [authBusy, setAuthBusy] = useState(false);
  const [authError, setAuthError] = useState("");

  // Start form state
  const [seedUrl, setSeedUrl] = useState("");
  const [title, setTitle] = useState("");
  const [question, setQuestion] = useState("");
  const [visibility, setVisibility] = useState<LiveVisibility>("private");
  const [startBusy, setStartBusy] = useState(false);
  const [startError, setStartError] = useState("");

  // Detail state
  const [job, setJob] = useState<LiveJobSummary | null>(null);
  const [bundle, setBundle] = useState<ParsedLiveBundle | null>(null);
  const [activeVersion, setActiveVersion] = useState<number | null>(initialVersion);
  const [loading, setLoading] = useState(mode === "detail");
  const [loadError, setLoadError] = useState<string | null>(null);
  const [notFoundError, setNotFoundError] = useState(false);

  // Visibility update state
  const [visBusy, setVisBusy] = useState(false);
  const [visNotice, setVisNotice] = useState("");
  const [visError, setVisError] = useState("");

  // Contextual contribution state
  const [selectedRequestId, setSelectedRequestId] = useState<string | null>(initialContributeId);
  const [contribUrl, setContribUrl] = useState("");
  const [contribBusy, setContribBusy] = useState(false);
  const [contribError, setContribError] = useState("");
  const [contribNotice, setContribNotice] = useState("");

  // Inline evidence reader state
  const [readerSelection, setReaderSelection] = useState<{
    versionId: string;
    span: SpanRange | null;
  } | null>(null);

  useEffect(() => {
    if (!citizenConfig) return;
    return subscribeCitizenSession(
      citizenConfig,
      (nextUser) => {
        setUser(nextUser);
        setAuthReady(true);
      },
      (notice) => setAuthError(notice)
    );
  }, [citizenConfig]);

  const getToken = useCallback(async (): Promise<string | null> => {
    if (!citizenConfig || !user) return null;
    try {
      return await citizenIdToken(citizenConfig, user);
    } catch {
      return null;
    }
  }, [citizenConfig, user]);

  async function handleInlineGoogleSignIn() {
    if (!citizenConfig) return;
    setAuthBusy(true);
    setAuthError("");
    try {
      await signInCitizenWithGoogle(citizenConfig, true);
    } catch (err) {
      setAuthError(mapFirebaseAuthError(err));
    } finally {
      setAuthBusy(false);
    }
  }

  useEffect(() => {
    if (mode !== "detail" || !authReady || !jobId) return;
    let cancelled = false;
    void getToken()
      .then(async (token) => {
        const summary = await fetchLiveJob(jobId, token);
        if (cancelled) return;
        setJob(summary);
        setLoadError(null);
        setNotFoundError(false);
        const resolvedVersion = initialVersion ?? summary.latest_version ?? null;
        setActiveVersion(resolvedVersion);
        if (summary.has_result || (summary.latest_version ?? 0) > 0) {
          const raw = await fetchLiveJobResult(jobId, initialVersion, token);
          if (!cancelled) setBundle(parseLiveAnalysisBundle(raw, PARSERS));
        } else {
          setBundle(null);
        }
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof LiveApiError && err.status === 404) {
          setNotFoundError(true);
        } else {
          setLoadError(err instanceof Error ? err.message : "Could not load this investigation.");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [authReady, getToken, initialVersion, jobId, mode, user]);

  // Poll while running or cancelling
  useEffect(() => {
    if (mode !== "detail" || !jobId || !isActiveJob(job)) return;
    const timer = window.setInterval(async () => {
      try {
        const token = await getToken();
        const next = await fetchLiveJob(jobId, token);
        setJob(next);
        if (!isActiveJob(next) && (next.has_result || (next.latest_version ?? 0) > 0)) {
          const nextVer = next.latest_version ?? null;
          setActiveVersion(nextVer);
          const raw = await fetchLiveJobResult(jobId, null, token);
          setBundle(parseLiveAnalysisBundle(raw, PARSERS));
          if (next.mode === "contribute" && next.state === "complete") {
            setContribNotice(`Contribution incorporated in Version ${nextVer ?? 2}.`);
            setSelectedRequestId(null);
            setContribUrl("");
          }
        }
      } catch {
        // Keep polling gracefully on transient errors
      }
    }, 1500);
    return () => window.clearInterval(timer);
  }, [getToken, job, jobId, mode]);

  async function handleStartSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setStartError("");
    const check = validateLiveSeedUrl(seedUrl);
    if (!check.ok) {
      setStartError(check.error);
      return;
    }
    const token = await getToken();
    if (!token) {
      setStartError("Sign in with Google before starting an investigation.");
      return;
    }
    setStartBusy(true);
    try {
      const created = await startLiveInvestigation(
        {
          url: check.url,
          visibility,
          title: title.trim() || undefined,
          question: question.trim() || undefined,
        },
        token
      );
      router.push(`/investigations/${created.id}`);
    } catch (err) {
      setStartError(err instanceof Error ? err.message : "Could not start the investigation.");
    } finally {
      setStartBusy(false);
    }
  }

  async function handleVisibilityChange(nextVisibility: LiveVisibility) {
    if (!jobId) return;
    setVisError("");
    setVisNotice("");
    const token = await getToken();
    if (!token) {
      setVisError("Sign in with Google to update visibility.");
      return;
    }
    setVisBusy(true);
    try {
      const updated = await updateLiveVisibility(jobId, nextVisibility, token);
      setJob(updated);
      const meta = visibilityMeta(nextVisibility);
      setVisNotice(`Visibility updated to ${meta.label}.`);
    } catch (err) {
      setVisError(err instanceof Error ? err.message : "Could not update visibility.");
    } finally {
      setVisBusy(false);
    }
  }

  async function handleContributionSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!jobId || !selectedRequestId || !job) return;
    setContribError("");
    setContribNotice("");
    const versionRecordId = bundle?.versionRecordId;
    if (!versionRecordId) {
      setContribError("Reload the investigation before submitting a source.");
      return;
    }
    const check = validateLiveSeedUrl(contribUrl);
    if (!check.ok) {
      setContribError(check.error);
      return;
    }
    const token = await getToken();
    if (!token) {
      setContribError("Sign in with Google to contribute a primary source.");
      return;
    }
    setContribBusy(true);
    try {
      const updated = await submitLiveContribution(
        jobId,
        {
          evidence_request_id: selectedRequestId,
          url: check.url,
          version_record_id: versionRecordId,
        },
        token
      );
      setJob(updated);
      if (!isActiveJob(updated)) {
        const nextVer = updated.latest_version ?? null;
        setActiveVersion(nextVer);
        const raw = await fetchLiveJobResult(jobId, null, token);
        setBundle(parseLiveAnalysisBundle(raw, PARSERS));
        setContribNotice(`Contribution incorporated in Version ${nextVer ?? 2}.`);
        setSelectedRequestId(null);
        setContribUrl("");
      }
    } catch (err) {
      setContribError(err instanceof Error ? err.message : "Could not submit contribution.");
    } finally {
      setContribBusy(false);
    }
  }

  async function handleVersionSwitch(versionNumber: number) {
    if (!jobId) return;
    setActiveVersion(versionNumber);
    setReaderSelection(null);
    const token = await getToken();
    try {
      const raw = await fetchLiveJobResult(jobId, versionNumber, token);
      setBundle(parseLiveAnalysisBundle(raw, PARSERS));
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : "Could not load that version.");
    }
  }

  function handleSelectSource(source: EvidenceSourceView) {
    setReaderSelection({
      versionId: source.versionId,
      span: source.span ? { start: source.span.start, end: source.span.end } : null,
    });
  }

  function handleContributeClick(requestId: string) {
    setSelectedRequestId(requestId);
    setContribError("");
    setContribNotice("");
    if (typeof window !== "undefined") {
      const url = new URL(window.location.href);
      url.searchParams.set("contribute", requestId);
      window.history.replaceState({}, "", url.toString());
    }
  }

  if (mode === "start") {
    return (
      <div className="mx-auto max-w-3xl space-y-8">
        <div>
          <p className="hosted-kicker">Open citizen investigation</p>
          <h1 className="text-h1 mt-2">Start a public-web investigation</h1>
          <p className="mt-4 text-lead text-fg-2">
            Submit a public HTTPS news or report URL. Civiscope saves dated copies of the article and linked pages,
            maps observed links and shared passages, and surfaces open evidence requests.
          </p>
        </div>

        {!authReady ? (
          <div className="hosted-panel">Checking your session…</div>
        ) : !user ? (
          <section className="hosted-panel citizen-card space-y-4" data-section="unified-start-auth">
            <h2 className="text-[20px] font-semibold text-fg">Sign in to start an investigation</h2>
            <p className="text-[15px] leading-relaxed text-fg-2">
              Use your Google account once across Civiscope. New investigations default to Private and only appear in
              the public directory if you explicitly publish them.
            </p>
            {authError ? (
              <p role="alert" className="form-alert">
                {authError}
              </p>
            ) : null}
            <div className="workspace-toolbar">
              {citizenConfig ? (
                <button
                  type="button"
                  className="button-primary inline-flex items-center gap-2"
                  disabled={authBusy}
                  onClick={() => void handleInlineGoogleSignIn()}
                >
                  <GoogleMark />
                  {authBusy ? "Signing in…" : "Sign in with Google"}
                </button>
              ) : null}
              <Link href="/login" className="button-secondary">
                Sign-in options
              </Link>
              <Link href="/cases" className="button-secondary">
                Explore public investigations
              </Link>
            </div>
          </section>
        ) : (
          <form onSubmit={(e) => void handleStartSubmit(e)} className="hosted-panel citizen-card space-y-6">
            <div className="space-y-2">
              <label htmlFor="unified-seed-url" className="block text-[14px] font-semibold text-fg">
                Public article URL (HTTPS)
              </label>
              <input
                id="unified-seed-url"
                type="url"
                required
                placeholder="https://example.org/news/article-path"
                value={seedUrl}
                onChange={(e) => setSeedUrl(e.target.value)}
                className="w-full rounded-md border border-input bg-background px-3 py-2.5 text-[15px] text-fg"
              />
              <p className="text-[13px] text-fg-3">
                Use a canonical public HTTPS article URL without tracking query parameters.
              </p>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <label htmlFor="unified-title" className="block text-[14px] font-semibold text-fg">
                  Investigation title (optional)
                </label>
                <input
                  id="unified-title"
                  type="text"
                  maxLength={160}
                  placeholder="Short descriptive title"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  className="w-full rounded-md border border-input bg-background px-3 py-2 text-[14px] text-fg"
                />
              </div>
              <div className="space-y-1.5">
                <label htmlFor="unified-question" className="block text-[14px] font-semibold text-fg">
                  Verification question (optional)
                </label>
                <input
                  id="unified-question"
                  type="text"
                  maxLength={280}
                  placeholder="What claim or source needs primary evidence?"
                  value={question}
                  onChange={(e) => setQuestion(e.target.value)}
                  className="w-full rounded-md border border-input bg-background px-3 py-2 text-[14px] text-fg"
                />
              </div>
            </div>

            <fieldset className="space-y-3">
              <legend className="text-[14px] font-semibold text-fg">Visibility</legend>
              <div className="grid gap-3">
                {VISIBILITY_OPTIONS.map((opt) => (
                  <label
                    key={opt.value}
                    className={`flex cursor-pointer items-start gap-3 rounded-lg border p-3.5 transition-colors ${
                      visibility === opt.value
                        ? "border-accent-strong bg-band/40"
                        : "border-line bg-surface hover:border-line-2"
                    }`}
                  >
                    <input
                      type="radio"
                      name="visibility"
                      value={opt.value}
                      checked={visibility === opt.value}
                      onChange={() => setVisibility(opt.value)}
                      className="mt-1"
                    />
                    <span className="min-w-0">
                      <span className="block text-[14.5px] font-semibold text-fg">{opt.label}</span>
                      <span className="mt-0.5 block text-[13.5px] text-fg-2">{opt.description}</span>
                    </span>
                  </label>
                ))}
              </div>
            </fieldset>

            {startError ? (
              <p role="alert" className="form-alert">
                {startError}
              </p>
            ) : null}

            <div className="workspace-toolbar">
              <button type="submit" className="button-primary" disabled={startBusy}>
                {startBusy ? "Starting investigation…" : "Start investigation"}
              </button>
              <Link href="/dashboard" className="button-secondary">
                Back to Citizen Portal
              </Link>
            </div>
          </form>
        )}
      </div>
    );
  }

  // Detail mode
  if (notFoundError) {
    return (
      <section className="hosted-panel citizen-card mx-auto max-w-2xl space-y-4" data-section="private-denied">
        <p className="hosted-kicker">Investigation unavailable</p>
        <h1 className="text-h2">This investigation is private or does not exist</h1>
        <p className="text-[15px] leading-relaxed text-fg-2">
          Private investigations are only visible to their owner. If this is your investigation, sign in with the Google
          account that created it.
        </p>
        <div className="workspace-toolbar">
          {!user && citizenConfig ? (
            <button
              type="button"
              className="button-primary inline-flex items-center gap-2"
              disabled={authBusy}
              onClick={() => void handleInlineGoogleSignIn()}
            >
              <GoogleMark />
              Sign in with Google
            </button>
          ) : null}
          <Link href="/cases" className="button-secondary">
            Explore public investigations
          </Link>
          <Link href="/dashboard" className="button-secondary">
            Citizen Portal
          </Link>
        </div>
      </section>
    );
  }

  if (loading && !job) {
    return <div className="hosted-panel">Loading investigation…</div>;
  }

  if (loadError && !job) {
    return (
      <section className="hosted-panel citizen-card space-y-4">
        <p role="alert" className="form-alert">
          {loadError}
        </p>
        <Link href="/cases" className="button-secondary">
          Back to investigations
        </Link>
      </section>
    );
  }

  const vis = job?.visibility ? visibilityMeta(job.visibility) : null;
  const provenance = bundle ? classifyLiveBundleProvenance(bundle) : null;
  const provenanceBadge = provenance ? EVIDENCE_PROVENANCE_BADGE[provenance] : null;
  const readerArtifact =
    readerSelection && bundle ? bundle.artifactsById[readerSelection.versionId] ?? null : null;
  const versions = job?.versions ?? [];

  return (
    <div className="space-y-8">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-2 text-[14px] text-fg-3">
        <Link href="/cases" className="link">
          Investigations
        </Link>
        <span aria-hidden>/</span>
        <span className="truncate text-fg">{job?.directory?.title ?? jobId}</span>
      </nav>

      <header className="space-y-4 border-b border-line pb-6">
        <div className="flex flex-wrap items-center gap-2">
          {vis ? <StatusBadge label={vis.label} tone={vis.tone} /> : null}
          {provenanceBadge ? (
            <StatusBadge
              label={provenanceBadge.label}
              tone={provenance === "live" ? "ok" : provenance === "synthetic" ? "warn" : "info"}
            />
          ) : null}
          {activeVersion ? <StatusBadge label={`Version ${activeVersion}`} tone="info" /> : null}
        </div>
        <h1 className="text-h1">{job?.directory?.title ?? "Live public-web investigation"}</h1>
        {job?.directory?.question ? (
          <p className="max-w-[65ch] text-lead text-fg-2">{job.directory.question}</p>
        ) : null}

        {versions.length > 0 ? (
          <div className="flex flex-wrap items-center gap-2 pt-2" aria-label="Investigation versions">
            {versions.map((v) => (
              <button
                key={v.version}
                type="button"
                onClick={() => void handleVersionSwitch(v.version)}
                aria-pressed={activeVersion === v.version}
                className={`rounded-md border px-3 py-1.5 text-[13.5px] font-medium transition-colors ${
                  activeVersion === v.version
                    ? "border-accent-strong bg-band text-accent-deep"
                    : "border-line bg-surface text-fg-2 hover:border-line-2 hover:text-fg"
                }`}
              >
                V{v.version}
                {v.contributed_by ? ` · ${v.contributed_by}` : ""}
                {v.created_at ? ` · ${formatEpochSeconds(v.created_at)}` : ""}
              </button>
            ))}
          </div>
        ) : null}
      </header>

      {job && isActiveJob(job) ? (
        <section className="hosted-panel citizen-card space-y-2" role="status">
          <p className="hosted-kicker">In progress</p>
          <h2 className="text-[18px] font-semibold text-fg">{stageLabel(job.phase, job.mode)}</h2>
          <p className="text-[14px] text-fg-2">
            Progress: {Math.round(job.progress)}% · Elapsed: {Math.round(job.elapsed_seconds)}s
          </p>
        </section>
      ) : null}

      {job?.can_manage_visibility && !isActiveJob(job) && (job.latest_version ?? 0) > 0 ? (
        <section className="hosted-panel citizen-card space-y-4" data-section="owner-visibility">
          <div className="citizen-card-head">
            <div>
              <p className="hosted-kicker">Owner visibility controls</p>
              <h2 className="text-[18px] font-semibold text-fg">Choose who can read or contribute</h2>
            </div>
            {vis ? <StatusBadge label={vis.label} tone={vis.tone} /> : null}
          </div>
          <div className="grid gap-3 md:grid-cols-3">
            {VISIBILITY_OPTIONS.map((opt) => {
              const current = job.visibility === opt.value;
              return (
                <button
                  key={opt.value}
                  type="button"
                  disabled={visBusy || current}
                  onClick={() => void handleVisibilityChange(opt.value)}
                  className={`rounded-lg border p-3.5 text-left transition-colors ${
                    current
                      ? "border-accent-strong bg-band/50"
                      : "border-line bg-surface hover:border-accent-strong"
                  }`}
                >
                  <span className="block text-[14.5px] font-semibold text-fg">{opt.label}</span>
                  <span className="mt-1 block text-[13px] text-fg-2">{opt.description}</span>
                </button>
              );
            })}
          </div>
          {visNotice ? (
            <p role="status" className="text-[14px] font-medium text-accent-deep">
              {visNotice}
            </p>
          ) : null}
          {visError ? (
            <p role="alert" className="form-alert">
              {visError}
            </p>
          ) : null}
        </section>
      ) : null}

      {contribNotice ? (
        <p role="status" className="hosted-panel font-medium text-accent-deep">
          {contribNotice}
        </p>
      ) : null}

      {bundle ? (
        <>
          <section id="evidence-requests" className="space-y-4">
            {bundle.evidenceRequests ? (
              <EvidenceNeeded
                sequence={activeVersion ?? job?.latest_version ?? 1}
                hasPreviousVersion={(activeVersion ?? 1) > 1}
                state={bundle.evidenceRequests}
                claimComparisons={bundle.claimComparisons}
                comparisonProfile={bundle.comparisonProfile}
                sourceHref={(src) => `#reader-${src.versionId}`}
                onSelectSource={handleSelectSource}
                onContribute={
                  job?.visibility === "public_open" || job?.can_contribute
                    ? handleContributeClick
                    : undefined
                }
              />
            ) : null}

            {selectedRequestId ? (
              <section
                className="hosted-panel citizen-card space-y-4 border-accent-strong"
                data-section="contextual-contribution"
              >
                <div className="citizen-card-head">
                  <div>
                    <p className="hosted-kicker">Contribute primary evidence</p>
                    <h3 className="text-[18px] font-semibold text-fg">
                      Submit a source for request <code>{selectedRequestId}</code>
                    </h3>
                  </div>
                  <button
                    type="button"
                    className="button-secondary"
                    onClick={() => setSelectedRequestId(null)}
                  >
                    Close
                  </button>
                </div>

                {!user ? (
                  <div className="space-y-3" data-section="contribute-auth-prompt">
                    <p className="text-[14.5px] text-fg-2">
                      Sign in once with Google to submit a primary source for this evidence request. Your selected
                      request stays open after sign-in.
                    </p>
                    {authError ? (
                      <p role="alert" className="form-alert">
                        {authError}
                      </p>
                    ) : null}
                    <div className="workspace-toolbar">
                      {citizenConfig ? (
                        <button
                          type="button"
                          className="button-primary inline-flex items-center gap-2"
                          disabled={authBusy}
                          onClick={() => void handleInlineGoogleSignIn()}
                        >
                          <GoogleMark />
                          {authBusy ? "Signing in…" : "Sign in with Google to contribute"}
                        </button>
                      ) : null}
                    </div>
                  </div>
                ) : (
                  <form onSubmit={(e) => void handleContributionSubmit(e)} className="space-y-4">
                    <div className="space-y-1.5">
                      <label htmlFor="contrib-url" className="block text-[14px] font-semibold text-fg">
                        Primary source URL (HTTPS)
                      </label>
                      <input
                        id="contrib-url"
                        type="url"
                        required
                        placeholder="https://official-source.example/document"
                        value={contribUrl}
                        onChange={(e) => setContribUrl(e.target.value)}
                        className="w-full rounded-md border border-input bg-background px-3 py-2 text-[14.5px] text-fg"
                      />
                    </div>
                    {contribError ? (
                      <p role="alert" className="form-alert">
                        {contribError}
                      </p>
                    ) : null}
                    <div className="workspace-toolbar">
                      <button type="submit" className="button-primary" disabled={contribBusy}>
                        {contribBusy ? "Submitting source…" : "Submit source"}
                      </button>
                    </div>
                  </form>
                )}
              </section>
            ) : null}
          </section>

          {bundle.comparisonProfile ? (
            <ComparisonProfileNotice profile={bundle.comparisonProfile} />
          ) : null}

          {bundle.investigation ? (
            <InvestigationDossier
              readerBaseHref={`/investigations/${jobId}`}
              version={bundle.investigation.version}
              dropped={bundle.investigation.dropped}
              machineVersion={null}
              artifactTexts={bundle.artifactTexts}
              historyAvailable={versions.length > 1}
              provenance={provenance ?? undefined}
            />
          ) : null}

          {readerArtifact ? (
            <section
              id={`reader-${readerArtifact.version_id}`}
              className="hosted-panel citizen-card space-y-4"
              aria-label="Saved page passage reader"
            >
              <div className="citizen-card-head">
                <h2 className="text-[18px] font-semibold text-fg">Saved page copy</h2>
                <button
                  type="button"
                  className="button-secondary"
                  onClick={() => setReaderSelection(null)}
                >
                  Close reader
                </button>
              </div>
              <EvidenceReaderContent
                artifact={readerArtifact}
                baseReaderHref={`/investigations/${jobId}`}
                span={readerSelection?.span ?? null}
                requested={Boolean(readerSelection?.span)}
                provenance={provenance ?? undefined}
              />
            </section>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
