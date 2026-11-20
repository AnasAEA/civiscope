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
      {pending ? "Starting investigation…" : "Start investigation"}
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
  const [advancedOpen, setAdvancedOpen] = useState(false);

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
  const showAdvanced = advancedOpen || urlInvalid || noteInvalid;

  return (
    <form action={formAction} data-form="report" className="sample-form">
      <input type="hidden" name="collection_id" value="checkpoint-fixture" />
      <input type="hidden" name="session_ref" value={sessionRef} />
      <input type="hidden" name="idempotency_key" value={idempotencyKey} />

      <div className="field-group">
        <span className="field-label" id="sample-picker-label">
          Choose a fictional story
        </span>
        <div className="sample-picker" role="group" aria-labelledby="sample-picker-label">
          {seeds.map((seed) => {
            const isSelected = submittedUrl === seed.url;
            return (
              <button
                key={seed.id}
                type="button"
                className={
                  isSelected ? "sample-option sample-option--selected" : "sample-option"
                }
                aria-pressed={isSelected}
                onClick={() => handleUseSeed(seed.url)}
              >
                <span className="sample-option-title" lang={seed.lang}>
                  {seed.title}
                </span>
                <span className="sample-option-meta">{seed.summary}</span>
              </button>
            );
          })}
        </div>
      </div>

      {state.error ? (
        <div className="form-alert" role="alert">
          {state.error}
        </div>
      ) : null}

      <div className="form-actions">
        <SubmitButton />
        <span className="form-actions-hint">
          Opens a private receipt for the selected fictional case.
        </span>
      </div>

      <details
        className="form-advanced"
        open={showAdvanced}
        onToggle={(event) => setAdvancedOpen(event.currentTarget.open)}
      >
        <summary className="form-advanced-summary">
          Advanced options (article URL &amp; private note)
        </summary>

        <div className="form-advanced-body">
          <div className="field-group">
            <label htmlFor="submitted_url" className="field-label">
              Article URL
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
              Only the two fictional demo articles above are supported. External URLs are refused.
            </p>
          </div>

          <div className="field-group">
            <label htmlFor="contributor_note" className="field-label">
              Note <span className="optional">(optional, stays private)</span>
            </label>
            <textarea
              id="contributor_note"
              name="note"
              rows={2}
              maxLength={2000}
              value={note}
              onChange={(event) => handleNoteChange(event.target.value)}
              aria-describedby="contributor_note_hint"
              aria-invalid={noteInvalid || undefined}
              placeholder="Where did you see this, or what looks worth checking?"
              className="textarea-input"
            />
            <p id="contributor_note_hint" className="field-hint">
              Saved privately with your submission and never shown on the receipt. Do not enter
              personal data.
            </p>
          </div>
        </div>
      </details>
    </form>
  );
}
