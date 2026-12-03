import { Archive, ArrowRight, CircleHelp, FileText, GitCompareArrows, Link2, ListOrdered, Users } from "lucide-react";
import Link from "next/link";

import { Badge } from "@/components/primitives/badge";
import { Button } from "@/components/primitives/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/primitives/card";
import { EVIDENCE_REQUEST_LABELS } from "@/lib/evidence-requests";
import { CaseGrid, materialLabel, NoCases } from "../components/case/case-index";
import { StatedDates, TwoDates } from "../components/case/overview-sections";
import { Photo, PhotoLayer } from "../components/site/media";
import { ProductTour } from "../components/site/product-tour";
import { Ticker } from "../components/site/ticker";
import { VideoBackdrop } from "../components/site/video-backdrop";
import { caseHref, evidenceHref, getCatalog } from "../lib/catalog";
import type { Investigation, Publication } from "../lib/catalog-contract";
import {
  caseStats, connectionGroups, datePair, formatDay, formatStated, hostOf, pageNamer, rankedSuggestions, RELATIONSHIP_LABELS,
} from "../lib/case-view";
import { unifiedLiveEnabled } from "../lib/unified-live-server";
import { citizenPlatformEnabled } from "../lib/prototype-config";

export const dynamic = "force-dynamic";

const EDGE = "right-[max(var(--gutter),calc((100%_-_var(--container))/2))]";

const STAGES = [
  { Icon: Link2, title: "1. Explore investigations", body: "Browse published cases, filter by open evidence requests, and see which claims still lack primary sources." },
  { Icon: Archive, title: "2. Inspect saved pages", body: "Read exact dated copies of each page. Links and repeated passages are observed; model suggestions stay separate." },
  { Icon: Users, title: "3. Contribute primary sources", body: "Submit an official document or independent report for an open gap. Receiving a source never verifies a claim automatically." },
  { Icon: GitCompareArrows, title: "4. Track every version", body: "Each accepted contribution publishes a new version while earlier versions, citations, and limitations remain readable." },
];

const AUDIENCES = [
  ["Journalists.", "Before quoting a report, see whether its key paragraph already appears elsewhere under another date, and point readers to the saved copy you looked at."],
  ["Citizens.", "When an alarming article lands in a group chat, see which pages repeat it word for word and which give a different account."],
  ["Moderators.", "When a forum fills with posts about one story, see whether they rest on several sources or on one paragraph copied many times."],
  ["Researchers.", "Study how a story moves across sites and languages. Every case keeps its saved pages, stated dates and connections, so you can cite what you studied."],
];

/** Small previews of the four kinds of material in a case, drawn from the featured case itself. */
function Bento({ investigation, version }: { investigation: Investigation; version: Publication }) {
  const name = pageNamer(version);
  const byId = new Map(version.sources.map((source) => [source.id, source]));
  const shared = version.relationships.find((r) => r.kind === "shared_text") ?? version.relationships.find((r) => r.basis === "observed");
  const citation = shared?.citations[0];
  const quoted = citation ? byId.get(citation.source) : undefined;
  const observedRows = connectionGroups(version).groups.filter((g) => g.kind === "observed").flatMap((g) => g.rows).slice(0, 3);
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
                  <Badge variant="secondary">Saved {formatDay(quoted.collected_at)}</Badge>
                  {quoted.declared_at ? <Badge variant="outline">States {formatStated(quoted.declared_at)}</Badge> : null}
                </span>
              </span>
              <span lang={quoted.jurisdiction === "FR" ? "fr" : undefined} className="mt-3 block font-serif text-[17px] leading-relaxed">{quote}</span>
            </Link>
          </CardContent>
        ) : null}
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-[18px]"><FileText aria-hidden className="size-5 text-accent-deep" />A saved copy of each page</CardTitle>
          <CardDescription className="text-[15.5px] leading-relaxed">The text as it was, with the day it was saved. If the original changes or disappears, the passage can still be read.</CardDescription>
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
          <CardTitle className="flex items-center gap-2 text-[18px]"><Link2 aria-hidden className="size-5 text-accent-deep" />Connections you can check</CardTitle>
          <CardDescription className="text-[15.5px] leading-relaxed">A link, or a paragraph repeated word for word. Each one opens the saved page at the exact passage.</CardDescription>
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
                    <span className="ml-auto text-[13px] text-muted-foreground max-sm:hidden">{RELATIONSHIP_LABELS[relationship.kind]}</span>
                  </li>
                );
              })}
            </ul>
          </CardContent>
        ) : null}
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-[18px]"><ListOrdered aria-hidden className="size-5 text-accent-deep" />Suggestions, kept apart</CardTitle>
          <CardDescription className="text-[15.5px] leading-relaxed">A model points to passages worth reading together. Ranked, never scored, never mixed with what was observed.</CardDescription>
        </CardHeader>
      </Card>
      <Card className="min-w-0 gap-6 lg:col-span-2">
        {requests.length ? (
          <CardContent>
            <ul className={`${preview} grid gap-2`}>
              {requests.map((request, index) => (
                <li key={`${request.kind}-${index}`} className="flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-md border bg-card px-3 py-2.5">
                  <CircleHelp aria-hidden className="size-4 text-muted-foreground" />
                  <span className="text-[14px] font-medium">{EVIDENCE_REQUEST_LABELS[request.kind]}</span>
                  <Badge variant="outline" className="ml-auto">{request.gap === "open" ? "Open" : request.gap === "resolved" ? "Resolved" : "Not evaluated"}</Badge>
                </li>
              ))}
            </ul>
          </CardContent>
        ) : null}
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-[18px]"><CircleHelp aria-hidden className="size-5 text-accent-deep" />What is missing</CardTitle>
          <CardDescription className="text-[15.5px] leading-relaxed">Pages that could not be saved and dates that disagree sit next to the findings, as requests for the evidence that would settle them.</CardDescription>
        </CardHeader>
      </Card>
    </div>
  );
}

export default async function Home() {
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

  return (
    <main id="main" tabIndex={-1}>
      <section aria-labelledby="hero-title" className="relative -mt-(--header-h) flex min-h-[min(100svh,900px)] items-end overflow-hidden bg-black">
        <VideoBackdrop
          video="/media/hero-earth-night-1080p.mp4"
          webm="/media/hero-earth-night-1080p.webm"
          mobileVideo="/media/hero-earth-night-540p.mp4"
          poster={{ webp: "/media/hero-earth-night-1080p-poster.webp", jpg: "/media/hero-earth-night-1080p-poster.jpg" }}
          still={{ webp: "/media/hero-earth-night-1080p-poster.webp", jpg: "/media/hero-earth-night-1080p-poster.jpg" }}
          controlsClassName={`bottom-6 ${EDGE}`}
        >
          <div aria-hidden className="absolute inset-0 bg-[linear-gradient(0deg,rgb(0_0_0/0.9)_0%,rgb(0_0_0/0.68)_46%,rgb(0_0_0/0.18)_100%)] md:bg-[linear-gradient(90deg,rgb(0_0_0/0.86)_0%,rgb(0_0_0/0.72)_42%,rgb(0_0_0/0.22)_66%,rgb(0_0_0/0)_100%)]" />
          <div aria-hidden className="absolute inset-x-0 top-0 h-44 bg-linear-to-b from-black/70 to-transparent" />
        </VideoBackdrop>
        <div className="frame relative z-10 pb-[clamp(72px,11vh,124px)] pt-28 sm:pt-36">
          <div className="max-w-[min(100%,700px)]">
            <h1 id="hero-title" className="rise text-display text-white">Trace a story across the pages that pick it up.</h1>
            <p className="rise rise-1 mt-6 max-w-[50ch] text-lead text-white/90">
              Explore dated copies of news pages, inspect what links or repeats them, and contribute primary sources where evidence is still missing.
            </p>
            <div className="rise rise-2 mt-8 flex flex-wrap gap-3">
              <Button asChild size="lg" className="min-h-11 bg-accent text-accent-ink hover:bg-mark">
                <Link href="/cases">Explore investigations</Link>
              </Button>
              {unifiedLive ? (
                <Button asChild size="lg" variant="outline" className="min-h-11 border-white/45 bg-black/35 text-white backdrop-blur-md hover:bg-black/55 hover:text-white">
                  <Link href="/investigations/new">Start investigation</Link>
                </Button>
              ) : citizen ? (
                <Button asChild size="lg" variant="outline" className="min-h-11 border-white/45 bg-black/35 text-white backdrop-blur-md hover:bg-black/55 hover:text-white">
                  <Link href="/dashboard">Open Citizen Portal</Link>
                </Button>
              ) : demo ? (
                <Button asChild size="lg" variant="outline" className="min-h-11 border-white/45 bg-black/35 text-white backdrop-blur-md hover:bg-black/55 hover:text-white">
                  <Link href={caseHref(demo.slug)}>Open the demo case</Link>
                </Button>
              ) : null}
            </div>
            {legacyLiveHref ? (
              <p className="rise rise-2 mt-5 text-[14.5px] text-white/95">
                Have an invitation code?{" "}
                <a
                  href={legacyLiveHref}
                  className="inline-flex min-h-11 items-center font-medium text-white underline decoration-white/75 underline-offset-4 transition-colors hover:decoration-white sm:min-h-0"
                >
                  Investigate a public article
                </a>{" "}
                <span className="text-white/85">(isolated live preview).</span>
              </p>
            ) : demo?.material === "fictional" ? (
              <p className="rise rise-3 mt-5 text-[14px] text-white/85">The demo case uses fictional websites, labelled on every page.</p>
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
                    Live public-web preview
                  </p>
                  <Badge variant="outline" className="border-amber-500/40 bg-amber-50 text-amber-900">
                    Invitation code required
                  </Badge>
                </div>
                <h2 id="live-investigation-entry-title" className="mt-2 text-[22px] font-medium tracking-[-0.015em] text-fg">
                  Investigate a new public article with invited collaborators
                </h2>
                <p className="mt-1.5 text-[15px] leading-[1.6] text-fg-2">
                  An invitation code is required to sign in to the isolated live service. Collect public pages, inspect extracted claims and comparisons, and contribute primary sources across persistent versions.
                </p>
              </div>
              <div className="shrink-0">
                <Button asChild size="lg" className="min-h-11 max-w-full bg-accent text-accent-ink hover:bg-mark">
                  <a href={legacyLiveHref}>Open live investigation <ArrowRight aria-hidden /></a>
                </Button>
              </div>
            </div>
          </div>
        </section>
      ) : null}

      {demo && version ? (
        <section aria-labelledby="demo-title" className="border-b border-line">
          <div className="frame section-y">
            <div className="grid gap-12 lg:grid-cols-12 lg:items-center">
              <div className="reveal min-w-0 lg:col-span-5">
                <Badge variant="secondary">{materialLabel(demo)}</Badge>
                <h2 id="demo-title" className="mt-5 text-h2">{demo.title}</h2>
                <p className="mt-6 text-[17px] leading-[1.65] text-fg-2">{demo.summary}</p>
                <p className="mt-4 text-[17px] leading-[1.65] text-fg-2">Civiscope does not decide which page is right. It shows what each one says, and asks for the evidence that is still missing.</p>
                <Button asChild size="lg" className="mt-8 min-h-11"><Link href={caseHref(demo.slug)}>Open the demo case <ArrowRight aria-hidden /></Link></Button>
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
              <h2 id="gives-title" className="text-h2 lg:col-span-6">What one link gives you</h2>
              <p className="text-lead text-fg-2 lg:col-span-6">A case is a public page anyone can read without an account. It holds four kinds of material, and no score or verdict.</p>
            </div>
            <Bento investigation={demo} version={version} />
          </div>
        </section>
      ) : null}

      {demo ? (
        <section aria-labelledby="tour-title" className="border-b border-line">
          <div className="frame section-y">
            <div className="mx-auto max-w-[680px] text-center">
              <Badge variant="secondary">Product tour</Badge>
              <h2 id="tour-title" className="mt-5 text-h2">Watch a case come together</h2>
              <p className="mt-5 text-lead text-fg-2">
                A screen recording of the demo case: the findings, the same paragraph under two dates, how the pages
                connect, and a saved copy opened at the highlighted passage.
              </p>
            </div>
            <div className="mx-auto mt-12 max-w-[1080px]">
              <ProductTour />
            </div>
          </div>
        </section>
      ) : null}

      <section aria-labelledby="built-title">
        <div className="relative h-[clamp(320px,36vw,500px)] overflow-hidden bg-black">
          <PhotoLayer name="printingPress" position="object-[50%_60%]" />
          <div aria-hidden className="absolute inset-0 bg-[linear-gradient(90deg,rgb(8_9_11/0.82)_0%,rgb(8_9_11/0.35)_55%,rgb(8_9_11/0.1)_100%)]" />
          <div className="frame absolute inset-x-0 bottom-0 pb-12">
            <h2 id="built-title" className="text-h1 text-white">How citizens participate</h2>
            <p className="mt-4 max-w-[46ch] text-lead text-white/85">From reading a published case to contributing primary evidence across versions.</p>
          </div>
        </div>
        <div className="frame section-y-sm">
          <ol className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
            {STAGES.map(({ Icon, title, body }) => (
              <li key={title} className="flex">
                <Card className="w-full gap-4 px-6 py-6">
                  <span className="inline-flex size-10 items-center justify-center rounded-lg bg-band text-accent-deep"><Icon aria-hidden className="size-5" /></span>
                  <h3 className="text-[18px] font-semibold leading-snug tracking-[-0.01em]">{title}</h3>
                  <p className="text-[15.5px] leading-relaxed text-fg-2">{body}</p>
                </Card>
              </li>
            ))}
          </ol>
          <Link href="/method" className="link mt-10 inline-flex items-center gap-1.5 text-[16px] font-medium">Read the full method <ArrowRight aria-hidden className="size-4" /></Link>
        </div>
      </section>

      <section aria-labelledby="who-title" className="border-t border-line">
        <div className="frame section-y">
          <div className="grid gap-12 lg:grid-cols-12 lg:items-center lg:gap-8">
            <div className="lg:col-span-4">
              <Photo name="laptopDesk" aspect="aspect-[16/9] lg:aspect-[4/5]" position="object-[50%_45%]" decorative />
            </div>
            <div className="lg:col-span-7 lg:col-start-6">
              <h2 id="who-title" className="text-h2">Who it is for</h2>
              <dl className="mt-10 grid gap-x-10 gap-y-9 sm:grid-cols-2">
                {AUDIENCES.map(([title, body]) => (
                  <div key={title} className="border-t border-line pt-5">
                    <dt className="text-[18px] font-medium tracking-[-0.015em]">{title}</dt>
                    <dd className="mt-2 text-[16px] leading-relaxed text-fg-2">{body}</dd>
                  </div>
                ))}
              </dl>
            </div>
          </div>
        </div>
      </section>

      {stats ? (
        <section aria-labelledby="numbers-title" className="band-teal">
          <div className="frame py-16 md:py-20">
            <h2 id="numbers-title" className="eyebrow">The demo case in numbers</h2>
            <dl className="mt-10 grid grid-cols-2 gap-y-10 lg:grid-cols-4">
              {(([
                [stats.pages, "pages saved"],
                [stats.observed, "connections seen on the pages themselves"],
                [stats.suggestions, "model suggestions, listed separately"],
                pair ? [pair.gapDays, "days between two dates on the same paragraph"] : [stats.openRequests, "open requests for evidence"],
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

      <section aria-labelledby="cases-title" className="border-b border-line">
        <div className="frame section-y">
          <div className="grid gap-6 lg:grid-cols-12 lg:items-end lg:gap-8">
            <h2 id="cases-title" className="text-h2 lg:col-span-5">Published cases</h2>
            <p className="text-[16px] leading-relaxed text-fg-2 lg:col-span-6 lg:col-start-7">
              Every case is open to read without an account. Demo cases run on fictional websites and are labelled as such on every page.
            </p>
          </div>
          {catalog === null ? (
            <Card className="mt-12 px-6 py-8"><h3 className="font-medium">Publications temporarily unavailable</h3><p className="text-[15px] text-fg-2">Please try again shortly.</p></Card>
          ) : investigations.length ? <CaseGrid items={investigations} heading="h3" className="mt-12" /> : <div className="mt-12"><NoCases /></div>}
          <div className="mt-8 flex justify-end">
            <Link href="/cases" className="link inline-flex items-center gap-1.5 text-[16px] font-medium">All cases <ArrowRight aria-hidden className="size-4" /></Link>
          </div>
        </div>
      </section>

      <section aria-labelledby="trace-title" className="relative isolate overflow-hidden bg-black">
        <PhotoLayer name="europeNight" position="object-[62%_50%]" className="-z-10" />
        <div aria-hidden className="absolute inset-0 -z-10 bg-[linear-gradient(0deg,rgb(8_9_11/0.94)_0%,rgb(8_9_11/0.84)_100%)] md:bg-[linear-gradient(90deg,rgb(8_9_11/0.94)_0%,rgb(8_9_11/0.8)_40%,rgb(8_9_11/0.15)_75%,rgb(8_9_11/0)_100%)]" />
        <div className="frame py-[clamp(5rem,11vw,9rem)]">
          <div className="max-w-[600px]">
            <h2 id="trace-title" className="text-h1 text-white">{citizen ? "Join the evidence review" : "Follow the evidence yourself"}</h2>
            <p className="mt-6 text-lead text-white/85">
              {citizen
                ? "Explore published investigations without an account, or open the Citizen Portal to follow cases, contribute primary sources, and track your private receipts."
                : "Open any published case and read it passage by passage: the saved pages, how they connect, and what is still missing."}
            </p>
            <div className="mt-10 flex flex-wrap gap-3">
              <Button asChild size="lg" className="min-h-11 bg-accent text-accent-ink hover:bg-mark">
                <Link href="/cases">Explore investigations</Link>
              </Button>
              {unifiedLive ? (
                <Button asChild size="lg" variant="outline" className="min-h-11 border-white/40 bg-white/5 text-white hover:bg-white/15 hover:text-white">
                  <Link href="/investigations/new">Start investigation</Link>
                </Button>
              ) : null}
              {citizen ? (
                <Button asChild size="lg" variant="outline" className="min-h-11 border-white/40 bg-white/5 text-white hover:bg-white/15 hover:text-white">
                  <Link href="/dashboard">Open Citizen Portal</Link>
                </Button>
              ) : null}
            </div>
          </div>
        </div>
      </section>
    </main>
  );
}
