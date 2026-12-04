import { ArrowRight } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

import { Avatar, AvatarFallback } from "@/components/primitives/avatar";
import type { MessageKey } from "@/lib/i18n/en";
import { cn } from "@/lib/utils";
import { Photo, PhotoLayer } from "../../components/site/media";
import { caseHref, getCatalog } from "../../lib/catalog";
import { getTranslator } from "../../lib/i18n-server";
import { citizenPlatformEnabled } from "../../lib/prototype-config";

export async function generateMetadata(): Promise<Metadata> {
  const { t } = await getTranslator();
  return { title: t("nav.about"), description: t("about.metaDescription") };
}

const TEAM = [
  { initials: "AA", name: "Anas Ait El Hadj" },
  { initials: "SC", name: "Salah Eddine Chahma" },
  { initials: "AE", name: "Abdel Kader El Houssami" },
  { initials: "IE", name: "Ilias El Marzouki" },
];

/** Keys that have a `.term` / `.detail` pair, for the definition lists. */
type TermKey = { [K in MessageKey]: K extends `${infer Base}.term` ? Base : never }[MessageKey];

const IS_NOT = ["factChecker", "wholeWeb", "rating", "official"] as const;
const PRINCIPLES = ["evidence", "method", "private", "people"] as const;

export default async function AboutPage() {
  const { t } = await getTranslator();
  const citizen = citizenPlatformEnabled();
  const catalog = await getCatalog();
  const demo = catalog?.investigations.find((item) => item.material === "fictional") ?? catalog?.investigations[0];
  const pair = (key: TermKey) => [t(`${key}.term`), t(`${key}.detail` as MessageKey)] as const;

  const is = (["about.is.record", "about.is.map", "about.is.missing", citizen ? "about.is.shared" : "about.is.versioned"] as const).map(pair);
  const isNot = IS_NOT.map((key) => pair(`about.isNot.${key}`));
  const governance = ([
    ...(citizen ? ["about.governance.contributions", "about.governance.moderation"] as const : []),
    "about.governance.publication",
    "about.governance.corrections",
  ] as const).map(pair);
  const next = [
    ["/method", t("about.next.method.title"), t("about.next.method.body")],
    ...(demo ? [[caseHref(demo.slug), t("home.openDemo"), t("about.next.demo.body")]] : []),
    citizen
      ? ["/dashboard", t("about.next.trace.title"), t("about.next.trace.body")]
      : ["/cases", t("about.next.browse.title"), t("about.next.browse.body")],
  ];

  return (
    <main id="main" tabIndex={-1}>
      <section className="relative -mt-(--header-h) flex min-h-[520px] items-end overflow-hidden bg-black md:min-h-[min(78svh,720px)]">
        <PhotoLayer name="grenoble" position="object-[50%_40%]" eager />
        <div aria-hidden className="absolute inset-0 bg-[linear-gradient(0deg,rgb(8_9_11/0.95)_0%,rgb(8_9_11/0.7)_35%,rgb(8_9_11/0.1)_70%,rgb(8_9_11/0.35)_100%)]" />
        <div className="frame relative w-full pb-14 pt-40">
          <h1 className="rise text-display text-white">{t("about.title")}</h1>
          <p className="rise rise-1 mt-6 max-w-[48ch] text-[15px] text-white/75">{t("about.photo")}</p>
        </div>
      </section>

      <section className="border-b border-line">
        <div className="frame section-y">
          <p className="mx-auto max-w-[760px] text-[clamp(1.375rem,2.2vw,1.75rem)] leading-[1.45] tracking-[-0.012em] md:text-center">
            {t("about.intro")}{" "}
            <span className="text-fg-2">{t("about.introMore")}</span>
          </p>
          <nav aria-label={t("about.onThisPage")} className="mx-auto mt-12 flex max-w-[760px] flex-wrap gap-2 md:justify-center">
            {[["why", t("about.why.title")], ["what", t("about.nav.what")], ["principles", t("about.principles.title")], ["governance", t("about.nav.governance")], ["team", t("about.team.title")], ["next", t("about.next.title")]].map(([id, label]) => (
              <a key={id} href={`#${id}`} className="inline-flex min-h-10 items-center rounded-md border border-line-2 px-3.5 text-[15px] text-fg-2 transition-colors hover:border-line-3 hover:text-fg">{label}</a>
            ))}
          </nav>
        </div>
      </section>

      <section id="why" aria-labelledby="why-title" className="band-paper scroll-mt-20">
        <div className="frame section-y">
          <div className="grid gap-12 lg:grid-cols-12 lg:gap-8">
            <div className="lg:col-span-6">
              <h2 id="why-title" className="text-h2">{t("about.why.title")}</h2>
              <div className="mt-8 grid gap-5 text-[16.5px] leading-[1.7] text-fg-2">
                <p>{t("about.why.p1")}</p>
                <p>{t("about.why.p2")}</p>
                <p>{t("about.why.p3")}</p>
                <p className="text-fg">{t("about.why.p4")}</p>
              </div>
            </div>
            <div className="lg:col-span-5 lg:col-start-8 lg:pt-20">
              <Photo name="readingRoom" aspect="aspect-[3/2] lg:aspect-[4/5]" caption={t("about.why.caption")} />
            </div>
          </div>
        </div>
      </section>

      <section id="what" aria-labelledby="what-title" className="scroll-mt-20 border-b border-line">
        <div className="frame section-y">
          <div className="grid gap-12 lg:grid-cols-12 lg:gap-8">
            <div className="lg:col-span-4">
              <h2 id="what-title" className="text-h2">{t("about.what.title")}</h2>
              <Photo name="magnifier" aspect="aspect-[4/3]" position="object-[40%_50%]" className="mt-10" decorative />
            </div>
            <div className="grid gap-12 sm:grid-cols-2 sm:gap-10 lg:col-span-7 lg:col-start-6">
              {([[t("about.what.is"), is], [t("about.what.isNot"), isNot]] as const).map(([heading, rows]) => (
                <div key={heading}>
                  <h3 className="label">{heading}</h3>
                  <dl className="mt-4 border-t border-line-2">
                    {rows.map(([term, detail]) => (
                      <div key={term} className="border-b border-line py-5">
                        <dt className="text-[17px] font-medium tracking-[-0.01em]">{term}</dt>
                        <dd className="mt-1.5 text-[15.5px] leading-relaxed text-fg-2">{detail}</dd>
                      </div>
                    ))}
                  </dl>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      <section id="principles" aria-labelledby="principles-title" className="band-teal scroll-mt-20">
        <div className="frame section-y">
          <h2 id="principles-title" className="text-h2">{t("about.principles.title")}</h2>
          <ol className="mt-12 grid gap-x-12 gap-y-10 md:grid-cols-2">
            {PRINCIPLES.map((key) => (
              <li key={key} className="border-t border-accent-strong/20 pt-6">
                <h3 className="text-[20px] font-medium leading-snug tracking-[-0.015em]">{t(`about.principle.${key}.title` as const)}</h3>
                <p className="mt-3 text-[16px] leading-relaxed text-fg-2">{t(`about.principle.${key}.body` as const)}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      <section id="governance" aria-labelledby="governance-title" className="scroll-mt-20 border-b border-line">
        <div className="frame section-y">
          <div className="grid gap-12 lg:grid-cols-12 lg:gap-8">
            <div className="lg:col-span-7">
              <span id="participation" className="scroll-mt-20" />
              <h2 id="governance-title" className="text-h2">{t("about.governance.title")}</h2>
              <dl className="mt-10 border-t border-line-2">
                {governance.map(([term, detail]) => (
                  <div key={term} className="grid gap-2 border-b border-line py-7 sm:grid-cols-[180px_minmax(0,1fr)] sm:gap-8">
                    <dt className="text-[18px] font-medium tracking-[-0.01em]">{term}</dt>
                    <dd className="text-[16px] leading-relaxed text-fg-2">{detail}</dd>
                  </div>
                ))}
              </dl>
            </div>
            <div className="lg:col-span-4 lg:col-start-9">
              <Photo name="archiveShelves" aspect="aspect-[4/3] lg:aspect-[3/5]" position="object-[50%_40%]" decorative />
            </div>
          </div>
        </div>
      </section>

      <section id="team" aria-labelledby="team-title" className="scroll-mt-20 border-b border-line">
        <div className="frame section-y">
          <div className="grid gap-6 lg:grid-cols-12 lg:items-end lg:gap-8">
            <h2 id="team-title" className="text-h2 lg:col-span-6">{t("about.team.title")}</h2>
            <p className="text-[16px] text-fg-2 lg:col-span-5 lg:col-start-8">{t("about.team.lead")}</p>
          </div>
          <ul className="mt-12 grid border-t border-line-2 sm:grid-cols-2 lg:grid-cols-4">
            {TEAM.map((member, index) => (
              <li key={member.name} className={cn("grid grid-cols-[auto_minmax(0,1fr)] items-center gap-x-4 border-b border-line py-5 sm:block sm:py-8 sm:pr-6", index % 2 && "sm:border-l sm:pl-6", index > 0 ? "lg:border-l lg:pl-6" : "lg:pl-0")}>
                <Avatar className="row-span-2 size-12 sm:size-16"><AvatarFallback className="bg-band text-[18px] font-medium text-accent-deep">{member.initials}</AvatarFallback></Avatar>
                <p className="self-end text-[17px] font-medium tracking-[-0.015em] sm:mt-6 sm:text-[18px]">{member.name}</p>
                <p className="self-start text-[14px] text-fg-3 sm:mt-1 sm:text-[15px]">Grenoble INP, Ensimag</p>
              </li>
            ))}
          </ul>
        </div>
      </section>

      <section id="next" aria-labelledby="next-title" className="scroll-mt-20">
        <div className="frame section-y">
          <h2 id="next-title" className="text-h2">{t("about.next.title")}</h2>
          <ul className="mt-10 grid border-t border-line-2 md:grid-cols-3">
            {next.map(([href, title, body], index) => (
              <li key={href} className={cn("border-b border-line py-8 md:pr-8", index > 0 && "md:border-l md:pl-8")}>
                <Link href={href} className="link inline-flex items-center gap-1.5 text-[18px] font-medium">{title} <ArrowRight aria-hidden className="size-4" /></Link>
                <p className="mt-3 text-[15.5px] leading-relaxed text-fg-2">{body}</p>
              </li>
            ))}
          </ul>
        </div>
      </section>
    </main>
  );
}
