import type { Metadata, Viewport } from "next";
import { connection } from "next/server";
import type { ReactNode } from "react";

import { fontVariables } from "@/app/fonts";
import { WorkspaceNavigation } from "../components/primary-navigation";
import { SiteFooter } from "../components/site/site-footer";
import { SiteHeader } from "../components/site/site-header";
import { citizenConfig, toCitizenClientConfig } from "../lib/citizen-config";
import { unifiedLiveEnabled } from "../lib/unified-live-server";
import { workspaceConfig } from "../lib/workspace-config";
import "./styles.css";

const READ_LINKS = [
  { label: "Investigations", href: "/cases" },
  { label: "Method", href: "/method" },
  { label: "About", href: "/mission" },
];

export const metadata: Metadata = {
  title: { default: "Civiscope | See what a story rests on before your group shares it", template: "%s | Civiscope" },
  description:
    "Start from a public article link: Civiscope saves the pages it relies on, compares its claims with them and lists the evidence still missing, so a community can check a story together before sharing it.",
  robots: { index: false, follow: false },
  icons: { icon: "/civiscope-mark.svg" },
};

export const viewport: Viewport = { themeColor: "#ffffff", colorScheme: "light" };

export default async function Layout({ children }: { children: ReactNode }) {
  // Only the build that serves nonced pages needs a render on every request.
  if (process.env.HOSTED_NONCE_BUILD === "true") await connection();
  const hasWorkspace = workspaceConfig() !== null;
  const citizen = citizenConfig();
  const hasCitizen = citizen !== null;
  const hasLive = unifiedLiveEnabled();
  const navItems = [
    { label: "Investigations", href: "/cases" },
    ...(hasLive ? [{ label: "Start investigation", href: "/investigations/new" }] : []),
    ...(hasCitizen ? [{ label: "Citizen Portal", href: "/dashboard" }] : []),
    { label: "Method", href: "/method" },
    { label: "About", href: "/mission" },
  ];
  const citizenLinks = citizen
    ? [
        ...(hasLive ? [{ label: "Start investigation", href: "/investigations/new" }] : []),
        { label: "Citizen Portal", href: "/dashboard" },
        ...(citizen.registration ? [{ label: "Create account", href: "/register" }] : []),
        { label: "Sign in", href: "/login" },
      ]
    : [];

  return (
    <html lang="en" className={fontVariables}>
      <body className="hosted-shell flex min-h-dvh flex-col">
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[60] focus:rounded-md focus:bg-accent focus:px-4 focus:py-2 focus:text-accent-ink"
        >
          Skip to main content
        </a>
        <WorkspaceNavigation enabled={hasWorkspace} disabled={hasCitizen}>
          <SiteHeader
            items={navItems}
            cta={hasCitizen ? { label: "Sign in", href: "/login" } : undefined}
            citizenConfig={citizen ? toCitizenClientConfig(citizen) : null}
          />
          <div className="flex-1">{children}</div>
          <SiteFooter
            columns={hasCitizen ? [{ title: "Read", links: READ_LINKS }, { title: "Take part", links: citizenLinks }] : [{ title: "Read", links: READ_LINKS }]}
          />
        </WorkspaceNavigation>
      </body>
    </html>
  );
}
