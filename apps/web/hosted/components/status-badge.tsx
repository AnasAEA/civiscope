import { Badge } from "@/components/primitives/badge";
import type { BadgeTone, StatusBadgeProps } from "@/components/ui/status-badge";
import { cn } from "@/lib/utils";

const TONES: Record<BadgeTone, string> = {
  neutral: "border-border bg-secondary text-secondary-foreground",
  info: "border-transparent bg-sky-100 text-sky-900",
  ok: "border-transparent bg-emerald-100 text-emerald-900",
  warn: "border-transparent bg-amber-100 text-amber-900",
  danger: "border-transparent bg-red-100 text-red-900",
  observed: "border-transparent bg-band text-accent-deep",
  inferred: "border-dashed border-suggest/60 bg-background text-fg-2",
};

/**
 * The hosted site's status pill: same props as the shared StatusBadge, drawn with the shadcn Badge. Text always
 * carries the meaning, so colour is never the only signal.
 */
export function StatusBadge({ label, tone = "neutral", className }: StatusBadgeProps) {
  return <Badge variant="outline" className={cn("text-[13px]", TONES[tone], className)}>{label}</Badge>;
}
