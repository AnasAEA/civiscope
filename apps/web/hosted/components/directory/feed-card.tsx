"use client";

import { ArrowRight, BookOpen, FileText, Globe, Plus } from "lucide-react";
import Link from "next/link";
import type { ComponentProps } from "react";

import { Button } from "@/components/primitives/button";
import { useI18n } from "@/lib/i18n/react";
import { cn } from "@/lib/utils";
import type { FeedItem } from "./feed-item";

const PARTICIPATION = {
  open: { label: "feed.participation.open", style: "border-accent-deep/15 bg-band text-accent-deep" },
  "read-only": { label: "feed.participation.readOnly", style: "border-line bg-bg-1 text-fg-2" },
  invitation: { label: "feed.participation.invitation", style: "border-line bg-bg-1 text-fg-2" },
  demo: { label: "caseHeader.fictional", style: "border-line bg-bg-1 text-fg-2" },
} as const;

const COLLECTION_STATUS = {
  complete: "feed.status.complete",
  partial: "feed.status.partial",
  running: "feed.status.running",
  cancelling: "feed.status.cancelling",
  failed: "feed.status.failed",
  cancelled: "feed.status.cancelled",
} as const;

function DossierLink({ href, ...props }: ComponentProps<"a"> & { href: string }) {
  return href.startsWith("/") ? <Link href={href} prefetch={false} {...props} /> : <a href={href} {...props} />;
}

export function FeedCard({ item }: { item: FeedItem }) {
  const tr = useI18n();
  const { t } = tr;
  const participation = PARTICIPATION[item.participation];
  const updated = item.updatedAt && (!item.publishedAt || item.updatedAt > item.publishedAt);
  const date = updated ? item.updatedAt : item.publishedAt;
  const status = t(item.status in COLLECTION_STATUS
    ? COLLECTION_STATUS[item.status as keyof typeof COLLECTION_STATUS]
    : "feed.status.unknown");

  return (
    <article className="min-w-0 overflow-hidden rounded-2xl border border-line-2 bg-bg shadow-xs">
      <div className="px-4 pb-5 pt-4 sm:px-7 sm:pb-6 sm:pt-6">
        <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-3">
          <div className="flex min-w-0 items-center gap-3">
            <span className={cn(
              "grid size-10 shrink-0 place-items-center rounded-xl",
              item.participation === "open" ? "bg-band text-accent-deep" : "bg-bg-2 text-fg-2",
            )}>
              {item.participation === "demo"
                ? <BookOpen aria-hidden className="size-[18px]" />
                : <Globe aria-hidden className="size-[18px]" />}
            </span>
            <div className="min-w-0">
              {item.publisher ? (
                <p dir="auto" className="text-sm font-semibold leading-5 [overflow-wrap:anywhere]">{item.publisher}</p>
              ) : null}
              <p className="flex flex-wrap items-baseline gap-x-2 text-[0.8125rem] leading-5 text-fg-3">
                {date ? <time dateTime={date}>{t(updated ? "feed.updated" : "feed.published", { date: tr.day(date) })}</time> : <span>{t("feed.noDate")}</span>}
                {item.version ? <span>V{item.version}</span> : null}
              </p>
            </div>
          </div>
          <span className={cn("rounded-full border px-2.5 py-0.5 text-[0.8125rem] font-semibold", participation.style)}>
            {t(participation.label)}
          </span>
        </div>

        <h3 dir="auto" className="mt-4 text-start font-display text-[clamp(1.3rem,3vw,1.75rem)] font-semibold leading-[1.19] tracking-[-0.022em] [overflow-wrap:anywhere] [text-wrap:wrap]">
          <DossierLink href={item.href} className="decoration-accent-strong underline-offset-4 hover:underline">
            {item.title || t("feed.untitled")}
          </DossierLink>
        </h3>
        {item.context && item.context !== item.title ? (
          <p dir="auto" className="mt-2 max-w-[65ch] text-start text-[0.9375rem] leading-relaxed text-fg-2 [overflow-wrap:anywhere]">{item.context}</p>
        ) : null}

        <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[0.8125rem] font-medium text-fg-2">
          <span className="inline-flex items-center gap-1.5">
            <span aria-hidden className={cn(
              "size-1.5 rounded-full",
              item.status === "complete" ? "bg-accent-strong" : item.status === "partial" ? "bg-warn" : "bg-fg-3",
            )} />
            {status}
          </span>
          {item.savedPages > 0 ? (
            <span className="inline-flex items-center gap-1.5">
              <FileText aria-hidden className="size-3.5" />
              {tr.plural("feed.savedPages", item.savedPages)}
            </span>
          ) : null}
          {item.openRequests > 0 ? (
            <span className="rounded-md bg-amber-50 px-1.5 py-0.5 text-amber-900">
              {tr.plural("cases.openEvidenceRequests", item.openRequests)}
            </span>
          ) : null}
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line bg-bg-1/65 px-3 py-2 sm:px-6">
        <Button asChild variant="ghost" className="min-h-11 px-2.5 text-accent-deep hover:bg-band hover:text-accent-deep">
          <DossierLink href={item.href}>{t("feed.read")} <ArrowRight aria-hidden /></DossierLink>
        </Button>
        {item.evidenceHref ? (
          <Button asChild variant="outline" className="min-h-11 border-accent-deep/25 text-accent-deep hover:bg-band hover:text-accent-deep">
            <DossierLink href={item.evidenceHref}>
              <Plus aria-hidden /> {t(item.participation === "invitation" ? "feed.reviewRequests" : "feed.contribute")}
            </DossierLink>
          </Button>
        ) : null}
      </div>
    </article>
  );
}

export function FeedSkeleton() {
  return (
    <div aria-hidden className="grid gap-3 motion-safe:animate-pulse">
      {[1, 2].map((row) => (
        <div key={row} className="space-y-4 rounded-2xl border border-line bg-bg p-5 sm:p-7">
          <div className="flex items-center gap-3">
            <div className="size-10 rounded-xl bg-bg-2" />
            <div className="h-3 w-24 rounded bg-bg-2" />
          </div>
          <div className="h-5 w-3/4 rounded bg-bg-2" />
          <div className="h-3 w-3/5 rounded bg-bg-2" />
          <div className="h-2 w-28 rounded bg-bg-2" />
        </div>
      ))}
    </div>
  );
}
