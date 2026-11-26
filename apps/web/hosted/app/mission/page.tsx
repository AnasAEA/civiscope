import type { Metadata } from "next";

import { MissionPageContent } from "@/components/ui/editorial-home";

export const metadata: Metadata = {
  title: "Mission, methodology & team",
  description:
    "How Civiscope turns citizen observations into versioned, evidence-linked investigations for Adopt AI Paris 2026 Challenge 4.",
};

export default function HostedMissionPage() {
  return (
    <main id="main" tabIndex={-1} className="home-main">
      <MissionPageContent
        primaryCta={{ href: "/cases", label: "Explore published investigations" }}
        secondaryCta={{ href: "/#how-it-works", label: "How the reader works" }}
      />
    </main>
  );
}
