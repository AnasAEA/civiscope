"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";

import { CopyableInvitation } from "@/components/copyable-invitation";
import { EvidenceNeeded } from "@/components/evidence-needed";
import { parseEvidenceRequests, type EvidenceRequestsView } from "@/lib/evidence-requests";
import { formatUtc } from "@/lib/investigation";
import { parseArtifact } from "@/lib/receipt-parse";
import type { ArtifactVersion, ChronologyEntry } from "@/lib/receipt-types";
import { reviewerOptions } from "@/lib/version-comparison";
import { parseHistory, parseState, parseVersion, type VersionRecord } from "@/lib/version-record";
import {
  invitationSchema,
  recipientsSchema,
  workspaceMessage,
  type CaseAccess,
  type WorkspaceRequest,
} from "../../lib/workspace-client";

import { VersionComparison } from "./version-comparison";

const UNAVAILABLE: EvidenceRequestsView = { kind: "unavailable" };

export function PrivateInvestigations({ request, cases, truncated, writes, opened, onOpen }: {
  request: WorkspaceRequest;
  cases: CaseAccess[];
  truncated: boolean;
  writes: boolean;
  opened: string | null;
  onOpen: (id: string) => void;
}) {
  const active = cases.find((item) => item.investigation_id === opened);
  return (
    <section id="private-investigations" className="hosted-section workspace-card" aria-labelledby="investigations-title">
      <h2 id="investigations-title">Authorized investigations</h2>
      {truncated ? <p>This list shows only the most recent investigations your account can open.</p> : null}
      {cases.length ? (
        <ul className="published-list">
          {cases.map((item, index) => (
            <CaseListItem key={item.investigation_id} item={item} index={index} request={request}
              opened={opened === item.investigation_id} onOpen={onOpen} />
          ))}
        </ul>
      ) : <p>Your account has no investigation access.</p>}
      {active ? <Investigation key={active.investigation_id} access={active} request={request} writes={writes} /> : null}
    </section>
  );
}

export function storedCaseTitle(record: VersionRecord | null) {
  const entries = record?.dossier.version.chronology;
  return entries?.filter(({ title }) => title).reduce<ChronologyEntry | null>((earliest, entry) =>
    !earliest || entry.collected_at < earliest.collected_at ? entry : earliest, null)?.title ?? null;
}

function CaseListItem({ item, index, request, opened, onOpen }: {
  item: CaseAccess;
  index: number;
  request: WorkspaceRequest;
  opened: boolean;
  onOpen: (id: string) => void;
}) {
  const container = useRef<HTMLLIElement>(null);
  const [title, setTitle] = useState<string | null>(null);

  useEffect(() => {
    const element = container.current;
    if (!element || !item.actions.includes("read")) return;
    const abort = new AbortController();
    // The workspace can list fifty cases. Load a title only when its card is in view.
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry?.isIntersecting) return;
      observer.disconnect();
      request(`/investigations/${item.investigation_id}`, { signal: abort.signal })
        .then((body) => {
          if (!abort.signal.aborted) setTitle(storedCaseTitle(parseState(body)?.record ?? null));
        })
        .catch(() => {});
    });
    observer.observe(element);
    return () => { abort.abort(); observer.disconnect(); };
  }, [item, request]);

  return (
    <li ref={container} className="hosted-panel">
      <button type="button" className="button-secondary" aria-pressed={opened}
        onClick={() => onOpen(item.investigation_id)}>
        {title && item.actions.includes("read") ? `Open investigation · ${title}` : `Open investigation ${index + 1}`}
      </button>
      <p>{item.collection_id === "govuk-news" ? "GOV.UK news" : item.collection_id}
        {item.work === "synthetic" ? " · Synthetic demonstration" : null}</p>
    </li>
  );
}

function Investigation({ access, request, writes }: { access: CaseAccess; request: WorkspaceRequest; writes: boolean }) {
  const base = `/investigations/${access.investigation_id}`;
  const [state, setState] = useState<ReturnType<typeof parseState>>(null);
  const [history, setHistory] = useState<ReturnType<typeof parseHistory>>(null);
  const [after, setAfter] = useState(0);
  const [historyError, setHistoryError] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const latest = state?.record ?? null;

  useEffect(() => {
    const abort = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function check() {
      try {
        const value = parseState(await request(base, { signal: abort.signal }));
        if (!value) throw new Error("Invalid investigation");
        if (abort.signal.aborted) return;
        setState(value);
        setError("");
        if (value.pending) timer = setTimeout(check, 2500);
      } catch (error) {
        if (!abort.signal.aborted) {
          setError(workspaceMessage(error));
          setState(null);
        }
      }
    }
    void check();
    return () => { abort.abort(); clearTimeout(timer); };
  }, [base, refresh, request]);

  const latestId = latest?.id;
  useEffect(() => {
    if (!latestId) return;
    const abort = new AbortController();
    request(`${base}/versions?after_sequence=${after}`, { signal: abort.signal })
      .then((body) => {
        if (abort.signal.aborted) return;
        const value = parseHistory(body);
        setHistory(value);
        setHistoryError(!value);
      })
      .catch(() => {
        if (!abort.signal.aborted) {
          setHistory(null);
          setHistoryError(true);
        }
      });
    return () => abort.abort();
  }, [after, base, latestId, refresh, request]);

  const [requests, setRequests] = useState<{ revision: number; view: EvidenceRequestsView } | null>(null);
  const appliedRevision = state?.appliedRevision;
  useEffect(() => {
    if (!latest || appliedRevision === undefined) return;
    const abort = new AbortController();
    request(`${base}/evidence-requests`, { signal: abort.signal })
      .then((body) => {
        if (abort.signal.aborted) return;
        const view = parseEvidenceRequests(body, { recordId: latest.id, version: latest.dossier.version });
        if (view?.appliedRevision === appliedRevision) setRequests({ revision: appliedRevision, view });
      })
      .catch(() => {
        if (!abort.signal.aborted) setRequests({ revision: appliedRevision, view: UNAVAILABLE });
      });
    return () => abort.abort();
  }, [appliedRevision, base, latest, request]);

  const currentRequests = requests && requests.revision === appliedRevision ? requests.view : UNAVAILABLE;
  const openRequests = currentRequests.kind === "available"
    ? currentRequests.requests.filter(({ gap }) => gap !== "resolved") : [];

  return (
    <div className="hosted-panel workspace-card">
      <div className="workspace-toolbar">
        <h3>{storedCaseTitle(latest) ?? "Investigation"}</h3>
        <button className="button-secondary" onClick={() => setRefresh(refresh + 1)}>Check for updates</button>
      </div>
      {access.work === "synthetic" ? <p>Synthetic demonstration</p> : null}
      {error ? <p role="alert">{error}</p> : !state ? <p role="status">Loading investigation…</p> : (
        <>
          <p role="status">
            {latest ? `V${latest.sequence} is current.` : "Waiting for the first publication."}
            {state.pending ? " An accepted update is processing." : null}
          </p>
          {latest && writes && access.actions.includes("invite") ? (
            <InvitationManager base={base} request={request} openRequests={openRequests} />
          ) : null}
          {latest && writes && access.actions.includes("correct") && !state.pending ? (
            <RejectSuggestion key={latest.id} base={base} request={request} revision={state.revision}
              record={latest} onSaved={() => setRefresh((value) => value + 1)} />
          ) : null}
          {latest ? (
            <>
              <h3>Version history</h3>
              {historyError ? <p>The version history is unavailable.</p> : history ? (
                <>
                  <ul className="hosted-versions">
                    {history.items.map((record) => (
                      <li key={record.id}>
                        <button className="button-secondary" aria-pressed={selected === record.id}
                          onClick={() => setSelected(record.id)}>Open V{record.sequence}</button>
                      </li>
                    ))}
                  </ul>
                  {after ? <button className="button-secondary" onClick={() => setAfter(0)}>First versions</button> : null}
                  {history.next !== null ? (
                    <button className="button-secondary" onClick={() => setAfter(history.next ?? 0)}>More versions</button>
                  ) : null}
                </>
              ) : <p>Loading versions…</p>}
              {selected ? (
                <>
                  <button className="button-secondary" onClick={() => setSelected(null)}>Back to current version</button>
                  <HistoricalVersion key={selected} base={base} id={selected} request={request} />
                </>
              ) : <VersionView key={latest.id} base={base} record={latest} view={currentRequests} request={request} />}
            </>
          ) : null}
        </>
      )}
    </div>
  );
}

function HistoricalVersion({ base, id, request }: { base: string; id: string; request: WorkspaceRequest }) {
  const [data, setData] = useState<{ record: VersionRecord; view: EvidenceRequestsView } | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const abort = new AbortController();
    const path = `${base}/versions/${id}`;
    Promise.all([
      request(path, { signal: abort.signal }),
      request(`${path}/evidence-requests`, { signal: abort.signal }).catch(() => null),
    ]).then(([version, body]) => {
      if (abort.signal.aborted) return;
      const record = parseVersion(version);
      if (!record) throw new Error("Invalid saved version");
      const view = parseEvidenceRequests(body, { recordId: record.id, version: record.dossier.version });
      setData({ record, view: view ?? UNAVAILABLE });
    }).catch((error: unknown) => {
      if (!abort.signal.aborted) setError(workspaceMessage(error));
    });
    return () => abort.abort();
  }, [base, id, request]);
  if (error) return <p role="alert">{error}</p>;
  if (!data) return <p role="status">Loading saved version…</p>;
  return <VersionView base={base} request={request} {...data} />;
}

function VersionView({ base, record, view, request }: {
  base: string;
  record: VersionRecord;
  view: EvidenceRequestsView;
  request: WorkspaceRequest;
}) {
  const version = record.dossier.version;
  const path = `${base}/versions/${record.id}/artifacts`;
  return (
    <div className="workspace-card">
      <h3>Version {record.sequence}</h3>
      <p><time dateTime={record.publishedAt}>{formatUtc(record.publishedAt)}</time> · {version.run_status} collection</p>
      <VersionComparison key={record.id} base={base} record={record} request={request} />
      <EvidenceNeeded sequence={record.sequence} hasPreviousVersion={!!record.previousId}
        state={view} sourceHref={({ versionId }) => `#stored-${versionId}`} />
      <section aria-label="Stored sources">
        <h4>Stored sources</h4>
        <ul className="published-list">
          {version.artifacts.map(({ version_id, source_url }) => (
            <li key={version_id} id={`stored-${version_id}`} className="hosted-panel">
              <StoredSource id={version_id} label={source_url} path={path} request={request} />
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

function StoredSource({ id, label, path, request }: { id: string; label: string; path: string; request: WorkspaceRequest }) {
  const [result, setResult] = useState<ArtifactVersion | null>(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);

  async function open() {
    setPending(true);
    setError("");
    try {
      const artifact = parseArtifact(await request(`${path}/${encodeURIComponent(id)}`));
      if (!artifact) throw new Error("Invalid stored source");
      setResult(artifact);
    } catch (error) {
      setError(workspaceMessage(error));
    } finally {
      setPending(false);
    }
  }

  return result ? (
    <>
      <h4>{result.title ?? label}</h4>
      <p className="workspace-source-text">{result.text}</p>
      <button className="button-secondary" onClick={() => setResult(null)}>Close stored text</button>
    </>
  ) : (
    <>
      <p>{label}</p>
      <button className="button-secondary" disabled={pending} onClick={open}>{pending ? "Opening…" : "Read stored text"}</button>
      {error ? <p role="alert">{error}</p> : null}
    </>
  );
}

function InvitationManager({ base, request, openRequests }: {
  base: string;
  request: WorkspaceRequest;
  openRequests: { id: string; title: string }[];
}) {
  const [recipients, setRecipients] = useState<ReturnType<typeof recipientsSchema.parse>["items"]>([]);
  const [requestId, setRequestId] = useState("");
  const requestClosed = !!requestId && !openRequests.some(({ id }) => id === requestId);
  const [issued, setIssued] = useState<ReturnType<typeof invitationSchema.parse> | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function loadRecipients() {
    setPending(true);
    setError("");
    setNotice("");
    try {
      const value = recipientsSchema.parse(await request(`${base}/recipients`));
      setRecipients(value.items);
      if (!value.items.length) setNotice("There are no eligible recipients.");
    } catch (error) {
      setError(workspaceMessage(error));
    } finally {
      setPending(false);
    }
  }

  async function issue(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (requestClosed) return;
    const fields = new FormData(event.currentTarget);
    setPending(true);
    setError("");
    setNotice("");
    try {
      setIssued(invitationSchema.parse(await request(`${base}/invitations`, {
        method: "POST",
        body: JSON.stringify({
          invitation_id: crypto.randomUUID(),
          recipient_principal_id: fields.get("recipient"),
          evidence_request_id: requestId || null,
        }),
      })));
    } catch (error) {
      setError(workspaceMessage(error));
    } finally {
      setPending(false);
    }
  }

  async function revoke() {
    if (!issued) return;
    setPending(true);
    setError("");
    try {
      await request(`${base}/invitations/${issued.invitation_id}`, { method: "DELETE" });
      setIssued(null);
      setNotice("Invitation revoked.");
    } catch (error) {
      setError(workspaceMessage(error));
    } finally {
      setPending(false);
    }
  }

  return (
    <details className="hosted-panel">
      <summary>Manage invitations</summary>
      {recipients.length ? (
        <form onSubmit={issue} className="workspace-form">
          <fieldset disabled={pending}>
            <label htmlFor="invite-recipient" className="field-label">Recipient</label>
            <select id="invite-recipient" name="recipient" className="text-input" defaultValue="" required>
              <option value="">Choose a recipient</option>
              {recipients.map(({ principal_id, label }) => (
                <option key={principal_id} value={principal_id}>{label || principal_id}</option>
              ))}
            </select>
            <label htmlFor="invite-request" className="field-label">Evidence request</label>
            <select id="invite-request" className="text-input" value={requestId}
              onChange={(event) => setRequestId(event.target.value)}>
              <option value="">General contribution</option>
              {requestClosed ? <option value={requestId} disabled>Selected request is no longer available</option> : null}
              {openRequests.map(({ id, title }) => <option key={id} value={id}>{title}</option>)}
            </select>
            <button className="button-primary" type="submit" disabled={requestClosed}>Issue invitation</button>
          </fieldset>
        </form>
      ) : <button className="button-secondary" disabled={pending} onClick={loadRecipients}>Find eligible recipients</button>}
      {issued ? (
        <div className="workspace-card">
          <CopyableInvitation key={issued.invitation_id} label="Invitation code" token={issued.token} />
          <p>Share privately with the named recipient. Expires <time dateTime={issued.expires_at}>{formatUtc(issued.expires_at)}</time>.</p>
          {issued.evidence_request_id ? (
            <p>Share the published request page separately from the invitation code.</p>
          ) : null}
          <button className="button-secondary" disabled={pending} onClick={revoke}>Revoke this invitation</button>
        </div>
      ) : null}
      {notice ? <p role="status">{notice}</p> : null}
      {error ? <p role="alert">{error}</p> : null}
    </details>
  );
}

function RejectSuggestion({ base, request, record, revision, onSaved }: {
  base: string;
  request: WorkspaceRequest;
  record: VersionRecord;
  revision: number;
  onSaved: () => void;
}) {
  const version = record.dossier.version;
  const suggestions = reviewerOptions(record);
  const key = useRef<string | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    setPending(true);
    setError("");
    key.current ??= crypto.randomUUID();
    try {
      await request(`${base}/corrections`, {
        method: "POST",
        body: JSON.stringify({
          action: "reject",
          target_version_record_id: record.id,
          relationship_id: fields.get("suggestion"),
          expected_machine_version_id: version.machine_version_id,
          expected_revision: revision,
          reason: fields.get("reason"),
          idempotency_key: key.current,
        }),
      });
      key.current = null;
      form.reset();
      onSaved();
    } catch (error) {
      setError(workspaceMessage(error));
    } finally {
      setPending(false);
    }
  }

  if (!suggestions.length) return null;
  return (
    <details className="hosted-panel">
      <summary>Review machine suggestions</summary>
      <form className="workspace-form" onSubmit={submit} onChange={() => { key.current = null; }}>
        <fieldset disabled={pending}>
          <label htmlFor="review-suggestion" className="field-label">Machine suggestion</label>
          <select id="review-suggestion" name="suggestion" className="text-input" required defaultValue="">
            <option value="">Choose a suggestion</option>
            {suggestions.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
          </select>
          <label htmlFor="review-reason" className="field-label">Reason for rejection</label>
          <textarea id="review-reason" name="reason" className="textarea-input" required maxLength={2000} />
          <button className="button-primary" type="submit">{pending ? "Recording…" : "Record rejection"}</button>
        </fieldset>
      </form>
      {error ? <p role="alert">{error}</p> : null}
    </details>
  );
}
