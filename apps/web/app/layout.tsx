import type { Metadata } from "next";
import type { ReactNode } from "react";
import { fontVariables } from "./fonts";
import "./globals.css";

const hostedLive = process.env.NEXT_PUBLIC_DEMO_RUNNER_ORIGIN === "/api/live";

export const metadata: Metadata = {
  title: hostedLive ? "Civiscope — Live investigation" : "Civiscope (development)",
  description: hostedLive
    ? "Investigate a public article, inspect extracted claims and bounded comparisons, and contribute primary evidence across persistent versions."
    : "Development foundation for Civiscope, an automated investigation and citizen vigilance project.",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={fontVariables}>
      <body>{children}</body>
    </html>
  );
}
