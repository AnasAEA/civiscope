import type { Metadata, Viewport } from "next";
import { connection } from "next/server";
import type { ReactNode } from "react";

import { fontVariables } from "@/app/fonts";
import { I18nProvider } from "@/lib/i18n/react";
import { WorkspaceNavigation } from "../components/primary-navigation";
import { SiteFooter } from "../components/site/site-footer";
import { SiteHeader } from "../components/site/site-header";
import { citizenConfig, toCitizenClientConfig } from "../lib/citizen-config";
import { getLocale, messagesFor } from "../lib/i18n-server";
import { unifiedLiveEnabled } from "../lib/unified-live-server";
import { workspaceConfig } from "../lib/workspace-config";
import "./styles.css";

export async function generateMetadata(): Promise<Metadata> {
  const m = messagesFor(await getLocale());
  return {
    title: { default: m["site.metaTitle"], template: "%s | Civiscope" },
    description: m["site.metaDescription"],
    robots: { index: false, follow: false },
    icons: { icon: "/civiscope-mark.svg" },
  };
}

export const viewport: Viewport = { themeColor: "#ffffff", colorScheme: "light" };

export default async function Layout({ children }: { children: ReactNode }) {
  // Only the build that serves nonced pages needs a render on every request.
  if (process.env.HOSTED_NONCE_BUILD === "true") await connection();
  // The language cookie makes every page render per request; pages here were already dynamic.
  const locale = await getLocale();
  const m = messagesFor(locale);
  const hasWorkspace = workspaceConfig() !== null;
  const citizen = citizenConfig();
  const hasCitizen = citizen !== null;
  const hasLive = unifiedLiveEnabled();
  const readLinks = [
    { label: m["nav.investigations"], href: "/cases" },
    { label: m["nav.method"], href: "/method" },
    { label: m["nav.about"], href: "/mission" },
  ];
  const navItems = [
    { label: m["nav.investigations"], href: "/cases" },
    ...(hasLive ? [{ label: m["nav.startInvestigation"], href: "/investigations/new" }] : []),
    ...(hasCitizen ? [{ label: m["nav.citizenPortal"], href: "/dashboard" }] : []),
    { label: m["nav.method"], href: "/method" },
    { label: m["nav.about"], href: "/mission" },
  ];
  const citizenLinks = citizen
    ? [
        ...(hasLive ? [{ label: m["nav.startInvestigation"], href: "/investigations/new" }] : []),
        { label: m["nav.citizenPortal"], href: "/dashboard" },
        ...(citizen.registration ? [{ label: m["nav.createAccount"], href: "/register" }] : []),
        { label: m["nav.signIn"], href: "/login" },
      ]
    : [];

  return (
    <html lang={locale} className={fontVariables}>
      <body className="hosted-shell flex min-h-dvh flex-col">
        <I18nProvider locale={locale} messages={m}>
          <a
            href="#main"
            className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[60] focus:rounded-md focus:bg-accent focus:px-4 focus:py-2 focus:text-accent-ink"
          >
            {m["site.skipToContent"]}
          </a>
          <WorkspaceNavigation enabled={hasWorkspace} disabled={hasCitizen}>
            <SiteHeader
              items={navItems}
              cta={hasCitizen ? { label: m["nav.signIn"], href: "/login" } : undefined}
              citizenConfig={citizen ? toCitizenClientConfig(citizen) : null}
            />
            <div className="flex-1">{children}</div>
            <SiteFooter
              columns={
                hasCitizen
                  ? [{ title: m["footer.read"], links: readLinks }, { title: m["footer.takePart"], links: citizenLinks }]
                  : [{ title: m["footer.read"], links: readLinks }]
              }
            />
          </WorkspaceNavigation>
        </I18nProvider>
      </body>
    </html>
  );
}
