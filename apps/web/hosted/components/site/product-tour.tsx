"use client";

/* eslint-disable @next/next/no-img-element -- next/image writes an inline style, which the strict style CSP forbids */
import { HeroVideoDialog } from "@/components/primitives/hero-video-dialog";
import { useHydrated } from "@/hooks/use-hydrated";
import { useI18n } from "@/lib/i18n/react";

const VIDEO = "/media/product-tour.webm";
const STILL = "/media/product-case.png";

// What the recording shows, in order. It was recorded on the demo case and stops before contributing,
// so it only lists the first two stages.
const CHAPTERS = [
  { stage: "Understand", text: "tour.chapter.question" },
  { stage: "Verify", text: "tour.chapter.dates" },
  { stage: "Verify", text: "tour.chapter.connections" },
  { stage: "Verify", text: "tour.chapter.passages" },
] as const;

function Chapters() {
  const { t } = useI18n();
  return (
    <ol aria-label={t("tour.chapters")} className="mt-6 grid gap-3 text-left sm:grid-cols-2 lg:grid-cols-4" data-section="tour-chapters">
      {CHAPTERS.map(({ stage, text }, index) => (
        <li key={text} className="flex min-w-0 gap-3 rounded-lg border bg-card px-4 py-3">
          <span aria-hidden className="text-[14px] font-semibold tabular-nums text-fg-3">{index + 1}</span>
          <span className="min-w-0">
            <span className="block text-[12.5px] font-semibold tracking-[0.04em] text-accent-deep uppercase">{t(`home.stageName.${stage}`)}</span>
            <span className="mt-0.5 block text-[14.5px] leading-snug text-fg-2">{t(text)}</span>
          </span>
        </li>
      ))}
    </ol>
  );
}

/**
 * A screen recording of the demo case behind a play button. The animated dialog mounts after hydration, so the
 * server HTML is a plain image with no inline style.
 */
export function ProductTour() {
  const hydrated = useHydrated();
  const alt = useI18n().t("tour.alt");
  return (
    <>
      {hydrated ? (
        <HeroVideoDialog animationStyle="from-center" videoSrc={VIDEO} thumbnailSrc={STILL} thumbnailAlt={alt} />
      ) : (
        <img src={STILL} alt={alt} width={1280} height={720} className="w-full rounded-xl border shadow-lg" />
      )}
      <Chapters />
    </>
  );
}
