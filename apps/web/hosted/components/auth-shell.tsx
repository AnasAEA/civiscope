import Link from "next/link";
import type { ReactNode } from "react";

import { StatusBadge } from "@/components/ui/status-badge";

type AuthShellProps = {
  kicker: string;
  title: string;
  lead: string;
  children: ReactNode;
  alternatePrompt: string;
  alternateHref: string;
  alternateLabel: string;
};

export function AuthShell({
  kicker,
  title,
  lead,
  children,
  alternatePrompt,
  alternateHref,
  alternateLabel,
}: AuthShellProps) {
  return (
    <main id="main" tabIndex={-1} className="hosted-main">
      <div className="auth-layout">
        <section className="auth-aside" aria-label="Citizen account overview">
          <p className="hosted-kicker">{kicker}</p>
          <h1>{title}</h1>
          <p className="auth-lead">{lead}</p>

          <div className="hosted-banner-note auth-prototype-note" role="note">
            <div className="auth-note-header">
              <StatusBadge label="Frontend prototype" tone="warn" />
              <span>Isolated fixture mode</span>
            </div>
            <p>
              This local prototype previews the open citizen account lifecycle without modifying the shared rehearsal
              Firebase project. All simulated actions are labeled as fixture data.
            </p>
          </div>

          <div className="hosted-panel auth-boundaries">
            <h2>What a verified citizen account unlocks</h2>
            <ul className="auth-boundary-list">
              <li>
                <strong>Create &amp; explore investigations</strong>
                <span>Start new public investigations from verifiable source URLs and follow other citizens&apos; dossiers.</span>
              </li>
              <li>
                <strong>Contribute evidence &amp; review AI suggestions</strong>
                <span>Respond directly to open evidence requests and submit reasoned corrections on machine suggestions.</span>
              </li>
              <li>
                <strong>Independent integrity boundaries</strong>
                <span>
                  Self-review conflict checks prevent reviewing your own inputs, and platform moderation/admin roles
                  stay strictly server-controlled.
                </span>
              </li>
            </ul>
            <div className="auth-aside-links">
              <Link href="/cases">Browse public dossiers</Link>
              <Link href="/mission">How Civiscope works</Link>
            </div>
          </div>
        </section>

        <section className="hosted-panel auth-card" aria-label={title}>
          {children}
          <footer className="auth-card-footer">
            <span>{alternatePrompt}</span>{" "}
            <Link href={alternateHref}>{alternateLabel}</Link>
          </footer>
        </section>
      </div>
    </main>
  );
}
