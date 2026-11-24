import type { Metadata } from "next";
import type { ReactNode } from "react";
import { ibmPlexMono, ibmPlexSans } from "./fonts";
import "./globals.css";

export const metadata: Metadata = {
  title: "Civiscope (development)",
  description: "Development foundation for Civiscope, an automated investigation and citizen vigilance project.",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={`${ibmPlexSans.variable} ${ibmPlexMono.variable}`}>
      <body>{children}</body>
    </html>
  );
}
