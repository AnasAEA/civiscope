import { notFound } from "next/navigation";

import { getCatalog } from "../../lib/catalog";
import {
  catalogToDiscoveryRequests,
  catalogToPublicInvestigations,
} from "../../lib/citizen-prototype";
import { citizenPrototypeEnabled } from "../../lib/prototype-config";
import { CitizenDashboard } from "./citizen-dashboard";

export const dynamic = "force-dynamic";
export const metadata = {
  title: "Citizen dashboard",
  description:
    "Open citizen dashboard for creating investigations, exploring public dossiers, contributing evidence, reviewing AI suggestions, and tracking private receipts.",
};

export default async function DashboardPage() {
  if (!citizenPrototypeEnabled()) notFound();
  const catalog = await getCatalog();
  const catalogRequests = catalog ? catalogToDiscoveryRequests(catalog.investigations) : [];
  const catalogInvestigations = catalog ? catalogToPublicInvestigations(catalog.investigations) : [];

  return (
    <main id="main" tabIndex={-1} className="hosted-main">
      <CitizenDashboard
        catalogRequests={catalogRequests}
        catalogInvestigations={catalogInvestigations}
      />
    </main>
  );
}
