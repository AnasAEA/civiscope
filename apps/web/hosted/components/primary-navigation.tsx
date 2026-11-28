"use client";

import Link from "next/link";
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import type { NavItem } from "@/components/ui/site-header";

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

export function WorkspaceFooterLink() {
  return useContext(WorkspaceNavigationContext) ? <Link href="/workspace">Workspace</Link> : null;
}

export function PrimaryNavigation({ items }: { items: readonly NavItem[] }) {
  const hasWorkspace = useContext(WorkspaceNavigationContext);
  const [open, setOpen] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);

  return (
    <div onBlur={(event) => {
      if (open && !event.currentTarget.contains(event.relatedTarget)) setOpen(false);
    }} onKeyDown={(event) => {
      if (open && event.key === "Escape") {
        event.preventDefault();
        setOpen(false);
        toggle.current?.focus();
      }
    }}>
      <button type="button" ref={toggle} className="button-secondary hosted-menu-toggle"
        aria-expanded={open} aria-controls="hosted-primary-navigation" onClick={() => setOpen(!open)}>
        Menu
      </button>
      <nav id="hosted-primary-navigation" className="cs-nav hosted-primary-navigation" aria-label="Primary"
        data-open={open}>
        {items.map(({ href, label }) => (
          <Link key={href} href={href} className="cs-nav-link" onClick={() => setOpen(false)}>{label}</Link>
        ))}
        {hasWorkspace ? (
          <Link href="/workspace" className="cs-nav-link" onClick={() => setOpen(false)}>Workspace</Link>
        ) : null}
      </nav>
    </div>
  );
}
