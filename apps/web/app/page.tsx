import { randomUUID } from "node:crypto";

import { SiteHeader } from "@/components/ui";
import { DossierGlimpse, EditorialHero, EditorialWorkflow } from "@/components/ui/editorial-home";
import { FIXTURE_SEEDS } from "@/lib/api";
import { getStackStatus, type Check, type CheckState } from "@/lib/stack-status";
import { ReportForm } from "./report-form";

// The status and initial form keys must be fresh on each request.
export const dynamic = "force-dynamic";

const NAV_ITEMS = [
  { label: "Try a sample", href: "#try-sample" },
  { label: "How it works", href: "#how-it-works" },
] as const;

const STATE_LABELS: Record<CheckState, string> = {
  ok: "OK",
  failed: "Unavailable",
  unknown: "Not checked",
};

const STEPS = [
  {
    number: "01",
    status: "Available now",
    statusTone: "live",
    title: "Start from a single link",
    body: "Submit a supported demo article and receive a private receipt tied to your browser. No account required.",
  },
  {
    number: "02",
    status: "Available in demo",
    statusTone: "live",
    title: "Gather and compare sources",
    body: "Collect linked pages within the supported fictional cases, compare their text and dates, and see which sources the run could not cover.",
  },
  {
    number: "03",
    status: "Planned",
    statusTone: "planned",
    title: "Update with human review",
    body: "A future workflow would let reviewers inspect changes between versions and correct mistaken connections.",
  },
] as const;

function StatusRow({ id, label, check }: { id: string; label: string; check: Check }) {
  return (
    <div className="diag-row">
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
    <div className="page-shell">
      <SiteHeader navItems={NAV_ITEMS} />

      <main className="home-main">
        <EditorialHero
          lead="Explore a fictional case. Compare collected sources, see observed links separately from machine suggestions, and check the limits of the evidence."
          primary={{ href: "#try-sample", label: "Explore a sample case" }}
          preview={
            <DossierGlimpse
              label="Fictional example of what Civiscope finds from one submitted article"
              caption="Example investigation"
              tag="Fictional case"
              source={{
                label: "1. You submit one link",
                headline: "“Urgent: Chem-Industrie dumps toxic blue sludge into local river”",
                meta: "Declared date: 2 Dec 2026",
              }}
              findings={[
                {
                  tone: "amber",
                  title: "Similar wording, conflicting declared date",
                  label: "2 Dec 2024",
                  body: "Another page carries nearly identical text with a 2024 declared date instead of 2026 — a conflict to inspect, not proof of which came first.",
                },
                {
                  tone: "teal",
                  title: "Linked official denial",
                  label: "2 Dec 2026",
                  body: "Chem-Industrie links back to the article and states the spill was harmless food dye.",
                },
              ]}
              footer={
                <>
                  Fictional example (<span lang="fr">Boue bleue toxique</span>). Civiscope surfaces
                  connected sources and date conflicts; it never declares what is true or which page
                  came first.
                </>
              }
            />
          }
        />

        {/* Simplified demo submission */}
        <section id="try-sample" className="editorial-section" aria-labelledby="try-heading">
          <div className="editorial-split">
            <div className="editorial-intro">
              <h2 id="try-heading" className="section-heading">
                Explore a sample case
              </h2>
              <p className="section-body">
                Pick one of our two fictional news stories to run an automated collection and open
                its private receipt.
              </p>
            </div>

            <div className="sample-sheet">
              <ReportForm
                seeds={FIXTURE_SEEDS}
                initialSessionRef={initialSessionRef}
                initialIdempotencyKey={initialIdempotencyKey}
              />
            </div>
          </div>
        </section>

        <EditorialWorkflow
          description="The demo keeps observed links separate from machine suggestions."
          steps={STEPS}
        />
      </main>

      <footer className="site-footer">
        <div className="site-footer-inner">
          <p className="footer-note">Civiscope &middot; Synthetic demonstration workspace.</p>

          <details className="footer-diagnostics">
            <summary>System status</summary>
            <dl className="diag-list">
              <StatusRow
                id="web"
                label="Web app"
                check={{ state: "ok", detail: "Rendered on the server." }}
              />
              <StatusRow id="api" label="API" check={api} />
              <StatusRow id="database" label="Database" check={database} />
            </dl>
          </details>
        </div>
      </footer>
    </div>
  );
}
