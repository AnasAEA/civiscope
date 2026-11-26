import Link from "next/link";
import type { ReactNode } from "react";

import { BrandLogo } from "@/app/brand-logo";
import { StatusBadge, type BadgeTone } from "./status-badge";

export type NavItem = {
  label: string;
  href: string;
};

export type SiteHeaderProps = {
  linkedLogo?: boolean;
  navItems?: readonly NavItem[];
  navigation?: ReactNode;
  contextLabel?: string;
  contextTone?: BadgeTone;
};

/**
 * Shared top navigation bar with the official Civiscope logo mark,
 * optional section links, and a restrained context pill.
 */
export function SiteHeader({
  linkedLogo = false,
  navItems = [],
  navigation,
  contextLabel,
  contextTone = "info",
}: SiteHeaderProps) {
  return (
    <header className="cs-header">
      <div className="cs-header-inner">
        <BrandLogo linked={linkedLogo} />

        {navigation ?? (navItems.length > 0 ? (
          <nav className="cs-nav" aria-label="Primary">
            {navItems.map((item) =>
              item.href.startsWith("#") ? (
                <a key={item.href} href={item.href} className="cs-nav-link">
                  {item.label}
                </a>
              ) : (
                <Link key={item.href} href={item.href} className="cs-nav-link">
                  {item.label}
                </Link>
              )
            )}
          </nav>
        ) : null)}

        {contextLabel ? (
          <div className="cs-header-meta">
            <StatusBadge label={contextLabel} tone={contextTone} />
          </div>
        ) : null}
      </div>
    </header>
  );
}
