import { ArrowRight, CalendarRange, Check } from "lucide-react";
import Link from "next/link";

import { Badge } from "@/components/primitives/badge";
import { Button } from "@/components/primitives/button";
import { Card, CardContent, CardHeader } from "@/components/primitives/card";
import type { Investigation, Publication } from "../../lib/catalog-contract";
import {
  caseFindings, datePair, formatDay, formatStated, gapWords, hostOf, howFound, hubOf, pageNamer, statedRows, type Source,
} from "../../lib/case-view";
import { StatedDatesPlot } from "../charts/stated-dates-plot";

const firstSentence = (text: string) => {
  const match = /^.{40,}?[.!?](\s|$)/.exec(text);
  return match ? `${match[0].trim()} […]` : text;
};
const langOf = (source: Source) => (source.jurisdiction === "FR" ? "fr" : undefined);

/** What the case shows, each finding next to the limit that qualifies it. */
export function Findings({ version }: { version: Publication }) {
  const findings = caseFindings(version);
  return (
    <section aria-labelledby="findings-title">
      <div className="grid gap-5 lg:grid-cols-12 lg:items-end lg:gap-8">
        <div className="lg:col-span-7">
          <p className="eyebrow">What this case shows</p>
          <h2 id="findings-title" className="mt-2 text-h3">What the case shows, and what limits each finding</h2>
        </div>
        <p className="text-[15px] leading-relaxed text-fg-2 lg:col-span-5">
          Civiscope saved a dated copy of each page, recorded the links and repeated passages it found, and kept model
          suggestions apart. Nothing here is a verdict.
        </p>
      </div>
      <Card className="mt-7 gap-0 overflow-hidden py-0">
        <div className="hidden grid-cols-2 gap-12 border-b bg-muted/50 px-5 py-3 text-[13px] font-medium text-muted-foreground lg:grid">
          <span>Finding</span>
          <span>What limits it</span>
        </div>
        <ol className="divide-y">
          {findings.map((item) => (
            <li key={item.finding} className="grid gap-3 px-5 py-5 lg:grid-cols-2 lg:gap-12">
              <div>
                <p className="text-[16px] leading-snug text-fg">{item.finding}</p>
                <a href={`#${item.anchor}`} className="link mt-2 inline-block text-sm">{item.cta}</a>
              </div>
              <p className="border-l-2 border-line-2 pl-4 text-[15px] leading-relaxed text-fg-2 lg:border-0 lg:pl-0">
                <span className="sr-only">What limits it: </span>{item.limit}
              </p>
            </li>
          ))}
        </ol>
      </Card>
    </section>
  );
}

function YearMarked({ iso, differs }: { iso: string; differs: boolean }) {
  const text = formatStated(iso);
  const match = /(\d{4})/.exec(text);
  if (!match || !differs) return <>{text}</>;
  const [before, after] = [text.slice(0, match.index), text.slice(match.index + 4)];
  return <>{before}<mark className="diff-mark"><span className="sr-only">differs: </span>{match[1]}</mark>{after}</>;
}

function PageCard({ source, hub, passage, differs, fictional, name }: {
  source: Source; hub: Source; passage: string; differs: boolean; fictional: boolean; name: string;
}) {
  return (
    <Card className="min-w-0 gap-5 py-6">
      <CardHeader className="flex flex-wrap items-start justify-between gap-2 px-6">
        <span className="min-w-0 max-w-full">
          <span className="block truncate text-[15px] font-medium">{name}</span>
          <span className="block truncate text-[13px] text-muted-foreground">{hostOf(source.url)}</span>
        </span>
        <span className="flex flex-wrap gap-1.5">
          {fictional ? <Badge variant="outline">Fictional site</Badge> : null}
          <Badge variant="secondary">{howFound(source, hub)}</Badge>
        </span>
      </CardHeader>
      <CardContent className="grid gap-5 px-6">
        <div>
          <p className="text-[13px] text-muted-foreground">Date the page states</p>
          <p className="mt-1 font-serif text-[22px] leading-snug text-foreground">
            <YearMarked iso={source.declared_at!} differs={differs} />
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
export function TwoDates({ investigation, version, evidenceHref, compact = false }: {
  investigation: Investigation;
  version: Publication;
  evidenceHref: (source: string) => string;
  compact?: boolean;
}) {
  const pair = datePair(version);
  if (!pair) return null;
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
          <p className="eyebrow">Is this really the same text?</p>
          <h2 id="two-dates-title" className="mt-2 text-h3">The paragraph matches word for word. The dates are {gapWords(pair.gapDays)} apart.</h2>
        </div>
        <div className="flex flex-wrap gap-2 lg:col-span-5 lg:justify-end">
          <Badge className="border-transparent bg-band px-2.5 py-1 text-[13px] text-accent-deep"><Check aria-hidden />Identical, {pair.group.length} characters</Badge>
          <Badge variant="outline" className="px-2.5 py-1 text-[13px]"><CalendarRange aria-hidden />{gapWords(pair.gapDays).replace(/^./, (c) => c.toUpperCase())} between the dates</Badge>
        </div>
      </div>
      <div className="mt-8 grid gap-4 md:grid-cols-2">
        <PageCard source={pair.a} hub={hub} passage={passage} differs={differs} fictional={fictional} name={name(pair.a)} />
        <PageCard source={pair.b} hub={hub} passage={passage} differs={differs} fictional={fictional} name={name(pair.b)} />
      </div>
      <figcaption className="mt-6 flex flex-wrap items-center justify-between gap-4">
        <span className="max-w-[70ch] text-[15px] leading-relaxed text-fg-2">
          Each date is the page&apos;s own claim. Civiscope does not decide which is right.
          {!compact && others.length ? ` The same paragraph is also on ${others.join(", ")}.` : ""}
        </span>
        <Button asChild variant="outline">
          <Link href={evidenceHref(pair.b.id)}>Open the saved copy <ArrowRight aria-hidden /></Link>
        </Button>
      </figcaption>
    </figure>
  );
}

/** When each page says it was published, as a chart with a table for screen readers. */
export function StatedDates({ version, compact = false }: { version: Publication; compact?: boolean }) {
  const rows = statedRows(version);
  if (!rows.length) return null;
  const pair = datePair(version);
  const title = pair
    ? `One copy dates the same paragraph ${gapWords(pair.gapDays)} ${Date.parse(pair.b.declared_at!) < Date.parse(pair.a.declared_at!) ? "earlier" : "later"}`
    : "When each page says it was published";
  const sorted = [...version.sources].filter((s) => s.declared_at).sort((a, b) => Date.parse(a.declared_at!) - Date.parse(b.declared_at!));

  return (
    <figure aria-labelledby="stated-dates-title" className="relative">
      <p className="eyebrow">When does each page say it was published?</p>
      <h2 id="stated-dates-title" className={compact ? "mt-2 text-[22px] font-medium leading-tight tracking-[-0.015em]" : "mt-2 text-h3"}>{title}</h2>
      <div className="mt-6 min-w-0 overflow-hidden" role="img" aria-label={`${title}. Each date is the one the page states about itself.`}>
        <StatedDatesPlot rows={rows} />
      </div>
      {pair ? (
        <p className="mt-5 flex items-center gap-2 text-[15px] font-medium text-fg">
          {pair.gapDays} days between the two dates on the same paragraph <CalendarRange aria-hidden className="size-4" />
        </p>
      ) : null}
      <figcaption className="mt-2 text-[15px] text-fg-2">Each date is the one the page states about itself. Civiscope does not decide which is right.</figcaption>
      <div className="sr-only left-0 top-0">
      <table>
        <caption>Dates stated by each saved page</caption>
        <thead><tr><th scope="col">Page</th><th scope="col">Date it states</th><th scope="col">Saved</th></tr></thead>
        <tbody>
          {sorted.map((source) => (
            <tr key={source.id}><td>{source.publisher}</td><td>{formatStated(source.declared_at!)}</td><td>{formatDay(source.collected_at)}</td></tr>
          ))}
        </tbody>
      </table>
      </div>
    </figure>
  );
}
