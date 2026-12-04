import { CalendarRange, FileSearch, Lock, Scale, type LucideIcon } from "lucide-react";
import Link from "next/link";

import { Badge } from "@/components/primitives/badge";
import { Card } from "@/components/primitives/card";
import { evidenceRequestLabel } from "@/lib/evidence-requests";
import { cn } from "@/lib/utils";
import type { Investigation, Publication } from "../../lib/catalog-contract";
import type { EvidenceRequest } from "../../lib/case-view";
import { getTranslator } from "../../lib/i18n-server";
import { unifiedLiveEnabled } from "../../lib/unified-live-server";
import { workspaceConfig } from "../../lib/workspace-config";

type Kind = EvidenceRequest["kind"];

/** Fixed wording per request kind: why the gap matters and what kind of page would close it. */
const KIND_COPY = {
  missing_primary_source: {
    why: "requests.why.missing_primary_source",
    helps: "requests.helps.missing_primary_source",
    Icon: FileSearch, card: "from-teal-50", tile: "bg-teal-100 text-teal-700", text: "text-teal-700",
  },
  inaccessible_document: {
    why: "requests.why.inaccessible_document",
    helps: "requests.helps.inaccessible_document",
    Icon: Lock, card: "from-rose-50", tile: "bg-rose-100 text-rose-700", text: "text-rose-700",
  },
  conflicting_publication_date: {
    why: "requests.why.conflicting_publication_date",
    helps: "requests.helps.conflicting_publication_date",
    Icon: CalendarRange, card: "from-indigo-50", tile: "bg-indigo-100 text-indigo-700", text: "text-indigo-700",
  },
  insufficient_independent_corroboration: {
    why: "requests.why.insufficient_independent_corroboration",
    helps: "requests.helps.insufficient_independent_corroboration",
    Icon: Scale, card: "from-violet-50", tile: "bg-violet-100 text-violet-700", text: "text-violet-700",
  },
} as const satisfies Record<Kind, { why: string; helps: string; Icon: LucideIcon; card: string; tile: string; text: string }>;

const GAP = {
  open: { label: "requests.gap.open", className: "border-transparent bg-amber-100 text-amber-900" },
  resolved: { label: "requests.gap.resolved", className: "border-transparent bg-emerald-100 text-emerald-800" },
  unknown: { label: "requests.gap.unknown", className: "" },
} as const;

/** Overview cards: one per request, linking to the full list. */
export async function RequestCards({ version, base }: { version: Publication; base: string }) {
  const items = version.requests?.items ?? [];
  if (!items.length) return null;
  const tr = await getTranslator();
  const { t } = tr;
  return (
    <section aria-labelledby="requests-title">
      <p className="eyebrow">{t("requests.eyebrow")}</p>
      <h2 id="requests-title" className="mt-2 text-h3">{tr.plural("requests.count", items.length)}</h2>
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
                  <Badge variant="outline" className={GAP[request.gap].className}>{t(GAP[request.gap].label)}</Badge>
                </div>
                <div>
                  <h3 className="text-[18px] font-semibold leading-snug tracking-[-0.01em]">{evidenceRequestLabel(tr, request.kind)}</h3>
                  <p className="mt-2 text-[15px] leading-relaxed text-fg-2">{t(copy.why)}</p>
                </div>
                <Link href={`${base}?tab=evidence#request-${index + 1}`} scroll={false} className={cn("link mt-auto w-fit text-[15px] font-medium", copy.text)}>
                  {t("requests.seeHelp")}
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
export async function RequestList({ investigation, version, evidenceHref }: {
  investigation: Investigation;
  version: Publication;
  evidenceHref: (source: string) => string;
}) {
  const tr = await getTranslator();
  const { t } = tr;
  const fictional = investigation.material === "fictional";
  const unifiedLive = unifiedLiveEnabled();
  const invitations = !unifiedLive && !fictional && workspaceConfig()?.publicRequests;
  const byId = new Map(version.sources.map((source) => [source.id, source]));

  return (
    <section aria-labelledby="public-evidence-requests">
      <p className="eyebrow">{t("requests.eyebrow")}</p>
      <h2 id="public-evidence-requests" className="mt-2 text-h3">{t("requests.title")}</h2>
      {version.requests === null ? (
        <Card className="mt-7 gap-2 px-6 py-6">
          <p className="font-medium">{t("requests.unavailable")}</p>
          <p className="max-w-[75ch] text-[15px] leading-relaxed text-fg-2">
            {t("requests.unavailableBody")}{" "}
            {t(unifiedLive ? "requests.unavailableLive" : "requests.unavailableInvite")}
          </p>
        </Card>
      ) : version.requests.items.length === 0 ? (
        <Card className="mt-7 px-6 py-6"><p className="font-medium">{t("requests.noneApproved")}</p></Card>
      ) : (
        <>
          <p className="mt-3 max-w-[75ch] text-[15px] leading-relaxed text-fg-2">
            {t(fictional ? "requests.introFictional" : "requests.intro")}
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
                          <Badge variant="outline" className={GAP[request.gap].className}>{t(GAP[request.gap].label)}</Badge>
                        </div>
                        <h3 className="mt-4 text-[22px] font-medium leading-snug tracking-[-0.015em]">{evidenceRequestLabel(tr, request.kind)}</h3>
                        <p className="mt-3 max-w-[66ch] text-[15.5px] leading-relaxed text-fg-2">{t(copy.why)}</p>
                        <p className="mt-5 text-[14px] font-medium">{t("requests.whatHelps")}</p>
                        <p className="mt-1 max-w-[66ch] text-[15.5px] leading-relaxed">{t(copy.helps)}</p>
                        {invitations && ref && request.gap === "open" ? (
                          <div className="mt-5">
                            <Link
                              href={`/workspace/contribute/${ref}`}
                              className="inline-flex min-h-11 items-center rounded-md bg-accent px-4 py-2 text-[15px] font-medium text-accent-ink transition-colors hover:bg-mark sm:min-h-10"
                            >
                              {t("requests.submitInvite")}
                            </Link>
                          </div>
                        ) : null}
                      </div>
                      <div className="grid content-start gap-5 lg:border-l lg:pl-8">
                        <div>
                          <p className="text-[14px] font-medium">{t("requests.supporting")}</p>
                          {pages.length ? (
                            <ul className="mt-1.5 grid gap-1 text-[15px]">
                              {pages.map((page) => <li key={page.id}><Link href={evidenceHref(page.id)} className="link">{page.title}</Link></li>)}
                            </ul>
                          ) : <p className="mt-1 text-[15px] text-fg-2">{t("requests.noSupporting")}</p>}
                        </div>
                        {received.length ? (
                          <div>
                            <p className="text-[14px] font-medium">{t("requests.candidates")}</p>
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
