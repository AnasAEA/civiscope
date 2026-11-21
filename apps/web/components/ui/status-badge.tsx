export type BadgeTone =
  | "neutral"
  | "info"
  | "ok"
  | "warn"
  | "danger"
  | "observed"
  | "inferred";

export type StatusBadgeProps = {
  label: string;
  tone?: BadgeTone;
  className?: string;
};

/**
 * Compact status or classification pill. Always pairs color with explicit text
 * so meaning is never conveyed by color alone.
 */
export function StatusBadge({ label, tone = "neutral", className }: StatusBadgeProps) {
  const classes = className ? `cs-badge cs-badge--${tone} ${className}` : `cs-badge cs-badge--${tone}`;
  return <span className={classes}>{label}</span>;
}
