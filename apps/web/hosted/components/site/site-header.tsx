"use client";

import type { User } from "firebase/auth";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { buttonVariants } from "@/components/primitives/button";
import { useI18n } from "@/lib/i18n/react";
import { cn } from "@/lib/utils";
import { signOutCitizen, subscribeCitizenSession } from "../../lib/citizen-auth";
import type { CitizenClientConfig } from "../../lib/citizen-config";
import { PrimaryNavigation, type NavItem } from "../primary-navigation";
import { LocaleSwitch } from "./locale-switch";
import { Logo } from "./logo";

/** Pages whose first section is a full-bleed photo or video: the header starts transparent over it. */
const OVERLAY_PATHS = new Set(["/", "/method", "/mission"]);

export type HeaderAction = { label: string; href: string };

/**
 * Sticky site header. Over a dark hero it is transparent with light text, and turns solid white once the
 * page scrolls. `.cs-header` is kept as a stable hook for the browser tests.
 */
export function SiteHeader({
  items,
  secondary,
  cta,
  citizenConfig = null,
}: {
  items: readonly NavItem[];
  secondary?: HeaderAction;
  cta?: HeaderAction;
  citizenConfig?: CitizenClientConfig | null;
}) {
  const { t } = useI18n();
  const pathname = usePathname() ?? "/";
  const overlay = OVERLAY_PATHS.has(pathname);
  const [scrolled, setScrolled] = useState(false);
  const [user, setUser] = useState<User | null>(null);
  const [signingOut, setSigningOut] = useState(false);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 24);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  useEffect(() => {
    if (!citizenConfig) return;
    return subscribeCitizenSession(citizenConfig, setUser, () => {});
  }, [citizenConfig]);

  async function handleSignOut() {
    if (!citizenConfig) return;
    setSigningOut(true);
    try {
      await signOutCitizen(citizenConfig);
    } finally {
      setSigningOut(false);
    }
  }

  const mobileActions = [
    ...(secondary ? [secondary] : []),
    ...(!user && cta ? [cta] : []),
  ];

  return (
    <header className={cn("cs-header site-header sticky top-0 z-40 text-fg", overlay && !scrolled && "on-dark is-top")}>
      <div className="frame flex h-16 items-center gap-6 md:gap-10">
        <Logo />
        <PrimaryNavigation items={items} mobileActions={mobileActions} />
        <div className="hidden items-center gap-4 sm:flex md:ml-auto">
          {secondary ? (
            <Link href={secondary.href} className="hidden text-[15px] text-fg-2 transition-colors hover:text-fg md:inline">
              {secondary.label}
            </Link>
          ) : null}
          {user && citizenConfig && pathname !== "/dashboard" ? (
            <button
              type="button"
              disabled={signingOut}
              onClick={() => void handleSignOut()}
              className={cn(buttonVariants({ size: "sm", variant: "outline" }), "hidden h-9 px-4 sm:inline-flex")}
            >
              {signingOut ? t("nav.signingOut") : t("nav.signOut")}
            </button>
          ) : !user && cta ? (
            <Link href={cta.href} className={cn(buttonVariants({ size: "sm" }), "hidden h-9 px-4 sm:inline-flex")}>
              {cta.label}
            </Link>
          ) : null}
        </div>
        <LocaleSwitch className="max-sm:ml-0" />
      </div>
    </header>
  );
}
