"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";

import type { LiveVisibility } from "@/lib/live-participation";
import { visibilityMeta } from "@/lib/live-participation";
import {
  buildSubmissionPhases,
  diagnoseSubmissionUrl,
  MAX_SUBMISSION_QUESTION_LENGTH,
  MAX_SUBMISSION_TITLE_LENGTH,
  MAX_SUBMISSION_URL_LENGTH,
  SUBMISSION_VISIBILITY_OPTIONS,
  type SubmissionDraft,
  type SubmissionErrorFeedback,
} from "../lib/investigation-submission";
import { liveApiErrorMessage, type LiveJobSummary } from "../lib/live-api-client";
import { GoogleMark } from "./google-mark";

export type InvestigationSubmissionProps = {
  draft: SubmissionDraft;
  onDraftChange: (next: SubmissionDraft) => void;
  signedInLabel: string | null;
  googleSignInAvailable: boolean;
  authBusy: boolean;
  authError: string | null;
  onSignIn: () => Promise<void>;
  submitting: boolean;
  submitError: SubmissionErrorFeedback | null;
  onSubmit: (cleanUrl: string) => Promise<void>;
  // Sends a new creation POST even though an earlier one from this tab may have started a job.
  onSubmitAgain: (cleanUrl: string) => Promise<void>;
  // Looks the earlier attempt up again in My investigations, without posting.
  onCheckAgain: () => Promise<void>;
  // A stored attempt is being settled after a reload ("checking"), or needs the same account.
  restoring: "checking" | "sign_in" | null;
  // The attempt restored after a reload had already finished.
  lastFinished: { id: string; ready: boolean } | null;
  activeJob: LiveJobSummary | null;
  onEditAndRetry: () => void;
  onStartAnother: () => void;
};

function isRunningJob(job: LiveJobSummary): boolean {
  return job.state === "running" || job.state === "cancelling";
}

function isCompletedJob(job: LiveJobSummary): boolean {
  return job.state === "complete" || job.state === "partial";
}

// Sharing is the step that brings in contributors, so the advice depends on who can already see it.
function nextStepCopy(visibility: LiveVisibility): string {
  if (visibility === "public_open") {
    return "Next, read what each claim rests on, then share the investigation's link with your group so the people who know where the evidence is can answer its open requests.";
  }
  if (visibility === "public_read") {
    return "Next, read what each claim rests on, then share the investigation's link with your group. To let others answer its open requests, open it to contributions from the investigation page.";
  }
  return "Next, read what each claim rests on. It is private for now: to share it with your group or let others answer its open requests, change who can see it from the investigation page.";
}

export function InvestigationSubmission({
  draft,
  onDraftChange,
  signedInLabel,
  googleSignInAvailable,
  authBusy,
  authError,
  onSignIn,
  submitting,
  submitError,
  onSubmit,
  onSubmitAgain,
  onCheckAgain,
  restoring,
  lastFinished,
  activeJob,
  onEditAndRetry,
  onStartAnother,
}: InvestigationSubmissionProps) {
  const urlInputRef = useRef<HTMLInputElement | null>(null);
  const [urlTouched, setUrlTouched] = useState(false);
  const [submittedAttempt, setSubmittedAttempt] = useState(false);
  const [titleExpanded, setTitleExpanded] = useState(Boolean(draft.title.trim()));

  const urlDiagnostic = diagnoseSubmissionUrl(draft.url);
  const showUrlError =
    !urlDiagnostic.ok && (submittedAttempt || (urlTouched && draft.url.trim().length > 0));
  const showUrlValid = urlDiagnostic.ok && (urlTouched || submittedAttempt);
  const isTitleOpen = titleExpanded || Boolean(draft.title.trim());

  useEffect(() => {
    if (submitError?.focusUrl && urlInputRef.current) {
      urlInputRef.current.focus();
    }
  }, [submitError]);

  function updateField<K extends keyof SubmissionDraft>(key: K, value: SubmissionDraft[K]) {
    onDraftChange({ ...draft, [key]: value });
  }

  function applySuggestedUrl(suggestedUrl: string) {
    onDraftChange({ ...draft, url: suggestedUrl });
    setUrlTouched(true);
    urlInputRef.current?.focus();
  }

  async function handleFormSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting || authBusy) return;
    setSubmittedAttempt(true);
    const check = diagnoseSubmissionUrl(draft.url);
    if (!check.ok) {
      urlInputRef.current?.focus();
      return;
    }
    await onSubmit(check.url);
  }

  async function handleRetryClick(force = false) {
    if (submitting || authBusy) return;
    setSubmittedAttempt(true);
    const check = diagnoseSubmissionUrl(draft.url);
    if (!check.ok) {
      urlInputRef.current?.focus();
      return;
    }
    await (force ? onSubmitAgain(check.url) : onSubmit(check.url));
  }

  function handleStartAnotherClick() {
    setUrlTouched(false);
    setSubmittedAttempt(false);
    setTitleExpanded(false);
    onStartAnother();
  }

  if (activeJob) {
    const phases = buildSubmissionPhases(activeJob);
    const running = isRunningJob(activeJob);
    const completed = isCompletedJob(activeJob);
    const vis = visibilityMeta(activeJob.visibility ?? draft.visibility);
    const jobUrl = draft.url.trim();
    const jobErrorMessage = activeJob.error
      ? liveApiErrorMessage(activeJob.error)
      : activeJob.state === "cancelled"
        ? "This investigation was cancelled before it finished."
        : "The investigation could not finish collecting or analyzing this page.";

    return (
      <div className="mx-auto max-w-2xl space-y-6">
        <header className="space-y-2">
          <p className="hosted-kicker">Investigation status</p>
          <h1 className="text-h1">
            {running
              ? "Working on your investigation"
              : completed
                ? activeJob.state === "partial"
                  ? "Investigation ready with partial sources"
                  : "Investigation ready"
                : activeJob.state === "cancelled"
                  ? "Investigation cancelled"
                  : "Investigation could not finish"}
          </h1>
          <p className="text-lead text-fg-2">
            {running
              ? "Civiscope is saving dated copies of the article and the pages it links to, then comparing the article's claims with them. Progress updates automatically."
              : completed
                ? activeJob.state === "partial"
                  ? "An initial dossier is ready. It records any sources that were unavailable or restricted during collection."
                  : "The saved pages, the compared claims and the open evidence requests are ready to review."
                : "Your original URL and notes are still saved so you can adjust them or try again."}
          </p>
          {completed ? (
            <p className="text-[15px] leading-relaxed text-fg-2" data-section="submission-next-step">
              {nextStepCopy(activeJob.visibility ?? draft.visibility)}
            </p>
          ) : null}
        </header>

        <section
          className="hosted-panel space-y-5 transition-opacity duration-200"
          data-section="submission-progress"
          aria-live="polite"
          role={running || completed ? "status" : "alert"}
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-3">
            <div className="flex items-center gap-2.5">
              {running ? (
                <span className="live-dot" aria-hidden="true" />
              ) : null}
              <span className="text-[15px] font-semibold text-fg">
                {running
                  ? phases.find((step) => step.state === "active")?.label ?? "In progress"
                  : completed
                    ? "Completed"
                    : activeJob.state === "cancelled"
                      ? "Cancelled"
                      : "Stopped"}
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-2 text-[13px] text-fg-3">
              <span className="rounded-full bg-bg-2 px-2.5 py-0.5 font-medium text-fg-2">
                {vis.label}
              </span>
              {activeJob.elapsed_seconds > 0 ? (
                <span className="tabular">
                  Elapsed: {Math.max(1, Math.round(activeJob.elapsed_seconds))}s
                </span>
              ) : null}
            </div>
          </div>

          <ol className="grid gap-2.5" aria-label="Investigation phases">
            {phases.map((step) => (
              <li
                key={step.id}
                className="flex items-start gap-3 rounded-lg border px-3.5 py-3 transition-colors duration-200"
                data-phase={step.id}
                data-state={step.state}
                style={
                  step.state === "active"
                    ? {
                        borderColor: "var(--color-accent-strong)",
                        backgroundColor: "var(--color-band)",
                      }
                    : step.state === "done"
                      ? {
                          borderColor: "rgb(26 127 55 / 0.28)",
                          backgroundColor: "rgb(236 253 245 / 0.65)",
                        }
                      : undefined
                }
              >
                <span
                  className="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full text-[12px] font-semibold"
                  aria-hidden="true"
                >
                  {step.state === "done" ? (
                    <span className="text-ok">✓</span>
                  ) : step.state === "active" ? (
                    <span className="live-dot" />
                  ) : (
                    <span className="size-2 rounded-full bg-line-3" />
                  )}
                </span>
                <div className="min-w-0 space-y-0.5">
                  <p className="text-[14px] font-semibold text-fg">{step.label}</p>
                  <p className="text-[13px] leading-snug text-fg-2">{step.description}</p>
                </div>
              </li>
            ))}
          </ol>

          {jobUrl ? (
            <div className="rounded-lg bg-muted/60 px-3.5 py-2.5 text-[13px] text-fg-2">
              <span className="font-medium text-fg">Source URL: </span>
              <span className="break-all">{jobUrl}</span>
            </div>
          ) : null}

          {!running && !completed ? (
            <div className="form-alert" role="alert">
              <p className="font-semibold">What happened</p>
              <p className="mt-1">{jobErrorMessage}</p>
            </div>
          ) : null}

          <div className="flex flex-wrap items-center gap-3 pt-1">
            {completed ? (
              <>
                <Link href={`/investigations/${activeJob.id}`} className="button-primary">
                  Open investigation
                </Link>
                <button type="button" className="button-secondary" onClick={handleStartAnotherClick}>
                  Start another investigation
                </button>
              </>
            ) : running ? (
              <>
                <Link href={`/investigations/${activeJob.id}`} className="button-secondary">
                  Open investigation page
                </Link>
                <button type="button" className="button-secondary" onClick={handleStartAnotherClick}>
                  Start another investigation
                </button>
              </>
            ) : (
              <>
                <button type="button" className="button-primary" onClick={onEditAndRetry}>
                  Edit and try again
                </button>
                <Link href={`/investigations/${activeJob.id}`} className="button-secondary">
                  View run details
                </Link>
              </>
            )}
          </div>
        </section>
      </div>
    );
  }

  if (restoring === "checking") {
    return (
      <div className="mx-auto max-w-2xl">
        <section className="hosted-panel space-y-2" role="status" data-section="submission-restoring">
          <p className="flex items-center gap-2 font-semibold text-fg">
            <span className="spinner" aria-hidden="true" />
            Checking the investigation you started from this tab…
          </p>
          <p className="text-[14px] text-fg-2">
            The page was reloaded after you pressed Start. Civiscope is looking for that investigation before showing the
            form again, so it is not started twice.
          </p>
        </section>
      </div>
    );
  }

  const isBusy = submitting || authBusy;
  const urlHintId = "submission-url-hint";
  const urlErrorId = "submission-url-error";
  const urlDescribedBy = showUrlError ? `${urlErrorId} ${urlHintId}` : urlHintId;

  return (
    <div className="mx-auto max-w-2xl space-y-8">
      <header className="space-y-3">
        <p className="hosted-kicker">New investigation</p>
        <h1 className="text-h1">Start from a public article</h1>
        <p className="text-lead text-fg-2">
          Every investigation begins with one public article URL. Civiscope saves a dated copy of the article and of the
          pages it links to, compares the article&apos;s claims with them, and opens evidence requests for what they
          cannot answer.
        </p>
      </header>

      <form
        onSubmit={(e) => void handleFormSubmit(e)}
        noValidate
        className="hosted-panel space-y-6"
        data-section="investigation-submission-form"
        aria-busy={isBusy}
      >
        {restoring === "sign_in" ? (
          <div className="form-alert" role="status" data-section="submission-restore-sign-in">
            <p className="font-semibold">You started an investigation from this tab</p>
            <p className="mt-1 text-[14px]">
              Sign in with the same Google account to follow it. Pressing Start with the same URL looks it up first
              instead of starting it again.
            </p>
          </div>
        ) : null}

        {lastFinished ? (
          <div className="form-alert" role="status" data-section="submission-last-finished">
            <p className="font-semibold">
              {lastFinished.ready
                ? "Your last investigation from this tab has finished"
                : "Your last investigation from this tab did not finish"}
            </p>
            <p className="mt-1">
              <Link href={`/investigations/${lastFinished.id}`} className="font-medium underline">
                {lastFinished.ready ? "Open your last investigation" : "View its run details"}
              </Link>
            </p>
          </div>
        ) : null}

        <div className="field-group">
          <label htmlFor="submission-seed-url" className="field-label text-[15px] font-semibold">
            Public article URL
          </label>
          <input
            ref={urlInputRef}
            id="submission-seed-url"
            name="url"
            type="url"
            inputMode="url"
            autoComplete="url"
            required
            maxLength={MAX_SUBMISSION_URL_LENGTH}
            className="field-input"
            placeholder="https://publisher.org/news/article"
            value={draft.url}
            disabled={isBusy}
            aria-invalid={showUrlError ? "true" : "false"}
            aria-describedby={urlDescribedBy}
            onChange={(e) => updateField("url", e.target.value)}
            onBlur={() => setUrlTouched(true)}
          />

          {showUrlError && !urlDiagnostic.ok ? (
            <div
              id={urlErrorId}
              role="alert"
              className="rounded-lg border border-destructive/30 bg-destructive/5 px-3.5 py-3 text-[14px] leading-relaxed text-destructive"
              data-url-error-code={urlDiagnostic.code}
            >
              <p className="font-semibold">{urlDiagnostic.message}</p>
              <p className="mt-1 text-fg-2">{urlDiagnostic.howToFix}</p>
              {urlDiagnostic.suggestedUrl && urlDiagnostic.suggestedLabel ? (
                <div className="mt-2.5 flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    className="button-secondary min-h-11 px-3.5 py-1.5 text-[14px]"
                    onClick={() => applySuggestedUrl(urlDiagnostic.suggestedUrl!)}
                  >
                    {urlDiagnostic.suggestedLabel}
                  </button>
                  <code className="max-w-full break-all text-[12.5px] text-fg-2">
                    {urlDiagnostic.suggestedUrl}
                  </code>
                </div>
              ) : null}
            </div>
          ) : null}

          <p id={urlHintId} className="field-hint">
            {showUrlValid ? (
              <span className="font-medium text-ok">
                Ready to check this public HTTPS address.
              </span>
            ) : (
              "The article your group is discussing, as a public https:// page without tracking parameters (?…) or page anchors (#…)."
            )}
          </p>
        </div>

        <div className="field-group">
          <label htmlFor="submission-question" className="field-label text-[15px] font-semibold">
            Investigation focus{" "}
            <span className="optional">(optional)</span>
          </label>
          <textarea
            id="submission-question"
            name="question"
            rows={3}
            maxLength={MAX_SUBMISSION_QUESTION_LENGTH}
            className="field-input"
            placeholder="e.g. Has the council actually voted to close the library?"
            value={draft.question}
            disabled={isBusy}
            aria-describedby="submission-question-hint"
            onChange={(e) => updateField("question", e.target.value)}
          />
          <p id="submission-question-hint" className="field-hint">
            The question your group wants settled. It is shown at the top of the investigation and in the directory, so
            contributors know what to look for. Civiscope does not answer it automatically: the analysis always starts
            from the article and the pages it links to.
          </p>
        </div>

        <details
          className="disclosure rounded-lg border bg-muted/30 px-4 py-2"
          open={isTitleOpen}
          onToggle={(e) => setTitleExpanded(e.currentTarget.open)}
        >
          <summary className="flex min-h-11 items-center justify-between gap-2 text-[14px] font-medium text-fg-2 hover:text-fg">
            <span>Add a custom title (optional)</span>
            <span className="chev text-fg-3" aria-hidden="true">
              ▸
            </span>
          </summary>
          <div className="field-group pb-2 pt-2">
            <label htmlFor="submission-title" className="field-label">
              Custom investigation title
            </label>
            <input
              id="submission-title"
              name="title"
              type="text"
              maxLength={MAX_SUBMISSION_TITLE_LENGTH}
              className="field-input"
              placeholder="Leave blank to use the article headline"
              value={draft.title}
              disabled={isBusy}
              onChange={(e) => updateField("title", e.target.value)}
            />
          </div>
        </details>

        <fieldset className="space-y-2.5 border-0 p-0">
          <legend className="text-[15px] font-semibold text-fg">
            Who can see this investigation?
          </legend>
          <p className="field-hint">
            New investigations start Private by default. You can change this later from the investigation page.
          </p>
          <div className="grid gap-2.5 pt-1" role="radiogroup" aria-label="Investigation visibility">
            {SUBMISSION_VISIBILITY_OPTIONS.map((option) => {
              const selected = draft.visibility === option.value;
              return (
                <label
                  key={option.value}
                  className={`flex min-h-11 cursor-pointer items-start gap-3 rounded-lg border p-3.5 transition-colors duration-150 ${
                    selected
                      ? "border-accent-strong bg-band/60"
                      : "border-line bg-bg hover:border-line-3"
                  }`}
                >
                  <input
                    type="radio"
                    name="visibility"
                    value={option.value}
                    checked={selected}
                    disabled={isBusy}
                    onChange={() => updateField("visibility", option.value as LiveVisibility)}
                    className="mt-1 size-4 shrink-0 accent-[var(--color-accent-strong)]"
                  />
                  <span className="min-w-0 space-y-0.5">
                    <span className="flex flex-wrap items-center gap-2 text-[15px] font-semibold text-fg">
                      <span>{option.label}</span>
                      {option.badge ? (
                        <span className="rounded-full bg-bg-2 px-2 py-0.5 text-[12px] font-medium text-fg-2">
                          {option.badge}
                        </span>
                      ) : null}
                    </span>
                    <span className="block text-[13.5px] leading-snug text-fg-2">
                      {option.summary}
                    </span>
                  </span>
                </label>
              );
            })}
          </div>
        </fieldset>

        {authError ? (
          <div role="alert" className="form-alert">
            <p className="font-semibold">Sign-in did not complete</p>
            <p className="mt-1">{authError}</p>
            <p className="mt-1 text-[13.5px] text-fg-2">
              Your URL and notes are still in the form.
            </p>
          </div>
        ) : null}

        {submitError ? (
          <div
            role="alert"
            className="form-alert space-y-2.5"
            data-submit-error-kind={submitError.kind}
          >
            <div>
              <p className="font-semibold">{submitError.title}</p>
              <p className="mt-1">{submitError.message}</p>
              <p className="mt-1 text-[13.5px] text-fg-2">{submitError.recoveryHint}</p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {submitError.requiresSignIn && googleSignInAvailable ? (
                <button
                  type="button"
                  className="button-secondary"
                  disabled={isBusy}
                  onClick={() => void onSignIn()}
                >
                  <GoogleMark />
                  {authBusy ? "Signing in…" : "Sign in with Google"}
                </button>
              ) : null}
              {submitError.canRetry ? (
                <button
                  type="button"
                  className="button-secondary"
                  disabled={isBusy}
                  onClick={() => void handleRetryClick()}
                >
                  Try again
                </button>
              ) : null}
              {submitError.kind === "unconfirmed" ? (
                <>
                  <button
                    type="button"
                    className="button-secondary"
                    disabled={isBusy}
                    onClick={() => void onCheckAgain()}
                  >
                    Check again
                  </button>
                  <button
                    type="button"
                    className="button-secondary"
                    disabled={isBusy}
                    onClick={() => void handleRetryClick(true)}
                  >
                    Submit again
                  </button>
                </>
              ) : null}
              {submitError.kind === "closed" ? (
                <Link href="/cases" className="button-secondary">
                  Browse public investigations
                </Link>
              ) : null}
            </div>
          </div>
        ) : null}

        <div className="space-y-3 border-t border-line pt-4">
          {signedInLabel ? (
            <p className="text-[13.5px] text-fg-2">
              Signed in as <span className="font-medium text-fg">{signedInLabel}</span>
            </p>
          ) : (
            <p className="text-[13.5px] text-fg-2">
              You&apos;ll sign in with Google when you submit. Your URL and notes stay right here.
            </p>
          )}

          <div className="flex flex-wrap items-center gap-3">
            {!signedInLabel ? (
              googleSignInAvailable ? (
                <button
                  type="submit"
                  className="button-primary"
                  disabled={isBusy}
                >
                  {isBusy ? (
                    <span className="spinner" aria-hidden="true" />
                  ) : (
                    <GoogleMark />
                  )}
                  {authBusy
                    ? "Signing in with Google…"
                    : submitting
                      ? "Starting investigation…"
                      : "Sign in with Google & start"}
                </button>
              ) : (
                <Link href="/login" className="button-primary">
                  Sign in to start
                </Link>
              )
            ) : (
              <button
                type="submit"
                className="button-primary"
                disabled={isBusy}
              >
                {submitting ? <span className="spinner" aria-hidden="true" /> : null}
                {submitting ? "Starting investigation…" : "Start investigation"}
              </button>
            )}

            <Link href="/cases" className="button-secondary">
              Browse public investigations
            </Link>
          </div>
        </div>
      </form>
    </div>
  );
}
