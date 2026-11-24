import type { ReactNode } from "react";

export function EditorialHero({ lead, primary, preview }: {
  lead: string;
  primary: { href: string; label: string };
  preview: ReactNode;
}) {
  return (
    <section className="hero" aria-labelledby="hero-heading">
      <div className="hero-copy">
        <h1 id="hero-heading" className="hero-title">
          Go beyond the headline. Follow the evidence.
        </h1>
        <p className="hero-lead">{lead}</p>
        <div className="hero-actions">
          <a href={primary.href} className="button-primary">{primary.label}</a>
          <a href="#how-it-works" className="hero-secondary-link">How Civiscope works</a>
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
