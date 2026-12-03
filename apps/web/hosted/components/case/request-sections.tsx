import { CalendarRange, FileSearch, Lock, Scale, type LucideIcon } from "lucide-react";
import Link from "next/link";

import { Badge } from "@/components/primitives/badge";
import { Card } from "@/components/primitives/card";
import { EVIDENCE_REQUEST_LABELS } from "@/lib/evidence-requests";
import { cn } from "@/lib/utils";
import type { Investigation, Publication } from "../../lib/catalog-contract";
import { plural, type EvidenceRequest } from "../../lib/case-view";
import { unifiedLiveEnabled } from "../../lib/unified-live-server";
import { workspaceConfig } from "../../lib/workspace-config";

type Kind = EvidenceRequest["kind"];

/** Fixed wording per request kind: why the gap matters and what kind of page would close it. */
const KIND_COPY: Record<Kind, { why: string; helps: string; Icon: LucideIcon; card: string; tile: string; text: string }> = {
  missing_primary_source: {
    why: "The saved pages refer to a document that Civiscope could not find among them.",
    helps: "The original document, from the body that issued it.",
    Icon: FileSearch, card: "from-teal-50", tile: "bg-teal-100 text-teal-700", text: "text-teal-700",
  },
  inaccessible_document: {
    why: "A page in scope could not be saved, so nothing it says is part of this case.",
    helps: "A public copy of the same page, or an archived version of it.",
    Icon: Lock, card: "from-rose-50", tile: "bg-rose-100 text-rose-700", text: "text-rose-700",
  },
  conflicting_publication_date: {
    why: "Pages carrying the same text state different publication dates.",
    helps: "The earliest dated copy, or a record of when the text was first published.",
    Icon: CalendarRange, card: "from-indigo-50", tile: "bg-indigo-100 text-indigo-700", text: "text-indigo-700",
  },
  insufficient_independent_corroboration: {
    why: "Every saved page comes from the same publisher or repeats the same account.",
    helps: "A page from a different publisher that reports on the same events.",
    Icon: Scale, card: "from-violet-50", tile: "bg-violet-100 text-violet-700", text: "text-violet-700",
  },
};

const GAP = {
  open: { label: "Gap open", className: "border-transparent bg-amber-100 text-amber-900" },
  resolved: { label: "Gap resolved", className: "border-transparent bg-emerald-100 text-emerald-800" },
  unknown: { label: "Gap not evaluated", className: "" },
} as const;

/** Overview cards: one per request, linking to the full list. */
export function RequestCards({ version, base }: { version: Publication; base: string }) {
  const items = version.requests?.items ?? [];
  if (!items.length) return null;
  return (
    <section aria-labelledby="requests-title">
      <p className="eyebrow">What evidence is still missing?</p>
      <h2 id="requests-title" className="mt-2 text-h3">
        {items.length} {plural(items.length, "request")} for evidence
      </h2>
      <ul className="mt-7 grid gap-4 md:grid-cols-2 lg:grid-cols-3">
        {items.map((request, index) => {
          const copy = KIND_COPY[request.kind];
          return (
            <li key={`${request.kind}-${index}`} className="flex">
              <Card className={cn("w-full gap-5 bg-linear-to-b to-card px-6 py-6", copy.card)}>
                <div className="flex items-start justify-between gap-3">
                  <span className={cn("inline-flex size-11 items-center justify-center rounded-xl", copy.tile)}>
                    <copy.Icon aria-hidden className="size-5.5" />
                  </span>
                  <Badge variant="outline" className={GAP[request.gap].className}>{GAP[request.gap].label}</Badge>
                </div>
                <div>
                  <h3 className="text-[18px] font-semibold leading-snug tracking-[-0.01em]">{EVIDENCE_REQUEST_LABELS[request.kind]}</h3>
                  <p className="mt-2 text-[15px] leading-relaxed text-fg-2">{copy.why}</p>
                </div>
                <Link href={`${base}?tab=evidence#request-${index + 1}`} scroll={false} className={cn("link mt-auto w-fit text-[15px] font-medium", copy.text)}>
                  See what would help
                </Link>
              </Card>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** Full request list: why each gap matters, what would close it, and the pages it concerns. */
export function RequestList({ investigation, version, evidenceHref }: {
  investigation: Investigation;
  version: Publication;
  evidenceHref: (source: string) => string;
}) {
  const fictional = investigation.material === "fictional";
  const unifiedLive = unifiedLiveEnabled();
  const invitations = !unifiedLive && !fictional && workspaceConfig()?.publicRequests;
  const byId = new Map(version.sources.map((source) => [source.id, source]));

  return (
    <section aria-labelledby="public-evidence-requests">
      <p className="eyebrow">What evidence is still missing?</p>
      <h2 id="public-evidence-requests" className="mt-2 text-h3">Evidence requests</h2>
      {version.requests === null ? (
        <Card className="mt-7 gap-2 px-6 py-6">
          <p className="font-medium">Evidence requests are unavailable for this publication.</p>
          <p className="max-w-[75ch] text-[15px] leading-relaxed text-fg-2">
            When a case publishes calls for missing evidence, each gap appears here: an original document, a page that
            could not be saved, a date to check, or a source outside the original publisher.{" "}
            {unifiedLive
              ? "You can browse live investigations that are open to contributions in the directory."
              : "Sending a page needs an invitation, and a page that is sent never settles a question on its own."}
          </p>
        </Card>
      ) : version.requests.items.length === 0 ? (
        <Card className="mt-7 px-6 py-6"><p className="font-medium">No evidence requests were approved for this version.</p></Card>
      ) : (
        <>
          <p className="mt-3 max-w-[75ch] text-[15px] leading-relaxed text-fg-2">
            {fictional
              ? "These requests and the pages sent in reply belong to the fictional demonstration."
              : "Each request names a specific evidence gap. When a submitted source is collected, Civiscope saves a dated copy and links it as candidate evidence in a new version — receiving a source never verifies a claim automatically."}
          </p>
          <ol className="mt-7 grid gap-5">
            {version.requests.items.map((request, index) => {
              const copy = KIND_COPY[request.kind];
              const pages = request.sources.map((id) => byId.get(id)).filter((s) => s !== undefined);
              const received = request.candidates.map((id) => byId.get(id)).filter((s) => s !== undefined);
              const ref = "ref" in request ? (request.ref as string | undefined) : undefined;
              return (
                <li key={`${request.kind}-${index}`} id={`request-${index + 1}`} className="scroll-mt-28">
                  <Card className="gap-0 py-0" data-request-kind={request.kind}>
                    <div className="grid gap-6 p-5 md:p-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,0.8fr)] lg:gap-12">
                      <div>
                        <div className="flex flex-wrap items-center gap-3">
                          <span className={cn("inline-flex size-9 items-center justify-center rounded-lg", copy.tile)}>
                            <copy.Icon aria-hidden className="size-4.5" />
                          </span>
                          <Badge variant="outline" className={GAP[request.gap].className}>{GAP[request.gap].label}</Badge>
                        </div>
                        <h3 className="mt-4 text-[22px] font-medium leading-snug tracking-[-0.015em]">{EVIDENCE_REQUEST_LABELS[request.kind]}</h3>
                        <p className="mt-3 max-w-[66ch] text-[15.5px] leading-relaxed text-fg-2">{copy.why}</p>
                        <p className="mt-5 text-[14px] font-medium">What would help</p>
                        <p className="mt-1 max-w-[66ch] text-[15.5px] leading-relaxed">{copy.helps}</p>
                        {invitations && ref && request.gap === "open" ? (
                          <div className="mt-5">
                            <Link
                              href={`/workspace/contribute/${ref}`}
                              className="inline-flex min-h-11 items-center rounded-md bg-accent px-4 py-2 text-[15px] font-medium text-accent-ink transition-colors hover:bg-mark sm:min-h-10"
                            >
                              Submit a primary source (invitation required)
                            </Link>
                          </div>
                        ) : null}
                      </div>
                      <div className="grid content-start gap-5 lg:border-l lg:pl-8">
                        <div>
                          <p className="text-[14px] font-medium">Supporting evidence</p>
                          {pages.length ? (
                            <ul className="mt-1.5 grid gap-1 text-[15px]">
                              {pages.map((page) => <li key={page.id}><Link href={evidenceHref(page.id)} className="link">{page.title}</Link></li>)}
                            </ul>
                          ) : <p className="mt-1 text-[15px] text-fg-2">No supporting page is stored in this publication.</p>}
                        </div>
                        {received.length ? (
                          <div>
                            <p className="text-[14px] font-medium">Candidate evidence received</p>
                            <ul className="mt-1.5 grid gap-1 text-[15px]">
                              {received.map((page) => <li key={page.id}><Link href={evidenceHref(page.id)} className="link">{page.title}</Link></li>)}
                            </ul>
                          </div>
                        ) : null}
                      </div>
                    </div>
                  </Card>
                </li>
              );
            })}
          </ol>
        </>
      )}
    </section>
  );
}
