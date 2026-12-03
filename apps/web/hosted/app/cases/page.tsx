import { Plus } from "lucide-react";
import Link from "next/link";
import { Suspense } from "react";

import { Button } from "@/components/primitives/button";
import { FeedSkeleton } from "../../components/directory/feed-card";
import { liveFeedItems, readPublicDirectory, type FeedItem } from "../../components/directory/feed-item";
import { UnifiedLiveDirectory } from "../../components/unified-live-directory";
import { caseHref, getCatalog } from "../../lib/catalog";
import type { Investigation } from "../../lib/catalog-contract";
import { caseStats, hubOf } from "../../lib/case-view";
import { caseText } from "../../lib/case-text";
import { getTranslator } from "../../lib/i18n-server";
import type { Translator } from "@/lib/i18n/translator";
import { fetchUnifiedPublicInvestigations, unifiedLiveEnabled } from "../../lib/unified-live-server";
import { workspaceConfig } from "../../lib/workspace-config";

export const dynamic = "force-dynamic";
export async function generateMetadata() {
  return { title: (await getTranslator()).t("cases.filter.public") };
}

async function legacyPublicFeed(origin: string, href: string) {
  try {
    const response = await fetch(`${origin}/api/live/v1/demo/public/investigations`, {
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(3000),
      headers: { Accept: "application/json" },
    });
    return liveFeedItems(await readPublicDirectory(response), href);
  } catch {
    return null;
  }
}

function catalogFeedItem(item: Investigation, invitations: boolean, tr: Translator): FeedItem {
  const text = caseText(tr, item);
  const current = item.versions[item.versions.length - 1];
  const stats = caseStats(current);
  const href = caseHref(item.slug);
  const demo = item.material === "fictional";
  const acceptsInvitations = !demo && invitations && current.requests?.items.some(
    (request) => request.gap === "open" && "ref" in request && Boolean(request.ref),
  );
  return {
    href,
    evidenceHref: acceptsInvitations ? `${href}?tab=evidence#public-evidence-requests` : undefined,
    participation: demo ? "demo" : acceptsInvitations ? "invitation" : "read-only",
    title: text.title,
    context: text.summary,
    publisher: hubOf(current)?.publisher,
    // Both languages stay searchable, whichever the reader chose.
    searchText: [item.title, item.summary, item.question, text.title, text.summary, text.question, ...current.sources.map((source) => source.publisher)].join(" "),
    publishedAt: item.versions[0].published_at,
    updatedAt: current.published_at,
    status: current.status,
    version: current.number,
    savedPages: stats.pages,
    openRequests: stats.openRequests,
  };
}

async function DirectoryFeed({ unified, origin, legacyHref, startHref }: {
  unified: boolean;
  origin: string;
  legacyHref?: string;
  startHref?: string;
}) {
  const tr = await getTranslator();
  const [catalog, live] = await Promise.all([
    getCatalog(),
    unified
      ? fetchUnifiedPublicInvestigations().then((items) => items.length ? liveFeedItems(items) : null)
      : legacyHref ? legacyPublicFeed(origin, legacyHref) : null,
  ]);
  // Use one timestamp for the server render and hydration.
  // eslint-disable-next-line react-hooks/purity
  const now = Date.now();
  const invitations = !unified && Boolean(workspaceConfig()?.publicRequests);
  return (
    <UnifiedLiveDirectory
      catalogItems={catalog?.investigations.map((item) => catalogFeedItem(item, invitations, tr)) ?? null}
      initialLiveItems={live}
      liveMode={unified ? "unified" : legacyHref ? "legacy" : "off"}
      startHref={startHref}
      now={now}
    />
  );
}

export default async function CasesPage() {
  const { t } = await getTranslator();
  const unified = unifiedLiveEnabled();
  const origin = process.env.CIVISCOPE_PUBLIC_INVESTIGATION_ORIGIN ?? "";
  const legacyHref = !unified && /^https:\/\/civiscope-live-web-\d+\.europe-west9\.run\.app$/.test(origin)
    ? `${origin}/live-demo`
    : undefined;
  const startHref = unified ? "/investigations/new" : legacyHref ? `${legacyHref}?view=start` : undefined;

  return (
    <main id="main" tabIndex={-1} className="bg-bg-1 pb-16 sm:pb-24">
      <div className="border-b border-accent-deep/10 bg-[radial-gradient(ellipse_at_90%_0%,var(--color-band-2),transparent_65%),linear-gradient(to_bottom_right,var(--color-bg),var(--color-band))]">
        <div className="mx-auto flex w-full max-w-[57rem] flex-col items-start gap-5 px-4 pb-8 pt-9 sm:px-7 sm:pb-11 sm:pt-12 md:flex-row md:items-end md:justify-between">
          <div>
            <h1 className="text-[clamp(2.35rem,6.2vw,3.55rem)] font-semibold leading-[1.02] tracking-[-0.045em] [text-wrap:wrap]">
              {t("cases.filter.public")}
            </h1>
            <p className="mt-3 max-w-[49ch] text-base leading-relaxed text-fg-2 sm:text-[1.0625rem]">
              {t(startHref ? "feed.leadContribute" : "feed.lead")}
            </p>
          </div>
          {startHref ? (
            <Button asChild className="h-12 rounded-lg bg-accent px-4 text-accent-ink shadow-xs hover:bg-mark">
              <Link href={startHref}><Plus aria-hidden /> {t("nav.startInvestigation")}</Link>
            </Button>
          ) : null}
        </div>
      </div>
      <div className="mx-auto w-full max-w-[57rem] px-4 pt-5 sm:px-7 sm:pt-7">
        <Suspense fallback={
          <div aria-busy="true">
            <p role="status" className="mb-3 text-sm text-fg-3">{t("feed.loading")}</p>
            <FeedSkeleton />
          </div>
        }>
          <DirectoryFeed unified={unified} origin={origin} legacyHref={legacyHref} startHref={startHref} />
        </Suspense>
      </div>
    </main>
  );
}
