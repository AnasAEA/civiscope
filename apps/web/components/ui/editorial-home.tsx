import Link from "next/link";
import type { ReactNode } from "react";

import { StatusBadge } from "./status-badge";

export function EditorialHero({ lead, primary, secondary, kicker, badges, preview }: {
  lead: string;
  primary: { href: string; label: string };
  secondary?: { href: string; label: string };
  kicker?: string;
  badges?: readonly { label: string; tone?: "neutral" | "info" | "ok" | "warn" | "observed" | "inferred" }[];
  preview: ReactNode;
}) {
  return (
    <section className="hero" aria-labelledby="hero-heading">
      <div className="hero-copy">
        {kicker ? <p className="hero-kicker">{kicker}</p> : null}
        <h1 id="hero-heading" className="hero-title">
          Go beyond the headline. Follow the evidence.
        </h1>
        <p className="hero-lead">{lead}</p>
        {badges && badges.length > 0 ? (
          <div className="hero-badges" aria-label="Investigation guarantees">
            {badges.map((item) => (
              <StatusBadge key={item.label} label={item.label} tone={item.tone ?? "neutral"} />
            ))}
          </div>
        ) : null}
        <div className="hero-actions">
          <a href={primary.href} className="button-primary">{primary.label}</a>
          <a href={secondary?.href ?? "#how-it-works"} className="hero-secondary-link">
            {secondary?.label ?? "How Civiscope works"}
          </a>
        </div>
      </div>
      {preview}
    </section>
  );
}

type GlimpseFinding = {
  tone: "amber" | "teal";
  title: string;
  label: string;
  body: string;
};

export function DossierGlimpse({ label, caption, tag, source, findings, footer }: {
  label: string;
  caption: string;
  tag: string;
  source: { label: string; headline: ReactNode; meta: string };
  findings: readonly GlimpseFinding[];
  footer: ReactNode;
}) {
  return (
    <figure className="dossier-glimpse" aria-label={label}>
      <figcaption className="dossier-glimpse-bar">
        <span className="dossier-glimpse-case">{caption}</span>
        <span className="dossier-glimpse-tag">{tag}</span>
      </figcaption>
      <div className="story-flow">
        <div className="story-input">
          <span className="story-step-label">{source.label}</span>
          <p className="story-headline">{source.headline}</p>
          <span className="story-meta">{source.meta}</span>
        </div>
        {findings.length > 0 && (
          <>
            <div className="story-connector" aria-hidden="true">
              <span className="story-connector-line" />
              <span className="story-connector-text">Civiscope surfaces</span>
              <span className="story-connector-line" />
            </div>
            <ul className="story-findings">
              {findings.map((finding) => (
                <li className={`story-finding story-finding--${finding.tone}`} key={finding.tone}>
                  <div className="story-finding-head">
                    <strong>{finding.title}</strong>
                    <span className={`story-date story-date--${finding.tone}`}>{finding.label}</span>
                  </div>
                  <p className="story-finding-body">{finding.body}</p>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
      <div className="dossier-glimpse-foot">
        <p className="dossier-glimpse-caveat">{footer}</p>
      </div>
    </figure>
  );
}

type EditorialStep = {
  number: string;
  title: string;
  body: string;
  status?: string;
  statusTone?: "live" | "progress" | "planned";
};

export function EditorialWorkflow({ description, steps }: {
  description: string;
  steps: readonly EditorialStep[];
}) {
  return (
    <section id="how-it-works" className="editorial-section" aria-labelledby="how-heading">
      <div className="editorial-header-row">
        <h2 id="how-heading" className="section-heading">How Civiscope works</h2>
        <p className="section-body">{description}</p>
      </div>
      <ol className="editorial-columns">
        {steps.map((step) => (
          <li key={step.number} className="editorial-col">
            <div className="step-meta">
              <span className="step-number">{step.number}</span>
              {step.status && (
                <span className={`step-status step-status--${step.statusTone}`}>{step.status}</span>
              )}
            </div>
            <h3 className="step-title">{step.title}</h3>
            <p className="step-body">{step.body}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}

const STATEMENT_KINDS = [
  {
    badge: "Observed",
    tone: "observed" as const,
    title: "What a source directly links to or repeats",
    summary: "A real link from one page to another, or a paragraph that appears word-for-word in more than one article.",
    rule: "You can click any quote to read it inside the saved copy of the page and see when that copy was collected.",
  },
  {
    badge: "Machine suggestion",
    tone: "inferred" as const,
    title: "Passages worth reading side by side",
    summary: "Automatic text comparison highlights articles that discuss the same subject or use similar phrasing so you do not have to find them all by hand.",
    rule: "Suggestions are starting points for reading, never proof that two sources agree or worked together.",
  },
  {
    badge: "Human review",
    tone: "warn" as const,
    title: "Corrections that stay on the record",
    summary: "When an automatic suggestion is misleading, a reviewer can remove it from the findings and explain why, without erasing the original article.",
    rule: "Each update publishes a new release and keeps earlier versions available so anyone can see what changed.",
  },
] as const;

const DIFFERENTIATION_ROWS = [
  {
    aspect: "What you read",
    conventional: "A final verdict or summary written after closed-door research.",
    civiscope: "A public dossier where every claim opens the exact quoted passage in the saved source.",
  },
  {
    aspect: "When new facts appear",
    conventional: "A static article that rarely shows how the story evolved over time.",
    civiscope: "Numbered releases (V1, V2, V3) with a clear comparison of what was added, changed, or corrected.",
  },
  {
    aspect: "How citizens take part",
    conventional: "People send a tip into a form and rarely see whether or how it helped.",
    civiscope: "Each dossier lists specific missing pieces, such as an original report or an earlier date, so contributors know what evidence is needed.",
  },
  {
    aspect: "How uncertainty is handled",
    conventional: "Single ratings that can make an incomplete picture look settled.",
    civiscope: "Direct links, automatic suggestions, and open questions stay clearly separated on the page.",
  },
] as const;

const ESTABLISH_CAN = [
  "Whether one collected page directly links to another, and the exact words used for the link.",
  "Whether two pages share the exact same passage word-for-word.",
  "When Civiscope saved a copy of a page versus the publication date claimed by the publisher.",
  "Which linked pages could not be reached or fell outside the sources checked in that run.",
  "What changed between two published versions of an investigation, including human corrections.",
] as const;

const ESTABLISH_CANNOT = [
  "Whether a contested story is ultimately true or false.",
  "Who wrote a passage first when two pages claim different publication dates.",
  "Whether similar wording comes from a coordinated campaign rather than normal news syndication.",
  "Complete coverage of the web: every investigation only checks a defined set of public sources.",
  "Automatic accusations: ten people reporting the same link does not make a claim more credible.",
] as const;

export function EditorialArchitecture({ missionHref = "/mission" }: { missionHref?: string }) {
  return (
    <>
      <section id="evidence-discipline" className="editorial-section" aria-labelledby="discipline-heading">
        <div className="editorial-header-row">
          <div>
            <p className="section-kicker">Clarity of evidence</p>
            <h2 id="discipline-heading" className="section-heading">
              Three kinds of statement, never blurred
            </h2>
          </div>
          <p className="section-body editorial-lead-limit">
            When a story spreads across regional outlets, reprints, and official replies, it is easy to lose track of
            where a claim started. Civiscope keeps what was directly seen separate from what software suggested and what a
            reviewer corrected.
          </p>
        </div>

        <div className="statement-grid">
          {STATEMENT_KINDS.map((item) => (
            <article key={item.badge} className={`statement-card statement-card--${item.tone}`}>
              <div className="statement-card-head">
                <StatusBadge label={item.badge} tone={item.tone} />
              </div>
              <h3 className="statement-card-title">{item.title}</h3>
              <p className="statement-card-body">{item.summary}</p>
              <p className="statement-card-rule">{item.rule}</p>
            </article>
          ))}
        </div>
      </section>

      <section id="differentiation" className="editorial-section" aria-labelledby="diff-heading">
        <div className="editorial-split">
          <div className="editorial-intro">
            <p className="section-kicker">Why Civiscope is different</p>
            <h2 id="diff-heading" className="section-heading">
              Built to show the evidence trail, not to hand down verdicts
            </h2>
            <p className="section-body">
              Most fact-checking sites ask you to trust a final summary. Civiscope helps citizens, journalists, and
              researchers inspect the sources themselves, see what is still missing, and follow how an investigation develops.
            </p>
            <p className="section-link-row">
              <Link href={missionHref} className="hero-secondary-link">
                Read our mission &amp; how participation works →
              </Link>
            </p>
          </div>

          <div className="comparison-table-wrap">
            <table className="comparison-table">
              <thead>
                <tr>
                  <th scope="col">In practice</th>
                  <th scope="col">Conventional fact-checking</th>
                  <th scope="col">Civiscope</th>
                </tr>
              </thead>
              <tbody>
                {DIFFERENTIATION_ROWS.map((row) => (
                  <tr key={row.aspect}>
                    <th scope="row">{row.aspect}</th>
                    <td>{row.conventional}</td>
                    <td className="comparison-highlight">{row.civiscope}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </section>

      <section id="boundaries" className="editorial-section" aria-labelledby="boundaries-heading">
        <div className="editorial-header-row">
          <div>
            <p className="section-kicker">Honest limits</p>
            <h2 id="boundaries-heading" className="section-heading">
              What Civiscope can and cannot establish
            </h2>
          </div>
          <p className="section-body editorial-lead-limit">
            A trustworthy civic tool must be as clear about what it does not know as what it found. Every dossier shows
            the boundaries of its search alongside the collected sources.
          </p>
        </div>

        <div className="boundary-grid">
          <article className="boundary-panel boundary-panel--can">
            <div className="boundary-panel-head">
              <StatusBadge label="Shown in the dossier" tone="ok" />
              <h3>What an investigation can show</h3>
            </div>
            <ul className="boundary-list">
              {ESTABLISH_CAN.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </article>

          <article className="boundary-panel boundary-panel--cannot">
            <div className="boundary-panel-head">
              <StatusBadge label="Requires human judgment" tone="warn" />
              <h3>What software never decides</h3>
            </div>
            <ul className="boundary-list">
              {ESTABLISH_CANNOT.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </article>
        </div>
      </section>
    </>
  );
}

const TEAM_MEMBERS = [
  {
    initials: "AA",
    name: "Anas Ait El Hadj",
    academic: "Grenoble INP, Ensimag",
  },
  {
    initials: "SC",
    name: "Salah Eddine Chahma",
    academic: "Grenoble INP, Ensimag",
  },
  {
    initials: "AE",
    name: "Abdel Kader El Houssami",
    academic: "Grenoble INP, Ensimag",
  },
  {
    initials: "IE",
    name: "Ilias El Marzouki",
    academic: "Grenoble INP, Ensimag",
  },
] as const;

const LIFECYCLE_STAGES = [
  {
    step: "Step 1",
    title: "A question starts from one source",
    detail:
      "You encounter an article or public report that raises questions. Starting from that single link, Civiscope gathers the page and follows links to related public documents within a clear, pre-defined scope.",
  },
  {
    step: "Step 2",
    title: "Comparing passages and dates",
    detail:
      "Civiscope saves a dated copy of each page so quotes cannot shift if a page is edited later. It highlights direct links and repeated paragraphs, and flags passages on the same topic for readers to compare.",
  },
  {
    step: "Step 3",
    title: "Showing what is still missing",
    detail:
      "No automatic search sees everything. When a linked document could not be reached, two pages claim conflicting dates, or every source comes from a single publisher, the dossier turns that gap into a specific call for evidence.",
  },
  {
    step: "Step 4",
    title: "Citizens contribute missing evidence",
    detail:
      "Instead of voting on whether a story is true, invited contributors can supply a missing primary document or an independent source. Civiscope folds the new material into the next version of the dossier.",
  },
  {
    step: "Step 5",
    title: "Reviewers refine findings without erasing history",
    detail:
      "If an automatic suggestion connects two unrelated passages, a reviewer can remove that connection and record the reason. Earlier versions stay readable, and anyone can compare what changed from one release to the next.",
  },
] as const;

export function MissionPageContent({
  primaryCta,
  secondaryCta,
}: {
  primaryCta: { href: string; label: string };
  secondaryCta: { href: string; label: string };
}) {
  return (
    <div className="mission-stack">
      <header className="mission-hero" aria-labelledby="mission-title">
        <div className="mission-hero-badges">
          <StatusBadge label="Adopt AI Paris 2026 · Challenge 4" tone="info" />
          <StatusBadge label="Grand Palais · 2–4 December 2026" tone="neutral" />
        </div>
        <h1 id="mission-title" className="mission-title">
          Turning scattered public questions into shared, verifiable investigations
        </h1>
        <p className="mission-lead">
          You encounter information that raises questions. Civiscope helps you examine the sources, discover what is
          missing, and contribute evidence. Other citizens and reviewers can build on that work, and everyone can follow
          how the investigation evolves.
        </p>
        <div className="hero-actions">
          <Link href={primaryCta.href} className="button-primary">
            {primaryCta.label}
          </Link>
          <Link href={secondaryCta.href} className="hero-secondary-link">
            {secondaryCta.label}
          </Link>
        </div>
      </header>

      <section className="editorial-section" aria-labelledby="problem-heading">
        <div className="editorial-split">
          <div className="editorial-intro">
            <p className="section-kicker">The problem we address</p>
            <h2 id="problem-heading" className="section-heading">
              Why public vigilance breaks down between headlines
            </h2>
            <p className="section-body">
              When a controversial claim circulates across local outlets, reprints, and official announcements, readers are
              often left to choose between trusting a brief summary or piecing together dozens of tabs on their own.
            </p>
          </div>

          <div className="mission-cards-grid">
            <article className="mission-card">
              <h3>Scattered traces</h3>
              <p>
                Reprints drop original dates, links break, and official responses appear days later on different websites.
                Without saved snapshots, it is hard to verify what a source actually said at the time.
              </p>
            </article>
            <article className="mission-card">
              <h3>Repetition looks like confirmation</h3>
              <p>
                Ten articles repeating the same paragraph can feel like ten independent sources. Comparing exact wording
                reveals when several outlets are echoing a single account.
              </p>
            </article>
            <article className="mission-card">
              <h3>Summaries without sources</h3>
              <p>
                Automatic summaries often blend documented facts with guesswork. Civiscope never asks you to trust an AI
                summary: every connection opens the exact quoted passage in the saved document.
              </p>
            </article>
            <article className="mission-card">
              <h3>Resisting noise and manipulation</h3>
              <p>
                A lasting citizen network cannot be steered by whoever submits the most reports. In Civiscope, duplicate
                submissions do not give a claim more weight, and every correction carries a clear reason.
              </p>
            </article>
          </div>
        </div>
      </section>

      <section id="lifecycle" className="editorial-section" aria-labelledby="lifecycle-heading">
        <div className="editorial-header-row">
          <div>
            <p className="section-kicker">From one link to a living dossier</p>
            <h2 id="lifecycle-heading" className="section-heading">
              How reports become investigations
            </h2>
          </div>
          <p className="section-body editorial-lead-limit">
            Software handles the repetitive work of gathering public pages and comparing passages, freeing citizens and
            reviewers to focus on missing context and sound judgment.
          </p>
        </div>

        <ol className="lifecycle-list">
          {LIFECYCLE_STAGES.map((stage) => (
            <li key={stage.step} className="lifecycle-item">
              <div className="lifecycle-step">
                <span className="step-number">{stage.step}</span>
              </div>
              <div className="lifecycle-body">
                <h3>{stage.title}</h3>
                <p>{stage.detail}</p>
              </div>
            </li>
          ))}
        </ol>
      </section>

      <section id="participation" className="editorial-section" aria-labelledby="participation-heading">
        <div className="editorial-split">
          <div className="editorial-intro">
            <p className="section-kicker">Collective participation</p>
            <h2 id="participation-heading" className="section-heading">
              How citizens and reviewers build on each other’s work
            </h2>
            <p className="section-body">
              An automated search only finds what is linked within its starting scope. Collective vigilance matters because
              local residents, domain readers, and journalists often know where the missing piece of evidence lives.
            </p>
          </div>

          <div className="participation-panels">
            <article className="mission-card">
              <div className="mission-card-head">
                <StatusBadge label="Focused calls for evidence" tone="info" />
                <h3>Specific questions instead of opinion polls</h3>
              </div>
              <p>
                Rather than asking visitors to vote on a headline, a dossier highlights concrete gaps: a referenced report
                that could not be retrieved, a two-year discrepancy in publication dates, or the need for an independent
                source outside the original publisher.
              </p>
            </article>

            <article className="mission-card">
              <div className="mission-card-head">
                <StatusBadge label="New evidence vs. open questions" tone="observed" />
                <h3>Contributions are examined, not rubber-stamped</h3>
              </div>
              <p>
                When a contributor supplies a new link for an open question, it is collected and added to the next release
                as candidate evidence so everyone can inspect it. Questions that require human judgment, such as which date
                is accurate or whether two sources are truly independent, stay open until reviewed.
              </p>
            </article>

            <article className="mission-card">
              <div className="mission-card-head">
                <StatusBadge label="Transparent history" tone="inferred" />
                <h3>Every version and correction stays visible</h3>
              </div>
              <p>
                When new sources arrive or a reviewer removes a mistaken machine suggestion, Civiscope publishes a new
                version of the dossier. Readers can switch between releases to see how the evidence grew and why changes
                were made.
              </p>
            </article>
          </div>
        </div>
      </section>

      <section id="hackathon-context" className="editorial-section" aria-labelledby="hackathon-heading">
        <div className="editorial-split">
          <div className="editorial-intro">
            <p className="section-kicker">Project origins</p>
            <h2 id="hackathon-heading" className="section-heading">
              Adopt AI Paris 2026 · Challenge 4
            </h2>
            <p className="section-body">
              Civiscope was created for the Disinformation and Democratic Sovereignty Hackathon at the Grand Palais in Paris
              (December 2–4, 2026), answering Challenge 4: <span lang="fr">« Bâtir un réseau de vigilance citoyen durable »</span>.
            </p>
          </div>

          <div className="mission-card">
            <h3>What you can explore today</h3>
            <p>
              On this public website, you can read approved investigation dossiers, compare observed links with automatic
              suggestions, jump directly to highlighted quotes in the saved sources, and review version histories. Our
              first public case examines the Environment Agency’s November 2026 drought reports collected from GOV.UK under
              the Open Government Licence v3.0.
            </p>
            <p>
              The full contribution and review workflow (starting an investigation from a link, issuing evidence requests,
              contributing missing sources, and publishing updated versions after reviewer corrections) runs in our
              investigation workspace and is being prepared for invited participant access. Civiscope is an independent
              student project and is not affiliated with or endorsed by any government institution.
            </p>
          </div>
        </div>
      </section>

      <section id="team" className="editorial-section" aria-labelledby="team-heading">
        <div className="editorial-header-row">
          <div>
            <p className="section-kicker">The team</p>
            <h2 id="team-heading" className="section-heading">
              Created by engineering students at Grenoble INP, Ensimag
            </h2>
          </div>
        </div>

        <ul className="team-grid">
          {TEAM_MEMBERS.map((member) => (
            <li key={member.name} className="team-card">
              <div className="team-card-top">
                <span className="team-avatar" aria-hidden="true">
                  {member.initials}
                </span>
                <div>
                  <h3 className="team-name">{member.name}</h3>
                  <p className="team-academic">{member.academic}</p>
                </div>
              </div>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
