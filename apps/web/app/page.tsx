import { randomUUID } from "node:crypto";
import Link from "next/link";

import { SiteHeader } from "@/components/ui";
import {
  DossierGlimpse,
  EditorialArchitecture,
  EditorialHero,
  EditorialWorkflow,
} from "@/components/ui/editorial-home";
import { FIXTURE_SEEDS } from "@/lib/api";
import { getStackStatus, type Check, type CheckState } from "@/lib/stack-status";
import { ReportForm } from "./report-form";

// The status and initial form keys must be fresh on each request.
export const dynamic = "force-dynamic";

const NAV_ITEMS = [
  { label: "Live web investigation", href: "/live-demo" },
  { label: "Try a sample", href: "#try-sample" },
  { label: "How it works", href: "#how-it-works" },
  { label: "Mission & team", href: "/mission" },
] as const;

const HERO_BADGES = [
  { label: "Quotes linked to saved sources", tone: "observed" as const },
  { label: "Observed evidence separated from machine suggestions", tone: "inferred" as const },
  { label: "Every version kept on record", tone: "info" as const },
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
    status: "Available in workspace",
    statusTone: "live",
    title: "Contribute evidence & compare versions",
    body: "See specific calls for missing evidence, add a new source to create the next version, and record reviewer corrections without losing earlier releases.",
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
      <SiteHeader
        navItems={NAV_ITEMS}
        contextLabel="Adopt AI Paris 2026"
        contextTone="info"
      />

      <main id="main" className="home-main">
        <EditorialHero
          kicker="Collective citizen vigilance · Adopt AI Paris 2026"
          lead="Investigate a live public article across the web or explore a fictional case. Compare collected sources, see observed links separately from machine suggestions, and check the limits of the evidence."
          badges={HERO_BADGES}
          primary={{ href: "/live-demo", label: "Investigate a live web article" }}
          secondary={{ href: "#try-sample", label: "Or try a fictional sample" }}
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
              <p className="section-kicker">Interactive sample</p>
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

        <EditorialArchitecture missionHref="/mission" />
      </main>

      <footer className="site-footer">
        <div className="site-footer-inner">
          <div className="footer-brand-col">
            <p className="footer-note">
              <strong>Civiscope</strong> &middot; Synthetic demonstration workspace. Built for Adopt AI Paris 2026
              (Challenge 4).
            </p>
            <nav className="footer-nav" aria-label="Footer">
              <Link href="/#try-sample">Sample cases</Link>
              <Link href="/#how-it-works">How it works</Link>
              <Link href="/#boundaries">What we establish</Link>
              <Link href="/mission">Mission &amp; team</Link>
            </nav>
          </div>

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
