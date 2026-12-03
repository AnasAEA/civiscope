"use client";

/* eslint-disable @next/next/no-img-element -- next/image writes an inline style, which the strict style CSP forbids */
import { HeroVideoDialog } from "@/components/primitives/hero-video-dialog";
import { useHydrated } from "@/hooks/use-hydrated";

const VIDEO = "/media/product-tour.webm";
const STILL = "/media/product-case.png";
const ALT = "The demo case in Civiscope: its title, the question it follows, the four headline numbers and the start of the findings.";

// What the recording shows, in order. It was recorded on the demo case and stops before contributing,
// so it only lists the first two stages.
const CHAPTERS = [
  { stage: "Understand", text: "The question the case follows and what was saved" },
  { stage: "Verify", text: "The date each page states about itself" },
  { stage: "Verify", text: "How the pages connect, observed or suggested" },
  { stage: "Verify", text: "The exact passages, quoted from the saved copies" },
] as const;

function Chapters() {
  return (
    <ol aria-label="In this recording" className="mt-6 grid gap-3 text-left sm:grid-cols-2 lg:grid-cols-4" data-section="tour-chapters">
      {CHAPTERS.map(({ stage, text }, index) => (
        <li key={text} className="flex min-w-0 gap-3 rounded-lg border bg-card px-4 py-3">
          <span aria-hidden className="text-[14px] font-semibold tabular-nums text-fg-3">{index + 1}</span>
          <span className="min-w-0">
            <span className="block text-[12.5px] font-semibold tracking-[0.04em] text-accent-deep uppercase">{stage}</span>
            <span className="mt-0.5 block text-[14.5px] leading-snug text-fg-2">{text}</span>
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
  return (
    <>
      {hydrated ? (
        <HeroVideoDialog animationStyle="from-center" videoSrc={VIDEO} thumbnailSrc={STILL} thumbnailAlt={ALT} />
      ) : (
        <img src={STILL} alt={ALT} width={1280} height={720} className="w-full rounded-xl border shadow-lg" />
      )}
      <Chapters />
    </>
  );
}
