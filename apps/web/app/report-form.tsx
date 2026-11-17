"use client";

import { useActionState, useState } from "react";
import { useFormStatus } from "react-dom";

import { submitReportAction, type SubmitReportState } from "@/app/actions";

type FixtureSeedOption = {
  readonly id: string;
  readonly title: string;
  readonly lang: string;
  readonly url: string;
  readonly summary: string;
};

type ReportFormProps = {
  seeds: readonly FixtureSeedOption[];
  initialSessionRef: string;
  initialIdempotencyKey: string;
};

const INITIAL_STATE: SubmitReportState = {
  error: null,
  status: null,
  invalidField: null,
  nextIdempotencyKey: null,
};

function SubmitButton() {
  // useFormStatus must live inside a child of <form> to read the active submission state.
  const { pending } = useFormStatus();
  return (
    <button type="submit" className="button-primary" disabled={pending}>
      {pending ? "Submitting…" : "Submit report"}
    </button>
  );
}

export function ReportForm({
  seeds,
  initialSessionRef,
  initialIdempotencyKey,
}: ReportFormProps) {
  const [state, formAction] = useActionState(submitReportAction, INITIAL_STATE);

  // session_ref is per form instance so payload fingerprints stay identical across retries.
  const [sessionRef] = useState(initialSessionRef);
  const [draftKey, setDraftKey] = useState(initialIdempotencyKey);
  const [editedAfterState, setEditedAfterState] = useState<SubmitReportState | null>(null);

  const [submittedUrl, setSubmittedUrl] = useState<string>(seeds[0]?.url ?? "");
  const [note, setNote] = useState("");

  // Reuse the key on network retries; rotate on user edits or after a 409 conflict.
  const idempotencyKey =
    state.nextIdempotencyKey && editedAfterState !== state ? state.nextIdempotencyKey : draftKey;

  function rotateDraftKey() {
    setDraftKey(crypto.randomUUID());
    setEditedAfterState(state);
  }

  function handleUrlChange(nextUrl: string) {
    setSubmittedUrl(nextUrl);
    rotateDraftKey();
  }

  function handleNoteChange(nextNote: string) {
    setNote(nextNote);
    rotateDraftKey();
  }

  function handleUseSeed(seedUrl: string) {
    if (seedUrl === submittedUrl) {
      return;
    }
    setSubmittedUrl(seedUrl);
    rotateDraftKey();
  }

  const urlInvalid = state.invalidField === "submitted_url";
  const noteInvalid = state.invalidField === "note";

  return (
    <form action={formAction} data-form="report" className="report-form">
      <input type="hidden" name="collection_id" value="checkpoint-fixture" />
      <input type="hidden" name="session_ref" value={sessionRef} />
      <input type="hidden" name="idempotency_key" value={idempotencyKey} />

      <div className="seed-picker">
        <p className="field-label" id="seed-picker-label">
          Registered fixture seeds
        </p>
        <p className="field-hint" id="seed-picker-hint">
          The local checkpoint accepts only these synthetic URLs (they resolve inside the worker, not
          in your browser).
        </p>
        <div className="seed-grid" role="group" aria-labelledby="seed-picker-label">
          {seeds.map((seed) => (
            <div key={seed.id} className="seed-card">
              <div className="seed-card-header">
                <strong lang={seed.lang}>{seed.title}</strong>
                <button
                  type="button"
                  className="button-secondary"
                  onClick={() => handleUseSeed(seed.url)}
                >
                  Use this seed
                </button>
              </div>
              <code className="seed-url">{seed.url}</code>
              <p className="seed-summary">{seed.summary}</p>
            </div>
          ))}
        </div>
      </div>

      <div className="field-group">
        <label htmlFor="submitted_url" className="field-label">
          Source URL to investigate
        </label>
        <input
          id="submitted_url"
          name="submitted_url"
          type="url"
          required
          value={submittedUrl}
          onChange={(event) => handleUrlChange(event.target.value)}
          aria-describedby="submitted_url_hint"
          aria-invalid={urlInvalid || undefined}
          placeholder="http://eco-lanceur.example/scandale_boue_bleue.html"
          className="text-input"
          autoComplete="off"
        />
        <p id="submitted_url_hint" className="field-hint">
          You can select a seed above or type another URL to see the checkpoint boundary error (HTTP
          422).
        </p>
      </div>

      <div className="field-group">
        <label htmlFor="contributor_note" className="field-label">
          Contributor note <span className="optional">(optional)</span>
        </label>
        <textarea
          id="contributor_note"
          name="note"
          rows={3}
          maxLength={2000}
          value={note}
          onChange={(event) => handleNoteChange(event.target.value)}
          aria-describedby="contributor_note_hint contributor_privacy"
          aria-invalid={noteInvalid || undefined}
          placeholder="Where did you find this page, or why is it worth checking?"
          className="textarea-input"
        />
        <p id="contributor_note_hint" className="field-hint">
          Up to 2,000 characters.
        </p>
        <p id="contributor_privacy" className="field-hint">
          Your note is stored privately with the report and is never returned in the receipt. This is
          a synthetic demo; don&apos;t include personal information.
        </p>
      </div>

      {state.error ? (
        <div className="form-alert" role="alert">
          {state.error}
        </div>
      ) : null}

      <div className="form-actions">
        <SubmitButton />
      </div>
    </form>
  );
}
