import type { Metadata } from "next";
import Link from "next/link";
import { connection } from "next/server";
import type { ReactNode } from "react";

import { ibmPlexMono, ibmPlexSans } from "@/app/fonts";
import { SiteHeader } from "@/components/ui/site-header";
import { workspaceConfig } from "../lib/workspace-config";
import "../../app/globals.css";
import "./hosted.css";

const NAV_ITEMS = [
  { label: "Investigations", href: "/cases" },
  { label: "How it works", href: "/#how-it-works" },
  { label: "Mission & team", href: "/mission" },
] as const;

export const metadata: Metadata = {
  title: { default: "Civiscope | Public investigations", template: "%s | Civiscope" },
  description: "Read public investigations and trace their findings to stored source evidence.",
  robots: { index: false, follow: false },
};

export default async function Layout({ children }: { children: ReactNode }) {
  // Only the build that serves nonced pages needs a render on every request.
  if (process.env.HOSTED_NONCE_BUILD === "true") await connection();
  const navItems = workspaceConfig()
    ? [...NAV_ITEMS, { label: "Workspace", href: "/workspace" }]
    : NAV_ITEMS;
  return (
    <html lang="en" className={`${ibmPlexSans.variable} ${ibmPlexMono.variable}`}>
      <body className="page-shell hosted-shell">
        <a className="hosted-skip" href="#main">Skip to content</a>
        <SiteHeader
          linkedLogo
          navItems={navItems}
          contextLabel="Adopt AI 2026"
          contextTone="info"
        />
        {children}
        <footer className="site-footer">
          <div className="site-footer-inner">
            <div className="footer-brand-col">
              <p className="footer-note">
                <strong>Civiscope</strong> &middot; Public investigation reader. Built for Adopt AI Paris 2026
                (Challenge 4).
              </p>
              <p className="footer-subnote">
                Every finding links to its saved source passage. Direct connections and automatic suggestions stay
                visibly separate.
              </p>
            </div>
            <nav className="footer-nav" aria-label="Footer">
              <Link href="/cases">Investigations</Link>
              <Link href="/#how-it-works">How it works</Link>
              <Link href="/#boundaries">What we establish</Link>
              <Link href="/mission">Mission &amp; team</Link>
            </nav>
          </div>
        </footer>
      </body>
    </html>
  );
}
