"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { Button } from "@/components/primitives/button";
import { VideoBackdrop } from "../components/site/video-backdrop";

const EVIDENCE = /^\/cases\/([a-z0-9][a-z0-9-]{0,63})\/versions\/([0-9]+)\/evidence\/.+/;

export default function NotFound() {
  const match = (usePathname() ?? "").match(EVIDENCE);
  const [title, body, back] = match
    ? ["This saved page is not part of the case", `Version ${match[2]} of this case holds no page at this address.`, { href: `/cases/${match[1]}/versions/${match[2]}`, label: `Back to version ${match[2]}` }]
    : ["This page is not part of Civiscope", "The address may be mistyped, or the case may not be published yet.", { href: "/", label: "Home" }];

  return (
    <main id="main" tabIndex={-1} className="relative flex min-h-[72svh] items-center overflow-hidden bg-black">
      <VideoBackdrop
        video="/media/loop-earth-aurora-dawn.mp4"
        poster={{ webp: "/media/loop-earth-aurora-dawn-poster.webp", jpg: "/media/loop-earth-aurora-dawn-poster.webp" }}
        position="object-[50%_60%]"
        controlsClassName="bottom-5 right-[max(var(--gutter),calc((100%_-_var(--container))/2))]"
      >
        <div aria-hidden className="absolute inset-0 bg-[linear-gradient(90deg,rgb(8_9_11/0.92)_0%,rgb(8_9_11/0.75)_45%,rgb(8_9_11/0.35)_100%)]" />
      </VideoBackdrop>
      <div className="frame relative z-10 py-24">
        <p className="text-[15px] font-medium text-white/70">Page not found</p>
        <h1 className="mt-4 max-w-[18ch] text-h1 text-white">{title}</h1>
        <p className="mt-5 max-w-[48ch] text-lead text-white/85">{body}</p>
        <div className="mt-9 flex flex-wrap gap-3">
          <Button asChild size="lg" className="bg-accent text-accent-ink hover:bg-mark"><Link href="/cases">Browse investigations</Link></Button>
          <Button asChild size="lg" variant="outline" className="border-white/40 bg-white/5 text-white hover:bg-white/15 hover:text-white"><Link href={back.href}>{back.label}</Link></Button>
        </div>
      </div>
    </main>
  );
}
