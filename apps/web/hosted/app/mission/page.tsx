import { ArrowRight } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

import { Avatar, AvatarFallback } from "@/components/primitives/avatar";
import { cn } from "@/lib/utils";
import { Photo, PhotoLayer } from "../../components/site/media";
import { caseHref, getCatalog } from "../../lib/catalog";
import { citizenPlatformEnabled } from "../../lib/prototype-config";

export const metadata: Metadata = {
  title: "About",
  description: "Why Civiscope exists, what it does and does not do, who decides what a case shows, and the team behind it.",
};

const TEAM = [
  { initials: "AA", name: "Anas Ait El Hadj" },
  { initials: "SC", name: "Salah Eddine Chahma" },
  { initials: "AE", name: "Abdel Kader El Houssami" },
  { initials: "IE", name: "Ilias El Marzouki" },
];

const IS_NOT = [
  ["A fact-checker.", "It does not rule on whether a claim is accurate, and it puts no label on pages or sites."],
  ["A search of the whole web.", "Each case looks only at an approved set of sites, paths and link depths, and says so on the page."],
  ["A rating system.", "Publishers and contributors are never scored."],
  ["An official service.", "Civiscope is an independent student project. It carries no endorsement from any government service or public institution."],
];

const PRINCIPLES = [
  ["We show evidence and leave the verdict to people.", "Every statement on a case points to a passage on a saved page. Civiscope never says a story is accurate or inaccurate. When two pages give different dates for the same paragraph, it shows both dates and keeps the question open."],
  ["The method is on the page.", "Each connection says how it was made: a link found in the page, a paragraph repeated word for word, or a model suggestion. Limits sit next to the findings they affect. Model suggestions are ranked #1, #2 and so on and never given a percentage, because a percentage would look more precise than the model is."],
  ["Contributors stay private.", "Email addresses and submitted links are not published. Public pages show only a handle, and only for actions that change a case, such as a correction."],
  ["People make the decisions, on the record.", "No automatic rule decides which date is right or whether a source is independent. Those questions stay open until a person reviews them. A correction carries its date and a written reason, and what was there before remains readable."],
];

export default async function AboutPage() {
  const citizen = citizenPlatformEnabled();
  const catalog = await getCatalog();
  const demo = catalog?.investigations.find((item) => item.material === "fictional") ?? catalog?.investigations[0];

  const is = [
    ["A record.", "It saves a dated copy of every page it reaches, so a passage can still be read after the original is edited or removed."],
    ["A map of connections.", "It records the links between pages and the paragraphs they repeat word for word. In a separate list it shows passages a language model thinks are worth comparing, ranked and clearly marked."],
    ["A list of what is missing.", "Each case states which pages it could not open and which questions are still open."],
    citizen
      ? ["A shared case file.", "Signed-in citizens can add a page the collection missed or correct a mistake, and each accepted change is recorded with what changed."]
      : ["A versioned case file.", "Every update is published as a new version, and earlier versions stay readable exactly as they were."],
  ];
  const governance = [
    ...(citizen ? [
      ["Contributions.", "Anyone can read a published case. Adding a page, correcting a connection or commenting needs an account with a confirmed email address and accepted terms. Each account has a daily allowance, so no single account can flood a case, and sending the same page many times gives it no extra weight."],
      ["Moderation.", "Citizens can flag a comment or dispute a correction. Operators review each request and record a decision with a reason: hiding a comment, locking a case while something is checked, or suspending an account for a set period. Every operator action is written to an audit trail."],
    ] : []),
    ["Publication.", "A case reaches this site only after a reviewer approves it. Each approval publishes a new version; nothing already published is overwritten."],
    ["Corrections.", "Each accepted correction is recorded with what changed and why, so what a case said before stays readable. A case is marked partly collected when some pages could not be saved."],
  ];
  const next = [
    ["/method", "See the method", "How a case is built, stage by stage, with what each stage can and cannot tell you."],
    ...(demo ? [[caseHref(demo.slug), "Open the demo case", "Read a published case for yourself, passage by passage."]] : []),
    citizen
      ? ["/dashboard", "Trace a link", "Send the address of a news article and follow each step on your private receipt."]
      : ["/cases", "Browse the cases", "Every published case, with its saved pages, connections and open requests."],
  ];

  return (
    <main id="main" tabIndex={-1}>
      <section className="relative -mt-(--header-h) flex min-h-[520px] items-end overflow-hidden bg-black md:min-h-[min(78svh,720px)]">
        <PhotoLayer name="grenoble" position="object-[50%_40%]" eager />
        <div aria-hidden className="absolute inset-0 bg-[linear-gradient(0deg,rgb(8_9_11/0.95)_0%,rgb(8_9_11/0.7)_35%,rgb(8_9_11/0.1)_70%,rgb(8_9_11/0.35)_100%)]" />
        <div className="frame relative w-full pb-14 pt-40">
          <h1 className="rise text-display text-white">About Civiscope</h1>
          <p className="rise rise-1 mt-6 max-w-[48ch] text-[15px] text-white/75">Grenoble, where the team studies at Grenoble INP, Ensimag.</p>
        </div>
      </section>

      <section className="border-b border-line">
        <div className="frame section-y">
          <p className="mx-auto max-w-[760px] text-[clamp(1.375rem,2.2vw,1.75rem)] leading-[1.45] tracking-[-0.012em] md:text-center">
            Civiscope helps people trace a news story across the pages that pick it up: the copies, the pages that link to it and the
            replies. Four engineering students at Grenoble INP, Ensimag built it.{" "}
            <span className="text-fg-2">This page explains why, what it does and does not do, and who decides what a case shows.</span>
          </p>
          <nav aria-label="On this page" className="mx-auto mt-12 flex max-w-[760px] flex-wrap gap-2 md:justify-center">
            {[["why", "Why we built it"], ["what", "What it is"], ["principles", "Principles"], ["governance", "Governance"], ["team", "The team"], ["next", "Next steps"]].map(([id, label]) => (
              <a key={id} href={`#${id}`} className="inline-flex min-h-10 items-center rounded-md border border-line-2 px-3.5 text-[15px] text-fg-2 transition-colors hover:border-line-3 hover:text-fg">{label}</a>
            ))}
          </nav>
        </div>
      </section>

      <section id="why" aria-labelledby="why-title" className="band-paper scroll-mt-20">
        <div className="frame section-y">
          <div className="grid gap-12 lg:grid-cols-12 lg:gap-8">
            <div className="lg:col-span-6">
              <h2 id="why-title" className="text-h2">Why we built it</h2>
              <div className="mt-8 grid gap-5 text-[16.5px] leading-[1.7] text-fg-2">
                <p>A news story rarely stays on the site that first published it. Within hours another site may run the same text, a campaign group may link to it with a theory of its own, and the company it accuses may answer with a statement. Months later a copy can resurface with a different date on it, and a reader has no easy way to notice.</p>
                <p>These copies cause two problems. The first is volume: ten pages carrying the same paragraph look like ten sources, even when all ten lead back to one. The second is time: a paragraph that reappears under an older date can make a recent event look old, or an old one look new.</p>
                <p>This matters for public debate. When people argue about a factory, a water notice or a drought, they argue with the articles they have read. If nobody can see which pages are copies and which date each one gives, the discussion turns into a contest over whose link is louder.</p>
                <p className="text-fg">Checking this by hand is possible, and slow: save each page before it changes, compare paragraphs letter by letter, note what each site says about its own date. Large newsrooms have people and tools for that work. Most citizens, local moderators and small newsrooms do not. Civiscope does the collecting and comparing, shows how it did it, and leaves the reading to people.</p>
              </div>
            </div>
            <div className="lg:col-span-5 lg:col-start-8 lg:pt-20">
              <Photo name="readingRoom" aspect="aspect-[3/2] lg:aspect-[4/5]" caption="Public memory depends on copies that can be found and compared." />
            </div>
          </div>
        </div>
      </section>

      <section id="what" aria-labelledby="what-title" className="scroll-mt-20 border-b border-line">
        <div className="frame section-y">
          <div className="grid gap-12 lg:grid-cols-12 lg:gap-8">
            <div className="lg:col-span-4">
              <h2 id="what-title" className="text-h2">What Civiscope is, and is not</h2>
              <Photo name="magnifier" aspect="aspect-[4/3]" position="object-[40%_50%]" className="mt-10" decorative />
            </div>
            <div className="grid gap-12 sm:grid-cols-2 sm:gap-10 lg:col-span-7 lg:col-start-6">
              {([["It is", is], ["It is not", IS_NOT]] as const).map(([heading, rows]) => (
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
          <h2 id="principles-title" className="text-h2">Principles</h2>
          <ol className="mt-12 grid gap-x-12 gap-y-10 md:grid-cols-2">
            {PRINCIPLES.map(([title, body]) => (
              <li key={title} className="border-t border-accent-strong/20 pt-6">
                <h3 className="text-[20px] font-medium leading-snug tracking-[-0.015em]">{title}</h3>
                <p className="mt-3 text-[16px] leading-relaxed text-fg-2">{body}</p>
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
              <h2 id="governance-title" className="text-h2">How the work is governed</h2>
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
            <h2 id="team-title" className="text-h2 lg:col-span-6">The team</h2>
            <p className="text-[16px] text-fg-2 lg:col-span-5 lg:col-start-8">Civiscope was built by four students at Grenoble INP, Ensimag.</p>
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
          <h2 id="next-title" className="text-h2">Next steps</h2>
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
