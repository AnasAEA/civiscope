import type { ReactNode } from "react";

export type StateKind = "empty" | "loading" | "partial" | "failed";

export type StatePanelProps = {
  kind: StateKind;
  title: string;
  description: string;
  action?: ReactNode;
};

/**
 * Standardized panel for empty, loading, partial, and failed states across
 * receipts, evidence readers, and investigation views.
 */
export function StatePanel({ kind, title, description, action }: StatePanelProps) {
  const role = kind === "failed" ? "alert" : "status";
  return (
    <section className={`cs-state-panel cs-state-panel--${kind}`} role={role}>
      {kind === "loading" ? <span className="spinner" aria-hidden="true" /> : null}
      <div className="cs-state-panel-body">
        <h3 className="cs-state-panel-title">{title}</h3>
        <p className="cs-state-panel-desc">{description}</p>
        {action ? <div className="cs-state-panel-action">{action}</div> : null}
      </div>
    </section>
  );
}
