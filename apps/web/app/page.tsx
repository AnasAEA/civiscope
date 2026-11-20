import { randomUUID } from "node:crypto";

import { SiteHeader } from "@/components/ui";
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
    status: "In progress",
    statusTone: "progress",
    title: "Gather and compare sources",
    body: "Collect permitted linked pages, keep observed links separate from machine suggestions, and surface date conflicts or skipped pages in the evidence dossier.",
  },
  {
    number: "03",
    status: "Planned",
    statusTone: "planned",
    title: "Update with human review",
    body: "Track new evidence through versioned diffs and let reviewers reject wrong connections. Volume and similarity never decide truth.",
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
        {/* First viewport: editorial newsroom composition */}
        <section className="hero" aria-labelledby="hero-heading">
          <div className="hero-copy">
            <h1 id="hero-heading" className="hero-title">
              Go beyond the headline. Follow the evidence.
            </h1>
            <p className="hero-lead">
              Explore how sources connect, compare what they actually say, and see how new evidence
              changes an investigation.
            </p>
            <div className="hero-actions">
              <a href="#try-sample" className="button-primary">
                Explore a sample case
              </a>
              <a href="#how-it-works" className="hero-secondary-link">
                How Civiscope works
              </a>
            </div>
          </div>

          {/* Clear 3-second visual story: 1 submitted link -> what Civiscope finds automatically */}
          <figure
            className="dossier-glimpse"
            aria-label="Fictional example of what Civiscope finds from one submitted article"
          >
            <figcaption className="dossier-glimpse-bar">
              <span className="dossier-glimpse-case">Example investigation</span>
              <span className="dossier-glimpse-tag">Fictional case</span>
            </figcaption>

            <div className="story-flow">
              <div className="story-input">
                <span className="story-step-label">1. You submit one link</span>
                <p className="story-headline">
                  “Urgent: Chem-Industrie dumps toxic blue sludge into local river”
                </p>
                <span className="story-meta">Declared date: 2 Dec 2026</span>
              </div>

              <div className="story-connector" aria-hidden="true">
                <span className="story-connector-line" />
                <span className="story-connector-text">Civiscope surfaces</span>
                <span className="story-connector-line" />
              </div>

              <ul className="story-findings">
                <li className="story-finding story-finding--amber">
                  <div className="story-finding-head">
                    <strong>Similar wording, conflicting declared date</strong>
                    <span className="story-date story-date--amber">2 Dec 2024</span>
                  </div>
                  <p className="story-finding-body">
                    Another page carries nearly identical text with a 2024 declared date instead of
                    2026 — a conflict to inspect, not proof of which came first.
                  </p>
                </li>

                <li className="story-finding story-finding--teal">
                  <div className="story-finding-head">
                    <strong>Linked official denial</strong>
                    <span className="story-date story-date--teal">2 Dec 2026</span>
                  </div>
                  <p className="story-finding-body">
                    Chem-Industrie links back to the article and states the spill was harmless food
                    dye.
                  </p>
                </li>
              </ul>
            </div>

            <div className="dossier-glimpse-foot">
              <p className="dossier-glimpse-caveat">
                Fictional example (<span lang="fr">Boue bleue toxique</span>). Civiscope surfaces
                connected sources and date conflicts; it never declares what is true or which page
                came first.
              </p>
            </div>
          </figure>
        </section>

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

        {/* Newspaper-column editorial workflow */}
        <section id="how-it-works" className="editorial-section" aria-labelledby="how-heading">
          <div className="editorial-header-row">
            <h2 id="how-heading" className="section-heading">
              How Civiscope works
            </h2>
            <p className="section-body">
              Observations, machine suggestions, and human assessments stay separate at every step.
            </p>
          </div>

          <ol className="editorial-columns">
            {STEPS.map((step) => (
              <li key={step.number} className="editorial-col">
                <div className="step-meta">
                  <span className="step-number">{step.number}</span>
                  <span className={`step-status step-status--${step.statusTone}`}>
                    {step.status}
                  </span>
                </div>
                <h3 className="step-title">{step.title}</h3>
                <p className="step-body">{step.body}</p>
              </li>
            ))}
          </ol>
        </section>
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
