import { ChevronRight, Minus, Plus, RefreshCw, X, type LucideIcon } from "lucide-react";
import Link from "next/link";

import { Badge } from "@/components/primitives/badge";
import { Card } from "@/components/primitives/card";
import type { VersionDiffItem } from "@/components/ui/version-diff-card";
import { cn } from "@/lib/utils";
import { versionHref } from "../../lib/catalog";
import type { Investigation, Publication } from "../../lib/catalog-contract";
import { formatDay } from "../../lib/case-view";
import { publicDiff } from "../../lib/diff";

const DIFF: Record<VersionDiffItem["kind"], { Icon: LucideIcon; tile: string; label: string }> = {
  added: { Icon: Plus, tile: "bg-emerald-100 text-emerald-700", label: "Added" },
  removed: { Icon: Minus, tile: "bg-rose-100 text-rose-700", label: "Removed" },
  suppressed: { Icon: X, tile: "bg-rose-100 text-rose-700", label: "Rejected" },
  changed: { Icon: RefreshCw, tile: "bg-bg-2 text-fg-2", label: "Changed" },
};

const CORRECTION = { reject: "Finding rejected", supersede: "Correction superseded", withdraw: "Correction withdrawn" };

/** Every published update, what changed since the one before, and the reviewer corrections it carries. */
export function HistorySection({ investigation, version, previous }: {
  investigation: Investigation;
  version: Publication;
  previous?: Publication;
}) {
  const diff = previous ? publicDiff(previous, version) : [];
  // Re-running the analysis can replace every connection; list those as counts, with each change one click away.
  const isRelationship = (item: VersionDiffItem) => / relationship between /.test(item.summary);
  const connectionChanges = diff.filter(isRelationship);
  const counted = (["added", "removed", "changed"] as const)
    .map((kind) => [kind, connectionChanges.filter((item) => item.kind === kind).length] as const)
    .filter(([, n]) => n > 0);
  const summary: VersionDiffItem[] = [
    ...counted.map(([kind, n]): VersionDiffItem => ({ kind, summary: `${n} ${n === 1 ? "connection" : "connections"} ${kind}.` })),
    ...diff.filter((item) => !isRelationship(item)),
  ];
  const corrected = version.corrections.some(({ state }) => state === "included");

  return (
    <section aria-labelledby="history" className="grid gap-8 lg:grid-cols-12 lg:gap-12">
      <div className="lg:col-span-4">
        <p className="eyebrow">How has this case changed?</p>
        <h2 id="history" className="mt-2 text-h3">Version history</h2>
        <p className="mt-3 text-[15px] leading-relaxed text-fg-2">
          Each update is published as a new version. Earlier versions stay readable exactly as they were.
        </p>
        <ol className="mt-6 grid gap-2">
          {[...investigation.versions].reverse().map((item) => {
            const current = item.number === version.number;
            return (
              <li key={item.number}>
                <Link
                  href={versionHref(investigation.slug, item.number)}
                  aria-current={current ? "page" : undefined}
                  className={cn(
                    "flex min-h-11 items-center justify-between gap-3 rounded-lg border px-4 py-2.5 text-[15px] transition-colors",
                    current ? "border-accent-strong bg-band/60 font-medium" : "hover:bg-bg-1",
                  )}
                >
                  <span>V{item.number} · {formatDay(item.published_at)}</span>
                  <span className="text-[13px] text-fg-3">{item.sources.length} pages</span>
                </Link>
              </li>
            );
          })}
        </ol>
      </div>

      <div className="grid content-start gap-6 lg:col-span-8">
        {previous ? (
          <Card className="gap-0 py-0" aria-label={`Version V${version.number} summary`} role="region">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b px-5 py-4">
              <p className="font-medium">V{version.number} <span className="font-normal text-fg-2">compared with V{previous.number}</span></p>
              <Badge variant="secondary">Approved public versions</Badge>
            </div>
            {summary.length ? (
              <ul className="divide-y">
                {summary.map((item, index) => {
                  const style = DIFF[item.kind];
                  return (
                    <li key={`${item.kind}-${index}`} className="flex gap-3 px-5 py-3.5">
                      <span className={cn("mt-0.5 inline-flex size-6 shrink-0 items-center justify-center rounded-md", style.tile)}>
                        <style.Icon aria-hidden className="size-3.5" />
                        <span className="sr-only">{style.label}: </span>
                      </span>
                      <div className="text-[15px] leading-relaxed">
                        <p>{item.summary}</p>
                        {item.detail ? <p className="mt-1 text-fg-2">{item.detail}</p> : null}
                      </div>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="px-5 py-4 text-[15px] text-fg-2">No changes detected in the published material available for comparison.</p>
            )}
            {connectionChanges.length ? (
              <details className="disclosure border-t px-5 py-4 text-[14px]">
                <summary className="inline-flex cursor-pointer items-center gap-1.5 font-medium"><ChevronRight aria-hidden className="chev size-4" /> Show each change</summary>
                <ul className="mt-3 grid gap-2 text-fg-2">
                  {connectionChanges.map((item, index) => <li key={index}>{item.summary}</li>)}
                </ul>
              </details>
            ) : null}
          </Card>
        ) : (
          <Card className="px-5 py-5"><p className="text-[15px] text-fg-2">V{version.number} is the first published version of this case.</p></Card>
        )}
        {previous && corrected ? (
          <p className="text-[15px] text-fg-2">A reviewer&apos;s correction applies to one finding. The case as a whole stays unendorsed.</p>
        ) : null}
        {previous && (!previous.requests || !version.requests) ? (
          <p className="text-[15px] text-fg-2">Evidence requests could not be compared between these publications.</p>
        ) : null}

        <div>
          <h3 className="text-[18px] font-semibold tracking-[-0.01em]">Corrections</h3>
          {version.corrections.length === 0 ? (
            <p className="mt-2 text-[15px] text-fg-2">No corrections published for this version.</p>
          ) : (
            <ul className="mt-3 grid gap-3">
              {version.corrections.map((correction, index) => (
                <li key={`${correction.at}-${index}`}>
                  <Card className="gap-1.5 px-5 py-4">
                    <p className="text-[15px] font-medium">
                      {CORRECTION[correction.action]} for V{correction.target}
                      <span className="font-normal text-fg-3"> · {correction.state === "included" ? "Applied to this version" : "Recorded"}, {formatDay(correction.at)}</span>
                    </p>
                    {correction.note ? <p className="text-[15px] leading-relaxed text-fg-2">{correction.note}</p> : null}
                  </Card>
                </li>
              ))}
            </ul>
          )}
        </div>
        <details className="disclosure group text-[14px] text-fg-2">
          <summary className="inline-flex min-h-9 items-center gap-1.5 font-medium text-fg"><ChevronRight aria-hidden className="chev size-4" /> Technical record</summary>
          <p className="mt-2 break-all text-[13px] text-fg-2">
            Analysis run <code className="[font-family:ui-monospace,SFMono-Regular,Menlo,monospace] text-[12.5px] text-fg">{version.machine_id}</code>
          </p>
        </details>
      </div>
    </section>
  );
}
