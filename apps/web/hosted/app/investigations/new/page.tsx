import { notFound } from "next/navigation";

import { UnifiedInvestigation } from "../../../components/unified-investigation";
import { citizenConfig, toCitizenClientConfig } from "../../../lib/citizen-config";
import { unifiedLiveEnabled } from "../../../lib/unified-live-server";

export const dynamic = "force-dynamic";
export const metadata = {
  title: "Start investigation",
  description: "Start a Civiscope investigation from a public article URL: saved pages, compared claims and open evidence requests your group can check.",
};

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
