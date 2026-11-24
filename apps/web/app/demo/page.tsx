import { randomUUID } from "node:crypto";
import Link from "next/link";

import { ActionBar, StatePanel, StatusBadge } from "@/components/ui";
import {
  getDemoCorrections,
  getDemoCurrentEvidenceRequests,
  getDemoHistory,
  getDemoState,
  type DemoCorrection,
  type DemoVersion,
} from "@/lib/demo-api";
import { demoRole, requireLocalDemo } from "@/lib/demo-session";
import type { EvidenceRequestsView } from "@/lib/evidence-requests";
import { formatUtc } from "@/lib/investigation";

import { signOut } from "./actions";
import { EvidenceNeeded } from "./evidence-needed";
import { InvitationForm, ReviewForm, SignInForm } from "./forms";
import { PollPublication } from "./poll-publication";
import { DemoError, PublishedDossier, relationshipLabel, versionHref } from "./presentation";

const TITLE = "Boue bleue toxique";

function History({ records, current, next, after }: {
  records: DemoVersion[];
  current: DemoVersion | null;
  next: number | null;
  after: number;
}) {
  return (
    <section id="history" className="demo-section">
      <h2>Publication history</h2>
      {records.length === 0 ? <p>No publications on this page.</p> : (
        <ol className="demo-history">
          {[...records].reverse().map((record) => (
            <li key={record.id}>
              <div>
                <Link href={versionHref(record.id)} className="quote-link">Open V{record.sequence}</Link>
                {current?.id === record.id ? <StatusBadge label="Latest" tone="info" /> : null}
              </div>
              <p>
                <time dateTime={record.publishedAt}>{formatUtc(record.publishedAt)}</time>
                {" · "}{record.dossier.version.artifacts.length} stored sources
              </p>
              {record.changes ? (
                <Link href={`${versionHref(record.id)}#difference`} className="quote-link">
                  Compare V{record.sequence - 1} ↔ V{record.sequence}
                </Link>
              ) : <p>First publication from the fictional seed report.</p>}
            </li>
          ))}
        </ol>
      )}
      {after > 0 ? <Link href="/demo#history" className="back-link">First publications</Link> : null}
      {next !== null ? <Link href={`/demo?after=${next}#history`} className="back-link">More publications</Link> : null}
    </section>
  );
}

function CorrectionLog({ events, current, appliedRevision, activeIds, reviewerId }: {
  events: DemoCorrection[];
  current: DemoVersion | null;
  appliedRevision: number;
  activeIds: string[];
  reviewerId: string;
}) {
  return (
    <section id="corrections" className="demo-section">
      <h2>Human corrections</h2>
      <p>A local reviewer can remove a machine suggestion from the findings. The decision is a review judgment. The sources and earlier versions remain available.</p>
      {events.length === 0 ? <p className="field-hint">No corrections recorded.</p> : (
        <ol className="demo-history" aria-label="Recorded corrections">
          {events.map((event) => {
            const stillActive = activeIds.includes(event.id);
            const suppressed = current?.dossier.version.suppressed_by_correction.includes(event.relationshipId);
            const pending = event.revision > appliedRevision;
            const status = pending ? "Awaiting publication" : stillActive && suppressed
              ? `Applied in V${current?.sequence}` : "Processed";
            return (
              <li key={event.id}>
                <div>
                  <strong>{event.action === "reject" ? "Suggestion rejected" : event.action === "withdraw" ? "Correction withdrawn" : "Correction superseded"}</strong>
                  <StatusBadge label={status} tone={pending ? "warn" : "info"} />
                </div>
                <p>{event.reason}</p>
                <p>
                  {event.authorId === reviewerId ? "Local reviewer" : `Reviewer ${event.authorId}`}
                  {" · "}<time dateTime={event.createdAt}>{formatUtc(event.createdAt)}</time>
                </p>
                <Link href={versionHref(event.targetId)} className="quote-link">Inspect the reviewed publication</Link>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}

export default async function DemoPage({ searchParams }: PageProps<"/demo">) {
  const config = await requireLocalDemo();
  const role = await demoRole(config);
  if (!role) {
    return (
      <>
        <h1>{TITLE}</h1>
        <p>A fictional investigation into how a claim about blue sludge circulated across several publications.</p>
        <section className="demo-section">
          <h2>Open the local investigation</h2>
          <p>Use the manager or reviewer code from the demo operator.</p>
          <SignInForm />
        </section>
        <Link href="/demo/contribute" className="quote-link">I have a contribution invitation</Link>
      </>
    );
  }

  const { after: cursor } = await searchParams;
  const after = typeof cursor === "string" && /^\d+$/.test(cursor) && Number.isSafeInteger(Number(cursor))
    ? Number(cursor) : 0;
  const token = config.bundle.principals[role].credential;
  const [state, history, corrections] = await Promise.all([
    getDemoState(config, token),
    getDemoHistory(config, token, after),
    getDemoCorrections(config, token),
  ]);
  const evidenceRequests: EvidenceRequestsView = state.ok && state.data.record
    ? await getDemoCurrentEvidenceRequests(config, token, state.data.record).then((res) =>
        res.ok ? res.data : { kind: "unavailable" }
      )
    : { kind: "unavailable" };
  const openRequests = evidenceRequests.kind === "available"
    ? evidenceRequests.requests
        .filter((item) => item.gap !== "resolved")
        .map(({ id, title }) => ({ id, title }))
    : [];

  return (
    <>
      <div className="demo-title">
        <div>
          <StatusBadge label={role === "manager" ? "Invitation manager" : "Local reviewer"} tone="info" />
          <h1>{TITLE}</h1>
          <p>How did the fictional claim about blue sludge circulate?</p>
        </div>
        <form action={signOut}><button className="button-secondary">Sign out</button></form>
      </div>
      {!state.ok ? <><DemoError {...state} /><a href="/demo" className="back-link">Check again</a></> : (
        <>
          <section className="demo-section" aria-labelledby="publication">
            <div className="demo-title">
              <div aria-live="polite">
                <h2 id="publication">{state.data.record ? `V${state.data.record.sequence} published` : "Waiting for the first publication"}</h2>
                {state.data.record ? (
                  <time dateTime={state.data.record.publishedAt}>{formatUtc(state.data.record.publishedAt)}</time>
                ) : null}
              </div>
              <PollPublication pending={state.data.pending} />
            </div>
            {state.data.pending ? (
              <StatePanel kind="loading" title="Processing an accepted update"
                description={state.data.record
                  ? `V${state.data.record.sequence} remains current while the worker processes the update.`
                  : "The worker is collecting the initial fictional report and preparing the dossier."} />
            ) : null}
          </section>
          {state.data.record ? (
            <EvidenceNeeded
              key={`${state.data.record.id}:${state.data.appliedRevision}`}
              record={state.data.record}
              state={evidenceRequests}
              canPrepare={role === "manager"}
            />
          ) : null}
          {role === "manager" && state.data.record ? (
            <ActionBar heading="Invite a second citizen"
              note="The invitation is bound to the demo’s second citizen. A person holding the code can submit under that attribution. Check for updates after they send a source.">
              <div id="contribution-invitation">
                <InvitationForm
                  key={`${state.data.record.id}:${state.data.appliedRevision}`}
                  requests={openRequests}
                />
              </div>
            </ActionBar>
          ) : null}
          {history.ok ? (
            <History records={history.data.items.filter((record) => record.sequence <= (state.data.record?.sequence ?? 0))}
              current={state.data.record} next={history.data.next} after={after} />
          ) : <DemoError {...history} />}
          {corrections.ok ? (
            <CorrectionLog events={corrections.data.filter((event) => event.revision <= state.data.revision)}
              current={state.data.record} appliedRevision={state.data.appliedRevision}
              activeIds={state.data.activeCorrections} reviewerId={config.bundle.principals.reviewer.id} />
          ) : <DemoError {...corrections} />}
          {role === "reviewer" && state.data.record && !state.data.pending ? (
            <ReviewSection key={state.data.record.id} record={state.data.record} revision={state.data.revision} />
          ) : null}
          {state.data.record ? <PublishedDossier config={config} token={token} record={state.data.record} /> : null}
        </>
      )}
    </>
  );
}

function ReviewSection({ record, revision }: { record: DemoVersion; revision: number }) {
  const { version } = record.dossier;
  const suggestions = version.relationships.flatMap((relationship, index) =>
    relationship.basis === "machine_inferred"
      ? [{ id: record.relationshipIds[index], label: relationshipLabel(record, index) }]
      : []
  );
  if (suggestions.length === 0) {
    return null;
  }
  return (
    <details className="demo-section demo-review">
      <summary>Reject a machine suggestion in V{record.sequence}</summary>
      <p><a href="#suggestions-heading" className="quote-link">Read the machine suggestions and supporting excerpts</a> before recording a reason.</p>
      <ReviewForm recordId={record.id} machineVersionId={version.machine_version_id} revision={revision}
        initialKey={randomUUID()} suggestions={suggestions} />
    </details>
  );
}
