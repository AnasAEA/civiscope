import { notFound } from "next/navigation";

import { getCatalog } from "../../lib/catalog";
import { citizenConfig, toCitizenClientConfig } from "../../lib/citizen-config";
import {
  catalogToDiscoveryRequests,
  catalogToPublicInvestigations,
} from "../../lib/citizen-prototype";
import { getTranslator } from "../../lib/i18n-server";
import { unifiedLiveEnabled } from "../../lib/unified-live-server";
import { CitizenDashboard } from "./citizen-dashboard";

export const dynamic = "force-dynamic";
export async function generateMetadata() {
  const { t } = await getTranslator();
  return { title: t("portal.metaTitle"), description: t("portal.metaDescription") };
}

export default async function DashboardPage() {
  const runtime = citizenConfig();
  if (!runtime) notFound();
  const catalog = await getCatalog();
  const catalogRequests = catalog ? catalogToDiscoveryRequests(catalog.investigations) : [];
  const catalogInvestigations = catalog ? catalogToPublicInvestigations(catalog.investigations) : [];

  return (
    <main id="main" tabIndex={-1} className="hosted-main">
      <CitizenDashboard
        config={toCitizenClientConfig(runtime)}
        catalogRequests={catalogRequests}
        catalogInvestigations={catalogInvestigations}
        unifiedLiveEnabled={unifiedLiveEnabled()}
      />
    </main>
  );
}
