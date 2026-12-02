import { notFound } from "next/navigation";

import { getCatalog } from "../../lib/catalog";
import { citizenConfig, toCitizenClientConfig } from "../../lib/citizen-config";
import {
  catalogToDiscoveryRequests,
  catalogToPublicInvestigations,
} from "../../lib/citizen-prototype";
import { CitizenDashboard } from "./citizen-dashboard";

export const dynamic = "force-dynamic";
export const metadata = {
  title: "Citizen dashboard",
  description:
    "Civiscope citizen dashboard for starting investigations, following dossiers, contributing evidence, and managing sessions.",
};

export default async function DashboardPage() {
  const runtime = citizenConfig();
  if (!runtime) notFound();
  const catalog = await getCatalog();
  const catalogRequests = catalog ? catalogToDiscoveryRequests(catalog.investigations) : [];
  const catalogInvestigations = catalog ? catalogToPublicInvestigations(catalog.investigations) : [];
  const liveOrigin = process.env.CIVISCOPE_PUBLIC_INVESTIGATION_ORIGIN ?? "";
  const liveBaseHref = /^https:\/\/civiscope-live-web-\d+\.europe-west9\.run\.app$/.test(liveOrigin)
    ? `${liveOrigin}/live-demo`
    : null;

  return (
    <main id="main" tabIndex={-1} className="hosted-main">
      <CitizenDashboard
        config={toCitizenClientConfig(runtime)}
        catalogRequests={catalogRequests}
        catalogInvestigations={catalogInvestigations}
        livePortalHref={liveBaseHref ? `${liveBaseHref}?view=portal` : null}
        liveStartHref={liveBaseHref ? `${liveBaseHref}?view=start` : null}
      />
    </main>
  );
}
