import { ArrowRight } from "lucide-react";
import Link from "next/link";

import { Badge } from "@/components/primitives/badge";
import { Card, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/primitives/card";
import { cn } from "@/lib/utils";
import { caseHref } from "../../lib/catalog";
import type { Investigation } from "../../lib/catalog-contract";
import { caseStats, formatDay, hostOf, plural } from "../../lib/case-view";

export type Material = "all" | "needs-evidence" | "public" | "fictional";

export function materialLabel(investigation: Investigation) {
  if (investigation.material === "fictional") return "Demonstration · fictional sites";
  const current = investigation.versions[investigation.versions.length - 1];
  return current.sources.some((source) => hostOf(source.url).endsWith("gov.uk"))
    ? "Published investigation · GOV.UK"
    : "Published investigation";
}

export function openRequestCount(investigation: Investigation): number {
  const current = investigation.versions[investigation.versions.length - 1];
  return caseStats(current).openRequests;
}

/** Published cases as cards. The title is the link; a pseudo-element stretches it over the whole card. */
export function CaseGrid({ items, className, heading: Heading = "h2" }: {
  items: Investigation[];
  className?: string;
  heading?: "h2" | "h3";
}) {
  return (
    <ul className={cn("grid gap-4 md:grid-cols-2 lg:grid-cols-3", className)}>
      {items.map((investigation) => {
        const current = investigation.versions[investigation.versions.length - 1];
        const stats = caseStats(current);
        const isDemo = investigation.material === "fictional";
        return (
          <li key={investigation.slug} className="flex">
            <Card className="group relative w-full min-w-0 gap-5 transition-shadow focus-within:ring-2 focus-within:ring-ring hover:shadow-md">
              <CardHeader className="px-6">
                <div className="flex flex-wrap gap-2">
                  <Badge
                    variant={isDemo ? "outline" : "secondary"}
                    className={isDemo ? "border-line-2 text-fg-2" : "border-transparent bg-band text-accent-deep"}
                  >
                    {materialLabel(investigation)}
                  </Badge>
                  {stats.openRequests > 0 ? (
                    <Badge variant="outline" className="border-amber-500/40 bg-amber-50 text-amber-900">
                      {stats.openRequests} open evidence {plural(stats.openRequests, "request")}
                    </Badge>
                  ) : null}
                  {current.status === "partial" ? <Badge variant="outline">Partly collected</Badge> : null}
                </div>
                <CardTitle className="mt-3 text-[22px] leading-tight tracking-[-0.015em]">
                  <Heading className="font-[inherit] text-[inherit] leading-[inherit] tracking-[inherit]">
                    <Link href={caseHref(investigation.slug)} className="outline-none after:absolute after:inset-0 after:rounded-xl">
                      {investigation.title}
                    </Link>
                  </Heading>
                </CardTitle>
                <CardDescription className="text-[15.5px] leading-relaxed">{investigation.summary}</CardDescription>
              </CardHeader>
              <CardFooter className="mt-auto justify-between border-t px-6 text-[14px] text-muted-foreground [.border-t]:pt-4">
                <span className="flex flex-wrap gap-x-4 gap-y-1 tabular-nums">
                  <span>{stats.pages} {plural(stats.pages, "page")}</span>
                  <span>
                    {stats.openRequests > 0
                      ? `${stats.openRequests} open ${plural(stats.openRequests, "request")}`
                      : "No open requests"}
                  </span>
                  <span>Updated {formatDay(current.published_at)}</span>
                </span>
                <ArrowRight aria-hidden className="size-4 shrink-0 text-foreground transition-transform group-hover:translate-x-0.5" />
              </CardFooter>
            </Card>
          </li>
        );
      })}
    </ul>
  );
}

const FILTERS: { key: Material; label: string; match: (item: Investigation) => boolean }[] = [
  { key: "all", label: "All investigations", match: () => true },
  { key: "needs-evidence", label: "Needs evidence", match: (item) => openRequestCount(item) > 0 },
  { key: "public", label: "Published investigations", match: (item) => item.material !== "fictional" },
  { key: "fictional", label: "Demonstrations", match: (item) => item.material === "fictional" },
];

export function parseMaterial(value: string | string[] | undefined): Material {
  const key = Array.isArray(value) ? value[0] : value;
  return FILTERS.some((filter) => filter.key === key) ? (key as Material) : "all";
}

/** Segmented filter by open evidence need and material kind. */
export function CaseFilters({ items, current }: { items: Investigation[]; current: Material }) {
  const hasFictional = items.some((item) => item.material === "fictional");
  const hasPublic = items.some((item) => item.material !== "fictional");
  const visibleFilters = FILTERS.filter((filter) => {
    if (filter.key === "fictional" || filter.key === "public") return hasFictional && hasPublic;
    return true;
  });
  return (
    <nav aria-label="Filter cases" className="inline-flex max-w-full flex-wrap gap-1 rounded-lg bg-muted p-1">
      {visibleFilters.map((filter) => {
        const active = filter.key === current;
        return (
          <Link
            key={filter.key}
            href={filter.key === "all" ? "/cases" : `/cases?material=${filter.key}`}
            aria-current={active ? "page" : undefined}
            scroll={false}
            className={cn(
              "inline-flex min-h-11 items-center gap-2 rounded-md px-3 text-[15px] font-medium transition-colors sm:min-h-9",
              active ? "bg-background text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
            )}
          >
            {filter.label}
            <span className="text-[13px] tabular-nums text-muted-foreground">{items.filter(filter.match).length}</span>
          </Link>
        );
      })}
    </nav>
  );
}

export function filterCases(items: Investigation[], material: Material) {
  return items.filter(FILTERS.find((filter) => filter.key === material)!.match);
}

/** Empty catalog. */
export function NoCases() {
  return (
    <Card className="items-center gap-2 px-6 py-14 text-center">
      <h2 className="text-[22px] font-medium">No published investigations</h2>
      <p className="text-[15px] text-fg-2">No investigations have been approved for publication yet.</p>
    </Card>
  );
}
