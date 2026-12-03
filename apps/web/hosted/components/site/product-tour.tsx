"use client";

/* eslint-disable @next/next/no-img-element -- next/image writes an inline style, which the strict style CSP forbids */
import { HeroVideoDialog } from "@/components/primitives/hero-video-dialog";
import { useHydrated } from "@/hooks/use-hydrated";
import { useI18n } from "@/lib/i18n/react";

const VIDEO = "/media/product-tour.webm";
const STILL = "/media/product-case.png";

/**
 * A screen recording of the demo case behind a play button. The animated dialog mounts after hydration, so the
 * server HTML is a plain image with no inline style.
 */
export function ProductTour() {
  const hydrated = useHydrated();
  const alt = useI18n().t("tour.alt");
  if (!hydrated) {
    return <img src={STILL} alt={alt} width={1280} height={720} className="w-full rounded-xl border shadow-lg" />;
  }
  return <HeroVideoDialog animationStyle="from-center" videoSrc={VIDEO} thumbnailSrc={STILL} thumbnailAlt={alt} />;
}
