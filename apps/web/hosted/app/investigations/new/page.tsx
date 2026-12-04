import { notFound } from "next/navigation";

import { UnifiedInvestigation } from "../../../components/unified-investigation";
import { citizenConfig, toCitizenClientConfig } from "../../../lib/citizen-config";
import { getTranslator } from "../../../lib/i18n-server";
import { unifiedLiveEnabled } from "../../../lib/unified-live-server";

export const dynamic = "force-dynamic";
export async function generateMetadata() {
  const { t } = await getTranslator();
  return { title: t("nav.startInvestigation"), description: t("submit.metaDescription") };
}

export default function NewInvestigationPage() {
  if (!unifiedLiveEnabled()) notFound();
  const citizen = citizenConfig();
  return (
    <main id="main" tabIndex={-1} className="frame pb-24 pt-12 md:pt-16">
      <UnifiedInvestigation
        mode="start"
        citizenConfig={citizen ? toCitizenClientConfig(citizen) : null}
      />
    </main>
  );
}
