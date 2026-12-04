import { CircleHelp, FileText, Link2, ListOrdered, type LucideIcon } from "lucide-react";
import Link from "next/link";

import { Badge } from "@/components/primitives/badge";
import { Card } from "@/components/primitives/card";
import { cn } from "@/lib/utils";
import type { Investigation, Publication } from "../../lib/catalog-contract";
import { caseText } from "../../lib/case-text";
import { caseStats, CountWord, hubOf } from "../../lib/case-view";
import { getTranslator } from "../../lib/i18n-server";

export const CASE_TABS = [
  { value: "overview", label: "caseHeader.tab.overview" },
  { value: "pages", label: "caseHeader.tab.pages" },
  { value: "connections", label: "caseHeader.tab.connections" },
  { value: "evidence", label: "caseHeader.tab.evidence" },
] as const;
export type CaseTab = (typeof CASE_TABS)[number]["value"];

export function parseTab(value: string | string[] | undefined): CaseTab {
  const tab = Array.isArray(value) ? value[0] : value;
  return CASE_TABS.some((item) => item.value === tab) ? (tab as CaseTab) : "overview";
}

type Stat = { label: string; value: number; note: string; Icon: LucideIcon; tint: string; tile: string };

/** Case header: where you are, what kind of case it is, the four headline numbers, then the sections. */
export async function CaseHeader({ investigation, version, tab, base }: {
  investigation: Investigation;
  version: Publication;
  tab: CaseTab;
  base: string;
}) {
  const tr = await getTranslator();
  const { t } = tr;
  const text = caseText(tr, investigation);
  const stats = caseStats(version);
  const hub = hubOf(version);
  const fictional = investigation.material === "fictional";
  const observedAllHub = version.relationships
    .filter((r) => r.basis === "observed")
    .every((r) => r.from === hub.id || r.to === hub.id);

  const cards: Stat[] = [
    {
      label: t("caseHeader.stat.pages"), value: stats.pages, Icon: FileText, tint: "from-teal-50", tile: "bg-teal-100 text-teal-700",
      note: stats.unreachable
        ? tr.plural("case.findings.unreachable", stats.unreachable, { n: CountWord(tr, stats.unreachable) })
        : t("caseHeader.stat.pagesAll"),
    },
    {
      label: tr.plural("caseHeader.stat.observed", stats.observed), value: stats.observed, Icon: Link2, tint: "from-emerald-50", tile: "bg-emerald-100 text-emerald-700",
      note: stats.observed && observedAllHub ? t("caseHeader.stat.observedHub", { publisher: hub.publisher }) : t("caseHeader.stat.observedNote"),
    },
    {
      label: tr.plural("caseHeader.stat.suggestions", stats.suggestions), value: stats.suggestions, Icon: ListOrdered, tint: "from-indigo-50", tile: "bg-indigo-100 text-indigo-700",
      note: stats.rejected
        ? tr.plural("caseHeader.stat.rejected", stats.rejected, { n: CountWord(tr, stats.rejected) })
        : t("caseHeader.stat.suggestionsNote"),
    },
    {
      label: tr.plural("caseHeader.stat.requests", stats.openRequests), value: stats.openRequests, Icon: CircleHelp, tint: "from-amber-50", tile: "bg-amber-100 text-amber-800",
      note: stats.openRequests ? t("caseHeader.stat.requestsNote") : t("caseHeader.stat.requestsNone"),
    },
  ];

  const counts: Partial<Record<CaseTab, number>> = {
    pages: stats.pages,
    connections: version.relationships.length,
    evidence: version.requests?.items.length ?? 0,
  };

  return (
    <header className="border-b border-line">
      <div className="frame pt-8 md:pt-10">
        <nav aria-label={t("caseHeader.breadcrumb")} className="text-sm text-fg-3">
          <ol className="flex flex-wrap items-center gap-2">
            <li><Link href="/cases" className="inline-flex min-h-11 items-center transition-colors hover:text-fg md:min-h-0">{t("nav.investigations")}</Link></li>
            <li aria-hidden>/</li>
            <li><span aria-current="page" className="text-fg-2">{text.title}</span></li>
          </ol>
        </nav>

        <div className="mt-8 flex flex-wrap gap-2">
          <Badge variant="secondary">{t(fictional ? "caseHeader.fictional" : "caseHeader.public")}</Badge>
          {version.status === "partial" ? <Badge variant="outline" className="border-warn/40 text-warn">{t("cases.partlyCollected")}</Badge> : null}
        </div>
        <h1 className="mt-5 text-h1">{text.title}</h1>
        <p className="mt-5 max-w-[62ch] text-lead text-fg-2">{text.summary}</p>
        <p className="mt-3 max-w-[70ch] text-[15px] text-fg-3">
          <span className="font-medium text-fg-2">{t("caseHeader.question")}</span> {text.question}
        </p>

        <dl className="mt-10 grid grid-cols-2 gap-3 lg:grid-cols-4">
          {cards.map(({ label, value, note, Icon, tint, tile }) => (
            <Card key={label} className={cn("gap-2 bg-linear-to-b to-card px-4 py-4 sm:px-5 sm:py-5", tint)}>
              <dt className="flex items-start justify-between gap-3 text-sm font-medium text-muted-foreground">
                {label}
                <span className={cn("inline-flex size-9 shrink-0 items-center justify-center rounded-lg max-sm:hidden", tile)}>
                  <Icon aria-hidden className="size-4.5" />
                </span>
              </dt>
              <dd className="font-display text-[30px] font-semibold leading-none tracking-[-0.02em] tabular-nums sm:text-[36px]">{value}</dd>
              <dd className="text-[13px] leading-snug text-muted-foreground sm:text-sm">{note}</dd>
            </Card>
          ))}
        </dl>

        <nav aria-label={t("caseHeader.sections")} className="-mb-px mt-10 flex flex-wrap gap-x-4 gap-y-1 sm:flex-nowrap sm:gap-6">
          {CASE_TABS.map((item) => {
            const active = item.value === tab;
            return (
              <Link
                key={item.value}
                href={item.value === "overview" ? base : `${base}?tab=${item.value}`}
                aria-current={active ? "page" : undefined}
                scroll={false}
                className={cn(
                  "inline-flex min-h-11 shrink-0 items-center gap-2 border-b-2 pb-1 text-[15px] transition-colors",
                  active ? "border-accent-strong font-semibold text-fg" : "border-transparent text-fg-2 hover:text-fg",
                )}
              >
                {t(item.label)}
                {counts[item.value] !== undefined ? (
                  <span className={cn("text-[13px] tabular-nums", active ? "font-medium text-fg-2" : "text-fg-3")}>
                    {counts[item.value]}
                  </span>
                ) : null}
              </Link>
            );
          })}
        </nav>
      </div>
    </header>
  );
}
