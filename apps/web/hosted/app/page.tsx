import { ArrowRight, CircleHelp, FileText, Link2, ListOrdered, ScanSearch, Users, type LucideIcon } from "lucide-react";
import Link from "next/link";

import { Badge } from "@/components/primitives/badge";
import { Button } from "@/components/primitives/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/primitives/card";
import { evidenceRequestLabel } from "@/lib/evidence-requests";
import type { Translator } from "@/lib/i18n/translator";
import { CaseGrid, materialLabel, NoCases } from "../components/case/case-index";
import { StatedDates, TwoDates } from "../components/case/overview-sections";
import { HomeJourney, StageChip, type HomeStage } from "../components/site/home-journey";
import { Photo, PhotoLayer } from "../components/site/media";
import { ProductTour } from "../components/site/product-tour";
import { Ticker } from "../components/site/ticker";
import { VideoBackdrop } from "../components/site/video-backdrop";
import { caseHref, evidenceHref, getCatalog } from "../lib/catalog";
import type { Investigation, Publication } from "../lib/catalog-contract";
import {
  caseStats, connectionGroups, datePair, formatStated, hostOf, pageNamer, rankedSuggestions, relationshipLabel,
} from "../lib/case-view";
import { caseText } from "../lib/case-text";
import { getTranslator } from "../lib/i18n-server";
import { unifiedLiveEnabled } from "../lib/unified-live-server";
import { citizenPlatformEnabled } from "../lib/prototype-config";

export const dynamic = "force-dynamic";

const EDGE = "right-[max(var(--gutter),calc((100%_-_var(--container))/2))]";

const STAGES = [
  { stage: "Understand", Icon: Link2 },
  { stage: "Verify", Icon: ScanSearch },
  { stage: "Contribute", Icon: Users },
] as const satisfies readonly { stage: HomeStage; Icon: LucideIcon }[];

const USE_CASES = ["share", "community", "evidence", "research"] as const;

/** Small previews of the four kinds of material in a case, drawn from the featured case itself. */
function Bento({ investigation, version, tr }: { investigation: Investigation; version: Publication; tr: Translator }) {
  const { t } = tr;
  const name = pageNamer(version);
  const byId = new Map(version.sources.map((source) => [source.id, source]));
  const shared = version.relationships.find((r) => r.kind === "shared_text") ?? version.relationships.find((r) => r.basis === "observed");
  const citation = shared?.citations[0];
  const quoted = citation ? byId.get(citation.source) : undefined;
  const observedRows = connectionGroups(version, tr).groups.filter((g) => g.kind === "observed").flatMap((g) => g.rows).slice(0, 3);
  const suggestions = rankedSuggestions(version).slice(0, 2);
  const requests = (version.requests?.items ?? []).slice(0, 2);
  const quote = citation && citation.quote.length > 180 ? `${citation.quote.slice(0, 170).trimEnd()} […]` : citation?.quote;
  const preview = "rounded-lg border bg-muted/60 p-4";

  return (
    <div className="mt-12 grid gap-4 lg:grid-cols-3">
      <Card className="min-w-0 gap-6 lg:col-span-2">
        {quoted && citation ? (
          <CardContent>
            <Link href={evidenceHref(investigation.slug, version.number, quoted.id)} className={`${preview} block transition-colors hover:border-accent-strong`}>
              <span className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-[14px] font-medium">{hostOf(quoted.url)}</span>
                <span className="flex flex-wrap gap-1.5">
                  <Badge variant="secondary">{t("home.bento.saved", { date: tr.day(quoted.collected_at) })}</Badge>
                  {quoted.declared_at ? <Badge variant="outline">{t("home.bento.states", { date: formatStated(tr, quoted.declared_at) })}</Badge> : null}
                </span>
              </span>
              <span lang={quoted.jurisdiction === "FR" ? "fr" : undefined} className="mt-3 block font-serif text-[17px] leading-relaxed">{quote}</span>
            </Link>
          </CardContent>
        ) : null}
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-[18px]"><FileText aria-hidden className="size-5 text-accent-deep" />{t("home.bento.copyTitle")}</CardTitle>
          <CardDescription className="text-[15.5px] leading-relaxed">{t("home.bento.copyBody")}</CardDescription>
        </CardHeader>
      </Card>
      <Card className="min-w-0 gap-6">
        {observedRows.length ? (
          <CardContent>
            <ul className={`${preview} grid gap-2`}>
              {observedRows.map((row) => (
                <li key={row.source.id} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-2 rounded-md border bg-card px-3 py-2">
                  <span className="truncate text-[14px] font-medium">{name(row.source)}</span>
                  <Badge className="border-transparent bg-band text-accent-deep">{row.lanes[0].label}</Badge>
                </li>
              ))}
            </ul>
          </CardContent>
        ) : null}
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-[18px]"><Link2 aria-hidden className="size-5 text-accent-deep" />{t("home.bento.connectionsTitle")}</CardTitle>
          <CardDescription className="text-[15.5px] leading-relaxed">{t("home.bento.connectionsBody")}</CardDescription>
        </CardHeader>
      </Card>
      <Card className="min-w-0 gap-6">
        {suggestions.length ? (
          <CardContent>
            <ul className={`${preview} grid gap-2`}>
              {suggestions.map(({ relationship, rank }) => {
                const other = byId.get(relationship.to);
                return (
                  <li key={relationship.id} className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 rounded-md border border-dashed bg-card px-3 py-2">
                    <Badge variant="outline" className="border-dashed tabular-nums">#{rank}</Badge>
                    <span className="min-w-0 max-w-full truncate text-[14px] font-medium">{other ? name(other) : null}</span>
                    <span className="ml-auto text-[13px] text-muted-foreground max-sm:hidden">{relationshipLabel(tr, relationship.kind)}</span>
                  </li>
                );
              })}
            </ul>
          </CardContent>
        ) : null}
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-[18px]"><ListOrdered aria-hidden className="size-5 text-accent-deep" />{t("home.bento.suggestionsTitle")}</CardTitle>
          <CardDescription className="text-[15.5px] leading-relaxed">{t("home.bento.suggestionsBody")}</CardDescription>
        </CardHeader>
      </Card>
      <Card className="min-w-0 gap-6 lg:col-span-2">
        {requests.length ? (
          <CardContent>
            <ul className={`${preview} grid gap-2`}>
              {requests.map((request, index) => (
                <li key={`${request.kind}-${index}`} className="flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-md border bg-card px-3 py-2.5">
                  <CircleHelp aria-hidden className="size-4 text-muted-foreground" />
                  <span className="text-[14px] font-medium">{evidenceRequestLabel(tr, request.kind)}</span>
                  <Badge variant="outline" className="ml-auto">{t(request.gap === "open" ? "home.bento.open" : request.gap === "resolved" ? "home.bento.resolved" : "home.bento.notEvaluated")}</Badge>
                </li>
              ))}
            </ul>
          </CardContent>
        ) : null}
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-[18px]"><CircleHelp aria-hidden className="size-5 text-accent-deep" />{t("home.bento.missingTitle")}</CardTitle>
          <CardDescription className="text-[15.5px] leading-relaxed">{t("home.bento.missingBody")}</CardDescription>
        </CardHeader>
      </Card>
    </div>
  );
}

export default async function Home() {
  const tr = await getTranslator();
  const { t } = tr;
  const catalog = await getCatalog();
  const investigations = catalog?.investigations ?? [];
  const demo = investigations.find((item) => item.material === "fictional") ?? investigations[0];
  const version = demo?.versions[demo.versions.length - 1];
  const pair = version ? datePair(version) : null;
  const stats = version ? caseStats(version) : null;
  const citizen = citizenPlatformEnabled();
  const unifiedLive = unifiedLiveEnabled();
  const liveOrigin = process.env.CIVISCOPE_PUBLIC_INVESTIGATION_ORIGIN ?? "";
  const legacyLiveHref = !unifiedLive && /^https:\/\/civiscope-live-web-\d+\.europe-west9\.run\.app$/.test(liveOrigin)
    ? `${liveOrigin}/live-demo`
    : null;
  const sourceHref = (source: string) => evidenceHref(demo!.slug, version!.number, source);
  // Starting is the main action wherever /investigations/new is served. Builds without it keep
  // reading as the main action and never link to a form they cannot open.
  const browse = { href: "/cases", label: t("common.browseInvestigations") };
  const primary = unifiedLive ? { href: "/investigations/new", label: t("home.hero.start") } : browse;
  const secondary = unifiedLive
    ? browse
    : citizen
      ? { href: "/dashboard", label: t("home.openPortal") }
      : demo
        ? { href: caseHref(demo.slug), label: t("home.openDemo") }
        : null;

  return (
    <main id="main" tabIndex={-1}>
      {/* Slides under the header and its 1 px bottom border, so the video fills the first screen from the top edge. */}
      <section aria-labelledby="hero-title" className="relative -mt-[calc(var(--header-h)+1px)] flex min-h-svh items-end overflow-hidden bg-black">
        <VideoBackdrop
          video="/media/hero-earth-night-1080p.mp4"
          webm="/media/hero-earth-night-1080p.webm"
          mobileVideo="/media/hero-earth-night-540p.mp4"
          poster={{ webp: "/media/hero-earth-night-1080p-poster.webp", jpg: "/media/hero-earth-night-1080p-poster.jpg" }}
          still={{ webp: "/media/hero-earth-night-1080p-poster.webp", jpg: "/media/hero-earth-night-1080p-poster.jpg" }}
          controlsClassName={`bottom-6 ${EDGE}`}
        >
          <div aria-hidden className="absolute inset-0 bg-[linear-gradient(0deg,rgb(0_0_0/0.9)_0%,rgb(0_0_0/0.68)_46%,rgb(0_0_0/0.18)_100%)] lg:bg-[linear-gradient(90deg,rgb(0_0_0/0.86)_0%,rgb(0_0_0/0.72)_50%,rgb(0_0_0/0.4)_74%,rgb(0_0_0/0)_100%)]" />
          <div aria-hidden className="absolute inset-x-0 top-0 h-44 bg-linear-to-b from-black/70 to-transparent" />
        </VideoBackdrop>
        <div className="frame relative z-10 pb-[clamp(72px,11vh,124px)] pt-28 sm:pt-36">
          <div className="max-w-[min(100%,720px)]">
            <h1 id="hero-title" className="rise text-display text-white">{t("home.hero.title")}</h1>
            <p className="rise rise-1 mt-6 max-w-[54ch] text-lead text-white/90" data-section="hero-lead">
              {t("home.hero.lead")}
            </p>
            <div className="rise rise-2 mt-8 flex flex-wrap gap-3" data-section="hero-actions">
              <Button asChild size="lg" className="min-h-11 bg-accent text-accent-ink hover:bg-mark">
                <Link href={primary.href}>{primary.label} <ArrowRight aria-hidden /></Link>
              </Button>
              {secondary ? (
                <Button asChild size="lg" variant="outline" className="min-h-11 border-white/45 bg-black/35 text-white backdrop-blur-md hover:bg-black/55 hover:text-white">
                  <Link href={secondary.href}>{secondary.label}</Link>
                </Button>
              ) : null}
            </div>
            {legacyLiveHref ? (
              <p className="rise rise-2 mt-5 text-[14.5px] text-white/95">
                {t("home.legacy.haveCode")}{" "}
                <a
                  href={legacyLiveHref}
                  className="inline-flex min-h-11 items-center font-medium text-white underline decoration-white/75 underline-offset-4 transition-colors hover:decoration-white sm:min-h-0"
                >
                  {t("home.legacy.investigate")}
                </a>{" "}
                <span className="text-white/85">{t("home.legacy.isolated")}</span>
              </p>
            ) : unifiedLive ? (
              <p className="rise rise-3 mt-5 text-[14px] text-white/85">{t("home.hero.readWithoutAccount")}</p>
            ) : demo?.material === "fictional" ? (
              <p className="rise rise-3 mt-5 text-[14px] text-white/85">{t("home.demoFictional")}</p>
            ) : null}
          </div>
        </div>
      </section>

      {legacyLiveHref ? (
        <section aria-labelledby="live-investigation-entry-title" className="border-b border-line bg-surface">
          <div className="frame py-8">
            <div className="flex flex-col gap-5 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0 max-w-2xl">
                <div className="flex flex-wrap items-center gap-2">
                  <p className="text-[12px] font-semibold tracking-[0.12em] uppercase text-accent">
                    {t("home.legacy.eyebrow")}
                  </p>
                  <Badge variant="outline" className="border-amber-500/40 bg-amber-50 text-amber-900">
                    {t("home.legacy.codeRequired")}
                  </Badge>
                </div>
                <h2 id="live-investigation-entry-title" className="mt-2 text-[22px] font-medium tracking-[-0.015em] text-fg">
                  {t("home.legacy.title")}
                </h2>
                <p className="mt-1.5 text-[15px] leading-[1.6] text-fg-2">{t("home.legacy.body")}</p>
              </div>
              <div className="shrink-0">
                <Button asChild size="lg" className="min-h-11 max-w-full bg-accent text-accent-ink hover:bg-mark">
                  <a href={legacyLiveHref}>{t("home.legacy.open")} <ArrowRight aria-hidden /></a>
                </Button>
              </div>
            </div>
          </div>
        </section>
      ) : null}

      <section aria-labelledby="stages-title" data-section="home-stages">
        <div className="frame section-y">
          <h2 id="stages-title" className="text-h2">{t("home.stages.title")}</h2>
          <p className="mt-5 max-w-[46ch] text-lead text-fg-2">{t("home.stages.lead")}</p>
          <ol className="mt-10 grid gap-4 lg:grid-cols-3">
            {STAGES.map(({ stage, Icon }, index) => (
              <li key={stage} className="flex" data-stage={stage.toLowerCase()}>
                <Card className="w-full gap-4 px-6 py-6">
                  <span className="flex items-center justify-between gap-3">
                    <span className="inline-flex size-10 items-center justify-center rounded-lg bg-band text-accent-deep"><Icon aria-hidden className="size-5" /></span>
                    <StageChip stage={stage} tr={tr} />
                  </span>
                  <h3 className="text-[18px] font-semibold leading-snug tracking-[-0.01em]">
                    <span className="sr-only">{tr.number(index + 1)}. {t(`home.stageName.${stage}`)}. </span>
                    {t(`home.stages.${stage.toLowerCase() as Lowercase<HomeStage>}.title`)}
                  </h3>
                  <p className="text-[15.5px] leading-relaxed text-fg-2">{t(`home.stages.${stage.toLowerCase() as Lowercase<HomeStage>}.body`)}</p>
                  <p className="mt-auto border-t border-line pt-4 text-[15px] leading-relaxed">
                    <span className="font-medium">{t("home.stages.gain")}{" "}</span>
                    <span className="text-fg-2">{t(`home.stages.${stage.toLowerCase() as Lowercase<HomeStage>}.gain`)}</span>
                  </p>
                </Card>
              </li>
            ))}
          </ol>
          <div className="mt-10 flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
            <p className="max-w-[72ch] text-[15.5px] leading-relaxed text-fg-2" data-section="home-limits">
              {t("home.stages.limits")}
            </p>
            <Link href="/method" className="link inline-flex shrink-0 items-center gap-1.5 text-[16px] font-medium">{t("home.readMethod")} <ArrowRight aria-hidden className="size-4" /></Link>
          </div>
        </div>
      </section>

      {demo && version ? (
        <section aria-labelledby="demo-title" className="border-b border-line">
          <div className="frame section-y">
            <div className="grid gap-12 lg:grid-cols-12 lg:items-center">
              <div className="reveal min-w-0 lg:col-span-5">
                <Badge variant="secondary">{materialLabel(demo, tr)}</Badge>
                <h2 id="demo-title" className="mt-5 text-h2">{caseText(tr, demo).title}</h2>
                <p className="mt-6 text-[17px] leading-[1.65] text-fg-2">{caseText(tr, demo).summary}</p>
                <p className="mt-4 text-[17px] leading-[1.65] text-fg-2">{t("home.demo.noVerdict")}</p>
                <Button asChild size="lg" className="mt-8 min-h-11"><Link href={caseHref(demo.slug)}>{t("home.openDemo")} <ArrowRight aria-hidden /></Link></Button>
              </div>
              <div className="reveal min-w-0 lg:col-span-7">
                <Card className="block min-w-0 gap-0 px-6 py-6 sm:px-8 sm:py-8">
                  <StatedDates version={version} compact />
                </Card>
              </div>
            </div>
            {pair ? (
              <div className="reveal mt-24">
                <TwoDates investigation={demo} version={version} evidenceHref={sourceHref} compact />
              </div>
            ) : null}
          </div>
        </section>
      ) : null}

      {demo && version ? (
        <section aria-labelledby="gives-title" className="band-paper">
          <div className="frame section-y">
            <div className="grid gap-6 lg:grid-cols-12 lg:items-end lg:gap-8">
              <h2 id="gives-title" className="text-h2 lg:col-span-6">{t("home.gives.title")}</h2>
              <p className="text-lead text-fg-2 lg:col-span-6">{t("home.gives.lead")}</p>
            </div>
            <Bento investigation={demo} version={version} tr={tr} />
          </div>
        </section>
      ) : null}

      {demo ? (
        <section aria-labelledby="tour-title" className="border-b border-line">
          <div className="frame section-y">
            <div className="mx-auto max-w-[680px] text-center">
              <Badge variant="secondary">{t("home.tour.badge")}</Badge>
              <h2 id="tour-title" className="mt-5 text-h2">{t("home.tour.title")}</h2>
              <p className="mt-5 text-lead text-fg-2">
                {t("home.tour.lead")}
              </p>
            </div>
            <div className="mx-auto mt-12 max-w-[1080px]">
              <ProductTour />
            </div>
          </div>
        </section>
      ) : null}

      {stats ? (
        <section aria-labelledby="numbers-title" className="band-teal">
          <div className="frame py-16 md:py-20">
            <h2 id="numbers-title" className="eyebrow">{t("home.numbers.title")}</h2>
            <dl className="mt-10 grid grid-cols-2 gap-y-10 lg:grid-cols-4">
              {(([
                [stats.pages, t("home.numbers.pages")],
                [stats.observed, t("home.numbers.observed")],
                [stats.suggestions, t("home.numbers.suggestions")],
                pair ? [pair.gapDays, t("home.numbers.gapDays")] : [stats.openRequests, t("home.numbers.openRequests")],
              ]) as [number, string][]).map(([value, label]) => (
                <div key={label} className="pr-6 lg:border-l lg:border-accent-strong/15 lg:pl-8 lg:first:border-l-0 lg:first:pl-0">
                  <dt className="sr-only">{label}</dt>
                  <dd className="text-stat tabular-nums"><Ticker value={value} /></dd>
                  <dd aria-hidden className="mt-4 max-w-[22ch] text-[15.5px] leading-snug text-fg-2">{label}</dd>
                </div>
              ))}
            </dl>
          </div>
        </section>
      ) : null}

      <section aria-labelledby="who-title" data-section="home-use-cases">
        <div className="frame section-y">
          <div className="grid gap-12 lg:grid-cols-12 lg:items-center lg:gap-8">
            <div className="lg:col-span-4">
              <Photo name="laptopDesk" aspect="aspect-[16/9] lg:aspect-[4/5]" position="object-[50%_45%]" decorative />
            </div>
            <div className="lg:col-span-7 lg:col-start-6">
              <h2 id="who-title" className="text-h2">{t("home.audience.title")}</h2>
              <p className="mt-5 text-lead text-fg-2">{t("home.audience.lead")}</p>
              <dl className="mt-10 grid gap-x-10 gap-y-9 sm:grid-cols-2">
                {USE_CASES.map((use) => (
                  <div key={use} className="border-t border-line pt-5">
                    <dt className="text-[18px] font-medium tracking-[-0.015em]">{t(`home.audience.${use}.title`)}</dt>
                    <dd className="mt-2 text-[16px] leading-relaxed text-fg-2">{t(`home.audience.${use}.body`)}</dd>
                  </div>
                ))}
              </dl>
              <Link href="/cases" className="link mt-10 inline-flex items-center gap-1.5 text-[16px] font-medium">{t("home.audience.find")} <ArrowRight aria-hidden className="size-4" /></Link>
            </div>
          </div>
        </div>
      </section>

      <HomeJourney tr={tr} />

      <section aria-labelledby="cases-title" className="border-b border-line">
        <div className="frame section-y">
          <div className="grid gap-6 lg:grid-cols-12 lg:items-end lg:gap-8">
            <h2 id="cases-title" className="text-h2 lg:col-span-5">{t("home.cases.title")}</h2>
            <p className="text-[16px] leading-relaxed text-fg-2 lg:col-span-6 lg:col-start-7">
              {t("home.cases.lead")}
            </p>
          </div>
          {catalog === null ? (
            <Card className="mt-12 px-6 py-8"><h3 className="font-medium">{t("home.cases.unavailable")}</h3><p className="text-[15px] text-fg-2">{t("home.cases.retry")}</p></Card>
          ) : investigations.length ? <CaseGrid items={investigations} heading="h3" className="mt-12" /> : <div className="mt-12"><NoCases /></div>}
          <div className="mt-8 flex justify-end">
            <Link href="/cases" className="link inline-flex items-center gap-1.5 text-[16px] font-medium">{t("home.cases.all")} <ArrowRight aria-hidden className="size-4" /></Link>
          </div>
        </div>
      </section>

      <section aria-labelledby="trace-title" className="relative isolate overflow-hidden bg-black">
        <PhotoLayer name="europeNight" position="object-[62%_50%]" className="-z-10" />
        <div aria-hidden className="absolute inset-0 -z-10 bg-[linear-gradient(0deg,rgb(8_9_11/0.94)_0%,rgb(8_9_11/0.84)_100%)] md:bg-[linear-gradient(90deg,rgb(8_9_11/0.94)_0%,rgb(8_9_11/0.8)_40%,rgb(8_9_11/0.15)_75%,rgb(8_9_11/0)_100%)]" />
        <div className="frame py-[clamp(5rem,11vw,9rem)]">
          <div className="max-w-[600px]">
            <h2 id="trace-title" className="text-h1 text-white">
              {unifiedLive ? t("home.cta.startTitle") : citizen ? t("home.cta.citizenTitle") : t("home.cta.title")}
            </h2>
            <p className="mt-6 text-lead text-white/85">
              {unifiedLive
                ? t("home.cta.startBody")
                : citizen
                  ? t("home.cta.citizenBody")
                  : t("home.cta.body")}
            </p>
            <div className="mt-10 flex flex-wrap gap-3" data-section="closing-actions">
              <Button asChild size="lg" className="min-h-11 bg-accent text-accent-ink hover:bg-mark">
                <Link href={primary.href}>{primary.label}</Link>
              </Button>
              {unifiedLive ? (
                <Button asChild size="lg" variant="outline" className="min-h-11 border-white/40 bg-white/5 text-white hover:bg-white/15 hover:text-white">
                  <Link href={browse.href}>{browse.label}</Link>
                </Button>
              ) : null}
              {citizen ? (
                <Button asChild size="lg" variant="outline" className="min-h-11 border-white/40 bg-white/5 text-white hover:bg-white/15 hover:text-white">
                  <Link href="/dashboard">{t("home.openPortal")}</Link>
                </Button>
              ) : null}
            </div>
          </div>
        </div>
      </section>
    </main>
  );
}
