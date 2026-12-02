import { Archive, BookOpenText, ChevronRight, GitCompareArrows, Info, Users } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

import { Alert, AlertDescription, AlertTitle } from "@/components/primitives/alert";
import { Button } from "@/components/primitives/button";
import { Card } from "@/components/primitives/card";
import { EVIDENCE_REQUEST_LABELS } from "@/lib/evidence-requests";
import { cn } from "@/lib/utils";
import { CollectBeam, type BeamPage } from "../../components/charts/collect-beam";
import { Photo, PhotoLayer } from "../../components/site/media";
import { caseHref, getCatalog } from "../../lib/catalog";
import type { Investigation, Publication } from "../../lib/catalog-contract";
import { caseStats, datePair, formatStated, hubOf, numWord, NumWord, pageNamer, plural } from "../../lib/case-view";
import { citizenPlatformEnabled } from "../../lib/prototype-config";

export const dynamic = "force-dynamic";
export const metadata: Metadata = {
  title: "Method",
  description: "How Civiscope builds a case from one link, and what each stage can and cannot tell you.",
};

const KINDS = [
  { kind: "observed", label: "Observed", line: "Solid", means: "Seen on the saved pages: a link, or a passage repeated word for word", not: "That either page is accurate" },
  { kind: "suggested", label: "Model suggestion #n", line: "Dashed", means: "A model thinks these passages are worth reading together", not: "That the pages agree, share an origin or were coordinated" },
  { kind: "human", label: "Reviewer correction", line: "Double", means: "Recorded by a person, with a date and a written reason", not: "That the rest of the case has been reviewed" },
];

const WILL_NOT = [
  ["Whether a story is accurate.", "It shows what each page says and where it came from. Weighing the claims is up to you."],
  ["Which date is right, or who wrote a passage first.", "The earliest date in a case is only the earliest date a page claims for itself."],
  ["Whether similar wording means people worked together.", "Copying is normal in news syndication, and templates repeat wording too."],
  ["Which sources to trust.", "Sites, pages and contributors are never rated."],
  ["Everything about a topic.", "Each case checks a bounded set of public pages and lists what it could not reach."],
  ["That a claim gains weight from repetition.", "The same link sent ten times counts once, and a page found by three routes is still one page."],
];

/** What each stage looked like in the featured case, computed from its latest published version. */
function demoNotes(investigation: Investigation, version: Publication) {
  const hub = hubOf(version);
  const name = pageNamer(version);
  const count = (via: string) => version.sources.filter((s) => s.id !== hub.id && s.discovery === via).length;
  const [feeds, links, search] = [count("feed"), count("hyperlink"), count("search_index")];
  const routes = [
    feeds ? `${numWord(feeds)} through news feeds` : "",
    search ? `${numWord(search)} from a search index` : "",
    links ? `${numWord(links)} linked from it` : "",
  ].filter(Boolean);
  const stats = caseStats(version);
  const pair = datePair(version);
  const requests = (version.requests?.items ?? []).filter((r) => r.gap === "open");
  return {
    collect: `Starting from ${name(hub)}, Civiscope saved ${numWord(stats.pages)} ${plural(stats.pages, "page")}${routes.length ? `: the submitted page, then ${routes.join(", ")}` : ""}.`,
    connect: `${NumWord(stats.observed)} observed ${plural(stats.observed, "connection")} and ${numWord(stats.suggestions)} model ${plural(stats.suggestions, "suggestion")}${stats.suggestions > 1 ? `, ranked #1 to #${stats.suggestions}` : ""}, kept in separate lists.`,
    read: pair
      ? `The same ${pair.group.length}-character paragraph is highlighted on ${name(pair.a)} and ${name(pair.b)}. The first states ${formatStated(pair.a.declared_at!)}; the second states ${formatStated(pair.b.declared_at!)}.`
      : `Each saved page shows the date it states about itself and the day Civiscope saved it.`,
    contribute: requests.length
      ? `${NumWord(requests.length)} ${plural(requests.length, "request")} ${plural(requests.length, "is", "are")} open: ${requests.map((r) => EVIDENCE_REQUEST_LABELS[r.kind].toLowerCase()).join("; ")}.${stats.rejected ? ` ${NumWord(stats.rejected)} model ${plural(stats.rejected, "suggestion was", "suggestions were")} rejected by a reviewer, with a reason.` : ""}`
      : `No evidence request is open on ${investigation.title}.`,
  };
}

export default async function MethodPage() {
  const citizen = citizenPlatformEnabled();
  const catalog = await getCatalog();
  const demo = catalog?.investigations.find((item) => item.material === "fictional") ?? catalog?.investigations[0];
  const version = demo?.versions[demo.versions.length - 1];
  const notes = demo && version ? demoNotes(demo, version) : null;
  const hub = version ? hubOf(version) : null;
  const name = version ? pageNamer(version) : null;
  const beamPages: BeamPage[] = version && hub && name
    ? version.sources.filter((s) => s.id !== hub.id && s.discovery !== "seed").map((s) => ({
      id: s.id,
      title: name(s),
      sub: s.discovery === "hyperlink" ? "Linked from the submitted page" : s.discovery === "feed" ? "From a news feed" : "From a search index",
      via: s.discovery as BeamPage["via"],
    }))
    : [];

  const steps = [
    {
      id: "collect", title: "Collect", photo: "serverRoom" as const,
      body: ["You send the address of one article. Civiscope first checks it against the sites it is allowed to collect from; anything outside that list is refused before a single page is fetched. It then follows the links on the page and the site's news feeds, up to a set number of links away, and saves a copy of each page it reaches: the text as it was at that moment, the day it was saved, and how it was found."],
      demo: notes?.collect,
      keep: "The scope is set in advance, so a page outside it is not saved even if it matters. The case lists that limit next to its findings.",
    },
    {
      id: "connect", title: "Connect",
      body: [
        "Civiscope records two kinds of connection, and never mixes them.",
        "Observed connections are things you can check on the saved pages yourself: a link from one page to another, or a passage that appears on both pages word for word. They are drawn with solid lines and labelled “Observed”.",
        "Model suggestions are pairs of passages a language model thinks are worth reading together: similar wording, the same claim in another language, or a different account of the same event. They are drawn with dashed lines, ranked (#1 is the pair the model would read first) and kept in their own list. A suggestion is a starting point for reading. It says nothing about agreement or origin.",
      ],
      demo: notes?.connect,
    },
    {
      id: "read", title: "Read",
      body: ["Every connection opens the saved page at the exact passage, highlighted. Each page shows the date it states about itself, the day Civiscope saved it and how it was found. Each finding carries the limit that qualifies it, right next to it."],
      demo: notes?.read,
      keep: "A stated date is the page's own claim. It can be missing, mistyped or changed.",
    },
    {
      id: "contribute", title: citizen ? "Contribute or correct" : "Review and correct",
      body: [citizen
        ? "Each case publishes evidence requests: specific gaps, such as a page that could not be saved or two dates that disagree. Signed-in citizens can answer by sending a page, which is saved and connected like any other and treated as candidate evidence; it does not close a request on its own. A wrong model suggestion can be rejected with a written reason, which stays on the record with its date."
        : "Each case publishes evidence requests: specific gaps, such as a page that could not be saved or two dates that disagree. Reviewers can reject a wrong model suggestion with a written reason. Every change is published as a new version, and what the case said before stays readable."],
      demo: notes?.contribute,
    },
  ];

  const faq = [
    ["Are the demo cases real?", "No. Demo cases run on fictional websites written to show how Civiscope works, and are labelled on every page. Their addresses end in .example, a name reserved for examples, so none of them can exist online. Cases from public sources link to the original pages."],
    ["If one page states an earlier date, did it come first?", "Not necessarily. A date on a page is the page's own claim, and an archive banner is a claim like any other. Settling it needs the earliest copy someone can find, ideally from an independent archive, which is why such cases carry an open request for one."],
    ["What is the difference between “Observed” and “Model suggestion”?", "An observed connection is something you can check on the saved pages: a link, or the same passage on both pages. A model suggestion is a pair of passages a language model thinks you should read together. Suggestions sit in their own list and are never counted as findings."],
    ["Why “#1” and not a percentage?", "The number is an order and nothing more: #1 is the pair the model would read first. A percentage suggests a precision the model does not have, and readers tend to treat “87%” as the chance that something happened. Ranks can also shift as new pages arrive."],
    ...(citizen ? [
      ["What happens to the link I send, and who can see it?", "Civiscope checks that the address is inside the collection scope, saves the pages it can reach and builds or updates a case. You get a private receipt that shows each step. Your link and your account details are not published; the case is, once it is approved."],
      ["Can a correction be undone?", "Yes, through a dispute. Anyone signed in can dispute a correction, and an operator reviews it and records a decision with a reason. Whatever the outcome, the earlier record stays readable."],
    ] : []),
  ];

  return (
    <main id="main" tabIndex={-1}>
      <section className="relative -mt-(--header-h) overflow-hidden bg-black">
        <PhotoLayer name="networkCables" position="object-[50%_40%]" className="opacity-90 grayscale" eager />
        <div aria-hidden className="absolute inset-0 bg-accent opacity-30 mix-blend-color" />
        <div aria-hidden className="absolute inset-0 bg-[linear-gradient(90deg,rgb(8_9_11/0.92)_0%,rgb(8_9_11/0.7)_45%,rgb(8_9_11/0.25)_100%)]" />
        <div className="frame relative pb-20 pt-40 md:pb-28 md:pt-48">
          <p className="rise eyebrow text-white/80">Method</p>
          <h1 className="rise rise-1 mt-4 max-w-[14ch] text-display text-white">How Civiscope builds a case</h1>
          <p className="rise rise-2 mt-8 max-w-[56ch] text-[clamp(1.125rem,1.6vw,1.375rem)] leading-[1.5] text-white/85">
            A case starts from one link. This page walks through each stage{demo ? ` with ${demo.title}` : ""}. At every stage you will see what
            Civiscope records and what it leaves for people to decide.
          </p>
        </div>
      </section>

      <section aria-labelledby="stages-title" className="border-b border-line">
        <div className="frame section-y">
          <div className="grid gap-6 lg:grid-cols-12 lg:items-end lg:gap-8">
            <h2 id="stages-title" className="text-h2 lg:col-span-6">Four stages, from one link to a case</h2>
            <p className="text-lead text-fg-2 lg:col-span-6">Civiscope does the collecting and the comparing. Deciding what the evidence means stays with the people reading it.</p>
          </div>
          <ol className="mt-12 grid gap-4 md:grid-cols-2 lg:grid-cols-4">
            {[
              { id: "collect", Icon: Archive, title: "Collect", body: "Save a dated copy of every page in scope, and note how each one was found." },
              { id: "connect", Icon: GitCompareArrows, title: "Connect", body: "Record links and repeated paragraphs as observed. Keep model suggestions in their own ranked list." },
              { id: "read", Icon: BookOpenText, title: "Read", body: "Open the saved page at the exact passage, highlighted, with the date each page states." },
              { id: "contribute", Icon: Users, title: citizen ? "Contribute" : "Correct", body: citizen ? "Send a missing page, or reject a wrong suggestion with a reason. Nothing is overwritten." : "Reject a wrong suggestion with a reason. Every change becomes a new version." },
            ].map(({ id, Icon, title, body }) => (
              <li key={id} className="flex">
                <Card className="w-full gap-4 px-6 py-6">
                  <span className="inline-flex size-10 items-center justify-center rounded-lg bg-band text-accent-deep"><Icon aria-hidden className="size-5" /></span>
                  <h3 className="text-[18px] font-semibold tracking-[-0.01em]">{title}</h3>
                  <p className="text-[15.5px] leading-relaxed text-fg-2">{body}</p>
                  <a href={`#${id}`} className="link mt-auto w-fit text-[15px] font-medium">Read how it works</a>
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
              <h2 id="collected-title" className="text-h3 lg:col-span-6">One link, and the pages around it</h2>
              <p className="text-[16px] leading-relaxed text-fg-2 lg:col-span-6">{notes?.collect}</p>
            </div>
            <div className="mt-10">
              <CollectBeam hub={{ title: name(hub), sub: "The submitted page" }} pages={beamPages} />
            </div>
          </div>
        </section>
      ) : null}

      <section aria-label="The four stages in detail">
        <div className="frame section-y">
          <div className="grid gap-12 lg:grid-cols-12 lg:gap-8">
            <nav aria-label="Stages" className="hidden lg:col-span-3 lg:block">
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
                      <AlertTitle className="text-accent-deep">In {demo?.title ?? "the demo case"}</AlertTitle>
                      <AlertDescription className="text-[16px] leading-relaxed text-fg">{step.demo}</AlertDescription>
                    </Alert>
                  ) : null}
                  {step.keep ? (
                    <Alert role="note" className="mt-4 border-dashed bg-transparent px-5 py-4">
                      <Info aria-hidden />
                      <AlertTitle>Keep in mind</AlertTitle>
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
          <h2 id="kinds-title" className="text-h2">The three kinds of statement</h2>
          <p className="mt-4 max-w-[60ch] text-lead text-fg-2">Every line on a case is one of three things, and each is drawn its own way.</p>
          <div className="mt-10 overflow-x-auto" role="region" aria-label="The three kinds of statement" tabIndex={0}>
            <table className="data-table min-w-[640px] text-[15px]">
              <thead>
                <tr><th scope="col">Label</th><th scope="col">Line</th><th scope="col">What it means</th><th scope="col">What it does not mean</th></tr>
              </thead>
              <tbody>
                {KINDS.map((kind) => (
                  <tr key={kind.kind}>
                    <td className="font-medium">{kind.label}</td>
                    <td><span className="flex items-center gap-3"><span aria-hidden className={cn("inline-block w-10 shrink-0", `kind-${kind.kind}`)} />{kind.line}</span></td>
                    <td>{kind.means}</td>
                    <td>{kind.not}</td>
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
            <h2 id="limits-title" className="text-h2 lg:col-span-4">What Civiscope will not tell you</h2>
            <dl className="grid gap-x-10 sm:grid-cols-2 lg:col-span-8">
              {WILL_NOT.map(([term, detail]) => (
                <div key={term} className="border-t border-line py-6">
                  <dt className="text-[17px] font-medium tracking-[-0.01em]">{term}</dt>
                  <dd className="mt-2 text-[15.5px] leading-relaxed text-fg-2">{detail}</dd>
                </div>
              ))}
            </dl>
          </div>
        </div>
      </section>

      <section aria-labelledby="faq-title">
        <div className="frame section-y">
          <div className="grid gap-12 lg:grid-cols-12 lg:gap-8">
            <h2 id="faq-title" className="text-h2 lg:col-span-4">Questions people ask first</h2>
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
                {demo ? <Button asChild size="lg"><Link href={caseHref(demo.slug)}>See it on the demo case</Link></Button> : null}
                <Button asChild size="lg" variant="outline"><Link href="/mission">About the team</Link></Button>
              </div>
            </div>
          </div>
        </div>
      </section>
    </main>
  );
}
