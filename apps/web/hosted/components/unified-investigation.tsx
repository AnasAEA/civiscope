"use client";

import type { User } from "firebase/auth";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";

import { EvidenceReaderContent } from "@/components/evidence-reader-content";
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
  visibilityMeta,
  type LiveVisibility,
} from "@/lib/live-participation";
import { parseArtifact, parseInvestigation } from "@/lib/receipt-parse";
import { buildVersionChanges } from "../lib/citizen-findings";
import type { CitizenLocale } from "../lib/citizen-api";
import {
  citizenIdToken,
  mapFirebaseAuthError,
  signInCitizenWithGoogle,
  subscribeCitizenSession,
} from "../lib/citizen-auth";
import type { CitizenClientConfig } from "../lib/citizen-config";
import {
  classifySubmissionError,
  clearSubmissionAttempt,
  clearSubmissionDraft,
  DEFAULT_SUBMISSION_DRAFT,
  findSubmittedJob,
  isAmbiguousStartFailure,
  loadSubmissionAttempt,
  loadSubmissionDraft,
  saveSubmissionAttempt,
  saveSubmissionDraft,
  unconfirmedSubmissionFeedback,
  type SubmissionAttempt,
  type SubmissionDraft,
  type SubmissionErrorFeedback,
} from "../lib/investigation-submission";
import {
  fetchLiveJob,
  fetchMyInvestigations,
  fetchLiveJobResult,
  isAbortError,
  LiveApiError,
  liveApiErrorMessage,
  startLiveInvestigation,
  submitLiveContribution,
  updateLiveVisibility,
  type LiveJobSummary,
} from "../lib/live-api-client";
import { GoogleMark } from "./google-mark";
import { DossierWorkspace, type InvestigationTabId } from "./investigation/dossier-workspace";
import { contributionAccessNote, type ContributionAccess } from "./investigation/open-questions";
import { ContributionFeedback, VersionChangesPanel } from "./investigation/version-changes";
import { VersionTimeline } from "./investigation/version-timeline";
import { InvestigationSubmission } from "./investigation-submission";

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
  initialTab = "findings",
  findingsLocale = "en",
  citizenConfig,
}: {
  mode: "start" | "detail";
  jobId?: string;
  initialVersion?: number | null;
  initialContributeId?: string | null;
  initialTab?: InvestigationTabId;
  findingsLocale?: CitizenLocale;
  citizenConfig: CitizenClientConfig | null;
}) {
  const [authReady, setAuthReady] = useState(!citizenConfig);
  const [user, setUser] = useState<User | null>(null);
  const [authBusy, setAuthBusy] = useState(false);
  const [authError, setAuthError] = useState("");

  // Start form state (delegated to InvestigationSubmission)
  const [submissionDraft, setSubmissionDraft] = useState<SubmissionDraft>(DEFAULT_SUBMISSION_DRAFT);
  const [submissionStorageReady, setSubmissionStorageReady] = useState(false);
  const [startBusy, setStartBusy] = useState(false);
  const [startError, setStartError] = useState<SubmissionErrorFeedback | null>(null);
  const [submittedJob, setSubmittedJob] = useState<LiveJobSummary | null>(null);
  const startLockRef = useRef(false);
  // The last creation POST from this tab, mirrored in sessionStorage (see investigation-submission).
  const attemptRef = useRef<SubmissionAttempt | null>(null);
  const [restoringAttempt, setRestoringAttempt] = useState(false);
  const [lastFinished, setLastFinished] = useState<{ id: string; ready: boolean } | null>(null);

  // Detail state
  const [job, setJob] = useState<LiveJobSummary | null>(null);
  const [bundle, setBundle] = useState<ParsedLiveBundle | null>(null);
  // activeVersion is the version the dossier shows. It only changes when that version's own
  // response arrives, so the timeline, header, citations and graph always describe one bundle.
  const [activeVersion, setActiveVersion] = useState<number | null>(initialVersion);
  const [loadingVersion, setLoadingVersion] = useState<number | null>(null);
  const activeVersionRef = useRef<number | null>(initialVersion);
  const bundleRequestRef = useRef<{ generation: number; controller: AbortController | null }>({
    generation: 0,
    controller: null,
  });
  // Every version bundle this page has loaded and validated, by version number. Only the change
  // summary reads an earlier version; citations and findings always come from `bundle`.
  const [loadedBundles, setLoadedBundles] = useState<Record<number, ParsedLiveBundle>>({});
  const [previousLoad, setPreviousLoad] = useState<{ version: number; state: "loading" | "error" } | null>(null);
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
  // The source this page submitted, so the version it produced can explain what changed.
  const [contribution, setContribution] = useState<{
    requestId: string;
    url: string;
    version: number | null;
    error: string | null;
  } | null>(null);

  // Inline evidence reader state
  const [readerSelection, setReaderSelection] = useState<{
    versionId: string;
    span: SpanRange | null;
  } | null>(null);
  const readerRef = useRef<HTMLElement | null>(null);

  // The reader renders below the whole dossier. Bring the highlighted passage into view when a
  // passage is opened, and move focus there for keyboard and screen reader users.
  useEffect(() => {
    if (!readerSelection) return;
    const node = readerRef.current;
    if (!node) return;
    const mark = node.querySelector("mark");
    if (mark) mark.scrollIntoView({ block: "center" });
    else node.scrollIntoView({ block: "start" });
    node.focus({ preventScroll: true });
  }, [readerSelection]);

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

  /**
   * Loads one version's bundle. A newer call aborts the older request and bumps the generation,
   * so an answer that arrives late (V2 -> V1 -> V2 with a slow V1) is dropped instead of
   * replacing the dossier. The record ID must also match the version that was asked for.
   */
  const loadBundle = useCallback(
    async (
      summary: LiveJobSummary,
      requestedVersion: number | null,
      token: string | null
    ): Promise<ParsedLiveBundle | null> => {
      if (!jobId) return null;
      bundleRequestRef.current.controller?.abort();
      const controller = new AbortController();
      const generation = bundleRequestRef.current.generation + 1;
      bundleRequestRef.current = { generation, controller };
      const isCurrent = () => bundleRequestRef.current.generation === generation;
      const resolvedVersion = requestedVersion ?? summary.latest_version ?? null;
      setLoadingVersion(resolvedVersion);
      try {
        const raw = await fetchLiveJobResult(jobId, requestedVersion, token, controller.signal);
        if (!isCurrent()) return null;
        const parsed = parseLiveAnalysisBundle(raw, PARSERS);
        const expectedRecord = summary.versions?.find((item) => item.version === resolvedVersion)?.version_record_id;
        if (parsed && expectedRecord && parsed.versionRecordId && parsed.versionRecordId !== expectedRecord) {
          setLoadError(`The server answered with a different version than Version ${resolvedVersion}. Reload the page.`);
          return null;
        }
        activeVersionRef.current = resolvedVersion;
        setActiveVersion(resolvedVersion);
        setBundle(parsed);
        if (parsed && resolvedVersion) {
          setLoadedBundles((current) => ({ ...current, [resolvedVersion]: parsed }));
        }
        setReaderSelection(null);
        setLoadError(null);
        if (typeof window !== "undefined" && resolvedVersion) {
          const url = new URL(window.location.href);
          if (url.searchParams.get("v") !== String(resolvedVersion)) {
            url.searchParams.set("v", String(resolvedVersion));
            window.history.replaceState(window.history.state, "", url.toString());
          }
        }
        return parsed;
      } catch (err) {
        if (!isCurrent() || isAbortError(err)) return null;
        setLoadError(err instanceof Error ? err.message : "Could not load that version.");
        return null;
      } finally {
        if (isCurrent()) {
          setLoadingVersion(null);
          bundleRequestRef.current.controller = null;
        }
      }
    },
    [jobId]
  );

  useEffect(() => {
    const requests = bundleRequestRef.current;
    return () => requests.controller?.abort();
  }, []);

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
        if (summary.has_result || (summary.latest_version ?? 0) > 0) {
          // A re-run after sign-in keeps the version the reader is already looking at.
          await loadBundle(summary, activeVersionRef.current ?? initialVersion, token);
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
  }, [authReady, getToken, initialVersion, jobId, loadBundle, mode, user]);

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
          const loaded = await loadBundle(next, nextVer, token);
          if (loaded && next.mode === "contribute" && next.state === "complete") {
            setContribNotice(`Contribution incorporated in Version ${nextVer ?? 2}.`);
            setContribution((current) => (current && current.version === null ? { ...current, version: nextVer } : current));
            setSelectedRequestId(null);
            setContribUrl("");
          } else if (next.mode === "contribute" && (next.state === "failed" || next.state === "cancelled")) {
            setContribution((current) =>
              current && current.version === null
                ? { ...current, error: next.state === "cancelled" ? "The contribution was cancelled." : liveApiErrorMessage(next.error) }
                : current
            );
          }
        }
      } catch {
        // Keep polling gracefully on transient errors
      }
    }, 1500);
    return () => window.clearInterval(timer);
  }, [getToken, job, jobId, loadBundle, mode]);

  // Restore saved submission draft in start mode after hydration
  useEffect(() => {
    if (mode !== "start") return;
    let cancelled = false;
    void Promise.resolve().then(() => {
      if (cancelled) return;
      const restored = loadSubmissionDraft();
      if (restored) {
        setSubmissionDraft(restored);
      }
      const attempt = loadSubmissionAttempt();
      if (attempt) {
        attemptRef.current = attempt;
        setRestoringAttempt(true);
      }
      setSubmissionStorageReady(true);
    });
    return () => {
      cancelled = true;
    };
  }, [mode]);

  // Poll submitted job in start mode while active so phases reflect real backend progress
  useEffect(() => {
    if (mode !== "start" || !submittedJob || !isActiveJob(submittedJob)) return;
    let cancelled = false;
    const pollJobId = submittedJob.id;
    const timer = window.setInterval(async () => {
      try {
        const token = await getToken();
        const next = await fetchLiveJob(pollJobId, token);
        if (cancelled) return;
        setSubmittedJob(next);
        if (!isActiveJob(next) && (next.state === "complete" || next.state === "partial")) {
          clearSubmissionDraft();
        }
      } catch {
        // Keep polling gracefully on transient errors
      }
    }, 1500);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [getToken, mode, submittedJob]);

  function rememberAttempt(attempt: SubmissionAttempt | null) {
    attemptRef.current = attempt;
    if (attempt) saveSubmissionAttempt(attempt);
    else clearSubmissionAttempt();
  }

  /**
   * Settles an attempt whose 202 this page never saw (or whose page was reloaded): find its job
   * in the owner's index, then show that job. Never sends a creation POST.
   */
  const settleAttempt = useCallback(
    async (attempt: SubmissionAttempt, knownToken?: string | null) => {
      const token = knownToken ?? (await getToken());
      if (!token) {
        setStartError(classifySubmissionError({ status: 401, code: "sign_in_required" }));
        return;
      }
      let jobId = attempt.state === "accepted" ? attempt.jobId : null;
      if (!jobId) {
        let mine;
        try {
          mine = await fetchMyInvestigations(token);
        } catch {
          setStartError(unconfirmedSubmissionFeedback("lookup_failed"));
          return;
        }
        const found = findSubmittedJob(attempt, mine);
        if (!found) {
          setStartError(unconfirmedSubmissionFeedback("not_listed"));
          return;
        }
        jobId = found.id;
        rememberAttempt({ ...attempt, state: "accepted", jobId });
      }
      setStartError(null);
      try {
        const current = await fetchLiveJob(jobId, token);
        if (isActiveJob(current)) {
          setSubmittedJob(current);
          return;
        }
        // Finished while the page was away: nothing left to protect, offer the result instead.
        rememberAttempt(null);
        const ready = current.state === "complete" || current.state === "partial";
        if (ready) {
          clearSubmissionDraft();
          setSubmissionDraft(DEFAULT_SUBMISSION_DRAFT);
        }
        setLastFinished({ id: jobId, ready });
      } catch (err) {
        if (err instanceof LiveApiError && err.status === 404) {
          rememberAttempt(null);
          return;
        }
        // The job exists; keep following it and let the poll catch up.
        setSubmittedJob({
          id: jobId,
          mode: "live",
          state: "running",
          phase: "queued",
          progress: 0,
          elapsed_seconds: 0,
          has_result: false,
          error: null,
          slot_held: true,
          visibility: attempt.request.visibility,
        });
      }
    },
    [getToken]
  );

  // Restore a stored attempt once the session is known (reload of the same tab).
  useEffect(() => {
    if (mode !== "start" || !authReady || !restoringAttempt) return;
    const attempt = attemptRef.current;
    if (!attempt) {
      setRestoringAttempt(false);
      return;
    }
    // Signed out: keep the record and ask for the same account (see InvestigationSubmission).
    if (!user) return;
    if (user.uid !== attempt.uid) {
      rememberAttempt(null);
      setRestoringAttempt(false);
      return;
    }
    let cancelled = false;
    void settleAttempt(attempt).finally(() => {
      if (!cancelled) setRestoringAttempt(false);
    });
    return () => {
      cancelled = true;
    };
  }, [authReady, mode, restoringAttempt, settleAttempt, user]);

  async function snapshotOwnedJobIds(token: string): Promise<string[] | null> {
    try {
      const mine = await fetchMyInvestigations(token, AbortSignal.timeout(4000));
      return mine.filter((item) => item.role === "owner").map((item) => item.id);
    } catch {
      return null;
    }
  }

  function handleDraftChange(next: SubmissionDraft) {
    setSubmissionDraft(next);
    saveSubmissionDraft(next);
    if (startError) setStartError(null);
  }

  async function handleStartSubmission(cleanUrl: string, options: { force?: boolean } = {}) {
    if (startLockRef.current) return;
    setStartError(null);
    setAuthError("");

    const check = validateLiveSeedUrl(cleanUrl);
    if (!check.ok) {
      setStartError(
        classifySubmissionError({
          status: 422,
          code: "invalid_public_url",
          message: check.error,
        })
      );
      return;
    }

    startLockRef.current = true;
    try {
      let activeUser = user;
      if (!activeUser) {
        if (!citizenConfig) {
          setStartError(classifySubmissionError({ status: 401, code: "sign_in_required" }));
          return;
        }
        setAuthBusy(true);
        try {
          activeUser = await signInCitizenWithGoogle(citizenConfig, true);
          setUser(activeUser);
        } catch (err) {
          setAuthError(mapFirebaseAuthError(err));
          return;
        } finally {
          setAuthBusy(false);
        }
      }

      if (!citizenConfig || !activeUser) {
        setStartError(classifySubmissionError({ status: 401, code: "sign_in_required" }));
        return;
      }

      setStartBusy(true);
      let token: string | null = null;
      try {
        token = await citizenIdToken(citizenConfig, activeUser);
      } catch {
        token = null;
      }
      if (!token) {
        setStartError(classifySubmissionError({ status: 401, code: "sign_in_required" }));
        return;
      }

      const earlier = attemptRef.current;
      if (earlier && earlier.uid !== activeUser.uid) {
        rememberAttempt(null);
      } else if (earlier && earlier.request.url === check.url && !options.force) {
        // Same page, same account, same URL as an attempt this tab already sent: settle that
        // attempt instead of posting it again. "Submit again" is the only way past this.
        await settleAttempt(earlier, token);
        return;
      }

      const request = {
        url: check.url,
        visibility: submissionDraft.visibility,
        title: submissionDraft.title.trim() || null,
        question: submissionDraft.question.trim() || null,
      };
      const attempt: SubmissionAttempt = {
        state: "pending",
        uid: activeUser.uid,
        request,
        startedAt: Date.now(),
        knownJobIds: await snapshotOwnedJobIds(token),
      };
      // Written BEFORE the POST: a reload from here on finds the attempt, whatever happens next.
      rememberAttempt(attempt);
      let created: LiveJobSummary;
      try {
        created = await startLiveInvestigation(
          {
            url: request.url,
            visibility: request.visibility,
            title: request.title ?? undefined,
            question: request.question ?? undefined,
          },
          token
        );
      } catch (err) {
        const status = err instanceof LiveApiError ? err.status : null;
        const code = err instanceof LiveApiError ? err.code : null;
        if (isAmbiguousStartFailure({ status, code })) {
          await settleAttempt(attempt, token);
          return;
        }
        rememberAttempt(null);
        throw err;
      }
      rememberAttempt({ ...attempt, state: "accepted", jobId: created.id });
      setLastFinished(null);
      setSubmittedJob(created);
      if (!isActiveJob(created) && (created.state === "complete" || created.state === "partial")) {
        clearSubmissionDraft();
      }
    } catch (err) {
      if (err instanceof LiveApiError) {
        setStartError(
          classifySubmissionError({
            status: err.status,
            code: err.code,
            message: err.message,
            retryAfter: err.retryAfter,
          })
        );
      } else {
        setStartError(
          classifySubmissionError({
            message: err instanceof Error ? err.message : "Could not start the investigation.",
          })
        );
      }
    } finally {
      setStartBusy(false);
      startLockRef.current = false;
    }
  }

  function handleEditAndRetry() {
    setSubmittedJob(null);
    setStartError(null);
    rememberAttempt(null);
    saveSubmissionDraft(submissionDraft);
  }

  // Also used from a running job's panel: the job keeps running, and the form comes back empty so
  // the same URL is never sent twice by accident.
  function handleStartAnother() {
    setSubmittedJob(null);
    setStartError(null);
    setAuthError("");
    setLastFinished(null);
    rememberAttempt(null);
    setSubmissionDraft(DEFAULT_SUBMISSION_DRAFT);
    clearSubmissionDraft();
  }

  async function handleCheckAgain() {
    const attempt = attemptRef.current;
    if (!attempt || startLockRef.current) return;
    startLockRef.current = true;
    setStartBusy(true);
    try {
      await settleAttempt(attempt);
    } finally {
      setStartBusy(false);
      startLockRef.current = false;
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
      setContribution({ requestId: selectedRequestId, url: check.url, version: null, error: null });
      if (!isActiveJob(updated)) {
        const nextVer = updated.latest_version ?? null;
        await loadBundle(updated, nextVer, token);
        setContribNotice(`Contribution incorporated in Version ${nextVer ?? 2}.`);
        setContribution((current) => (current ? { ...current, version: nextVer } : current));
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
    if (!jobId || !job) return;
    if (versionNumber === activeVersionRef.current && loadingVersion === null) return;
    const summary = job;
    // Supersede the older request now, not after the token round trip, and remember which click
    // this is: if another click lands while we wait for the token, this one never starts.
    bundleRequestRef.current.controller?.abort();
    const generation = bundleRequestRef.current.generation + 1;
    bundleRequestRef.current = { generation, controller: null };
    setLoadingVersion(versionNumber);
    const token = await getToken();
    if (bundleRequestRef.current.generation !== generation) return;
    await loadBundle(summary, versionNumber, token);
  }

  async function handleLoadPreviousVersion(version: number) {
    if (!jobId || !job || version < 1 || loadedBundles[version]) return;
    setPreviousLoad({ version, state: "loading" });
    try {
      const token = await getToken();
      const raw = await fetchLiveJobResult(jobId, version, token);
      const parsed = parseLiveAnalysisBundle(raw, PARSERS);
      const expected = job.versions?.find((item) => item.version === version)?.version_record_id;
      if (!parsed || (expected && parsed.versionRecordId !== expected)) {
        throw new Error("The earlier version did not match its published record.");
      }
      setLoadedBundles((current) => ({ ...current, [version]: parsed }));
      setPreviousLoad(null);
    } catch {
      setPreviousLoad({ version, state: "error" });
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
    if (!authReady || !submissionStorageReady) {
      return (
        <div className="mx-auto max-w-2xl space-y-3">
          <h1 className="text-h1">Start from a public article</h1>
          <p className="text-lead text-fg-2" role="status">Preparing the investigation form…</p>
        </div>
      );
    }

    const signedInLabel = user ? user.displayName || user.email || "Google account" : null;
    return (
      <InvestigationSubmission
        draft={submissionDraft}
        onDraftChange={handleDraftChange}
        signedInLabel={signedInLabel}
        googleSignInAvailable={Boolean(citizenConfig)}
        authBusy={authBusy}
        authError={authError || null}
        onSignIn={handleInlineGoogleSignIn}
        submitting={startBusy}
        submitError={startError}
        onSubmit={(cleanUrl) => handleStartSubmission(cleanUrl)}
        onSubmitAgain={(cleanUrl) => handleStartSubmission(cleanUrl, { force: true })}
        onCheckAgain={handleCheckAgain}
        restoring={restoringAttempt ? (user ? "checking" : "sign_in") : null}
        lastFinished={lastFinished}
        activeJob={submittedJob}
        onEditAndRetry={handleEditAndRetry}
        onStartAnother={handleStartAnother}
      />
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
  const latestVersion = job?.latest_version ?? null;
  const openToSources = Boolean(job?.visibility === "public_open" || job?.can_contribute);
  const access: ContributionAccess = !openToSources
    ? { allowed: false, reason: "closed", latestVersion }
    : latestVersion !== null && activeVersion !== null && activeVersion !== latestVersion
      ? { allowed: false, reason: "historical", latestVersion }
      : job?.max_versions && latestVersion !== null && latestVersion >= job.max_versions
        ? { allowed: false, reason: "version_limit", latestVersion }
        : { allowed: true, reason: null, latestVersion };
  const activeMeta = versions.find((item) => item.version === activeVersion) ?? null;
  const previousBundle = activeVersion && activeVersion > 1 ? loadedBundles[activeVersion - 1] ?? null : null;
  const versionChanges =
    bundle && activeVersion && activeVersion > 1
      ? buildVersionChanges({ version: activeVersion, current: bundle, previous: previousBundle, published: activeMeta })
      : null;
  const contributionChanges =
    bundle && contribution && contribution.version !== null && contribution.version === activeVersion
      ? buildVersionChanges({
          version: contribution.version,
          current: bundle,
          previous: loadedBundles[contribution.version - 1] ?? null,
          published: { submitted_url: contribution.url, evidence_request_id: contribution.requestId },
        })
      : null;

  const questionContext = job?.question_context;
  const citizenQuestion = questionContext?.question ?? null;
  const legacyQuestion = questionContext === undefined && bundle?.questionFindings === undefined
    ? job?.directory?.question : null;
  const headerQuestion = bundle ? legacyQuestion : citizenQuestion ?? legacyQuestion;
  const dossierBundle = bundle?.questionFindings && (
    !citizenQuestion?.trim() || questionContext?.question_ref !== bundle.questionFindings.question_ref
  ) ? { ...bundle, questionFindings: null } : bundle;

  return (
    <div className="space-y-8">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-2 text-[14px] text-fg-3">
        <Link href="/cases" className="link">
          Investigations
        </Link>
        <span aria-hidden>/</span>
        <span className="truncate text-fg">{job?.directory?.title ?? jobId}</span>
      </nav>

      <header className="space-y-4 border-b border-line pb-6" data-section="investigation-header">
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
        {headerQuestion ? (
          <p className="max-w-[65ch] text-lead text-fg-2">{headerQuestion}</p>
        ) : null}

        <VersionTimeline
          versions={versions}
          activeVersion={activeVersion}
          loadingVersion={loadingVersion}
          onSelectVersion={(ver) => void handleVersionSwitch(ver)}
        />
        {versionChanges && !contributionChanges ? (
          <VersionChangesPanel
            changes={versionChanges}
            previousLoad={
              previousLoad && previousLoad.version === (activeVersion ?? 0) - 1 ? previousLoad.state : "idle"
            }
            onLoadPrevious={() => void handleLoadPreviousVersion((activeVersion ?? 0) - 1)}
          />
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
      {contributionChanges ? <ContributionFeedback changes={contributionChanges} /> : null}
      {contribution?.error ? (
        <p role="alert" className="form-alert" data-section="contribution-failed">
          Your source was not incorporated. {contribution.error}
        </p>
      ) : null}

      {dossierBundle ? (
        <div id="evidence-requests" className="space-y-8">
          <DossierWorkspace
            bundle={dossierBundle}
            citizenQuestion={citizenQuestion}
            findingsLocale={findingsLocale}
            access={access}
            defaultTab={initialContributeId ? "evidence" : initialTab}
            onOpenArtifact={(versionId) => setReaderSelection({ versionId, span: null })}
            onSelectSource={handleSelectSource}
            onContributeRequest={handleContributeClick}
            contributionRequestId={selectedRequestId}
            contributionPanel={
              selectedRequestId ? (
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

                  {job && !access.allowed ? (
                    <p className="text-[14.5px] font-medium text-fg" data-field="contribution-access">
                      {contributionAccessNote(access)}
                    </p>
                  ) : !user ? (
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
              ) : null
            }
          />

          {readerArtifact ? (
            <section
              ref={readerRef}
              id={`reader-${readerArtifact.version_id}`}
              tabIndex={-1}
              className="hosted-panel citizen-card scroll-mt-24 space-y-4"
              aria-label="Saved page passage reader"
              data-section="saved-passage-reader"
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
        </div>
      ) : null}
    </div>
  );
}
