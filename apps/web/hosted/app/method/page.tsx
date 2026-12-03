import { Archive, BookOpenText, ChevronRight, GitCompareArrows, Info, Users } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

import { Alert, AlertDescription, AlertTitle } from "@/components/primitives/alert";
import { Button } from "@/components/primitives/button";
import { Card } from "@/components/primitives/card";
import { evidenceRequestLabel } from "@/lib/evidence-requests";
import type { Translator } from "@/lib/i18n/translator";
import { cn } from "@/lib/utils";
import { CollectBeam, type BeamPage } from "../../components/charts/collect-beam";
import { Photo, PhotoLayer } from "../../components/site/media";
import { caseHref, getCatalog } from "../../lib/catalog";
import type { Investigation, Publication } from "../../lib/catalog-contract";
import { caseStats, countWord, CountWord, datePair, formatStated, hubOf, pageNamer } from "../../lib/case-view";
import { caseText } from "../../lib/case-text";
import { getTranslator } from "../../lib/i18n-server";
import { citizenPlatformEnabled } from "../../lib/prototype-config";

export const dynamic = "force-dynamic";
export async function generateMetadata(): Promise<Metadata> {
  const { t } = await getTranslator();
  return { title: t("nav.method"), description: t("method.metaDescription") };
}

const KINDS = ["observed", "suggested", "human"] as const;
const WILL_NOT = ["accuracy", "date", "wording", "trust", "everything", "repetition"] as const;

/** What each stage looked like in the featured case, computed from its latest published version. */
function demoNotes(investigation: Investigation, version: Publication, tr: Translator) {
  const hub = hubOf(version);
  const name = pageNamer(version);
  const count = (via: string) => version.sources.filter((s) => s.id !== hub.id && s.discovery === via).length;
  const [feeds, links, search] = [count("feed"), count("hyperlink"), count("search_index")];
  const routes = [
    feeds ? tr.t("method.demo.routeFeeds", { n: countWord(tr, feeds) }) : "",
    search ? tr.t("method.demo.routeSearch", { n: countWord(tr, search) }) : "",
    links ? tr.t("method.demo.routeLinks", { n: countWord(tr, links) }) : "",
  ].filter(Boolean);
  const stats = caseStats(version);
  const pair = datePair(version);
  const requests = (version.requests?.items ?? []).filter((r) => r.gap === "open");
  const saved = tr.plural("method.demo.collect", stats.pages, { start: name(hub), n: countWord(tr, stats.pages) });
  const suggestions = tr.plural(stats.suggestions > 1 ? "method.demo.suggestionsRanked" : "method.demo.suggestions", stats.suggestions, {
    n: countWord(tr, stats.suggestions),
    last: stats.suggestions,
  });
  return {
    collect: routes.length ? tr.t("method.demo.collectRoutes", { saved, routes: tr.list(routes) }) : `${saved}.`,
    connect: tr.t("method.demo.connect", {
      observed: tr.plural("method.demo.observed", stats.observed, { n: CountWord(tr, stats.observed) }),
      suggestions,
    }),
    read: pair
      ? tr.t("method.demo.readPair", {
        length: pair.group.length,
        a: name(pair.a),
        b: name(pair.b),
        first: formatStated(tr, pair.a.declared_at!),
        second: formatStated(tr, pair.b.declared_at!),
      })
      : tr.t("method.demo.read"),
    contribute: requests.length
      ? `${tr.plural("method.demo.requests", requests.length, {
        n: CountWord(tr, requests.length),
        list: requests.map((r) => evidenceRequestLabel(tr, r.kind).toLocaleLowerCase(tr.locale)).join(tr.locale === "fr" ? "\u202F; " : "; "),
      })}${stats.rejected ? ` ${tr.plural("method.demo.rejected", stats.rejected, { n: CountWord(tr, stats.rejected) })}` : ""}`
      : tr.t("method.demo.noRequest", { title: caseText(tr, investigation).title }),
  };
}

export default async function MethodPage() {
  const tr = await getTranslator();
  const { t } = tr;
  const citizen = citizenPlatformEnabled();
  const catalog = await getCatalog();
  const demo = catalog?.investigations.find((item) => item.material === "fictional") ?? catalog?.investigations[0];
  const version = demo?.versions[demo.versions.length - 1];
  const notes = demo && version ? demoNotes(demo, version, tr) : null;
  const hub = version ? hubOf(version) : null;
  const name = version ? pageNamer(version) : null;
  const beamPages: BeamPage[] = version && hub && name
    ? version.sources.filter((s) => s.id !== hub.id && s.discovery !== "seed").map((s) => ({
      id: s.id,
      title: name(s),
      sub: t(s.discovery === "hyperlink" ? "method.beam.linked" : s.discovery === "feed" ? "case.found.feed" : "case.found.search"),
      via: s.discovery as BeamPage["via"],
    }))
    : [];

  const steps = [
    {
      id: "collect", title: t("method.stage.collect"), photo: "serverRoom" as const,
      body: [t("method.collect.body")],
      demo: notes?.collect,
      keep: t("method.collect.keep"),
    },
    {
      id: "connect", title: t("method.stage.connect"),
      body: [t("method.connect.body1"), t("method.connect.body2"), t("method.connect.body3")],
      demo: notes?.connect,
    },
    {
      id: "read", title: t("method.stage.read"),
      body: [t("method.read.body")],
      demo: notes?.read,
      keep: t("method.read.keep"),
    },
    {
      id: "contribute", title: t(citizen ? "method.contribute.titleCitizen" : "method.contribute.title"),
      body: [t(citizen ? "method.contribute.bodyCitizen" : "method.contribute.body")],
      demo: notes?.contribute,
    },
  ];

  const faq = (["demo", "earlier", "difference", "rank", ...(citizen ? ["link", "undo"] as const : [])] as const)
    .map((key) => [t(`method.faq.${key}.q` as const), t(`method.faq.${key}.a` as const)] as const);

  return (
    <main id="main" tabIndex={-1}>
      <section className="relative -mt-(--header-h) overflow-hidden bg-black">
        <PhotoLayer name="networkCables" position="object-[50%_40%]" className="opacity-90 grayscale" eager />
        <div aria-hidden className="absolute inset-0 bg-accent opacity-30 mix-blend-color" />
        <div aria-hidden className="absolute inset-0 bg-[linear-gradient(90deg,rgb(8_9_11/0.92)_0%,rgb(8_9_11/0.7)_45%,rgb(8_9_11/0.25)_100%)]" />
        <div className="frame relative pb-20 pt-40 md:pb-28 md:pt-48">
          <p className="rise eyebrow text-white/80">{t("nav.method")}</p>
          <h1 className="rise rise-1 mt-4 max-w-[14ch] text-display text-white">{t("method.hero.title")}</h1>
          <p className="rise rise-2 mt-8 max-w-[56ch] text-[clamp(1.125rem,1.6vw,1.375rem)] leading-[1.5] text-white/85">
            {demo ? t("method.hero.leadDemo", { title: caseText(tr, demo).title }) : t("method.hero.lead")}
          </p>
        </div>
      </section>

      <section aria-labelledby="stages-title" className="border-b border-line">
        <div className="frame section-y">
          <div className="grid gap-6 lg:grid-cols-12 lg:items-end lg:gap-8">
            <h2 id="stages-title" className="text-h2 lg:col-span-6">{t("method.stages.title")}</h2>
            <p className="text-lead text-fg-2 lg:col-span-6">{t("method.stages.lead")}</p>
          </div>
          <ol className="mt-12 grid gap-4 md:grid-cols-2 lg:grid-cols-4">
            {[
              { id: "collect", Icon: Archive, title: t("method.stage.collect"), body: t("method.card.collect") },
              { id: "connect", Icon: GitCompareArrows, title: t("method.stage.connect"), body: t("method.card.connect") },
              { id: "read", Icon: BookOpenText, title: t("method.stage.read"), body: t("method.card.read") },
              { id: "contribute", Icon: Users, title: t(citizen ? "method.stage.contribute" : "method.stage.correct"), body: t(citizen ? "method.card.contribute" : "method.card.correct") },
            ].map(({ id, Icon, title, body }) => (
              <li key={id} className="flex">
                <Card className="w-full gap-4 px-6 py-6">
                  <span className="inline-flex size-10 items-center justify-center rounded-lg bg-band text-accent-deep"><Icon aria-hidden className="size-5" /></span>
                  <h3 className="text-[18px] font-semibold tracking-[-0.01em]">{title}</h3>
                  <p className="text-[15.5px] leading-relaxed text-fg-2">{body}</p>
                  <a href={`#${id}`} className="link mt-auto w-fit text-[15px] font-medium">{t("method.howItWorks")}</a>
                </Card>
              </li>
            ))}
          </ol>
        </div>
      </section>

      {demo && hub && name && beamPages.length ? (
        <section aria-labelledby="collected-title" className="border-b border-line bg-bg-1 max-lg:hidden">
          <div className="frame section-y-sm">
            <div className="grid gap-6 lg:grid-cols-12 lg:items-end lg:gap-8">
              <h2 id="collected-title" className="text-h3 lg:col-span-6">{t("method.beam.title")}</h2>
              <p className="text-[16px] leading-relaxed text-fg-2 lg:col-span-6">{notes?.collect}</p>
            </div>
            <div className="mt-10">
              <CollectBeam hub={{ title: name(hub), sub: t("method.beam.hub") }} pages={beamPages} />
            </div>
          </div>
        </section>
      ) : null}

      <section aria-label={t("method.detailLabel")}>
        <div className="frame section-y">
          <div className="grid gap-12 lg:grid-cols-12 lg:gap-8">
            <nav aria-label={t("method.stagesNav")} className="hidden lg:col-span-3 lg:block">
              <ol className="sticky top-28 grid gap-1 border-l border-line-2">
                {steps.map((step) => (
                  <li key={step.id}>
                    <a href={`#${step.id}`} className="-ml-px flex border-l border-transparent py-2 pl-4 text-[15.5px] text-fg-2 transition-colors hover:border-fg hover:text-fg">{step.title}</a>
                  </li>
                ))}
              </ol>
            </nav>
            <div className="lg:col-span-8 lg:col-start-5">
              {steps.map((step, index) => (
                <article key={step.id} id={step.id} aria-labelledby={`${step.id}-title`} className={cn("scroll-mt-24", index > 0 && "mt-20 border-t border-line pt-16")}>
                  <h2 id={`${step.id}-title`} className="text-h2">{step.title}</h2>
                  <div className="mt-6 grid max-w-[65ch] gap-4 text-[17px] leading-[1.7] text-fg-2">
                    {step.body.map((paragraph) => <p key={paragraph.slice(0, 32)}>{paragraph}</p>)}
                  </div>
                  {step.photo ? <Photo name={step.photo} aspect="aspect-[21/9]" className="mt-8" decorative /> : null}
                  {step.demo ? (
                    <Alert role="note" className="mt-8 border-accent-strong/30 bg-band/50 px-5 py-4">
                      <BookOpenText aria-hidden />
                      <AlertTitle className="text-accent-deep">{demo ? t("method.inCase", { title: caseText(tr, demo).title }) : t("method.inDemo")}</AlertTitle>
                      <AlertDescription className="text-[16px] leading-relaxed text-fg">{step.demo}</AlertDescription>
                    </Alert>
                  ) : null}
                  {step.keep ? (
                    <Alert role="note" className="mt-4 border-dashed bg-transparent px-5 py-4">
                      <Info aria-hidden />
                      <AlertTitle>{t("method.keepInMind")}</AlertTitle>
                      <AlertDescription className="text-[15.5px] leading-relaxed">{step.keep}</AlertDescription>
                    </Alert>
                  ) : null}
                </article>
              ))}
            </div>
          </div>
        </div>
      </section>

      <section aria-labelledby="kinds-title" className="band-teal">
        <div className="frame section-y-sm">
          <h2 id="kinds-title" className="text-h2">{t("method.kinds.title")}</h2>
          <p className="mt-4 max-w-[60ch] text-lead text-fg-2">{t("method.kinds.lead")}</p>
          <div className="mt-10 overflow-x-auto" role="region" aria-label={t("method.kinds.title")} tabIndex={0}>
            <table className="data-table min-w-[640px] text-[15px]">
              <thead>
                <tr><th scope="col">{t("method.kinds.label")}</th><th scope="col">{t("method.kinds.line")}</th><th scope="col">{t("method.kinds.means")}</th><th scope="col">{t("method.kinds.not")}</th></tr>
              </thead>
              <tbody>
                {KINDS.map((kind) => (
                  <tr key={kind}>
                    <td className="font-medium">{t(`method.kind.${kind}.label` as const)}</td>
                    <td><span className="flex items-center gap-3"><span aria-hidden className={cn("inline-block w-10 shrink-0", `kind-${kind}`)} />{t(`method.kind.${kind}.line` as const)}</span></td>
                    <td>{t(`method.kind.${kind}.means` as const)}</td>
                    <td>{t(`method.kind.${kind}.not` as const)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </section>

      <section aria-labelledby="limits-title" className="border-b border-line">
        <div className="frame section-y">
          <div className="grid gap-12 lg:grid-cols-12 lg:gap-8">
            <h2 id="limits-title" className="text-h2 lg:col-span-4">{t("method.willNot.title")}</h2>
            <dl className="grid gap-x-10 sm:grid-cols-2 lg:col-span-8">
              {WILL_NOT.map((key) => (
                <div key={key} className="border-t border-line py-6">
                  <dt className="text-[17px] font-medium tracking-[-0.01em]">{t(`method.willNot.${key}.term` as const)}</dt>
                  <dd className="mt-2 text-[15.5px] leading-relaxed text-fg-2">{t(`method.willNot.${key}.detail` as const)}</dd>
                </div>
              ))}
            </dl>
          </div>
        </div>
      </section>

      <section aria-labelledby="faq-title">
        <div className="frame section-y">
          <div className="grid gap-12 lg:grid-cols-12 lg:gap-8">
            <h2 id="faq-title" className="text-h2 lg:col-span-4">{t("method.faq.title")}</h2>
            <div className="border-t border-line lg:col-span-8">
              {faq.map(([question, answer]) => (
                <details key={question} className="disclosure border-b border-line">
                  <summary className="flex cursor-pointer items-start justify-between gap-6 py-6 text-[18px] font-medium tracking-[-0.01em]">
                    {question}
                    <ChevronRight aria-hidden className="chev mt-1 size-5 shrink-0 text-fg-3" />
                  </summary>
                  <p className="max-w-[64ch] pb-7 text-[16px] leading-relaxed text-fg-2">{answer}</p>
                </details>
              ))}
              <div className="mt-12 flex flex-wrap gap-3">
                {demo ? <Button asChild size="lg"><Link href={caseHref(demo.slug)}>{t("method.seeDemo")}</Link></Button> : null}
                <Button asChild size="lg" variant="outline"><Link href="/mission">{t("method.aboutTeam")}</Link></Button>
              </div>
            </div>
          </div>
        </div>
      </section>
    </main>
  );
}
