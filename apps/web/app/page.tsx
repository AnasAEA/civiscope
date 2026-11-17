import { randomUUID } from "node:crypto";

import { FIXTURE_SEEDS } from "@/lib/api";
import { getStackStatus, type Check, type CheckState } from "@/lib/stack-status";
import { ReportForm } from "./report-form";

// The status and initial form keys must be fresh on each request.
export const dynamic = "force-dynamic";

const STATE_LABELS: Record<CheckState, string> = {
  ok: "OK",
  failed: "Failed",
  unknown: "Unknown",
};

const GROUND_RULES = [
  "Report volume can raise review priority. It never establishes truth.",
  "Content similarity and timing are not proof of coordination.",
  "LLM output is not evidence. Every claim traces back to an inspectable source.",
  "Machine findings can appear automatically. Endorsed assessments require human review.",
];

function StatusRow({ id, label, check }: { id: string; label: string; check: Check }) {
  return (
    <div className="status-row">
      <dt>{label}</dt>
      <dd data-check={id} data-state={check.state}>
        <span className="state">{STATE_LABELS[check.state]}</span>
        <span className="detail">{check.detail}</span>
      </dd>
    </div>
  );
}

export default async function HomePage() {
  const { api, database } = await getStackStatus();
  const initialSessionRef = randomUUID();
  const initialIdempotencyKey = randomUUID();

  return (
    <main>
      <header className="masthead">
        <p className="wordmark">
          Civi<span>scope</span>
        </p>
        <p className="badge">Local fixture checkpoint</p>
      </header>

      <h1>From scattered citizen observations to evidence-backed investigations.</h1>
      <p className="lead">
        Submit a registered synthetic article URL to start bounded collection and automated passage
        retrieval, then track your run through its private receipt.
      </p>

      <section aria-labelledby="submit-heading">
        <h2 id="submit-heading">Submit a report</h2>
        <ReportForm
          seeds={FIXTURE_SEEDS}
          initialSessionRef={initialSessionRef}
          initialIdempotencyKey={initialIdempotencyKey}
        />
      </section>

      <section aria-labelledby="status-heading">
        <h2 id="status-heading">Stack status</h2>
        <dl className="status">
          <StatusRow
            id="web"
            label="Web server"
            check={{ state: "ok", detail: "This page was rendered on the server." }}
          />
          <StatusRow id="api" label="API liveness" check={api} />
          <StatusRow id="database" label="Database readiness" check={database} />
        </dl>
        <p className="note">Checked by the server on each page load. Reload to check again.</p>
      </section>

      <section aria-labelledby="rules-heading">
        <h2 id="rules-heading">Ground rules</h2>
        <ul className="rules">
          {GROUND_RULES.map((rule) => (
            <li key={rule}>{rule}</li>
          ))}
        </ul>
      </section>
    </main>
  );
}
