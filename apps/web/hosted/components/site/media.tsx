"use client";

/* eslint-disable @next/next/no-img-element -- next/image writes an inline style, which the strict style CSP forbids */
import { useI18n } from "@/lib/i18n/react";
import { cn } from "@/lib/utils";

/**
 * Every photo the site uses, with its credit, so a credit can never be left out. Sizes are the files' own.
 * `author` is the Unsplash photographer; null marks NASA imagery. Alt text lives in the dictionaries (media.alt.*).
 */
export const PHOTOS = {
  printingPress: { src: "/media/photo-printing-press.webp", w: 2400, h: 1602, author: "Bank Phrom" },
  magnifier: { src: "/media/photo-magnifier-print.webp", w: 2400, h: 1600, author: "Spencer Liao" },
  archiveShelves: { src: "/media/photo-archive-shelves.webp", w: 1200, h: 2132, author: "T. Selin Erkan" },
  serverRoom: { src: "/media/photo-server-room.webp", w: 2400, h: 1350, author: "Taylor Vick" },
  networkCables: { src: "/media/photo-network-cables.webp", w: 2400, h: 1600, author: "Scott Rodgerson" },
  laptopDesk: { src: "/media/photo-laptop-desk.webp", w: 1200, h: 1800, author: "Ebru Doğan" },
  grenoble: { src: "/media/photo-grenoble-dusk.webp", w: 2400, h: 1600, author: "Marc Wieland" },
  readingRoom: { src: "/media/photo-library-reading-room.webp", w: 2400, h: 1600, author: "Thomas Bormans" },
  europeNight: { src: "/media/earth-night-europe-16x9.webp", w: 2362, h: 1328, author: null },
} as const;
export type PhotoKey = keyof typeof PHOTOS;

function usePhotoText(name: PhotoKey) {
  const { t } = useI18n();
  const { author } = PHOTOS[name];
  return {
    alt: t(`media.alt.${name}` as const),
    credit: author ? t("media.creditUnsplash", { author }) : t("media.creditNasa"),
  };
}

/** A framed photograph with its credit underneath. `aspect` and `position` are Tailwind classes, never inline styles. */
export function Photo({ name, aspect = "aspect-[3/2]", position = "object-center", caption, decorative = false, className }: {
  name: PhotoKey;
  aspect?: string;
  position?: string;
  caption?: React.ReactNode;
  decorative?: boolean;
  className?: string;
}) {
  const photo = PHOTOS[name];
  const text = usePhotoText(name);
  return (
    <figure className={cn("grid gap-2.5", className)}>
      <div className={cn("relative overflow-hidden rounded-lg bg-bg-2", aspect)}>
        <img src={photo.src} width={photo.w} height={photo.h} alt={decorative ? "" : text.alt} loading="lazy" decoding="async" className={cn("media-cover", position)} />
      </div>
      <figcaption className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        {caption ? <span className="text-[14px] leading-snug text-fg-2">{caption}</span> : <span />}
        <span className="credit text-fg-3">{text.credit}</span>
      </figcaption>
    </figure>
  );
}

/** A full-bleed photo behind a band; its credit sits bottom-right over the image. */
export function PhotoLayer({ name, position = "object-center", className, eager = false }: {
  name: PhotoKey;
  position?: string;
  className?: string;
  eager?: boolean;
}) {
  const photo = PHOTOS[name];
  const text = usePhotoText(name);
  return (
    <>
      <img src={photo.src} width={photo.w} height={photo.h} alt="" loading={eager ? "eager" : "lazy"} decoding="async" className={cn("media-cover", position, className)} />
      <span className="credit absolute bottom-4 right-[max(var(--gutter),calc((100%_-_var(--container))/2))] z-10 rounded-[3px] bg-black/55 px-1.5 py-0.5 text-white/80">
        {text.credit}
      </span>
    </>
  );
}
