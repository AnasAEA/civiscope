import { ArrowRight } from "lucide-react";
import Link from "next/link";

import { caseHref, evidenceHref, versionHref } from "../../lib/catalog";
import { getTranslator } from "../../lib/i18n-server";
import type { Investigation, Publication } from "../../lib/catalog-contract";
import { CaseHeader, type CaseTab } from "./case-header";
import { ConnectionList, Connections, PagesTable } from "./evidence-sections";
import { HistorySection } from "./history-section";
import { Findings, StatedDates, TwoDates } from "./overview-sections";
import { RequestCards, RequestList } from "./request-sections";

/**
 * One published case. The overview tells the story in order (findings, the two dates, the timeline, the
 * connections, what is missing, the history); the other tabs hold the full tables behind it.
 */
export async function CasePage({ investigation, version, previous, tab }: {
  investigation: Investigation;
  version: Publication;
  previous?: Publication;
  tab: CaseTab;
}) {
  const { t } = await getTranslator();
  const latest = version.number === investigation.versions[investigation.versions.length - 1].number;
  const base = latest ? caseHref(investigation.slug) : versionHref(investigation.slug, version.number);
  const sourceHref = (source: string) => evidenceHref(investigation.slug, version.number, source);
  const seeAll = (target: CaseTab, label: string) => (
    <Link href={`${base}?tab=${target}`} scroll={false} className="link mt-6 inline-flex items-center gap-1.5 text-[15px] font-medium">
      {label} <ArrowRight aria-hidden className="size-4" />
    </Link>
  );

  return (
    <main id="main" tabIndex={-1} className="pb-24">
      <CaseHeader investigation={investigation} version={version} tab={tab} base={base} />
      {!latest ? (
        <div className="frame mt-6">
          <p role="note" className="rounded-lg border border-warn/30 bg-amber-50 px-4 py-3 text-[15px] text-amber-900">
            {t("casePage.earlier", { version: version.number })}{" "}
            <Link href={caseHref(investigation.slug)} className="link font-medium">{t("casePage.openLatest")}</Link>
          </p>
        </div>
      ) : null}

      {tab === "overview" ? (
        <div className="frame grid grid-cols-[minmax(0,1fr)] gap-20 pt-14 md:gap-24 md:pt-16">
          <Findings version={version} />
          <div id="two-dates" className="scroll-mt-28 empty:hidden">
            <TwoDates investigation={investigation} version={version} evidenceHref={sourceHref} />
          </div>
          <div id="stated-dates" className="scroll-mt-28 empty:hidden">
            <StatedDates version={version} />
          </div>
          <div id="connections" className="scroll-mt-28">
            <Connections version={version} evidenceHref={sourceHref} footer={seeAll("connections", t("casePage.seeAllConnections"))} />
          </div>
          <div className="empty:hidden">
            <RequestCards version={version} base={base} />
          </div>
          <div id="pages-summary" className="scroll-mt-28">
            <PagesTable investigation={investigation} version={version} evidenceHref={sourceHref} />
            {seeAll("pages", t("casePage.seeAllPages"))}
          </div>
          <HistorySection investigation={investigation} version={version} previous={previous} />
        </div>
      ) : null}

      {tab === "pages" ? (
        <div className="frame pt-14 md:pt-16">
          <PagesTable investigation={investigation} version={version} evidenceHref={sourceHref} showScope />
        </div>
      ) : null}

      {tab === "connections" ? (
        <div className="frame grid grid-cols-[minmax(0,1fr)] gap-16 pt-14 md:pt-16">
          <Connections version={version} evidenceHref={sourceHref} />
          <ConnectionList version={version} evidenceHref={sourceHref} />
        </div>
      ) : null}

      {tab === "evidence" ? (
        <div className="frame pt-14 md:pt-16">
          <RequestList investigation={investigation} version={version} evidenceHref={sourceHref} />
        </div>
      ) : null}
    </main>
  );
}
