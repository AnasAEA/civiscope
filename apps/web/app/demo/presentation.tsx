import Link from "next/link";

import { InvestigationDossier } from "@/components/investigation-dossier";
import { VersionDiffCard } from "@/components/ui/version-diff-card";
import { getDemoArtifact, type DemoCorrection, type DemoVersion } from "@/lib/demo-api";
import type { demoConfig } from "@/lib/demo-session";
import { compareVersions } from "@/lib/version-comparison";

export const versionHref = (recordId: string) => `/demo/version/${recordId}`;

export function DemoError({ status, error }: { status: number; error: string }) {
  const titles: Record<number, string> = {
    401: "Access expired",
    403: "Action forbidden",
    404: "Item unavailable",
    409: "Investigation changed",
    422: "Request invalid",
    503: "Local service unavailable",
  };
  return (
    <section className="receipt-error" role="alert" data-error-status={status}>
      <h2>{titles[status]}</h2>
      <p>{error}</p>
    </section>
  );
}

export function PublicationDiff({ record, previous, corrections }: {
  record: DemoVersion;
  previous: DemoVersion;
  corrections: readonly DemoCorrection[];
}) {
  const diff = compareVersions(record, previous, corrections, (recordId, sourceId) =>
    `${versionHref(recordId)}/artifacts/${encodeURIComponent(sourceId)}`);
  if (!diff) return null;

  return (
    <section className="demo-section" aria-labelledby="difference">
      <h2 id="difference">V{previous.sequence} ↔ V{record.sequence} changes</h2>
      {record.changes && !record.changes.added_artifact_versions.length && !record.changes.removed_artifact_versions.length ? (
        <p>All {record.dossier.version.artifacts.length} source pages carry forward from V{previous.sequence}.</p>
      ) : null}
      <VersionDiffCard versionLabel={`V${record.sequence}`} previousLabel={`V${previous.sequence}`} {...diff} />
      {diff.items.some(({ kind }) => kind === "suppressed") ? (
        <p>A reviewer removed a specific suggestion. The dossier remains unendorsed.</p>
      ) : null}
      <Link href={versionHref(previous.id)} className="quote-link">Open V{previous.sequence} dossier</Link>
    </section>
  );
}

export async function PublishedDossier({ config, token, record }: {
  config: NonNullable<Awaited<ReturnType<typeof demoConfig>>>;
  token: string;
  record: DemoVersion;
}) {
  const { version, dropped } = record.dossier;
  const ids = new Set(version.relationships.flatMap((rel) =>
    rel.supporting_spans.map((span) => span.artifact_version_id)
  ));
  const texts = await Promise.all(Array.from(ids, async (id) => {
    const result = await getDemoArtifact(config, token, record.id, id);
    return [id, result.ok ? result.data.text : null] as const;
  }));

  return (
    <InvestigationDossier
      readerBaseHref={`${versionHref(record.id)}/artifacts`}
      version={version}
      dropped={dropped}
      machineVersion={null}
      artifactTexts={new Map(texts)}
      historyAvailable
    />
  );
}
