import { notFound } from "next/navigation";

import { UnifiedInvestigation } from "../../../components/unified-investigation";
import { citizenConfig, toCitizenClientConfig } from "../../../lib/citizen-config";
import { unifiedLiveEnabled } from "../../../lib/unified-live-server";

export const dynamic = "force-dynamic";
export const metadata = {
  title: "Investigation",
  description: "Saved pages, observed connections, citations, version history, and open evidence requests.",
};

export default async function InvestigationDetailPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ v?: string | string[]; contribute?: string | string[] }>;
}) {
  if (!unifiedLiveEnabled()) notFound();
  const [{ id }, query] = await Promise.all([params, searchParams]);
  if (!/^[a-f0-9]{32}$/.test(id)) notFound();
  const rawV = Array.isArray(query.v) ? query.v[0] : query.v;
  const initialVersion = rawV && /^[1-6]$/.test(rawV) ? Number(rawV) : null;
  const rawContribute = Array.isArray(query.contribute) ? query.contribute[0] : query.contribute;
  const initialContributeId =
    rawContribute && /^[a-zA-Z0-9_-]{4,80}$/.test(rawContribute) ? rawContribute : null;
  const citizen = citizenConfig();

  return (
    <main id="main" tabIndex={-1} className="frame pb-24 pt-12 md:pt-16">
      <UnifiedInvestigation
        mode="detail"
        jobId={id}
        initialVersion={initialVersion}
        initialContributeId={initialContributeId}
        citizenConfig={citizen ? toCitizenClientConfig(citizen) : null}
      />
    </main>
  );
}
