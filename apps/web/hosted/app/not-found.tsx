"use client";

/* eslint-disable @next/next/no-img-element -- next/image adds an inline style, which the strict style CSP forbids */
import Link from "next/link";
import { usePathname } from "next/navigation";

import { Button } from "@/components/primitives/button";
import { useI18n } from "@/lib/i18n/react";

const EVIDENCE = /^\/cases\/([a-z0-9][a-z0-9-]{0,63})\/versions\/([0-9]+)\/evidence\/.+/;

export default function NotFound() {
  const { t } = useI18n();
  const match = (usePathname() ?? "").match(EVIDENCE);
  const [title, body, back] = match
    ? [t("notFound.evidenceTitle"), t("notFound.evidenceBody", { version: match[2] }), { href: `/cases/${match[1]}/versions/${match[2]}`, label: t("notFound.backToVersion", { version: match[2] }) }]
    : [t("notFound.title"), t("notFound.body"), { href: "/", label: t("notFound.home") }];

  return (
    <main id="main" tabIndex={-1} className="relative flex min-h-[72svh] items-center overflow-hidden bg-black">
      <div className="absolute inset-0 overflow-hidden bg-black">
        <img
          src="/media/loop-earth-aurora-dawn-poster.webp"
          alt=""
          className="media-cover object-[50%_60%]"
        />
        <div aria-hidden className="absolute inset-0 bg-[linear-gradient(90deg,rgb(8_9_11/0.92)_0%,rgb(8_9_11/0.75)_45%,rgb(8_9_11/0.35)_100%)]" />
      </div>
      <div className="frame relative z-10 py-24">
        <p className="text-[15px] font-medium text-white/70">{t("notFound.eyebrow")}</p>
        <h1 className="mt-4 max-w-[18ch] text-h1 text-white">{title}</h1>
        <p className="mt-5 max-w-[48ch] text-lead text-white/85">{body}</p>
        <div className="mt-9 flex flex-wrap gap-3">
          <Button asChild size="lg" className="bg-accent text-accent-ink hover:bg-mark"><Link href="/cases">{t("common.browseInvestigations")}</Link></Button>
          <Button asChild size="lg" variant="outline" className="border-white/40 bg-white/5 text-white hover:bg-white/15 hover:text-white"><Link href={back.href}>{back.label}</Link></Button>
        </div>
      </div>
    </main>
  );
}
