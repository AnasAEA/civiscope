"use client";

import { Pause, Play } from "lucide-react";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";

import { cn } from "@/lib/utils";

type Sources = { webp?: string; jpg: string };

const REDUCE = "(prefers-reduced-motion: reduce)";
function subscribeMotion(onChange: () => void) {
  const query = window.matchMedia(REDUCE);
  query.addEventListener("change", onChange);
  return () => query.removeEventListener("change", onChange);
}

/**
 * Full-bleed media behind text. Without JavaScript, or with reduced motion, a still image shows. Otherwise a
 * muted, looping, inline video plays over the poster, with a visible pause button (WCAG 2.2.2). Classes only,
 * no inline style, so the strict style CSP holds.
 */
export function VideoBackdrop({ video, poster, still, position = "object-[50%_35%]", label = "background video", controlsClassName, children }: {
  video: string;
  poster: Sources;
  still?: Sources;
  position?: string;
  label?: string;
  controlsClassName?: string;
  children?: React.ReactNode;
}) {
  const ref = useRef<HTMLVideoElement>(null);
  const reduce = useSyncExternalStore(subscribeMotion, () => window.matchMedia(REDUCE).matches, () => true);
  const [playing, setPlaying] = useState<boolean | null>(null);

  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    if (reduce) {
      element.pause();
      return;
    }
    element.muted = true;
    element.play().then(() => setPlaying(true), () => setPlaying(null));
  }, [reduce]);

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
      {!reduce ? (
        <video ref={ref} aria-hidden="true" tabIndex={-1} muted loop playsInline preload="metadata" poster={poster.jpg} className={cn("motion-video media-cover", position)}>
          <source src={video} type="video/mp4" />
        </video>
      ) : null}
      {children}
      {!reduce && playing !== null ? (
        <button
          type="button"
          onClick={toggle}
          aria-label={playing ? `Pause ${label}` : `Play ${label}`}
          className={cn(
            "absolute z-20 inline-flex size-10 items-center justify-center rounded-md border border-white/30 bg-black/45 text-white backdrop-blur-sm transition-colors hover:border-white/60",
            controlsClassName ?? "bottom-5 left-[var(--gutter)]",
          )}
        >
          {playing ? <Pause aria-hidden className="size-4" /> : <Play aria-hidden className="size-4" />}
        </button>
      ) : null}
    </div>
  );
}
