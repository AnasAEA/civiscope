"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { Badge } from "@/components/primitives/badge";
import { Button } from "@/components/primitives/button";
import { Card } from "@/components/primitives/card";
import {
  formatEpochSeconds,
  visibilityMeta,
  type PublicLiveInvestigation,
} from "@/lib/live-participation";
import { plural } from "../lib/case-view";
import { fetchPublicInvestigations } from "../lib/live-api-client";

export function UnifiedLiveDirectory({
  initialItems,
  material,
  searchQuery,
}: {
  initialItems: PublicLiveInvestigation[];
  material: string;
  searchQuery: string;
}) {
  const [items, setItems] = useState<PublicLiveInvestigation[]>(initialItems);

  useEffect(() => {
    if (initialItems.length > 0) return;
    let cancelled = false;
    void fetchPublicInvestigations()
      .then((loaded) => {
        if (!cancelled) setItems(loaded.filter((item) => item.visibility !== "private"));
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [initialItems]);

  const normalizedSearch = searchQuery.trim().toLowerCase();
  const filtered = items.filter((item) => {
    if (material === "fictional") return false;
    if (material === "needs-evidence" && item.openRequestCount <= 0) return false;
    if (!normalizedSearch) return true;
    return `${item.title} ${item.question ?? ""} ${item.publisher} ${item.seedUrl}`
      .toLowerCase()
      .includes(normalizedSearch);
  });

  if (filtered.length === 0) return null;

  return (
    <section
      className="mt-10"
      aria-labelledby="live-public-investigations-heading"
      data-section="live-directory-section"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="live-public-investigations-heading" className="text-h3">
          Live public-web investigations
        </h2>
        <Link href="/investigations/new" className="link text-[15px] font-medium">
          Start a new investigation
        </Link>
      </div>
      <ul className="mt-5 grid gap-4 md:grid-cols-2 lg:grid-cols-3">
        {filtered.map((item) => {
          const vis = visibilityMeta(item.visibility);
          const detailHref = `/investigations/${item.id}${item.latestVersion ? `?v=${item.latestVersion}` : ""}`;
          const contributeHref = `/investigations/${item.id}${item.latestVersion ? `?v=${item.latestVersion}` : ""}#evidence-requests`;
          return (
            <li key={item.id} className="flex">
              <Card className="flex w-full min-w-0 flex-col gap-4 p-6">
                <div className="flex flex-wrap gap-2">
                  <Badge variant="secondary" className="border-transparent bg-band text-accent-deep">
                    Live · {vis.shortLabel}
                  </Badge>
                  {item.openRequestCount > 0 ? (
                    <Badge variant="outline" className="border-amber-500/40 bg-amber-50 text-amber-900">
                      {item.openRequestCount} open evidence {plural(item.openRequestCount, "request")}
                    </Badge>
                  ) : (
                    <Badge variant="outline">No open requests</Badge>
                  )}
                </div>
                <div>
                  <h3 className="text-[20px] font-medium leading-tight tracking-[-0.015em] text-fg">
                    {item.title}
                  </h3>
                  {item.question ? (
                    <p className="mt-2 text-[15px] leading-relaxed text-fg-2">{item.question}</p>
                  ) : null}
                </div>
                <p className="text-[13.5px] text-muted-foreground">
                  <code>{item.publisher}</code>
                  {" · "}
                  {item.storedArticles} {plural(item.storedArticles, "page")}
                  {item.latestVersion ? ` · V${item.latestVersion}` : ""}
                  {item.updatedAt ? ` · ${formatEpochSeconds(item.updatedAt)}` : ""}
                </p>
                <div className="mt-auto flex flex-wrap gap-2 pt-2">
                  <Button asChild size="sm" variant="outline" className="min-h-11 sm:min-h-9">
                    <Link href={detailHref}>Inspect investigation</Link>
                  </Button>
                  {item.visibility === "public_open" && item.openRequestCount > 0 ? (
                    <Button asChild size="sm" className="min-h-11 bg-accent text-accent-ink hover:bg-mark sm:min-h-9">
                      <Link href={contributeHref}>Contribute evidence</Link>
                    </Button>
                  ) : null}
                </div>
              </Card>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
