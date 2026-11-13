import { getStackStatus, type Check, type CheckState } from "@/lib/stack-status";

// The status must reflect the running stack, so this page is rendered per request.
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

  return (
    <main>
      <header className="masthead">
        <p className="wordmark">
          Civi<span>scope</span>
        </p>
        <p className="badge">Development skeleton</p>
      </header>

      <h1>From scattered citizen observations to evidence-backed investigations.</h1>
      <p className="lead">
        Civiscope is our project for Challenge 4 of the Adopt AI 2026 Disinformation and Democratic
        Sovereignty Hackathon. Our working direction is automatic collection and analysis extended by
        citizen observations. The investigation engine is not implemented yet. This page only checks
        the development stack and collects no reports or source material.
      </p>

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
