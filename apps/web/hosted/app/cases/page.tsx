import Link from "next/link";

import { Badge } from "@/components/primitives/badge";
import { Button } from "@/components/primitives/button";
import { Card } from "@/components/primitives/card";
import {
  CaseFilters,
  CaseGrid,
  filterCases,
  NoCases,
  openRequestCount,
  parseMaterial,
} from "../../components/case/case-index";
import { Unavailable } from "../../components/states";
import { caseHref, getCatalog } from "../../lib/catalog";
import { plural } from "../../lib/case-view";
import { citizenPlatformEnabled } from "../../lib/prototype-config";
import { workspaceConfig } from "../../lib/workspace-config";

export const dynamic = "force-dynamic";
export const metadata = { title: "Published investigations" };

export default async function CasesPage({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const [catalog, query] = await Promise.all([getCatalog(), searchParams]);
  if (!catalog) return <Unavailable />;
  const material = parseMaterial(query.material);
  const rawSearch = Array.isArray(query.q) ? query.q[0] : query.q;
  const searchQuery = (rawSearch ?? "").trim();
  const normalizedSearch = searchQuery.toLowerCase();
  const sortedCatalog = [...catalog.investigations].sort((a, b) => {
    const aDate = Date.parse(a.versions[a.versions.length - 1]?.published_at ?? "") || 0;
    const bDate = Date.parse(b.versions[b.versions.length - 1]?.published_at ?? "") || 0;
    return bDate - aDate;
  });
  const filteredByMaterial = filterCases(sortedCatalog, material);
  const items = normalizedSearch
    ? filteredByMaterial.filter((item) => {
        const current = item.versions[item.versions.length - 1];
        const haystack = [
          item.title,
          item.summary,
          item.question,
          ...(current?.sources.map((s) => s.publisher) ?? []),
        ]
          .join(" ")
          .toLowerCase();
        return haystack.includes(normalizedSearch);
      })
    : filteredByMaterial;
  const fictional = catalog.investigations.some((item) => item.material === "fictional");
  const publicItems = catalog.investigations.filter((item) => item.material !== "fictional");
  const publicOpenItems = publicItems.filter((item) => openRequestCount(item) > 0);
  const publicOpenRequests = publicOpenItems.reduce((sum, item) => sum + openRequestCount(item), 0);
  const publicContributionsOpen = Boolean(workspaceConfig()?.publicRequests) && publicOpenRequests > 0;
  const citizen = citizenPlatformEnabled();
  const liveOrigin = process.env.CIVISCOPE_PUBLIC_INVESTIGATION_ORIGIN ?? "";
  const liveHref = /^https:\/\/civiscope-live-web-\d+\.europe-west9\.run\.app$/.test(liveOrigin)
    ? `${liveOrigin}/live-demo`
    : null;

  return (
    <main id="main" tabIndex={-1} className="frame pb-24 pt-16 md:pt-20">
      <div className="grid gap-6 lg:grid-cols-12 lg:items-end lg:gap-8">
        <div className="lg:col-span-7">
          <h1 className="text-h1">Published investigations</h1>
          <p className="mt-5 max-w-[56ch] text-lead text-fg-2">
            Every investigation starts from one link and shows the saved pages, how they connect, and where primary evidence is still missing.
          </p>
        </div>
        {fictional ? (
          <p className="text-[15.5px] leading-relaxed text-fg-2 lg:col-span-5">
            Published investigations use real public sources. Demonstrations run on fictional websites and are labelled on every page.
          </p>
        ) : null}
      </div>

      <Card className="mt-8 gap-4 border-line bg-surface px-5 py-5 sm:px-6" data-section="cases-participation-banner">
        <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
          <div className="min-w-0 max-w-2xl">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant={publicContributionsOpen ? "secondary" : "outline"}>
                {publicContributionsOpen
                  ? `${publicOpenRequests} open public ${plural(publicOpenRequests, "request")}`
                  : "Public catalog is read-only right now"}
              </Badge>
            </div>
            <p className="mt-2 text-[15px] leading-relaxed text-fg-2">
              {publicContributionsOpen
                ? `${publicOpenItems.length} published ${plural(publicOpenItems.length, "investigation")} currently ${publicOpenItems.length === 1 ? "has" : "have"} open evidence requests accepting contributions.`
                : publicOpenRequests > 0
                  ? "Open evidence requests on published catalog cases currently require an operator invitation to submit directly. You can inspect every case here or participate through the Citizen Portal."
                  : "No published public investigations in this catalog currently have open evidence requests accepting submissions. Demo cases use fictional sites for illustration."}
            </p>
          </div>
          <div className="flex flex-wrap gap-2.5 shrink-0">
            {publicContributionsOpen && publicOpenItems[0] ? (
              <Button asChild size="default" className="min-h-11 bg-accent text-accent-ink hover:bg-mark sm:min-h-9">
                <Link href={`${caseHref(publicOpenItems[0].slug)}?tab=evidence`}>Review open requests</Link>
              </Button>
            ) : null}
            {citizen ? (
              <Button asChild size="default" variant={publicContributionsOpen ? "outline" : "default"} className="min-h-11 sm:min-h-9">
                <Link href="/dashboard">Open Citizen Portal</Link>
              </Button>
            ) : null}
            {liveHref ? (
              <Button asChild size="default" variant="outline" className="min-h-11 sm:min-h-9">
                <a href={liveHref}>Live preview (invitation required)</a>
              </Button>
            ) : null}
          </div>
        </div>
      </Card>

      <div className="mt-10 border-t border-line pt-8">
        {catalog.investigations.length === 0 ? <NoCases /> : (
          <>
            <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
              <CaseFilters items={sortedCatalog} current={material} />
              <form method="get" action="/cases" className="flex w-full max-w-md items-center gap-2">
                {material !== "all" ? <input type="hidden" name="material" value={material} /> : null}
                <label htmlFor="cases-search" className="sr-only">
                  Search investigations
                </label>
                <input
                  id="cases-search"
                  name="q"
                  type="search"
                  defaultValue={searchQuery}
                  placeholder="Search by topic, title, or publisher…"
                  className="min-h-11 w-full rounded-md border border-line-2 bg-bg px-3 text-[15px] text-fg placeholder:text-fg-3 focus-visible:outline-2 focus-visible:outline-accent-strong sm:min-h-10"
                />
                <Button type="submit" variant="outline" className="min-h-11 shrink-0 sm:min-h-10">
                  Search
                </Button>
                {searchQuery ? (
                  <Button asChild variant="ghost" className="min-h-11 shrink-0 sm:min-h-10">
                    <Link href={material === "all" ? "/cases" : `/cases?material=${material}`}>Clear</Link>
                  </Button>
                ) : null}
              </form>
            </div>
            {items.length > 0 ? (
              <CaseGrid items={items} className="mt-8" />
            ) : (
              <Card className="mt-8 items-center gap-2 px-6 py-12 text-center">
                <h2 className="text-[20px] font-medium">No investigations match your selection</h2>
                <p className="max-w-[54ch] text-[15px] text-fg-2">
                  {searchQuery
                    ? `No investigations matched “${searchQuery}”. Try a broader term or clear the search filter.`
                    : material === "needs-evidence"
                      ? "None of the investigations in this catalog currently have open evidence requests."
                      : "Try switching filters to view all published investigations."}
                </p>
                <Button asChild variant="outline" className="mt-3 min-h-11 sm:min-h-9">
                  <Link href="/cases">Show all investigations</Link>
                </Button>
              </Card>
            )}
          </>
        )}
      </div>
    </main>
  );
}
