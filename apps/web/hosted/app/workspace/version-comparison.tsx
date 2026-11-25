"use client";

import { useEffect, useState } from "react";

import { VersionDiffCard } from "@/components/ui/version-diff-card";
import { parseCorrections } from "@/lib/correction-events";
import { compareVersions } from "@/lib/version-comparison";
import { parseVersion, type VersionRecord } from "@/lib/version-record";
import type { WorkspaceRequest } from "../../lib/workspace-client";

export function VersionComparison({ base, record, request }: {
  base: string;
  record: VersionRecord;
  request: WorkspaceRequest;
}) {
  const [comparison, setComparison] = useState<{
    diff: ReturnType<typeof compareVersions>;
    previousSequence: number;
  } | null>();
  useEffect(() => {
    if (!record.previousId) return;
    const abort = new AbortController();
    const options = { signal: abort.signal };
    Promise.all([
      request(`${base}/versions/${record.previousId}`, options),
      request(`${base}/corrections?state=all`, options).catch(() => null),
    ]).then(([body, corrections]) => {
      if (abort.signal.aborted) return;
      const previous = parseVersion(body);
      if (!previous) {
        setComparison(null);
        return;
      }
      const diff = compareVersions(record, previous, parseCorrections(corrections) ?? [], (versionId, sourceId) =>
        versionId === record.id ? `#stored-${sourceId}` : undefined);
      setComparison({ diff, previousSequence: previous.sequence });
    }).catch(() => {
      if (!abort.signal.aborted) setComparison(null);
    });
    return () => abort.abort();
  }, [base, record, request]);

  if (!record.previousId) return null;
  if (comparison === undefined) return <p role="status">Loading version comparison…</p>;
  if (!comparison?.diff) return <p>The comparison with the previous version is unavailable.</p>;
  return (
    <>
      <VersionDiffCard versionLabel={`V${record.sequence}`} previousLabel={`V${comparison.previousSequence}`}
        {...comparison.diff} />
      {comparison.diff.items.some(({ kind }) => kind === "suppressed") ? (
        <p>A reviewer removed a specific suggestion. The dossier remains unendorsed.</p>
      ) : null}
    </>
  );
}
