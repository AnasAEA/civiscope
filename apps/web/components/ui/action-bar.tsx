import type { ReactNode } from "react";

export type ActionBarProps = {
  heading?: string;
  note?: string;
  children: ReactNode;
};

/**
 * Shared container for contribution or reviewer actions (#38 / #43).
 */
export function ActionBar({ heading, note, children }: ActionBarProps) {
  return (
    <div className="cs-action-bar">
      {heading || note ? (
        <div className="cs-action-bar-copy">
          {heading ? <strong className="cs-action-bar-heading">{heading}</strong> : null}
          {note ? <p className="cs-action-bar-note">{note}</p> : null}
        </div>
      ) : null}
      <div className="cs-action-bar-controls">{children}</div>
    </div>
  );
}
