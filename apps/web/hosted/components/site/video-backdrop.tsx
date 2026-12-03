"use client";

import { Pause, Play } from "lucide-react";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";

import { useI18n } from "@/lib/i18n/react";
import { cn } from "@/lib/utils";

type Sources = { webp?: string; jpg: string };

const REDUCE = "(prefers-reduced-motion: reduce)";

type NetworkInfo = EventTarget & { saveData?: boolean };

function networkConnection(): NetworkInfo | null {
  if (typeof navigator === "undefined") return null;
  return (navigator as Navigator & { connection?: NetworkInfo }).connection ?? null;
}

function preferStill(): boolean {
  if (typeof window === "undefined") return true;
  return window.matchMedia(REDUCE).matches || Boolean(networkConnection()?.saveData);
}

function subscribeMotionOrSaveData(onChange: () => void) {
  const query = window.matchMedia(REDUCE);
  const conn = networkConnection();
  query.addEventListener("change", onChange);
  conn?.addEventListener("change", onChange);
  return () => {
    query.removeEventListener("change", onChange);
    conn?.removeEventListener("change", onChange);
  };
}

/**
 * Full-bleed media behind text. Without JavaScript, with reduced motion, or under Data Saver, a still image shows.
 * Otherwise a muted, looping, inline video plays over the poster with responsive mobile/desktop variants and a
 * visible 44x44px pause button (WCAG 2.2.2). Classes only, no inline style, so the strict style CSP holds.
 */
export function VideoBackdrop({ video, webm, mobileVideo, poster, still, position = "object-[50%_35%]", label, controlsClassName, children }: {
  video: string;
  webm?: string;
  mobileVideo?: string;
  poster: Sources;
  still?: Sources;
  position?: string;
  label?: string;
  controlsClassName?: string;
  children?: React.ReactNode;
}) {
  const { t } = useI18n();
  const name = label ?? t("video.background");
  const ref = useRef<HTMLVideoElement>(null);
  const suppressVideo = useSyncExternalStore(subscribeMotionOrSaveData, preferStill, () => true);
  const [playing, setPlaying] = useState<boolean | null>(null);

  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    if (suppressVideo) {
      element.pause();
      return;
    }
    element.muted = true;
    element.play().then(() => setPlaying(true), () => setPlaying(null));
  }, [suppressVideo]);

  const toggle = () => {
    const element = ref.current;
    if (!element) return;
    if (element.paused) element.play().then(() => setPlaying(true), () => {});
    else {
      element.pause();
      setPlaying(false);
    }
  };
  const frame = still ?? poster;

  return (
    <div className="absolute inset-0 overflow-hidden bg-black">
      <picture>
        {frame.webp ? <source media={REDUCE} srcSet={frame.webp} type="image/webp" /> : null}
        <source media={REDUCE} srcSet={frame.jpg} type="image/jpeg" />
        {poster.webp ? <source srcSet={poster.webp} type="image/webp" /> : null}
        <img src={poster.jpg} alt="" fetchPriority="high" className={cn("media-cover", position)} />
      </picture>
      {!suppressVideo ? (
        <video ref={ref} aria-hidden="true" tabIndex={-1} muted loop playsInline preload="metadata" poster={poster.jpg} className={cn("motion-video media-cover", position)}>
          {mobileVideo ? <source src={mobileVideo} type="video/mp4" media="(max-width: 767px)" /> : null}
          {webm ? <source src={webm} type="video/webm" /> : null}
          <source src={video} type="video/mp4" />
        </video>
      ) : null}
      {children}
      {!suppressVideo && playing !== null ? (
        <button
          type="button"
          onClick={toggle}
          aria-label={t(playing ? "video.pause" : "video.play", { name })}
          className={cn(
            "absolute z-20 inline-flex size-11 items-center justify-center rounded-md border border-white/35 bg-black/55 text-white backdrop-blur-md transition-colors hover:border-white/70",
            controlsClassName ?? "bottom-5 left-[var(--gutter)]",
          )}
        >
          {playing ? <Pause aria-hidden className="size-4" /> : <Play aria-hidden className="size-4" />}
        </button>
      ) : null}
    </div>
  );
}
