"use client";

import { Link2, Newspaper, Rss, Search, type LucideIcon } from "lucide-react";
import { useRef, type RefObject } from "react";

import { AnimatedBeam } from "@/components/primitives/animated-beam";
import { useHydrated } from "@/hooks/use-hydrated";
import { cn } from "@/lib/utils";

export type BeamPage = { id: string; title: string; sub: string; via: "feed" | "search_index" | "hyperlink" };

const ICONS: Record<BeamPage["via"], LucideIcon> = { feed: Rss, search_index: Search, hyperlink: Newspaper };
const BEAM = { pathColor: "#9aa3ad", pathOpacity: 0.35, pathWidth: 1.5, gradientStartColor: "#45ede0", gradientStopColor: "#067a70", duration: 4 };

function Node({ ref, Icon, title, sub, hub }: { ref?: React.Ref<HTMLDivElement>; Icon: LucideIcon; title: string; sub: string; hub?: boolean }) {
  return (
    <div ref={ref} className={cn("z-10 flex w-[280px] items-center gap-3 rounded-xl border bg-card px-3.5 py-3 shadow-sm", hub && "border-accent-strong/40 bg-band py-4 shadow-md")}>
      <span className={cn("inline-flex size-9 shrink-0 items-center justify-center rounded-lg", hub ? "bg-accent-strong text-white" : "bg-muted text-muted-foreground")}>
        <Icon aria-hidden className="size-4.5" />
      </span>
      <span className="grid min-w-0 leading-tight">
        <span className="truncate text-[15px] font-semibold">{title}</span>
        <span className="truncate text-[13.5px] text-muted-foreground">{sub}</span>
      </span>
    </div>
  );
}

/** One page and the beam that joins it to the submitted link; it owns its ref so the list can be any length. */
function Spoke({ page, side, index, hub, box, animate }: {
  page: BeamPage; side: "left" | "right"; index: number; hub: RefObject<HTMLDivElement | null>; box: RefObject<HTMLDivElement | null>; animate: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const curvature = (index - 1) * 40;
  return (
    <>
      <Node ref={ref} Icon={ICONS[page.via]} title={page.title} sub={page.sub} />
      {animate ? (
        <AnimatedBeam {...BEAM} containerRef={box} fromRef={side === "left" ? ref : hub} toRef={side === "left" ? hub : ref} curvature={curvature} delay={side === "right" ? 0.3 : 0} />
      ) : null}
    </>
  );
}

/**
 * The collection behind a case: the submitted page in the middle, pages that came from feeds or a search index on
 * the left, pages it links to on the right. Decorative: the section text states the same counts.
 */
export function CollectBeam({ hub, pages }: { hub: { title: string; sub: string }; pages: BeamPage[] }) {
  const box = useRef<HTMLDivElement>(null);
  const hubRef = useRef<HTMLDivElement>(null);
  const hydrated = useHydrated();
  const left = pages.filter((page) => page.via !== "hyperlink").slice(0, 4);
  const right = pages.filter((page) => page.via === "hyperlink").slice(0, 4);

  return (
    <div ref={box} aria-hidden className="relative grid grid-cols-[auto_1fr_auto_1fr_auto] items-center overflow-hidden rounded-2xl border bg-card px-8 py-10 shadow-sm">
      <div className="grid gap-5">{left.map((page, i) => <Spoke key={page.id} page={page} side="left" index={i} hub={hubRef} box={box} animate={hydrated} />)}</div>
      <span />
      <Node ref={hubRef} Icon={Link2} title={hub.title} sub={hub.sub} hub />
      <span />
      <div className="grid gap-5">{right.map((page, i) => <Spoke key={page.id} page={page} side="right" index={i} hub={hubRef} box={box} animate={hydrated} />)}</div>
    </div>
  );
}
