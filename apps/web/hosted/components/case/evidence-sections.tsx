import { ArrowUpRight, ChevronRight } from "lucide-react";
import Link from "next/link";

import { Badge } from "@/components/primitives/badge";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/primitives/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/primitives/table";
import { cn } from "@/lib/utils";
import type { Investigation, Publication } from "../../lib/catalog-contract";
import {
  connectionGroups, connectionsTitle, CountWord, excerptAnchor, formatStated, hostOf, howFound,
  hubOf, isObserved, pageNamer, rankedSuggestions, relationshipLabel, sharedGroups,
} from "../../lib/case-view";
import { backendText } from "@/lib/i18n/backend";
import { getTranslator } from "../../lib/i18n-server";

const SOURCE_KIND = {
  institutional: "evidence.sourceKind.institutional",
  journalistic: "evidence.sourceKind.journalistic",
  scientific: "evidence.sourceKind.scientific",
  open_data: "evidence.sourceKind.open_data",
  civil_society: "evidence.sourceKind.civil_society",
  legal_record: "evidence.sourceKind.legal_record",
  other: "evidence.sourceKind.other",
} as const;

const KIND_TONE = {
  observed: "border-transparent bg-band text-accent-deep",
  suggested: "border-dashed border-suggest/75 bg-muted/45 text-fg-2",
};

/** Pages around the submitted link, grouped by how each one connects to it. */
export async function Connections({ version, evidenceHref, footer }: {
  version: Publication;
  evidenceHref: (source: string) => string;
  footer?: React.ReactNode;
}) {
  const tr = await getTranslator();
  const { t } = tr;
  const { groups, between } = connectionGroups(version, tr);
  const name = pageNamer(version);
  const byId = new Map(version.sources.map((source) => [source.id, source]));
  return (
    <section aria-labelledby="connections-title">
      <p className="eyebrow">{t("evidence.connections.eyebrow")}</p>
      <h2 id="connections-title" className="mt-2 text-h3">{connectionsTitle(version, tr)}</h2>
      {groups.length === 0 && between.length === 0 ? (
        <Card className="mt-7 px-6 py-6">
          <p className="font-medium">{t("evidence.connections.noneTitle")}</p>
          <p className="text-[15px] text-fg-2">{t("evidence.connections.noneBody")}</p>
        </Card>
      ) : (
        <div className="mt-7 grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {groups.map((group) => (
            <Card key={group.key} className={cn("gap-0 py-0", group.kind === "suggested" && "border-dashed")}>
              <CardHeader className="border-b px-5 py-4 [.border-b]:pb-4">
                <CardDescription className="text-[13px] font-medium">
                  {t(group.kind === "observed" ? "evidence.observed" : group.kind === "suggested" ? "evidence.suggestion" : "evidence.noConnection")}
                </CardDescription>
                <CardTitle className="text-base leading-snug">{group.heading}</CardTitle>
              </CardHeader>
              <ul className="divide-y">
                {group.rows.map((row) => (
                  <li key={row.source.id} className="flex flex-col gap-2 px-5 py-3.5 sm:flex-row sm:items-start sm:justify-between sm:gap-3">
                    <div className="min-w-0">
                      <Link href={evidenceHref(row.source.id)} className="line-clamp-2 text-[15px] font-medium hover:underline">{name(row.source)}</Link>
                      <p className="text-sm text-muted-foreground">{hostOf(row.source.url)}</p>
                    </div>
                    <div className="flex flex-wrap gap-1 sm:shrink-0 sm:flex-col sm:items-end">
                      {row.lanes.map((lane) => (
                        <Badge key={lane.relationship.id} variant="outline" className={KIND_TONE[lane.kind]}>{lane.label}</Badge>
                      ))}
                    </div>
                  </li>
                ))}
              </ul>
            </Card>
          ))}
          {between.length ? (
            <Card className="gap-0 py-0">
              <CardHeader className="border-b px-5 py-4 [.border-b]:pb-4">
                <CardDescription className="text-[13px] font-medium">{t("evidence.observed")}</CardDescription>
                <CardTitle className="text-base leading-snug">{t("evidence.connections.between")}</CardTitle>
              </CardHeader>
              <ul className="divide-y">
                {between.map((relationship) => {
                  const from = byId.get(relationship.from);
                  const to = byId.get(relationship.to);
                  return (
                    <li key={relationship.id} className="grid gap-2 px-5 py-3.5">
                      <Badge variant="outline" className={isObserved(relationship) ? KIND_TONE.observed : KIND_TONE.suggested}>{relationshipLabel(tr, relationship.kind)}</Badge>
                      <p className="text-[15px] leading-snug">
                        {from ? <Link href={evidenceHref(from.id)} className="font-medium hover:underline">{name(from)}</Link> : null}
                        <span className="text-fg-3"> {t("evidence.and")} </span>
                        {to ? <Link href={evidenceHref(to.id)} className="font-medium hover:underline">{name(to)}</Link> : null}
                      </p>
                    </li>
                  );
                })}
              </ul>
            </Card>
          ) : null}
        </div>
      )}
      <p className="mt-5 text-[15px] text-fg-2">{t("evidence.connections.note")}</p>
      {footer}
    </section>
  );
}

/** Every connection with its passages, each one opening the saved page at the highlighted text. */
export async function ConnectionList({ version, evidenceHref }: { version: Publication; evidenceHref: (source: string) => string }) {
  const tr = await getTranslator();
  const { t } = tr;
  const byId = new Map(version.sources.map((source) => [source.id, source]));
  const name = pageNamer(version);
  const ranks = new Map(rankedSuggestions(version).map(({ relationship, rank }) => [relationship.id, rank]));
  const sections = [
    { key: "observed", title: t("evidence.list.observedTitle"), note: t("evidence.list.observedNote"), items: version.relationships.filter(isObserved) },
    { key: "suggested", title: t("evidence.list.suggestedTitle"), note: t("evidence.list.suggestedNote"), items: version.relationships.filter((r) => !isObserved(r)) },
  ];

  return (
    <div className="grid gap-12">
      {sections.map((section) => (
        <section key={section.key} aria-labelledby={`list-${section.key}`}>
          <div className="flex flex-wrap items-baseline justify-between gap-3">
            <h3 id={`list-${section.key}`} className="text-[20px] font-semibold tracking-[-0.01em]">{section.title}</h3>
            <span className="text-sm tabular-nums text-fg-3">{section.items.length}</span>
          </div>
          <p className="mt-1 max-w-[75ch] text-[15px] text-fg-2">{section.note}</p>
          {section.items.length === 0 ? <p className="mt-4 text-[15px] text-fg-3">{t("evidence.list.none")}</p> : (
            <ul className="mt-5 grid gap-3">
              {section.items.map((relationship) => {
                const observed = isObserved(relationship);
                const from = byId.get(relationship.from);
                const to = byId.get(relationship.to);
                return (
                  <li key={relationship.id}>
                    <Card className={cn("gap-0 py-0", !observed && "border-dashed")}>
                      <details className="disclosure group">
                        <summary className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-4">
                          <ChevronRight aria-hidden className="chev size-4 shrink-0 text-fg-3" />
                          <Badge variant="outline" className={observed ? KIND_TONE.observed : KIND_TONE.suggested}>
                            {observed ? t("evidence.observed") : t("evidence.suggestionRank", { rank: ranks.get(relationship.id) ?? "" })}
                          </Badge>
                          <span className="text-[15px] font-medium">{relationshipLabel(tr, relationship.kind)}</span>
                          <span className="text-[15px] text-fg-2">{from ? name(from) : null} <span aria-hidden>→</span><span className="sr-only">{t("evidence.and")}</span> {to ? name(to) : null}</span>
                        </summary>
                        <div className="grid gap-4 border-t px-5 py-5">
                          {relationship.citations.map((citation) => (
                            <figure key={`${citation.source}-${citation.start}`} className="grid gap-2">
                              <figcaption className="text-[13px] font-medium text-fg-3">{byId.get(citation.source)?.publisher}</figcaption>
                              <blockquote lang={byId.get(citation.source)?.jurisdiction === "FR" ? "fr" : undefined} className={cn("border-l-2 pl-4 font-serif text-[16px] leading-[1.6] text-fg-2", observed ? "border-accent-strong" : "border-dashed border-suggest")}>
                                {citation.quote}
                              </blockquote>
                              {/* A full page load, so the passage becomes the :target and gets its highlight. */}
                              <a href={`${evidenceHref(citation.source)}#${excerptAnchor(citation.start, citation.end)}`} className="link w-fit text-sm">
                                {t("evidence.openHighlighted")}
                              </a>
                            </figure>
                          ))}
                          <p className="text-[13px] text-fg-3">{t("evidence.method", { method: relationship.method })}</p>
                        </div>
                      </details>
                    </Card>
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      ))}
    </div>
  );
}

function scopeOf(version: Publication) {
  const hosts = new Set<string>();
  for (const source of version.sources) {
    try {
      const url = new URL(source.url);
      const first = url.pathname.split("/").filter(Boolean)[0];
      hosts.add(`${url.hostname.replace(/^www\./, "")}${first ? `/${first}/` : "/"}`);
    } catch {
      hosts.add(source.url);
    }
  }
  return [...hosts];
}

/** Every saved page in one table: how it was found, the date it states and when Civiscope saved it. */
export async function PagesTable({ investigation, version, evidenceHref, showScope = false }: {
  investigation: Investigation;
  version: Publication;
  evidenceHref: (source: string) => string;
  showScope?: boolean;
}) {
  const tr = await getTranslator();
  const { t } = tr;
  const hub = hubOf(version);
  const shared = new Set(sharedGroups(version).flatMap((group) => [...group.ids]));
  const fictional = investigation.material === "fictional";
  const publishers = new Set(version.sources.map((s) => s.publisher)).size;
  const name = pageNamer(version);

  return (
    <section aria-labelledby="pages-title" id="pages" className="scroll-mt-28">
      <p className="eyebrow">{t("evidence.pages.eyebrow")}</p>
      <h2 id="pages-title" className="mt-2 text-h3">{tr.plural("case.findings.pages", version.sources.length, { n: CountWord(tr, version.sources.length) })}</h2>
      {publishers === 1 ? (
        <p className="mt-3 max-w-[75ch] text-[15px] text-fg-2">{t("evidence.pages.onePublisher")}</p>
      ) : null}
      <Card className="mt-7 gap-0 overflow-hidden py-0">
        <Table className="min-w-[760px] text-[15px]">
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead className="h-11 bg-muted/50 px-5 text-left text-muted-foreground">{t("overview.stated.page")}</TableHead>
              <TableHead className="h-11 bg-muted/50 px-5 text-left text-muted-foreground">{t("evidence.pages.howFound")}</TableHead>
              <TableHead className="h-11 bg-muted/50 px-5 text-left text-muted-foreground">{t("evidence.pages.kind")}</TableHead>
              <TableHead className="h-11 bg-muted/50 px-5 text-left text-muted-foreground">{t("overview.stated.date")}</TableHead>
              <TableHead className="h-11 bg-muted/50 px-5 text-left text-muted-foreground">{t("overview.stated.saved")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {version.sources.map((source) => (
              <TableRow key={source.id}>
                <TableCell className="whitespace-normal px-5 py-3.5 align-top">
                  <Link href={evidenceHref(source.id)} className="line-clamp-2 max-w-[38ch] font-medium leading-snug hover:underline">{name(source)}</Link>
                  {!fictional ? (
                    <a
                      href={source.url}
                      rel="noreferrer"
                      className="mt-0.5 inline-flex min-h-7 items-center gap-1 py-1 text-sm text-muted-foreground hover:text-fg hover:underline"
                      aria-label={t("evidence.pages.original", { host: hostOf(source.url) })}
                    >
                      <span>{hostOf(source.url)}</span>
                      <ArrowUpRight aria-hidden className="size-3.5 shrink-0" />
                    </a>
                  ) : (
                    <span className="mt-0.5 flex items-center gap-1 text-sm text-muted-foreground">{hostOf(source.url)}</span>
                  )}
                </TableCell>
                <TableCell className="px-5 py-3.5 align-top text-fg-2">{howFound(tr, source, hub)}</TableCell>
                <TableCell className="px-5 py-3.5 align-top text-fg-2">{t(source.source_type ? SOURCE_KIND[source.source_type] : "evidence.sourceKind.none")}</TableCell>
                <TableCell className="px-5 py-3.5 align-top">
                  <span className="flex flex-wrap items-center gap-2 tabular-nums">
                    {source.declared_at ? formatStated(tr, source.declared_at) : <span className="text-fg-3">{t("evidence.pages.noDate")}</span>}
                    {shared.has(source.id) ? <Badge className="border-transparent bg-band text-accent-deep">{t("evidence.pages.sameParagraph")}</Badge> : null}
                  </span>
                </TableCell>
                <TableCell className="px-5 py-3.5 align-top tabular-nums text-fg-2">{tr.day(source.collected_at)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Card>
      {showScope ? (
        <div className="mt-10 grid gap-6 lg:grid-cols-2">
          <Card className="gap-3 px-6 py-6">
            <h3 className="text-base font-semibold">{t("evidence.scope.title")}</h3>
            <p className="text-[15px] leading-relaxed text-fg-2">{t("evidence.scope.body", { scope: scopeOf(version).join(", ") })}</p>
          </Card>
          <Card className="gap-3 px-6 py-6">
            <h3 className="text-base font-semibold">{t("evidence.scope.limits")}</h3>
            <ul className="grid list-disc gap-1.5 pl-5 text-[15px] leading-relaxed text-fg-2">
              {version.limitations.map((limitation) => <li key={limitation}>{backendText(tr, limitation)}</li>)}
            </ul>
          </Card>
        </div>
      ) : null}
    </section>
  );
}
