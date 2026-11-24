"use client";

import { useRef, useState, type FormEvent } from "react";

import {
  acceptedSchema,
  workspaceMessage,
  type WorkspaceData,
  type WorkspaceRequest,
} from "../../lib/workspace-client";

type SubmitProps = { request: WorkspaceRequest; onReceipt: (id: string) => void };

function useSubmission({ request, onReceipt }: SubmitProps) {
  const key = useRef<string | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [accepted, setAccepted] = useState<string | null>(null);

  function changed() {
    key.current = null;
    setAccepted(null);
  }

  async function send(form: HTMLFormElement, path: string, payload: object, headers?: HeadersInit) {
    setError("");
    setPending(true);
    key.current ??= crypto.randomUUID();
    try {
      const accepted = acceptedSchema.parse(await request(path, {
        method: "POST",
        headers,
        body: JSON.stringify({ ...payload, idempotency_key: key.current }),
      }));
      key.current = null;
      form.reset();
      setAccepted(accepted.receipt_id);
      onReceipt(accepted.receipt_id);
    } catch (error) {
      setError(workspaceMessage(error));
    } finally {
      setPending(false);
    }
  }

  return { changed, send, pending, error, accepted };
}

function SubmissionStatus({ error, accepted }: { error: string; accepted: string | null }) {
  return (
    <>
      {error ? <p role="alert" className="form-alert">{error}</p> : null}
      {accepted ? <p role="status">Submission received. <a href="#selected-receipt">Open your private receipt</a>.</p> : null}
    </>
  );
}

function Fields({ id }: { id: string }) {
  return (
    <>
      <div className="field-group">
        <label className="field-label" htmlFor={`${id}-url`}>Source URL</label>
        <input id={`${id}-url`} name="url" type="url" className="text-input" maxLength={2048} required />
      </div>
      <div className="field-group">
        <label className="field-label" htmlFor={`${id}-note`}>Private note <span className="optional">(optional)</span></label>
        <textarea id={`${id}-note`} name="note" className="textarea-input" maxLength={2000} />
      </div>
    </>
  );
}

export function ReportForm({ collections, ...props }: SubmitProps & {
  collections: WorkspaceData["collections"];
}) {
  const submission = useSubmission(props);
  const sessionRef = useRef<string | null>(null);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    sessionRef.current ??= crypto.randomUUID();
    void submission.send(form, "/reports", {
      collection_id: fields.get("collection"),
      submitted_url: fields.get("url"),
      contributor: { session_ref: sessionRef.current, note: fields.get("note") || null },
    });
  }

  return (
    <details className="hosted-panel">
      <summary>Start an investigation</summary>
      <p>Sign in with this account to find your receipt later.</p>
      <form className="workspace-form" onSubmit={submit} onChange={submission.changed}>
        <fieldset disabled={submission.pending}>
          <div className="field-group">
            <label htmlFor="report-collection" className="field-label">Collection</label>
            <select className="text-input" id="report-collection" name="collection">
              {collections.map(({ collection_id, work }) => (
                <option key={collection_id} value={collection_id}>
                  {collection_id}{work === "synthetic" ? " (synthetic demonstration)" : ""}
                </option>
              ))}
            </select>
          </div>
          <Fields id="report" />
          <button className="button-primary" type="submit">{submission.pending ? "Sending…" : "Submit report"}</button>
        </fieldset>
        <SubmissionStatus {...submission} />
      </form>
    </details>
  );
}

export function ContributionForm(props: SubmitProps) {
  const submission = useSubmission(props);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    const caseId = String(fields.get("case")).trim().toLowerCase();
    void submission.send(form, `/investigations/${encodeURIComponent(caseId)}/contributions`, {
      submitted_url: fields.get("url"),
      note: fields.get("note") || null,
      evidence_request_id: String(fields.get("request")).trim() || null,
    }, { "Civiscope-Invitation": String(fields.get("invitation")).trim() });
  }

  return (
    <details className="hosted-panel">
      <summary>Use an evidence invitation</summary>
      <p>Use the references and code shared with this account. Sign in with the same account to return to your receipt.</p>
      <form className="workspace-form" onSubmit={submit} onChange={submission.changed} autoComplete="off">
        <fieldset disabled={submission.pending}>
          <div className="field-group">
            <label htmlFor="contribution-case" className="field-label">Investigation reference</label>
            <input id="contribution-case" name="case" className="text-input" maxLength={36}
              pattern="[A-Fa-f0-9]{8}(?:-[A-Fa-f0-9]{4}){3}-[A-Fa-f0-9]{12}" required />
          </div>
          <div className="field-group">
            <label htmlFor="contribution-request" className="field-label">Request reference</label>
            <input id="contribution-request" name="request" className="text-input" maxLength={128} />
            <p className="field-hint">Enter the request reference the manager shared with the invitation, if provided.</p>
          </div>
          <div className="field-group">
            <label htmlFor="contribution-code" className="field-label">Invitation code</label>
            <input id="contribution-code" name="invitation" className="text-input" type="password"
              minLength={47} maxLength={47} required />
          </div>
          <Fields id="contribution" />
          <button className="button-primary" type="submit">{submission.pending ? "Sending…" : "Submit source"}</button>
        </fieldset>
        <SubmissionStatus {...submission} />
      </form>
    </details>
  );
}
