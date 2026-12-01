/* eslint-disable @next/next/no-img-element -- next/image writes an inline style, which the strict style CSP forbids */
import { cn } from "@/lib/utils";

/** Every photo the site uses, with its credit, so a credit can never be left out. Sizes are the files' own. */
export const PHOTOS = {
  printingPress: { src: "/media/photo-printing-press.webp", w: 2400, h: 1602, credit: "Photo: Bank Phrom / Unsplash", alt: "Newspaper pages running at speed through the rollers of a printing press." },
  magnifier: { src: "/media/photo-magnifier-print.webp", w: 2400, h: 1600, credit: "Photo: Spencer Liao / Unsplash", alt: "A magnifying glass resting on a page of printed text." },
  archiveShelves: { src: "/media/photo-archive-shelves.webp", w: 1200, h: 2132, credit: "Photo: T. Selin Erkan / Unsplash", alt: "Rows of labelled archive boxes on deep shelves." },
  serverRoom: { src: "/media/photo-server-room.webp", w: 2400, h: 1350, credit: "Photo: Taylor Vick / Unsplash", alt: "A bright server room with rows of cabinets under blue cable trays." },
  networkCables: { src: "/media/photo-network-cables.webp", w: 2400, h: 1600, credit: "Photo: Scott Rodgerson / Unsplash", alt: "Blue network cables fanning out from a switch." },
  laptopDesk: { src: "/media/photo-laptop-desk.webp", w: 1200, h: 1800, credit: "Photo: Ebru Doğan / Unsplash", alt: "A person typing on a laptop next to a notebook of handwritten notes." },
  grenoble: { src: "/media/photo-grenoble-dusk.webp", w: 2400, h: 1600, credit: "Photo: Marc Wieland / Unsplash", alt: "Grenoble at dusk, with the Isère river, lit streets and the Alps behind." },
  readingRoom: { src: "/media/photo-library-reading-room.webp", w: 2400, h: 1600, credit: "Photo: Thomas Bormans / Unsplash", alt: "A round library reading room lined with curved bookshelves." },
  europeNight: { src: "/media/earth-night-europe-16x9.webp", w: 2362, h: 1328, credit: "Earth imagery: NASA Earth Observatory", alt: "Europe at night seen from orbit, with city lights tracing the coasts and the major cities." },
} as const;
export type PhotoKey = keyof typeof PHOTOS;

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
  return (
    <figure className={cn("grid gap-2.5", className)}>
      <div className={cn("relative overflow-hidden rounded-lg bg-bg-2", aspect)}>
        <img src={photo.src} width={photo.w} height={photo.h} alt={decorative ? "" : photo.alt} loading="lazy" decoding="async" className={cn("media-cover", position)} />
      </div>
      <figcaption className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        {caption ? <span className="text-[14px] leading-snug text-fg-2">{caption}</span> : <span />}
        <span className="credit text-fg-3">{photo.credit}</span>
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
  return (
    <>
      <img src={photo.src} width={photo.w} height={photo.h} alt="" loading={eager ? "eager" : "lazy"} decoding="async" className={cn("media-cover", position, className)} />
      <span className="credit absolute bottom-4 right-[max(var(--gutter),calc((100%_-_var(--container))/2))] z-10 rounded-[3px] bg-black/55 px-1.5 py-0.5 text-white/80">
        {photo.credit}
      </span>
    </>
  );
}
