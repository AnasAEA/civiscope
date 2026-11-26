import Link from "next/link";
import type { ReactNode } from "react";

import { StatusBadge } from "@/components/ui/status-badge";

type AuthShellProps = {
  kicker: string;
  title: string;
  lead: string;
  mode: "hosted" | "emulator";
  children: ReactNode;
  alternatePrompt: string;
  alternateHref: string;
  alternateLabel: string;
};

export function AuthShell({
  kicker,
  title,
  lead,
  mode,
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

          {mode === "emulator" ? (
            <div className="hosted-banner-note auth-prototype-note" role="note">
              <div className="auth-note-header">
                <StatusBadge label="Auth emulator" tone="info" />
                <span>Local development mode</span>
              </div>
              <p>
                Authentication runs against the local Firebase Auth emulator. No cloud Firebase project or live
                credentials are touched.
              </p>
            </div>
          ) : null}

          <div className="hosted-panel auth-boundaries">
            <h2>What a verified citizen account unlocks</h2>
            <ul className="auth-boundary-list">
              <li>
                <strong>Create &amp; explore investigations</strong>
                <span>
                  Start investigations from allowed source URLs, follow dossiers, and track private submission receipts.
                </span>
              </li>
              <li>
                <strong>Contribute evidence &amp; review machine suggestions</strong>
                <span>
                  Respond to open evidence requests, add citizen comments, and submit attributed corrections on
                  machine-inferred relationships.
                </span>
              </li>
              <li>
                <strong>Independent integrity boundaries</strong>
                <span>
                  Other participants only see your opaque citizen handle. Self-review conflict checks and
                  administrator permissions are strictly server-enforced.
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
