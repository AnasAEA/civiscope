export type LimitationItem = {
  code?: string;
  detail: string;
};

export type LimitationBannerProps = {
  title?: string;
  items: readonly LimitationItem[];
};

/**
 * Surfaces coverage and analysis limitations directly beside findings
 * rather than hiding them behind a click.
 */
export function LimitationBanner({
  title = "Coverage & method limitations",
  items,
}: LimitationBannerProps) {
  if (items.length === 0) {
    return null;
  }

  return (
    <aside className="cs-limitation-banner" aria-label={title}>
      <p className="cs-limitation-title">{title}</p>
      <ul className="cs-limitation-list">
        {items.map((item, index) => (
          <li key={`${item.code ?? "lim"}-${index}`}>
            {item.code ? <span className="cs-limitation-code">{item.code}</span> : null}
            <span>{item.detail}</span>
          </li>
        ))}
      </ul>
    </aside>
  );
}
