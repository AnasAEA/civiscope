import { FilePlus2, Info, Link2, MessagesSquare, ScanSearch, Share2, UserRound, UsersRound } from "lucide-react";
import type { LucideIcon } from "lucide-react";

import { Badge } from "@/components/primitives/badge";
import { Card } from "@/components/primitives/card";

export type HomeStage = "Understand" | "Verify" | "Contribute";

type JourneyStep = {
  Icon: LucideIcon;
  who: "Nadia" | "Tomás" | "The group";
  stage: HomeStage | null;
  title: string;
  body: string;
};

// Invented people, group and article. The section says so before the first step, and the steps only
// use what the product does today: one public article URL, saved pages, compared claims, evidence
// requests, contributions against a request and a new version that keeps the earlier ones.
const STEPS: readonly JourneyStep[] = [
  {
    Icon: MessagesSquare,
    who: "Nadia",
    stage: null,
    title: "A link lands in the group",
    body: "A local news article says the council will close the neighbourhood library to pay for a car park. Members are reposting it and asking Nadia, who runs the residents' group, whether it is true. She doesn't want to delete it or repeat it before she knows what it rests on.",
  },
  {
    Icon: Link2,
    who: "Nadia",
    stage: "Understand",
    title: "She starts an investigation from the article",
    body: "She pastes the article's public link and writes the group's focus: “Has the council actually voted to close the library?” Civiscope saves a dated copy of the article and of the pages it links to.",
  },
  {
    Icon: ScanSearch,
    who: "Nadia",
    stage: "Verify",
    title: "She reads what the claim rests on",
    body: "The closure claim links to a council agenda. Reading the saved copy, she finds the library listed for discussion, not for a vote. No saved page backs the claim, so the investigation opens an evidence request for a primary source.",
  },
  {
    Icon: Share2,
    who: "Nadia",
    stage: null,
    title: "She shares the investigation, not a verdict",
    body: "She makes it public and open to contributions, then posts the link in the group: here is what the article cites, and here is what is still missing. Members can read every saved page without an account.",
  },
  {
    Icon: FilePlus2,
    who: "Tomás",
    stage: "Contribute",
    title: "A neighbour adds the missing document",
    body: "Tomás goes to council meetings and knows where the minutes are published. He signs in and sends their public link against the open request. His page is saved and compared like any other; sending it does not settle anything by itself.",
  },
  {
    Icon: UsersRound,
    who: "The group",
    stage: "Verify",
    title: "Everyone reads the new version",
    body: "Civiscope publishes a new version that includes the minutes. The group can read what they say about the library, and the first version stays readable for anyone who wants to compare.",
  },
];

const GAINS = [
  {
    Icon: UserRound,
    title: "What Nadia gets",
    points: [
      "An answer to the thread that points to sources instead of her opinion.",
      "A dated record of what the article said, even if it is edited later.",
      "Help from members who know where the documents are.",
    ],
  },
  {
    Icon: UserRound,
    title: "Why Tomás contributes",
    points: [
      "The request names exactly what is missing, so he knows his link is useful.",
      "One public document saves everyone else the search.",
      "His source sits in a record the whole group can check, instead of in a reply that scrolls away.",
    ],
  },
] as const;

export function StageChip({ stage, className = "" }: { stage: HomeStage; className?: string }) {
  return (
    <Badge className={`border-transparent bg-band text-accent-deep ${className}`} data-stage={stage.toLowerCase()}>
      {stage}
    </Badge>
  );
}

/**
 * One use case worked through: a community organizer and a contributor. It sits below the general sections, since
 * organizers are a first use case for the product, not the only people the homepage speaks to.
 */
export function HomeJourney() {
  return (
    <section aria-labelledby="journey-title" className="band-paper" data-section="home-journey">
      <div className="frame section-y">
        <div className="grid gap-12 lg:grid-cols-12 lg:gap-8">
          <div className="min-w-0 lg:sticky lg:top-28 lg:col-span-4 lg:self-start">
            <p className="text-[14px] font-medium text-accent-deep" data-section="journey-use-case">Use case: keeping a community informed</p>
            <Badge variant="outline" className="mt-3 gap-1.5 bg-card text-[13px]">
              <Info aria-hidden />
              Illustrative example
            </Badge>
            <h2 id="journey-title" className="mt-5 text-h2">One story, one neighbourhood group</h2>
            <p className="mt-5 text-lead text-fg-2">
              How an investigation helps someone who keeps a group informed, and why a neighbour would add to it.
            </p>
            <p className="mt-5 rounded-lg border bg-card px-4 py-3 text-[14.5px] leading-relaxed text-fg-2" data-section="journey-disclaimer">
              Nadia, Tomás, their group and the article are invented to show the steps. This is not a real investigation,
              and the outcome is not a result Civiscope produced.
            </p>
          </div>

          <ol className="grid min-w-0 gap-4 lg:col-span-8" aria-label="Steps in the example">
            {STEPS.map(({ Icon, who, stage, title, body }, index) => (
              <li key={title} className="flex min-w-0 gap-4">
                <span className="flex flex-col items-center">
                  <span className="inline-flex size-10 shrink-0 items-center justify-center rounded-full border bg-card text-accent-deep">
                    <Icon aria-hidden className="size-5" />
                  </span>
                  {index < STEPS.length - 1 ? <span aria-hidden className="mt-2 w-px flex-1 bg-line" /> : null}
                </span>
                <div className="min-w-0 pb-4">
                  <p className="flex flex-wrap items-center gap-2 text-[13.5px] font-medium text-fg-2">
                    <span>{who}</span>
                    {stage ? <StageChip stage={stage} /> : null}
                  </p>
                  <h3 className="mt-1.5 text-[18px] font-semibold leading-snug tracking-[-0.01em]">{title}</h3>
                  <p className="mt-2 max-w-[62ch] text-[15.5px] leading-relaxed text-fg-2">{body}</p>
                </div>
              </li>
            ))}
          </ol>
        </div>

        <div className="mt-10 grid gap-4 md:grid-cols-2">
          {GAINS.map(({ Icon, title, points }) => (
            <Card key={title} className="gap-4 px-6 py-6">
              <h3 className="flex items-center gap-2 text-[18px] font-semibold tracking-[-0.01em]">
                <Icon aria-hidden className="size-5 text-accent-deep" />
                {title}
              </h3>
              <ul className="grid gap-2.5">
                {points.map((point) => (
                  <li key={point} className="flex gap-2.5 text-[15.5px] leading-relaxed text-fg-2">
                    <span aria-hidden className="mt-2.5 size-1.5 shrink-0 rounded-full bg-accent-strong" />
                    <span>{point}</span>
                  </li>
                ))}
              </ul>
            </Card>
          ))}
        </div>
      </div>
    </section>
  );
}
