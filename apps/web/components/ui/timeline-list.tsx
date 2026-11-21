export type TimelineEntry = {
  id: string;
  title: string;
  sourceHostPath: string;
  declaredDate: string | null;
  declaredSourceField?: string | null;
  collectedAt: string;
  lang?: string;
};

export type TimelineListProps = {
  entries: readonly TimelineEntry[];
  caption?: string;
};

/**
 * Renders chronology with declared publication dates and collection timestamps
 * in separate columns. Undated entries are grouped separately rather than
 * sorted by collection time.
 */
export function TimelineList({ entries, caption }: TimelineListProps) {
  const dated = entries.filter((entry) => entry.declaredDate !== null);
  const undated = entries.filter((entry) => entry.declaredDate === null);

  return (
    <div className="cs-timeline">
      {caption ? <p className="cs-timeline-caption">{caption}</p> : null}
      <div className="cs-timeline-table-wrap">
        <table className="cs-timeline-table">
          <thead>
            <tr>
              <th scope="col">Source</th>
              <th scope="col">Declared publication date</th>
              <th scope="col">Collected</th>
            </tr>
          </thead>
          <tbody>
            {dated.map((entry) => (
              <tr key={entry.id}>
                <td>
                  <span className="cs-timeline-title" lang={entry.lang}>
                    {entry.title}
                  </span>
                  <span className="cs-timeline-host">{entry.sourceHostPath}</span>
                </td>
                <td>
                  <span className="cs-timeline-date">{entry.declaredDate}</span>
                  {entry.declaredSourceField ? (
                    <span className="cs-timeline-field">{entry.declaredSourceField}</span>
                  ) : null}
                </td>
                <td className="cs-timeline-collected">{entry.collectedAt}</td>
              </tr>
            ))}
            {undated.length > 0 ? (
              <tr className="cs-timeline-group-row">
                <th scope="colgroup" colSpan={3}>
                  No declared publication date in metadata ({undated.length})
                </th>
              </tr>
            ) : null}
            {undated.map((entry) => (
              <tr key={entry.id}>
                <td>
                  <span className="cs-timeline-title" lang={entry.lang}>
                    {entry.title}
                  </span>
                  <span className="cs-timeline-host">{entry.sourceHostPath}</span>
                </td>
                <td className="cs-timeline-missing">No declared date</td>
                <td className="cs-timeline-collected">{entry.collectedAt}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
