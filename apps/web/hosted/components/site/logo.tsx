import Link from "next/link";

import { cn } from "@/lib/utils";

/** The Civiscope mark and wordmark, linked to the home page. */
export function Logo({ className }: { className?: string }) {
  return (
    <Link href="/" aria-label="Civiscope" className={cn("inline-flex min-h-11 shrink-0 items-center gap-2.5 text-foreground", className)}>
      {/* eslint-disable-next-line @next/next/no-img-element -- a 24px SVG mark, no optimisation needed */}
      <img src="/civiscope-mark.svg" alt="" width={24} height={24} className="size-6 rounded-[5px]" />
      <span aria-hidden className="font-display text-[17px] font-semibold tracking-[-0.02em]">Civiscope</span>
    </Link>
  );
}
