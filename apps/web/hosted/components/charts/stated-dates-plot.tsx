"use client";

import { useMemo } from "react";
import { Bar, BarChart, CartesianGrid, Cell, LabelList, XAxis } from "recharts";

import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/primitives/chart";
import { useHydrated } from "@/hooks/use-hydrated";
import { useI18n } from "@/lib/i18n/react";
import type { Translator } from "@/lib/i18n/translator";

/**
 * One page in the case: the date it states about itself and whether it carries the shared paragraph. `name`
 * goes in the tooltip; `tag` labels a single-page bar and is empty when pages share a publisher.
 */
export type PlotRow = { name: string; tag: string; t: number; same: boolean };

type Bucket = { t: number; when: string; pages: number; names: string[]; tags: string[]; same: boolean; top: string };

const DAY = 86_400_000;
/** Pages grouped by the month they state, or by day when every date falls within four months. */
function group(rows: PlotRow[], tr: Translator) {
  const ts = rows.map((r) => r.t);
  const min = Math.min(...ts);
  const max = Math.max(...ts);
  const monthly = max - min > 120 * DAY;
  const key = (t: number) => {
    const d = new Date(t);
    return monthly ? Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1) : Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate());
  };
  const shift = (t: number, n: number) => {
    const d = new Date(t);
    return monthly ? Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + n, 1) : t + n * DAY;
  };
  const format = (t: number) =>
    new Date(t).toLocaleDateString(tr.locale === "fr" ? "fr-FR" : "en-GB", monthly ? { month: "short", year: "numeric", timeZone: "UTC" } : { day: "numeric", month: "short", timeZone: "UTC" });

  const out: Bucket[] = [];
  for (let t = shift(key(min), -1); t <= shift(key(max), 1); t = shift(t, 1)) out.push({ t, when: format(t), pages: 0, names: [], tags: [], same: false, top: "" });
  for (const row of rows) {
    const bucket = out.find((b) => b.t === key(row.t));
    if (!bucket) continue;
    bucket.pages += 1;
    bucket.names.push(row.name);
    bucket.tags.push(row.tag);
    bucket.same ||= row.same;
  }
  // Labels at the edges anchor inwards so they never run off the plot.
  const used = out.map((b, i) => (b.pages ? i : -1)).filter((i) => i >= 0);
  out.forEach((bucket, i) => {
    const text = bucket.pages === 0 ? "" : bucket.pages === 1 && bucket.tags[0] ? bucket.tags[0] : tr.plural("cases.pages", bucket.pages);
    const anchor = i === used[0] && i < out.length / 2 ? "start" : i === used[used.length - 1] && i > out.length / 2 ? "end" : "middle";
    bucket.top = text ? `${anchor}|${text}` : "";
  });
  return out;
}

/** Stated publication dates as a bar chart: teal where a bar holds a page carrying the shared paragraph. */
export function StatedDatesPlot({ rows }: { rows: PlotRow[] }) {
  const hydrated = useHydrated();
  const tr = useI18n();
  const data = useMemo(() => group(rows, tr), [rows, tr]);
  // No colour in the config: shadcn would emit an unnonced <style>, which the strict style CSP blocks.
  const config = { pages: { label: tr.t("overview.stated.page") } } satisfies ChartConfig;
  if (!hydrated || rows.length === 0) return <div aria-hidden className="h-[260px]" />;

  return (
    <ChartContainer config={config} className="aspect-auto h-[260px] w-full min-w-0">
      <BarChart accessibilityLayer data={data} margin={{ top: 28, left: 4, right: 4 }}>
        <CartesianGrid vertical={false} />
        <XAxis dataKey="when" tickLine={false} axisLine={false} tickMargin={10} minTickGap={28} interval="preserveStartEnd" />
        <ChartTooltip
          cursor={false}
          content={<ChartTooltipContent hideIndicator formatter={(_, __, item) => <span className="text-foreground">{(item.payload as Bucket).names.join(", ")}</span>} />}
        />
        <Bar dataKey="pages" radius={6} maxBarSize={44} isAnimationActive={false}>
          {data.map((bucket) => <Cell key={bucket.t} fill={bucket.same ? "var(--color-accent-strong)" : "var(--color-bg-3)"} />)}
          <LabelList
            dataKey="top"
            content={(props) => {
              const [anchor, label] = String(props.value ?? "").split("|") as ["start" | "middle" | "end", string];
              const x0 = Number(props.x ?? 0);
              const width = Number(props.width ?? 0);
              const x = anchor === "start" ? x0 : anchor === "end" ? x0 + width : x0 + width / 2;
              return label ? <text x={x} y={Number(props.y ?? 0) - 10} textAnchor={anchor} className="fill-foreground text-[13px] font-medium">{label}</text> : null;
            }}
          />
        </Bar>
      </BarChart>
    </ChartContainer>
  );
}
