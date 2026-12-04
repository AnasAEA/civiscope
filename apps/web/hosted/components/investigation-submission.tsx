"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { useI18n } from "@/lib/i18n/react";
import type { LiveVisibility } from "@/lib/live-participation";
import {
  buildSubmissionPhases,
  diagnoseSubmissionUrl,
  MAX_SUBMISSION_QUESTION_LENGTH,
  MAX_SUBMISSION_TITLE_LENGTH,
  MAX_SUBMISSION_URL_LENGTH,
  submissionVisibilityOptions,
  type SubmissionDraft,
  type SubmissionErrorFeedback,
} from "../lib/investigation-submission";
import type { LiveJobSummary } from "../lib/live-api-client";
import { liveErrorText, visibilityText } from "../lib/live-i18n";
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
  const tr = useI18n();
  const { t } = tr;
  const urlInputRef = useRef<HTMLInputElement | null>(null);
  const [urlTouched, setUrlTouched] = useState(false);
  const [submittedAttempt, setSubmittedAttempt] = useState(false);
  const [titleExpanded, setTitleExpanded] = useState(Boolean(draft.title.trim()));

  const urlDiagnostic = diagnoseSubmissionUrl(draft.url, tr);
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
    const check = diagnoseSubmissionUrl(draft.url, tr);
    if (!check.ok) {
      urlInputRef.current?.focus();
      return;
    }
    await onSubmit(check.url);
  }

  async function handleRetryClick(force = false) {
    if (submitting || authBusy) return;
    setSubmittedAttempt(true);
    const check = diagnoseSubmissionUrl(draft.url, tr);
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
    const phases = buildSubmissionPhases(activeJob, tr);
    const running = isRunningJob(activeJob);
    const completed = isCompletedJob(activeJob);
    const vis = visibilityText(tr, activeJob.visibility ?? draft.visibility);
    const jobUrl = draft.url.trim();
    const jobErrorMessage = activeJob.error
      ? liveErrorText(tr, activeJob.error)
      : t(activeJob.state === "cancelled" ? "submit.status.cancelledBody" : "submit.status.failedBody");

    return (
      <div className="mx-auto max-w-2xl space-y-6">
        <header className="space-y-2">
          <p className="hosted-kicker">{t("submit.status.kicker")}</p>
          <h1 className="text-h1">
            {t(running
              ? "submit.status.runningTitle"
              : completed
                ? activeJob.state === "partial"
                  ? "submit.status.partialTitle"
                  : "submit.status.readyTitle"
                : activeJob.state === "cancelled"
                  ? "submit.status.cancelledTitle"
                  : "submit.status.failedTitle")}
          </h1>
          <p className="text-lead text-fg-2">
            {t(running
              ? "submit.status.runningLead"
              : completed
                ? activeJob.state === "partial"
                  ? "submit.status.partialLead"
                  : "submit.status.readyLead"
                : "submit.status.failedLead")}
          </p>
          {completed ? (
            <p className="text-[15px] leading-relaxed text-fg-2" data-section="submission-next-step">
              {t(`submit.next.${activeJob.visibility ?? draft.visibility}`)}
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
                  ? phases.find((step) => step.state === "active")?.label ?? t("submit.status.inProgress")
                  : t(completed
                    ? "submit.status.completed"
                    : activeJob.state === "cancelled"
                      ? "submit.status.cancelled"
                      : "submit.status.stopped")}
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-2 text-[13px] text-fg-3">
              <span className="rounded-full bg-bg-2 px-2.5 py-0.5 font-medium text-fg-2">
                {vis.label}
              </span>
              {activeJob.elapsed_seconds > 0 ? (
                <span className="tabular">
                  {t("submit.status.elapsed", { seconds: Math.max(1, Math.round(activeJob.elapsed_seconds)) })}
                </span>
              ) : null}
            </div>
          </div>

          <ol className="grid gap-2.5" aria-label={t("submit.status.phases")}>
            {phases.map((step) => (
              <li
                key={step.id}
                className="flex items-start gap-3 rounded-lg border px-3.5 py-3 transition-colors duration-200"
                data-phase={step.id}
                data-state={step.state}
                aria-current={step.state === "active" ? "step" : undefined}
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
                  ) : step.state === "failed" ? (
                    <span className="text-destructive">×</span>
                  ) : (
                    <span className="size-2 rounded-full bg-line-3" />
                  )}
                </span>
                <div className="min-w-0 space-y-0.5">
                  <p className="flex flex-wrap items-baseline gap-x-2">
                    <span className="text-[14px] font-semibold text-fg">{step.label}</span>
                    <span className={step.state === "failed" ? "text-[13px] font-medium text-destructive" : "text-[13px] text-fg-2"}>
                      {t(`submit.phase.state.${step.state}`)}
                    </span>
                  </p>
                  {step.state === "active" || (step.id === "finished" && step.state === "done") ? (
                    <p className="text-[13px] leading-snug text-fg-2">{step.description}</p>
                  ) : null}
                </div>
              </li>
            ))}
          </ol>

          {jobUrl ? (
            <div className="rounded-lg bg-muted/60 px-3.5 py-2.5 text-[13px] text-fg-2">
              <span className="font-medium text-fg">{t("submit.status.sourceUrl")} </span>
              <span className="break-all">{jobUrl}</span>
            </div>
          ) : null}

          {!running && !completed ? (
            <div className="form-alert" role="alert">
              <p className="font-semibold">{t("submit.status.whatHappened")}</p>
              <p className="mt-1">{jobErrorMessage}</p>
            </div>
          ) : null}

          <div className="flex flex-wrap items-center gap-3 pt-1">
            {completed ? (
              <>
                <Link href={`/investigations/${activeJob.id}`} className="button-primary">
                  {t("submit.status.open")}
                </Link>
                <button type="button" className="button-secondary" onClick={handleStartAnotherClick}>
                  {t("submit.status.another")}
                </button>
              </>
            ) : running ? (
              <>
                <Link href={`/investigations/${activeJob.id}`} className="button-secondary">
                  {t("submit.status.openPage")}
                </Link>
                <button type="button" className="button-secondary" onClick={handleStartAnotherClick}>
                  {t("submit.status.another")}
                </button>
              </>
            ) : (
              <>
                <button type="button" className="button-primary" onClick={onEditAndRetry}>
                  {t("submit.status.editRetry")}
                </button>
                <Link href={`/investigations/${activeJob.id}`} className="button-secondary">
                  {t("submit.status.runDetails")}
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
            {t("submit.restore.checking")}
          </p>
          <p className="text-[14px] text-fg-2">{t("submit.restore.checkingBody")}</p>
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
        <p className="hosted-kicker">{t("submit.form.kicker")}</p>
        <h1 className="text-h1">{t("submit.form.title")}</h1>
        <p className="text-lead text-fg-2">{t("submit.form.lead")}</p>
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
            <p className="font-semibold">{t("submit.restore.signInTitle")}</p>
            <p className="mt-1 text-[14px]">{t("submit.restore.signInBody")}</p>
          </div>
        ) : null}

        {lastFinished ? (
          <div className="form-alert" role="status" data-section="submission-last-finished">
            <p className="font-semibold">
              {t(lastFinished.ready ? "submit.restore.finished" : "submit.restore.notFinished")}
            </p>
            <p className="mt-1">
              <Link href={`/investigations/${lastFinished.id}`} className="font-medium underline">
                {t(lastFinished.ready ? "submit.restore.openLast" : "submit.restore.lastDetails")}
              </Link>
            </p>
          </div>
        ) : null}

        <div className="field-group">
          <label htmlFor="submission-seed-url" className="field-label text-[15px] font-semibold">
            {t("submit.form.urlLabel")}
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
            placeholder={t("submit.form.urlPlaceholder")}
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
              <span className="font-medium text-ok">{t("submit.form.urlReady")}</span>
            ) : (
              t("submit.form.urlHint")
            )}
          </p>
        </div>

        <div className="field-group">
          <label htmlFor="submission-question" className="field-label text-[15px] font-semibold">
            {t("submit.form.questionLabel")}{" "}
            <span className="optional">{t("submit.form.optional")}</span>
          </label>
          <textarea
            id="submission-question"
            name="question"
            rows={3}
            maxLength={MAX_SUBMISSION_QUESTION_LENGTH}
            className="field-input"
            placeholder={t("submit.form.questionPlaceholder")}
            value={draft.question}
            disabled={isBusy}
            aria-describedby="submission-question-hint"
            onChange={(e) => updateField("question", e.target.value)}
          />
          <p id="submission-question-hint" className="field-hint">
            {t("submit.form.questionHint")}
          </p>
        </div>

        <details
          className="disclosure rounded-lg border bg-muted/30 px-4 py-2"
          open={isTitleOpen}
          onToggle={(e) => setTitleExpanded(e.currentTarget.open)}
        >
          <summary className="flex min-h-11 items-center justify-between gap-2 text-[14px] font-medium text-fg-2 hover:text-fg">
            <span>{t("submit.form.addTitle")}</span>
            <span className="chev text-fg-3" aria-hidden="true">
              ▸
            </span>
          </summary>
          <div className="field-group pb-2 pt-2">
            <label htmlFor="submission-title" className="field-label">
              {t("submit.form.titleLabel")}
            </label>
            <input
              id="submission-title"
              name="title"
              type="text"
              maxLength={MAX_SUBMISSION_TITLE_LENGTH}
              className="field-input"
              placeholder={t("submit.form.titlePlaceholder")}
              value={draft.title}
              disabled={isBusy}
              onChange={(e) => updateField("title", e.target.value)}
            />
          </div>
        </details>

        <fieldset className="space-y-2.5 border-0 p-0">
          <legend className="text-[15px] font-semibold text-fg">
            {t("submit.form.visibilityLegend")}
          </legend>
          <p className="field-hint">{t("submit.form.visibilityHint")}</p>
          <div className="grid gap-2.5 pt-1" role="radiogroup" aria-label={t("submit.form.visibilityLabel")}>
            {submissionVisibilityOptions(tr).map((option) => {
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
            <p className="font-semibold">{t("submit.form.signInFailed")}</p>
            <p className="mt-1">{authError}</p>
            <p className="mt-1 text-[13.5px] text-fg-2">{t("submit.form.keptInForm")}</p>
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
                  {t(authBusy ? "submit.form.signingIn" : "submit.form.signInGoogle")}
                </button>
              ) : null}
              {submitError.canRetry ? (
                <button
                  type="button"
                  className="button-secondary"
                  disabled={isBusy}
                  onClick={() => void handleRetryClick()}
                >
                  {t("error.retry")}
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
                    {t("submit.form.checkAgain")}
                  </button>
                  <button
                    type="button"
                    className="button-secondary"
                    disabled={isBusy}
                    onClick={() => void handleRetryClick(true)}
                  >
                    {t("submit.form.submitAgain")}
                  </button>
                </>
              ) : null}
              {submitError.kind === "closed" ? (
                <Link href="/cases" className="button-secondary">
                  {t("submit.form.browsePublic")}
                </Link>
              ) : null}
            </div>
          </div>
        ) : null}

        <div className="space-y-3 border-t border-line pt-4">
          {signedInLabel ? (
            <p className="text-[13.5px] text-fg-2">
              {t("submit.form.signedInAs")} <span className="font-medium text-fg">{signedInLabel}</span>
            </p>
          ) : (
            <p className="text-[13.5px] text-fg-2">
              {t("submit.form.signInOnSubmit")}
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
                  {t(authBusy
                    ? "submit.form.signingInGoogle"
                    : submitting
                      ? "submit.form.starting"
                      : "submit.form.signInAndStart")}
                </button>
              ) : (
                <Link href="/login" className="button-primary">
                  {t("submit.form.signInToStart")}
                </Link>
              )
            ) : (
              <button
                type="submit"
                className="button-primary"
                disabled={isBusy}
              >
                {submitting ? <span className="spinner" aria-hidden="true" /> : null}
                {submitting ? t("submit.form.starting") : t("nav.startInvestigation")}
              </button>
            )}

            <Link href="/cases" className="button-secondary">
              {t("submit.form.browsePublic")}
            </Link>
          </div>
        </div>
      </form>
    </div>
  );
}
