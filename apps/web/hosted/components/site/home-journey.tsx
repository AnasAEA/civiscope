import { FilePlus2, Info, Link2, MessagesSquare, ScanSearch, Share2, UserRound, UsersRound } from "lucide-react";
import type { LucideIcon } from "lucide-react";

import { Badge } from "@/components/primitives/badge";
import { Card } from "@/components/primitives/card";
import type { MessageKey } from "@/lib/i18n/en";
import type { Translator } from "@/lib/i18n/translator";

export type HomeStage = "Understand" | "Verify" | "Contribute";

type JourneyStep = {
  Icon: LucideIcon;
  who: "Nadia" | "Tomás" | "The group";
  stage: HomeStage | null;
  title: MessageKey;
  body: MessageKey;
};

// Invented people, group and article. The section says so before the first step, and the steps only
// use what the product does today: one public article URL, saved pages, compared claims, evidence
// requests, contributions against a request and a new version that keeps the earlier ones.
const STEPS: readonly JourneyStep[] = [
  {
    Icon: MessagesSquare,
    who: "Nadia",
    stage: null,
    title: "home.journey.step.link.title",
    body: "home.journey.step.link.body",
  },
  {
    Icon: Link2,
    who: "Nadia",
    stage: "Understand",
    title: "home.journey.step.start.title",
    body: "home.journey.step.start.body",
  },
  {
    Icon: ScanSearch,
    who: "Nadia",
    stage: "Verify",
    title: "home.journey.step.read.title",
    body: "home.journey.step.read.body",
  },
  {
    Icon: Share2,
    who: "Nadia",
    stage: null,
    title: "home.journey.step.share.title",
    body: "home.journey.step.share.body",
  },
  {
    Icon: FilePlus2,
    who: "Tomás",
    stage: "Contribute",
    title: "home.journey.step.contribute.title",
    body: "home.journey.step.contribute.body",
  },
  {
    Icon: UsersRound,
    who: "The group",
    stage: "Verify",
    title: "home.journey.step.review.title",
    body: "home.journey.step.review.body",
  },
];

const GAINS = [
  {
    Icon: UserRound,
    title: "home.journey.gain.nadia.title",
    points: ["home.journey.gain.nadia.source", "home.journey.gain.nadia.record", "home.journey.gain.nadia.help"],
  },
  {
    Icon: UserRound,
    title: "home.journey.gain.tomas.title",
    points: ["home.journey.gain.tomas.source", "home.journey.gain.tomas.record", "home.journey.gain.tomas.help"],
  },
] as const;

export function StageChip({ stage, tr, className = "" }: { stage: HomeStage; tr: Translator; className?: string }) {
  return (
    <Badge className={`border-transparent bg-band text-accent-deep ${className}`} data-stage={stage.toLowerCase()}>
      {tr.t(`home.stageName.${stage}`)}
    </Badge>
  );
}

/**
 * One use case worked through: a community organizer and a contributor. It sits below the general sections, since
 * organizers are a first use case for the product, not the only people the homepage speaks to.
 */
export function HomeJourney({ tr }: { tr: Translator }) {
  const { t } = tr;
  return (
    <section aria-labelledby="journey-title" className="band-paper" data-section="home-journey">
      <div className="frame section-y">
        <div className="grid gap-12 lg:grid-cols-12 lg:gap-8">
          <div className="min-w-0 lg:sticky lg:top-28 lg:col-span-4 lg:self-start">
            <p className="text-[14px] font-medium text-accent-deep" data-section="journey-use-case">{t("home.journey.useCase")}</p>
            <Badge variant="outline" className="mt-3 gap-1.5 bg-card text-[13px]">
              <Info aria-hidden />
              {t("home.journey.example")}
            </Badge>
            <h2 id="journey-title" className="mt-5 text-h2">{t("home.journey.title")}</h2>
            <p className="mt-5 text-lead text-fg-2">
              {t("home.journey.lead")}
            </p>
            <p className="mt-5 rounded-lg border bg-card px-4 py-3 text-[14.5px] leading-relaxed text-fg-2" data-section="journey-disclaimer">
              {t("home.journey.fiction")}
            </p>
          </div>

          <ol className="grid min-w-0 gap-4 lg:col-span-8" aria-label={t("home.journey.steps")}>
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
                    <span>{who === "The group" ? t("home.journey.group") : who}</span>
                    {stage ? <StageChip stage={stage} tr={tr} /> : null}
                  </p>
                  <h3 className="mt-1.5 text-[18px] font-semibold leading-snug tracking-[-0.01em]">{t(title)}</h3>
                  <p className="mt-2 max-w-[62ch] text-[15.5px] leading-relaxed text-fg-2">{t(body)}</p>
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
                {t(title)}
              </h3>
              <ul className="grid gap-2.5">
                {points.map((point) => (
                  <li key={point} className="flex gap-2.5 text-[15.5px] leading-relaxed text-fg-2">
                    <span aria-hidden className="mt-2.5 size-1.5 shrink-0 rounded-full bg-accent-strong" />
                    <span>{t(point)}</span>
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
