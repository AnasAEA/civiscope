"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import type { NavItem } from "@/components/ui/site-header";

export function PrimaryNavigation({ items }: { items: readonly NavItem[] }) {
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
      </nav>
    </div>
  );
}
