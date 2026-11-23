import type { Metadata } from "next";
import localFont from "next/font/local";
import type { ReactNode } from "react";
import { SiteHeader } from "@/components/ui/site-header";
import "../../app/globals.css";
import "./hosted.css";

const sans = localFont({
  src: [
    { path: "../../app/fonts/IBMPlexSans-Regular.woff2", weight: "400" },
    { path: "../../app/fonts/IBMPlexSans-SemiBold.woff2", weight: "600" },
    { path: "../../app/fonts/IBMPlexSans-Bold.woff2", weight: "700" },
  ],
  variable: "--font-ibm-plex-sans",
  display: "swap",
});

export const metadata: Metadata = {
  title: { default: "Civiscope | Public investigations", template: "%s | Civiscope" },
  description: "Read public investigations and trace their findings to stored source evidence.",
  robots: { index: false, follow: false },
};

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={sans.variable}>
      <body className="hosted-body">
        <a className="hosted-skip" href="#main">Skip to content</a>
        <SiteHeader linkedLogo navItems={[{ label: "Investigations", href: "/" }]} />
        {children}
        <footer className="hosted-footer">Civiscope <span>Public investigation archive</span></footer>
      </body>
    </html>
  );
}
