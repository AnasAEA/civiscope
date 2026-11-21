export type EvidenceExcerptProps = {
  sourceLabel: string;
  quote: string;
  highlight?: string;
  meta?: string;
  lang?: string;
};

/**
 * Plain-text evidence quote box. Never renders source text as HTML.
 * Optional `highlight` marks a matching substring cleanly for comparison views (#36).
 */
export function EvidenceExcerpt({
  sourceLabel,
  quote,
  highlight,
  meta,
  lang,
}: EvidenceExcerptProps) {
  let content: React.ReactNode = quote;
  if (highlight) {
    const idx = quote.indexOf(highlight);
    if (idx >= 0) {
      content = (
        <>
          {quote.slice(0, idx)}
          <mark className="cs-highlight">{quote.slice(idx, idx + highlight.length)}</mark>
          {quote.slice(idx + highlight.length)}
        </>
      );
    }
  }

  return (
    <figure className="cs-excerpt">
      <figcaption className="cs-excerpt-header">
        <span className="cs-excerpt-source">{sourceLabel}</span>
        {meta ? <span className="cs-excerpt-meta">{meta}</span> : null}
      </figcaption>
      <blockquote className="cs-excerpt-quote" lang={lang}>
        {content}
      </blockquote>
    </figure>
  );
}
