"use client";

import { Menu, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";

import { useI18n } from "@/lib/i18n/react";
import { cn } from "@/lib/utils";

export type NavItem = { label: string; href: string };

const WorkspaceNavigationContext = createContext(false);

export function WorkspaceNavigation({
  enabled,
  disabled = false,
  children,
}: {
  enabled: boolean;
  disabled?: boolean;
  children: ReactNode;
}) {
  const [available, setAvailable] = useState(false);

  useEffect(() => {
    if (enabled || disabled) return;
    // Prerendered pages don't have the runtime workspace configuration.
    const controller = new AbortController();
    async function checkAvailability() {
      const response = await fetch("/api/workspace/me", {
        cache: "no-store",
        credentials: "omit",
        redirect: "error",
        signal: controller.signal,
      });
      if (response.status === 401 && (await response.json())?.detail === "Valid sign-in required"
        && !controller.signal.aborted) {
        setAvailable(true);
      }
    }
    void checkAvailability().catch(() => {});
    return () => controller.abort();
  }, [disabled, enabled]);

  return (
    <WorkspaceNavigationContext.Provider value={!disabled && (enabled || available)}>
      {children}
    </WorkspaceNavigationContext.Provider>
  );
}

export function WorkspaceFooterLink({ className }: { className?: string }) {
  const { t } = useI18n();
  return useContext(WorkspaceNavigationContext) ? <Link href="/workspace" className={className}>{t("nav.workspace")}</Link> : null;
}

function isActive(pathname: string, href: string) {
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`);
}

/**
 * Primary navigation: inline links from 768px, a toggled panel below it. The panel closes on navigation,
 * on Escape (focus returns to the toggle) and when focus leaves it.
 */
export function PrimaryNavigation({
  items,
  mobileActions = [],
}: {
  items: readonly NavItem[];
  mobileActions?: readonly NavItem[];
}) {
  const hasWorkspace = useContext(WorkspaceNavigationContext);
  const { t } = useI18n();
  const pathname = usePathname() ?? "/";
  const [open, setOpen] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  const links = hasWorkspace ? [...items, { label: t("nav.workspace"), href: "/workspace" }] : items;

  return (
    <div
      className="ml-auto md:ml-0 md:flex-1"
      onBlur={(event) => {
        if (open && !event.currentTarget.contains(event.relatedTarget)) setOpen(false);
      }}
      onKeyDown={(event) => {
        if (open && event.key === "Escape") {
          event.preventDefault();
          setOpen(false);
          toggle.current?.focus();
        }
      }}
    >
      <button
        type="button"
        ref={toggle}
        className="inline-flex h-11 items-center gap-2 rounded-md border border-line-2 px-3.5 text-sm font-medium text-fg transition-colors hover:bg-fg/5 md:h-9 md:hidden"
        aria-expanded={open}
        aria-controls="hosted-primary-navigation"
        onClick={() => setOpen(!open)}
      >
        {open ? <X aria-hidden className="size-4" /> : <Menu aria-hidden className="size-4" />}
        {t("nav.menu")}
      </button>
      <nav
        id="hosted-primary-navigation"
        aria-label={t("nav.primary")}
        data-open={open}
        className={cn(
          "md:flex md:items-center md:gap-7",
          "max-md:fixed max-md:inset-x-0 max-md:top-16 max-md:z-50 max-md:hidden max-md:flex-col max-md:border-b max-md:border-line max-md:bg-bg max-md:px-4 max-md:pb-4 max-md:pt-1 max-md:shadow-lg",
          "max-md:data-[open=true]:flex",
        )}
      >
        {links.map(({ href, label }) => {
          const active = isActive(pathname, href);
          return (
            <Link
              key={href}
              href={href}
              aria-current={active ? "page" : undefined}
              onClick={() => setOpen(false)}
              className={cn(
                "text-[15px] transition-colors hover:text-fg",
                "max-md:flex max-md:h-12 max-md:items-center max-md:border-b max-md:border-line max-md:text-[17px]",
                active ? "font-medium text-fg" : "text-fg-2",
              )}
            >
              {label}
            </Link>
          );
        })}
        {mobileActions.map(({ href, label }) => {
          const active = isActive(pathname, href);
          return (
            <Link
              key={href}
              href={href}
              aria-current={active ? "page" : undefined}
              onClick={() => setOpen(false)}
              className={cn(
                "md:hidden flex h-12 items-center border-b border-line text-[17px] transition-colors hover:text-fg",
                active ? "font-medium text-fg" : "text-fg-2",
              )}
            >
              {label}
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
