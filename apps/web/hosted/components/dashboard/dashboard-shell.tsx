"use client";

/* eslint-disable @next/next/no-img-element -- a 32px mark; next/image would add an inline style the CSP forbids */
import {
  Activity, ArrowLeft, FilePlus2, FileSearch, FolderOpen, Gauge, LayoutDashboard, LayoutList, MessageSquareText,
  ScrollText, ShieldCheck, SlidersHorizontal, UserRound, Users, type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { useEffect } from "react";

import { Separator } from "@/components/primitives/separator";
import {
  Sidebar, SidebarContent, SidebarGroup, SidebarGroupContent, SidebarGroupLabel, SidebarHeader, SidebarInset, SidebarMenu,
  SidebarMenuBadge, SidebarMenuButton, SidebarMenuItem, SidebarProvider, SidebarTrigger,
} from "@/components/primitives/sidebar";
import { cn } from "@/lib/utils";

export type DashSection = { id: string; label: string; count?: number; disabled?: boolean };

const ICONS: Record<string, LucideIcon> = {
  overview: LayoutDashboard, explore: FolderOpen, create: FilePlus2, reviews: MessageSquareText, requests: FileSearch,
  activity: Activity, settings: UserRound, accounts: Users, queue: ShieldCheck, moderation: ShieldCheck,
  investigations: FolderOpen, actions: SlidersHorizontal, controls: Gauge, pauses: Gauge, audit: ScrollText,
};

/**
 * Frame for the citizen dashboard and the administrator console: a shadcn Sidebar (collapsible to icons, a sheet on
 * phones) whose items are the sections, as a tab list, then a slim top bar and the content. While it is mounted the
 * public header and footer step aside.
 */
export function DashboardShell({ eyebrow, tablistLabel, sections, active, onSelect, children }: {
  eyebrow: string;
  tablistLabel: string;
  sections: DashSection[];
  active: string;
  onSelect: (id: string) => void;
  children: React.ReactNode;
}) {
  useEffect(() => {
    document.body.dataset.chrome = "app";
    return () => { delete document.body.dataset.chrome; };
  }, []);
  const current = sections.find((section) => section.id === active);

  return (
    <SidebarProvider>
      <Sidebar collapsible="icon" variant="inset">
        <SidebarHeader>
          <SidebarMenu>
            <SidebarMenuItem>
              <SidebarMenuButton size="lg" asChild>
                <Link href="/">
                  <img src="/civiscope-mark.svg" alt="" width={32} height={32} className="size-8 shrink-0 rounded-lg" />
                  <span className="grid leading-tight">
                    <span className="font-semibold text-sidebar-accent-foreground">Civiscope</span>
                    <span className="text-[13px] text-sidebar-foreground">{eyebrow}</span>
                  </span>
                </Link>
              </SidebarMenuButton>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarHeader>
        <SidebarContent>
          <SidebarGroup>
            <SidebarGroupLabel>{eyebrow}</SidebarGroupLabel>
            <SidebarGroupContent>
              <SidebarMenu role="tablist" aria-label={tablistLabel} aria-orientation="vertical">
                {sections.map((section) => {
                  const Icon = ICONS[section.id] ?? LayoutList;
                  const selected = section.id === active;
                  return (
                    <SidebarMenuItem key={section.id} role="none">
                      <SidebarMenuButton
                        role="tab"
                        aria-selected={selected}
                        isActive={selected}
                        disabled={section.disabled}
                        tooltip={section.label}
                        onClick={() => onSelect(section.id)}
                        className="h-9 text-[15px]"
                      >
                        <Icon aria-hidden />
                        <span>{section.label}</span>
                      </SidebarMenuButton>
                      {section.count !== undefined ? <SidebarMenuBadge className="tabular-nums">{section.count}</SidebarMenuBadge> : null}
                    </SidebarMenuItem>
                  );
                })}
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
          <SidebarGroup className="mt-auto">
            <SidebarGroupContent>
              <SidebarMenu>
                <SidebarMenuItem>
                  <SidebarMenuButton asChild tooltip="Published cases">
                    <Link href="/cases"><ArrowLeft aria-hidden /><span>Published cases</span></Link>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        </SidebarContent>
      </Sidebar>
      <SidebarInset>
        <div className="flex h-14 shrink-0 items-center gap-2 border-b px-4 lg:px-6">
          <SidebarTrigger className="-ml-1" />
          <Separator orientation="vertical" className="mx-2 data-[orientation=vertical]:h-4" />
          <p className="truncate text-[15px] text-muted-foreground">
            {eyebrow}{current ? <span className="text-foreground"> / {current.label}</span> : null}
          </p>
        </div>
        <div className="dash-content flex flex-1 flex-col gap-6 px-4 py-6 lg:px-8 lg:py-8">{children}</div>
      </SidebarInset>
    </SidebarProvider>
  );
}

const METER_FILL = { teal: "fill-teal-600", indigo: "fill-indigo-500", amber: "fill-amber-500", violet: "fill-violet-500", rose: "fill-rose-500" } as const;

/** A usage meter: a thin bar plus the exact numbers. SVG attributes, never an inline style (strict style CSP). */
export function Meter({ label, used, limit, note, tint = "teal" }: {
  label: string; used: number; limit: number; note?: string; tint?: keyof typeof METER_FILL;
}) {
  const pct = limit > 0 ? Math.min(100, Math.round((used / limit) * 100)) : 0;
  const near = pct >= 90;
  return (
    <div>
      <div className="flex items-baseline justify-between gap-3 text-[14px]">
        <span>{label}</span>
        <span className="tabular-nums text-fg-2">{used} <span className="text-fg-3">of {limit} used</span></span>
      </div>
      <svg viewBox="0 0 100 4" preserveAspectRatio="none" className="mt-2 block h-2 w-full overflow-hidden rounded-full" role="meter" aria-valuemin={0} aria-valuemax={limit} aria-valuenow={used} aria-label={`${label}: ${used} of ${limit} used`}>
        <rect width="100" height="4" className="fill-fg/[0.06]" />
        <rect width={pct} height="4" rx="2" className={cn(near ? "fill-warn" : METER_FILL[tint])} />
      </svg>
      {near ? <p className="mt-1.5 text-[13.5px] text-warn">{Math.max(0, limit - used)} left until it resets</p> : note ? <p className="mt-1.5 text-[13px] text-fg-3">{note}</p> : null}
    </div>
  );
}
