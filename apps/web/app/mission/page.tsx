import type { Metadata } from "next";
import Link from "next/link";

import { SiteHeader } from "@/components/ui";
import { MissionPageContent } from "@/components/ui/editorial-home";

const NAV_ITEMS = [
  { label: "Try a sample", href: "/#try-sample" },
  { label: "How it works", href: "/#how-it-works" },
  { label: "Mission & team", href: "/mission" },
] as const;

export const metadata: Metadata = {
  title: "Mission, methodology & team | Civiscope",
  description:
    "How Civiscope turns citizen observations into versioned, evidence-linked investigations for Adopt AI Paris 2026 Challenge 4.",
};

export default function MissionPage() {
  return (
    <div className="page-shell">
      <SiteHeader
        linkedLogo
        navItems={NAV_ITEMS}
        contextLabel="Adopt AI Paris 2026"
        contextTone="info"
      />
      <main id="main" className="home-main">
        <MissionPageContent
          primaryCta={{ href: "/#try-sample", label: "Explore a sample case" }}
          secondaryCta={{ href: "/#how-it-works", label: "How Civiscope works" }}
        />
      </main>
      <footer className="site-footer">
        <div className="site-footer-inner">
          <div className="footer-brand-col">
            <p className="footer-note">
              <strong>Civiscope</strong> &middot; Automated, evidence-linked investigation workspace. Built for Adopt AI
              Paris 2026 (Challenge 4).
            </p>
            <p className="footer-subnote">
              Observed connections, machine suggestions, and human corrections remain visibly separate.
            </p>
          </div>
          <nav className="footer-nav" aria-label="Footer">
            <Link href="/#try-sample">Sample cases</Link>
            <Link href="/#how-it-works">How it works</Link>
            <Link href="/#boundaries">What we establish</Link>
            <Link href="/mission">Mission &amp; team</Link>
          </nav>
        </div>
      </footer>
    </div>
  );
}
