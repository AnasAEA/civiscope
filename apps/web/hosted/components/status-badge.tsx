import type { BadgeTone, StatusBadgeProps } from "@/components/ui/status-badge";
import { cn } from "@/lib/utils";

/** The approved prototype's status pill (Tailwind UI pattern): light tint, inset ring and a dot in the same colour. */
const TONES: Record<BadgeTone, string> = {
  neutral: "bg-slate-50 text-slate-700 ring-slate-500/20",
  info: "bg-slate-50 text-slate-700 ring-slate-500/20",
  ok: "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
  warn: "bg-amber-50 text-amber-800 ring-amber-600/25",
  danger: "bg-rose-50 text-rose-700 ring-rose-600/20",
  observed: "bg-teal-50 text-teal-800 ring-teal-600/20",
  inferred: "bg-white text-slate-600 ring-slate-400/40",
};

/**
 * Shows enum values such as "read_write" as words. A token with digits or other characters next to it
 * (rel_water_01, admin:accounts) is left exactly as it is.
 */
const ENUM_WORD = /(?<![\w:-])[a-z]+(?:_[a-z]+)+(?![\w:-])/g;
export const readable = (label: string) => label.replace(ENUM_WORD, (word) => word.replaceAll("_", " "));

/** Same props as the shared StatusBadge. Text always carries the meaning; colour and dot only reinforce it. */
export function StatusBadge({ label, tone = "neutral", className }: StatusBadgeProps) {
  return (
    <span
      data-slot="badge"
      className={cn("inline-flex w-fit max-w-full shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-0.5 text-[13px] font-medium leading-5 ring-1 ring-inset", TONES[tone], className)}
    >
      <span aria-hidden className="size-1.5 shrink-0 rounded-full bg-current" />
      {readable(label)}
    </span>
  );
}
