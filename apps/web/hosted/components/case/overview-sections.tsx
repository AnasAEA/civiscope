import { ArrowRight, CalendarRange, Check } from "lucide-react";
import Link from "next/link";

import { Badge } from "@/components/primitives/badge";
import { Button } from "@/components/primitives/button";
import { Card, CardContent, CardHeader } from "@/components/primitives/card";
import type { Translator } from "@/lib/i18n/translator";
import type { Investigation, Publication } from "../../lib/catalog-contract";
import {
  caseFindings, datePair, formatStated, gapWords, hostOf, howFound, hubOf, pageNamer, statedRows, type Source,
} from "../../lib/case-view";
import { getTranslator } from "../../lib/i18n-server";
import { StatedDatesPlot } from "../charts/stated-dates-plot";

const firstSentence = (text: string) => {
  const match = /^.{40,}?[.!?](\s|$)/.exec(text);
  return match ? `${match[0].trim()} […]` : text;
};
const langOf = (source: Source) => (source.jurisdiction === "FR" ? "fr" : undefined);

/** What the case shows, each finding next to the limit that qualifies it. */
export async function Findings({ version }: { version: Publication }) {
  const tr = await getTranslator();
  const { t } = tr;
  const findings = caseFindings(version, tr);
  return (
    <section aria-labelledby="findings-title">
      <div className="grid gap-5 lg:grid-cols-12 lg:items-end lg:gap-8">
        <div className="lg:col-span-7">
          <p className="eyebrow">{t("overview.findings.eyebrow")}</p>
          <h2 id="findings-title" className="mt-2 text-h3">{t("overview.findings.title")}</h2>
        </div>
        <p className="text-[15px] leading-relaxed text-fg-2 lg:col-span-5">{t("overview.findings.intro")}</p>
      </div>
      <Card className="mt-7 gap-0 overflow-hidden py-0">
        <div className="hidden grid-cols-2 gap-12 border-b bg-muted/50 px-5 py-3 text-[13px] font-medium text-muted-foreground lg:grid">
          <span>{t("overview.findings.finding")}</span>
          <span>{t("overview.findings.limit")}</span>
        </div>
        <ol className="divide-y">
          {findings.map((item) => (
            <li key={item.finding} className="grid gap-3 px-5 py-5 lg:grid-cols-2 lg:gap-12">
              <div>
                <p className="text-[16px] leading-snug text-fg">{item.finding}</p>
                <a href={`#${item.anchor}`} className="link mt-2 inline-block text-sm">{item.cta}</a>
              </div>
              <p className="border-l-2 border-line-2 pl-4 text-[15px] leading-relaxed text-fg-2 lg:border-0 lg:pl-0">
                <span className="sr-only">{t("overview.findings.limitPrefix")} </span>{item.limit}
              </p>
            </li>
          ))}
        </ol>
      </Card>
    </section>
  );
}

function YearMarked({ iso, differs, tr }: { iso: string; differs: boolean; tr: Translator }) {
  const text = formatStated(tr, iso);
  const match = /(\d{4})/.exec(text);
  if (!match || !differs) return <>{text}</>;
  const [before, after] = [text.slice(0, match.index), text.slice(match.index + 4)];
  return <>{before}<mark className="diff-mark"><span className="sr-only">{tr.t("overview.differs")} </span>{match[1]}</mark>{after}</>;
}

function PageCard({ source, hub, passage, differs, fictional, name, tr }: {
  source: Source; hub: Source; passage: string; differs: boolean; fictional: boolean; name: string; tr: Translator;
}) {
  return (
    <Card className="min-w-0 gap-5 py-6">
      <CardHeader className="flex flex-wrap items-start justify-between gap-2 px-6">
        <span className="min-w-0 max-w-full">
          <span className="block truncate text-[15px] font-medium">{name}</span>
          <span className="block truncate text-[13px] text-muted-foreground">{hostOf(source.url)}</span>
        </span>
        <span className="flex flex-wrap gap-1.5">
          {fictional ? <Badge variant="outline">{tr.t("overview.fictionalSite")}</Badge> : null}
          <Badge variant="secondary">{howFound(tr, source, hub)}</Badge>
        </span>
      </CardHeader>
      <CardContent className="grid gap-5 px-6">
        <div>
          <p className="text-[13px] text-muted-foreground">{tr.t("overview.statedDate")}</p>
          <p className="mt-1 font-serif text-[22px] leading-snug text-foreground">
            <YearMarked iso={source.declared_at!} differs={differs} tr={tr} />
          </p>
        </div>
        <blockquote lang={langOf(source)} className="border-l-2 border-accent-strong pl-4 font-serif text-[16px] leading-[1.6] text-fg-2">
          {passage}
        </blockquote>
      </CardContent>
    </Card>
  );
}

/** The same paragraph on two pages that state different dates: the case's central comparison. */
export async function TwoDates({ investigation, version, evidenceHref, compact = false }: {
  investigation: Investigation;
  version: Publication;
  evidenceHref: (source: string) => string;
  compact?: boolean;
}) {
  const pair = datePair(version);
  if (!pair) return null;
  const tr = await getTranslator();
  const { t } = tr;
  const gap = gapWords(tr, pair.gapDays);
  const hub = hubOf(version);
  const passage = compact ? firstSentence(pair.group.quote) : pair.group.quote;
  const differs = new Date(pair.a.declared_at!).getUTCFullYear() !== new Date(pair.b.declared_at!).getUTCFullYear();
  const fictional = investigation.material === "fictional";
  const name = pageNamer(version);
  const others = pair.others.map(name);

  return (
    <figure aria-labelledby="two-dates-title">
      <div className="grid gap-5 lg:grid-cols-12 lg:items-end lg:gap-8">
        <div className="lg:col-span-7">
          <p className="eyebrow">{t("overview.twoDates.eyebrow")}</p>
          <h2 id="two-dates-title" className="mt-2 text-h3">{t("overview.twoDates.title", { gap })}</h2>
        </div>
        <div className="flex flex-wrap gap-2 lg:col-span-5 lg:justify-end">
          <Badge className="border-transparent bg-band px-2.5 py-1 text-[13px] text-accent-deep"><Check aria-hidden />{t("overview.twoDates.identical", { length: pair.group.length })}</Badge>
          <Badge variant="outline" className="px-2.5 py-1 text-[13px]"><CalendarRange aria-hidden />{t("overview.twoDates.between", { gap }).replace(/^./, (c) => c.toUpperCase())}</Badge>
        </div>
      </div>
      <div className="mt-8 grid gap-4 md:grid-cols-2">
        <PageCard source={pair.a} hub={hub} passage={passage} differs={differs} fictional={fictional} name={name(pair.a)} tr={tr} />
        <PageCard source={pair.b} hub={hub} passage={passage} differs={differs} fictional={fictional} name={name(pair.b)} tr={tr} />
      </div>
      <figcaption className="mt-6 flex flex-wrap items-center justify-between gap-4">
        <span className="max-w-[70ch] text-[15px] leading-relaxed text-fg-2">
          {t("overview.twoDates.caption")}
          {!compact && others.length ? ` ${t("overview.twoDates.alsoOn", { pages: tr.list(others) })}` : ""}
        </span>
        <Button asChild variant="outline">
          <Link href={evidenceHref(pair.b.id)}>{t("overview.openSavedCopy")} <ArrowRight aria-hidden /></Link>
        </Button>
      </figcaption>
    </figure>
  );
}

/** When each page says it was published, as a chart with a table for screen readers. */
export async function StatedDates({ version, compact = false }: { version: Publication; compact?: boolean }) {
  const rows = statedRows(version);
  if (!rows.length) return null;
  const tr = await getTranslator();
  const { t } = tr;
  const pair = datePair(version);
  const title = pair
    ? t(Date.parse(pair.b.declared_at!) < Date.parse(pair.a.declared_at!) ? "overview.stated.earlier" : "overview.stated.later", { gap: gapWords(tr, pair.gapDays) })
    : t("overview.stated.title");
  const sorted = [...version.sources].filter((s) => s.declared_at).sort((a, b) => Date.parse(a.declared_at!) - Date.parse(b.declared_at!));

  return (
    <figure aria-labelledby="stated-dates-title" className="relative">
      <p className="eyebrow">{t("overview.stated.eyebrow")}</p>
      <h2 id="stated-dates-title" className={compact ? "mt-2 text-[22px] font-medium leading-tight tracking-[-0.015em]" : "mt-2 text-h3"}>{title}</h2>
      <div className="mt-6 min-w-0 overflow-hidden" role="img" aria-label={`${title}. ${t("overview.stated.note")}`}>
        <StatedDatesPlot rows={rows} />
      </div>
      {pair ? (
        <p className="mt-5 flex items-center gap-2 text-[15px] font-medium text-fg">
          {tr.plural("overview.stated.gapDays", pair.gapDays)} <CalendarRange aria-hidden className="size-4" />
        </p>
      ) : null}
      <figcaption className="mt-2 text-[15px] text-fg-2">{t("case.findings.datedLimit")}</figcaption>
      <div className="sr-only left-0 top-0">
      <table>
        <caption>{t("overview.stated.caption")}</caption>
        <thead><tr><th scope="col">{t("overview.stated.page")}</th><th scope="col">{t("overview.stated.date")}</th><th scope="col">{t("overview.stated.saved")}</th></tr></thead>
        <tbody>
          {sorted.map((source) => (
            <tr key={source.id}><td>{source.publisher}</td><td>{formatStated(tr, source.declared_at!)}</td><td>{tr.day(source.collected_at)}</td></tr>
          ))}
        </tbody>
      </table>
      </div>
    </figure>
  );
}
