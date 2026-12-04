"use client";

import { CircleAlert, Search, X } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";

import { Button } from "@/components/primitives/button";
import { useI18n } from "@/lib/i18n/react";
import { cn } from "@/lib/utils";
import { FeedCard, FeedSkeleton } from "./directory/feed-card";
import { liveFeedItems, readPublicDirectory, type FeedItem } from "./directory/feed-item";

const FILTERS = [
  { key: "all", label: "feed.filter.all" },
  { key: "recent", label: "feed.filter.recent" },
  { key: "needs-evidence", label: "cases.filter.needsEvidence" },
  { key: "public", label: "caseHeader.public" },
  { key: "fictional", label: "cases.filter.fictional" },
] as const;
type Filter = (typeof FILTERS)[number]["key"];

const RECENT_DAYS = 30;
const DAY_MS = 86_400_000;

function feedHref(filter: Filter, query: string) {
  const params = new URLSearchParams();
  if (filter !== "all") params.set("material", filter);
  if (query) params.set("q", query);
  return params.size ? `/cases?${params}` : "/cases";
}

function changeFeed(href: string) {
  if (window.location.pathname + window.location.search !== href) {
    window.history.pushState(null, "", href);
  }
}

function normalizeSearch(text: string) {
  return text.toLowerCase().normalize("NFD").replace(/\p{Diacritic}/gu, "");
}

function DirectorySearch({ filter, query }: { filter: Filter; query: string }) {
  const { t } = useI18n();
  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = new FormData(event.currentTarget).get("q");
    if (typeof text === "string") changeFeed(feedHref(filter, text.trim()));
  }

  return (
    <form role="search" action="/cases" onSubmit={search} className="flex min-w-0 flex-wrap gap-2">
      {filter !== "all" ? <input type="hidden" name="material" value={filter} /> : null}
      <label htmlFor="cases-search" className="sr-only">{t("feed.searchLabel")}</label>
      <div className="relative min-w-0 basis-44 flex-1">
        <Search aria-hidden className="pointer-events-none absolute left-3.5 top-1/2 size-[18px] -translate-y-1/2 text-fg-3" />
        <input
          id="cases-search"
          name="q"
          type="search"
          defaultValue={query}
          placeholder={t("feed.searchPlaceholder")}
          className="h-12 w-full rounded-lg border border-line-2 bg-bg pl-10 pr-3 text-base shadow-xs placeholder:text-fg-3"
        />
      </div>
      <Button type="submit" className="h-12 rounded-lg px-4 sm:px-6">{t("feed.search")}</Button>
      {query ? (
        <Button asChild variant="outline" className="h-12 rounded-lg">
          <Link
            href={feedHref(filter, "")}
            prefetch={false}
            onNavigate={(event) => {
              event.preventDefault();
              changeFeed(feedHref(filter, ""));
            }}
          ><X aria-hidden /> {t("feed.clearSearch")}</Link>
        </Button>
      ) : null}
    </form>
  );
}

function FeedNotice({ children, recover }: { children: ReactNode; recover: ReactNode }) {
  return (
    <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-900/15 bg-amber-50 px-4 py-3 text-sm text-amber-950">
      <p className="flex items-center gap-2">
        <CircleAlert aria-hidden className="size-4 shrink-0" />
        {children}
      </p>
      {recover}
    </div>
  );
}

export function UnifiedLiveDirectory({ catalogItems, initialLiveItems, liveMode, startHref, now }: {
  catalogItems: FeedItem[] | null;
  initialLiveItems: FeedItem[] | null;
  liveMode: "unified" | "legacy" | "off";
  startHref?: string;
  now: number;
}) {
  const tr = useI18n();
  const { t } = tr;
  const params = useSearchParams();
  const filter = FILTERS.find(({ key }) => key === params.get("material"))?.key ?? "all";
  const query = params.get("q")?.trim() ?? "";
  const hydrateLive = liveMode === "unified" && initialLiveItems === null;
  const [live, setLive] = useState<{ items: FeedItem[]; attempt: number; failed: boolean }>();
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!hydrateLive) return;
    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(20_000)]);
    void fetch("/api/investigations/v1/demo/public/investigations", {
      cache: "no-store",
      headers: { Accept: "application/json" },
      signal,
    }).then(readPublicDirectory).then((items) => {
      if (!controller.signal.aborted) setLive({ items: liveFeedItems(items), attempt, failed: false });
    }).catch(() => {
      if (!controller.signal.aborted) setLive({ items: [], attempt, failed: true });
    });
    return () => controller.abort();
  }, [hydrateLive, attempt]);

  const loading = hydrateLive && live?.attempt !== attempt;
  const liveFailed = (hydrateLive && !loading && live?.failed) || (liveMode === "legacy" && initialLiveItems === null);
  const catalogFailed = catalogItems === null;
  const items = [...(initialLiveItems ?? (hydrateLive ? live?.items : undefined) ?? []), ...(catalogItems ?? [])];
  const hasDemos = items.some((item) => item.participation === "demo");
  const terms = normalizeSearch(query).split(/\s+/).filter(Boolean);
  const cutoff = now - RECENT_DAYS * DAY_MS;
  const matching = items.map((item) => ({
    item,
    date: Math.max(Date.parse(item.updatedAt ?? "") || 0, Date.parse(item.publishedAt ?? "") || 0),
  })).filter(({ item, date }) => {
    if (filter === "needs-evidence" && item.openRequests === 0) return false;
    if (filter === "recent" && (date < cutoff || date > now)) return false;
    if (filter === "fictional" && item.participation !== "demo") return false;
    if (filter === "public" && item.participation === "demo") return false;
    const text = normalizeSearch(item.searchText);
    return terms.every((term) => text.includes(term));
  }).sort((a, b) => b.date - a.date);
  const filtered = Boolean(query || filter !== "all");
  const partial = liveFailed || catalogFailed;

  return (
    <section aria-labelledby="feed-heading" className="grid gap-4">
      <DirectorySearch key={query} filter={filter} query={query} />
      <nav aria-label={t("feed.filterLabel")} className="flex flex-wrap gap-2">
        {FILTERS.filter(({ key }) => hasDemos || filter === key || (key !== "public" && key !== "fictional")).map(({ key, label }) => {
          const href = feedHref(key, query);
          return (
            <Link
              key={key}
              href={href}
              prefetch={false}
              aria-label={key === "all" ? t("cases.filter.all") : undefined}
              aria-current={key === filter ? "page" : undefined}
              onNavigate={(event) => {
                event.preventDefault();
                changeFeed(href);
              }}
              className={cn(
                "inline-flex min-h-11 items-center rounded-full border px-3.5 text-sm font-medium transition-colors",
                key === filter
                  ? "border-accent-deep/30 bg-band text-accent-deep"
                  : "border-line-2 bg-bg text-fg-2 hover:border-accent-deep/35 hover:text-accent-deep",
              )}
            >{t(label)}</Link>
          );
        })}
      </nav>

      <div className="mt-1 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 border-t border-line pt-4">
        <h2 id="feed-heading" className="text-[1.125rem] font-semibold tracking-tight">
          {t(filter === "recent" ? "feed.recentTitle" : "feed.title")}
        </h2>
        <p role="status" className="text-sm tabular-nums text-fg-3">
          {loading
            ? t("feed.loadingLive")
            : tr.plural(partial ? "feed.countAvailable" : "feed.count", matching.length)}
        </p>
      </div>

      {liveFailed ? (
        <FeedNotice recover={hydrateLive ? (
          <Button type="button" variant="outline" className="min-h-11" onClick={() => setAttempt((value) => value + 1)}>
            {t("feed.retryLive")}
          </Button>
        ) : (
          <Button asChild variant="outline" className="min-h-11"><a href={feedHref(filter, query)}>{t("feed.reloadDirectory")}</a></Button>
        )}>
          {t("feed.liveFailed")}
        </FeedNotice>
      ) : null}
      {catalogFailed ? (
        <FeedNotice recover={
          <Button asChild variant="outline" className="min-h-11"><a href={feedHref(filter, query)}>{t("feed.reloadCatalog")}</a></Button>
        }>
          {t("feed.catalogFailed")}
        </FeedNotice>
      ) : null}

      <div aria-busy={loading}>
        {loading && filter !== "fictional" ? <FeedSkeleton /> : null}
        {matching.length > 0 ? (
          <ul className={cn("grid gap-3", loading && filter !== "fictional" && "mt-3")}>
            {matching.map(({ item }) => <li key={item.href} className="min-w-0"><FeedCard item={item} /></li>)}
          </ul>
        ) : !loading && !partial ? (
          <div className="rounded-2xl border border-line-2 bg-bg p-6 text-center sm:p-10">
            <h3 className="text-h3">{t(filtered ? "feed.noMatch" : "feed.noneYet")}</h3>
            {filtered ? (
              <>
                <p className="mt-2 text-sm text-fg-2">{t("feed.tryDifferent")}</p>
                <Button asChild variant="outline" className="mt-4 min-h-11">
                  <Link href="/cases" prefetch={false} onNavigate={(event) => {
                    event.preventDefault();
                    changeFeed("/cases");
                  }}>{t("feed.showAll")}</Link>
                </Button>
              </>
            ) : startHref ? (
              <Button asChild variant="outline" className="mt-4 min-h-11">
                <Link href={startHref}>{t("nav.startInvestigation")}</Link>
              </Button>
            ) : null}
          </div>
        ) : null}
      </div>
    </section>
  );
}
