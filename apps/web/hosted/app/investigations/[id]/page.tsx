import { headers } from "next/headers";
import { notFound } from "next/navigation";

import type { InvestigationTabId } from "../../../components/investigation/dossier-workspace";
import { UnifiedInvestigation } from "../../../components/unified-investigation";
import { citizenConfig, toCitizenClientConfig } from "../../../lib/citizen-config";
import { unifiedLiveEnabled } from "../../../lib/unified-live-server";

const VALID_TABS = new Set<InvestigationTabId>(["findings", "evidence", "sources", "connections", "methodology"]);

/** "overview" is what the findings tab was called before, so older links still land on it. */
function parseTab(raw: string | undefined): InvestigationTabId | null {
  if (raw === "overview") return "findings";
  return raw && VALID_TABS.has(raw as InvestigationTabId) ? (raw as InvestigationTabId) : null;
}

export const dynamic = "force-dynamic";
export const metadata = {
  title: "Investigation",
  description: "What saved evidence says about an article's claims, the open questions you can help answer, and every saved page behind them.",
};

export default async function InvestigationDetailPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{
    v?: string | string[];
    contribute?: string | string[];
    tab?: string | string[];
  }>;
}) {
  if (!unifiedLiveEnabled()) notFound();
  const [{ id }, query, requestHeaders] = await Promise.all([params, searchParams, headers()]);
  if (!/^[a-f0-9]{32}$/.test(id)) notFound();
  const rawV = Array.isArray(query.v) ? query.v[0] : query.v;
  const initialVersion = rawV && /^[1-6]$/.test(rawV) ? Number(rawV) : null;
  const rawContribute = Array.isArray(query.contribute) ? query.contribute[0] : query.contribute;
  const initialContributeId =
    rawContribute && /^[a-zA-Z0-9_-]{4,80}$/.test(rawContribute) ? rawContribute : null;
  const rawTab = Array.isArray(query.tab) ? query.tab[0] : query.tab;
  const initialTab: InvestigationTabId = initialContributeId ? "evidence" : parseTab(rawTab) ?? "findings";
  const citizen = citizenConfig();
  const preferredLanguage = requestHeaders.get("accept-language")
    ?.split(",")
    .map((entry) => {
      const [tag, weight] = entry.trim().toLowerCase().split(";q=");
      return { language: tag.split("-")[0], weight: weight === undefined ? 1 : Number(weight) };
    })
    .filter(({ language, weight }) => weight > 0 && (language === "en" || language === "fr"))
    .sort((a, b) => b.weight - a.weight)[0]?.language;

  return (
    <main id="main" tabIndex={-1} className="frame pb-24 pt-12 md:pt-16">
      <UnifiedInvestigation
        mode="detail"
        jobId={id}
        initialVersion={initialVersion}
        initialContributeId={initialContributeId}
        initialTab={initialTab}
        findingsLocale={preferredLanguage === "fr" ? "fr" : "en"}
        citizenConfig={citizen ? toCitizenClientConfig(citizen) : null}
      />
    </main>
  );
}
