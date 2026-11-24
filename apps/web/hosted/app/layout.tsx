import type { Metadata } from "next";
import type { ReactNode } from "react";

import { ibmPlexMono, ibmPlexSans } from "@/app/fonts";
import { SiteHeader } from "@/components/ui/site-header";
import { workspaceConfig } from "../lib/workspace-config";
import "../../app/globals.css";
import "./hosted.css";

const NAV_ITEMS = [
  { label: "Investigations", href: "/cases" },
  { label: "How it works", href: "/#how-it-works" },
] as const;

export const metadata: Metadata = {
  title: { default: "Civiscope | Public investigations", template: "%s | Civiscope" },
  description: "Read public investigations and trace their findings to stored source evidence.",
  robots: { index: false, follow: false },
};

export default function Layout({ children }: { children: ReactNode }) {
  const navItems = workspaceConfig()
    ? [...NAV_ITEMS, { label: "Workspace", href: "/workspace" }]
    : NAV_ITEMS;
  return (
    <html lang="en" className={`${ibmPlexSans.variable} ${ibmPlexMono.variable}`}>
      <body className="page-shell hosted-shell">
        <a className="hosted-skip" href="#main">Skip to content</a>
        <SiteHeader linkedLogo navItems={navItems} />
        {children}
        <footer className="site-footer">
          <div className="site-footer-inner">
            <p className="footer-note">Civiscope &middot; Public investigations</p>
          </div>
        </footer>
      </body>
    </html>
  );
}
