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
 * Keep the links inline only at desktop widths, where the longer French labels, account action and
 * language switch fit on one row. The menu closes on navigation, Escape and when focus leaves it.
 */
export function PrimaryNavigation({
  items,
  renderActions,
}: {
  items: readonly NavItem[];
  renderActions?: (closeMenu: () => void) => ReactNode;
}) {
  const hasWorkspace = useContext(WorkspaceNavigationContext);
  const { t } = useI18n();
  const pathname = usePathname() ?? "/";
  const [open, setOpen] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  const links = hasWorkspace ? [...items, { label: t("nav.workspace"), href: "/workspace" }] : items;

  return (
    <div
      className="ml-auto xl:ml-0 xl:min-w-0 xl:flex-1"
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
        className="inline-flex h-11 items-center gap-1.5 whitespace-nowrap rounded-md border border-line-2 px-2.5 text-sm font-medium text-fg transition-colors hover:bg-fg/5 xl:hidden"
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
          "xl:flex xl:items-center xl:gap-7",
          "max-xl:fixed max-xl:inset-x-0 max-xl:top-16 max-xl:z-50 max-xl:hidden max-xl:max-h-[calc(100dvh-var(--header-h))] max-xl:flex-col max-xl:overflow-y-auto max-xl:border-b max-xl:border-line max-xl:bg-bg max-xl:px-4 max-xl:pb-4 max-xl:pt-1 max-xl:shadow-lg",
          "max-xl:data-[open=true]:flex",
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
                "text-[15px] transition-colors hover:text-fg xl:shrink-0 xl:whitespace-nowrap",
                "max-xl:flex max-xl:min-h-12 max-xl:shrink-0 max-xl:items-center max-xl:border-b max-xl:border-line max-xl:text-[17px]",
                active ? "font-medium text-fg" : "text-fg-2",
              )}
            >
              {label}
            </Link>
          );
        })}
        {renderActions ? (
          <div className="flex shrink-0 flex-wrap items-center gap-4 pt-3 xl:ml-auto xl:pt-0">
            {renderActions(() => setOpen(false))}
          </div>
        ) : null}
      </nav>
    </div>
  );
}
