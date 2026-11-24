"use client";

import { startTransition, useActionState, useState, type FormEvent } from "react";

import { contribute, invite, rejectSuggestion, signIn, type ActionState } from "./actions";

function submitWithDraft(event: FormEvent<HTMLFormElement>, dispatch: (form: FormData) => void) {
  // A completed form action resets native controls, even when the API refused the request.
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  startTransition(() => dispatch(form));
}

function ActionError({ state }: { state: ActionState }) {
  return state.error ? (
    <p className="form-error" role="alert" data-error-status={state.status}>{state.error}</p>
  ) : null;
}

export function SignInForm() {
  const [state, action, busy] = useActionState(signIn, {});
  return (
    <form action={action} className="demo-form">
      <div className="field-group">
        <label className="field-label" htmlFor="access-code">Local operator code</label>
        <input id="access-code" name="access_code" className="text-input" type="password"
          autoComplete="off" maxLength={64} required />
      </div>
      <button className="button-primary" disabled={busy}>{busy ? "Opening…" : "Open investigation"}</button>
      <ActionError state={state} />
    </form>
  );
}

export function InvitationForm({
  requests = [],
  fixedRequestId,
}: {
  requests?: { id: string; title: string }[];
  fixedRequestId?: string;
}) {
  const [state, action, busy] = useActionState(invite, {});
  const [requestId, setRequestId] = useState(fixedRequestId ?? "");
  // Automatic checks refresh the request list; keep the form (and an issued code) mounted and
  // fall back to a general invitation if the chosen request is no longer open.
  const selected = requests.some(({ id }) => id === requestId) ? requestId : "";
  return (
    <form action={action} onSubmit={(event) => submitWithDraft(event, action)} className="demo-form">
      {fixedRequestId ? (
        <input type="hidden" name="evidence_request_id" value={fixedRequestId} />
      ) : requests.length > 0 ? (
        <div className="field-group">
          <label className="field-label" htmlFor="invitation-request">
            Evidence request <span className="optional">(optional)</span>
          </label>
          <select id="invitation-request" name="evidence_request_id" className="text-input"
            value={selected} onChange={(event) => setRequestId(event.target.value)}>
            <option value="">General contribution (not bound to a request)</option>
            {requests.map(({ id, title }) => <option key={id} value={id}>{title}</option>)}
          </select>
        </div>
      ) : null}
      <button className="button-primary" disabled={busy}>{busy ? "Issuing…" : "Issue invitation"}</button>
      <ActionError state={state} />
      {state.invitation ? (
        <div className="field-group">
          <label className="field-label" htmlFor="issued-invitation">Invitation for the second citizen</label>
          <input id="issued-invitation" className="text-input" value={state.invitation.token}
            readOnly onFocus={(event) => event.currentTarget.select()} />
          <p className="field-hint" role="status">
            Share this code privately. Expires at{" "}
            <time dateTime={state.invitation.expiresAt}>
              {new Date(state.invitation.expiresAt).toISOString().slice(11, 16)} UTC
            </time>.
          </p>
        </div>
      ) : null}
    </form>
  );
}

export function ContributionForm({ initialKey, source, initialNote, requestId }: {
  initialKey: string;
  source: string;
  initialNote: string;
  requestId?: string;
}) {
  const [state, action, busy] = useActionState(contribute, {});
  const [invitation, setInvitation] = useState("");
  const [url, setUrl] = useState(source);
  const [note, setNote] = useState(initialNote);
  const [key] = useState(initialKey);

  return (
    <form action={action} onSubmit={(event) => submitWithDraft(event, action)} className="demo-form">
      {requestId ? <input type="hidden" name="evidence_request_id" value={requestId} /> : null}
      <div className="field-group">
        <label className="field-label" htmlFor="invitation">Development invitation</label>
        <input id="invitation" name="invitation" className="text-input" type="password"
          autoComplete="off" maxLength={47} required value={invitation}
          onChange={(event) => setInvitation(event.target.value)} />
      </div>
      <div className="field-group">
        <label className="field-label" htmlFor="source-url">Source URL</label>
        <input id="source-url" name="submitted_url" type="url" className="text-input"
          aria-describedby="source-url-hint" maxLength={2048} required
          value={url} onChange={(event) => setUrl(event.target.value)} />
        <p className="field-hint" id="source-url-hint">
          {source ? "The suggested URL is a fictional page outside the initial collection run."
            : "Enter the URL of the permitted source you want the collector to check."}
        </p>
      </div>
      <div className="field-group">
        <label className="field-label" htmlFor="note">Contributor note <span className="optional">(optional)</span></label>
        <textarea id="note" name="note" className="textarea-input" maxLength={2000}
          value={note} onChange={(event) => setNote(event.target.value)} />
      </div>
      <input type="hidden" name="idempotency_key" value={state.nextKey ?? key} />
      <button className="button-primary" disabled={busy}>{busy ? "Submitting…" : "Submit source"}</button>
      <ActionError state={state} />
    </form>
  );
}

export function ReviewForm({ recordId, machineVersionId, revision, initialKey, suggestions }: {
  recordId: string;
  machineVersionId: string;
  revision: number;
  initialKey: string;
  suggestions: { id: string; label: string }[];
}) {
  const [state, action, busy] = useActionState(rejectSuggestion, {});
  const [relationshipId, setRelationshipId] = useState("");
  const [reason, setReason] = useState("");
  const [key] = useState(initialKey);

  return (
    <form action={action} onSubmit={(event) => submitWithDraft(event, action)} className="demo-form">
      <input type="hidden" name="record_id" value={recordId} />
      <input type="hidden" name="machine_version_id" value={machineVersionId} />
      <input type="hidden" name="revision" value={revision} />
      <input type="hidden" name="idempotency_key" value={key} />
      <div className="field-group">
        <label className="field-label" htmlFor="suggestion">Machine suggestion</label>
        <select id="suggestion" name="relationship_id" className="text-input" required
          value={relationshipId} onChange={(event) => setRelationshipId(event.target.value)}>
          <option value="">Choose a suggestion</option>
          {suggestions.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
        </select>
      </div>
      <div className="field-group">
        <label className="field-label" htmlFor="reason">Reason for rejection</label>
        <textarea id="reason" name="reason" className="textarea-input" required maxLength={2000}
          value={reason} onChange={(event) => setReason(event.target.value)} />
      </div>
      <button className="button-primary" disabled={busy}>{busy ? "Recording…" : "Record rejection"}</button>
      <ActionError state={state} />
    </form>
  );
}
