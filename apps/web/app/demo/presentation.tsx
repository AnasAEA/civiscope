import Link from "next/link";

import { InvestigationDossier } from "@/components/investigation-dossier";
import { VersionDiffCard, type VersionDiffItem } from "@/components/ui/version-diff-card";
import { getDemoArtifact, type DemoVersion } from "@/lib/demo-api";
import type { demoConfig } from "@/lib/demo-session";
import { hostAndPath } from "@/lib/investigation";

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

function sourceLabel(record: DemoVersion, id: string) {
  const { chronology, artifacts } = record.dossier.version;
  const title = chronology.find((item) => item.version_id === id)?.title;
  const url = artifacts.find((item) => item.version_id === id)?.source_url;
  return title ?? (url ? hostAndPath(url) : id);
}

const RELATIONSHIP_LABELS: Record<string, string> = {
  explicit_hyperlink: "Observed link",
  shared_text: "Observed shared text",
  topical_similarity: "Suggested topical similarity",
  same_assertion: "Suggested same assertion",
  opposing_stance: "Suggested opposing stance",
};

export function relationshipLabel(record: DemoVersion, index: number) {
  const relationship = record.dossier.version.relationships[index];
  const type = RELATIONSHIP_LABELS[relationship.relationship_type] ??
    relationship.relationship_type.replaceAll("_", " ");
  return `${type} between “${sourceLabel(record, relationship.source_version_id)}” and “${sourceLabel(record, relationship.target_version_id)}”`;
}

function relationshipName(record: DemoVersion, id: string) {
  const index = record.relationshipIds.indexOf(id);
  return index < 0 ? id : relationshipLabel(record, index);
}

function describeRelationshipChange(record: DemoVersion, previous: DemoVersion, id: string) {
  const before = previous.dossier.version.relationships[previous.relationshipIds.indexOf(id)];
  const after = record.dossier.version.relationships[record.relationshipIds.indexOf(id)];
  if (!before || !after) {
    return "Relationship details changed.";
  }
  const changes: string[] = [];
  if (before.basis === "machine_inferred" && after.basis === "machine_inferred") {
    if (before.score !== after.score || before.score_semantics !== after.score_semantics) {
      changes.push("Similarity score changed.");
    }
  }
  if (JSON.stringify(before.supporting_spans) !== JSON.stringify(after.supporting_spans)) {
    changes.push("Supporting excerpts changed.");
  }
  if (JSON.stringify(before.limitations) !== JSON.stringify(after.limitations)) {
    changes.push("Relationship notes changed.");
  }
  return changes.join(" ") || "Relationship details changed.";
}

const OTHER_CHANGES: Record<string, string> = {
  chronology: "The source chronology changed.",
  methods: "The analysis methods changed.",
  run_status: "The collection outcome changed.",
  stop_reason: "The collection stop reason changed.",
  coverage_limitations: "Collection coverage notes changed.",
  analysis_limitations: "Analysis limitations changed.",
  suppressed_by_correction: "The list of suggestions suppressed by review changed.",
};

export function PublicationDiff({ record, previous }: { record: DemoVersion; previous: DemoVersion }) {
  const changes = record.changes;
  if (!changes) {
    return null;
  }

  const items: VersionDiffItem[] = [
    ...changes.added_artifact_versions.map((id): VersionDiffItem => ({
      kind: "added",
      summary: `Source added. ${sourceLabel(record, id)}`,
      href: `${versionHref(record.id)}/artifacts/${encodeURIComponent(id)}`,
    })),
    ...changes.removed_artifact_versions.map((id): VersionDiffItem => ({
      kind: "removed",
      summary: `Source removed. ${sourceLabel(previous, id)}`,
      href: `${versionHref(previous.id)}/artifacts/${encodeURIComponent(id)}`,
    })),
    ...changes.added_relationships.map((id): VersionDiffItem => ({
      kind: "added", summary: `Relationship added. ${relationshipName(record, id)}`,
    })),
    ...changes.removed_relationships.map((id): VersionDiffItem => {
      const suppressed = record.dossier.version.suppressed_by_correction.includes(id);
      return {
        kind: suppressed ? "suppressed" : "removed",
        summary: `${suppressed ? "Suggestion removed by reviewer correction" : "Relationship removed"}. ${relationshipName(previous, id)}`,
      };
    }),
    ...changes.changed_relationships.map((id): VersionDiffItem => ({
      kind: "changed", summary: `${describeRelationshipChange(record, previous, id)} ${relationshipName(record, id)}`,
    })),
    ...changes.other_changes.map((item): VersionDiffItem => ({
      kind: "changed", summary: OTHER_CHANGES[item] ?? `${item.replaceAll("_", " ")} changed.`,
    })),
  ];

  return (
    <section className="demo-section" aria-labelledby="difference">
      <h2 id="difference">V{previous.sequence} ↔ V{record.sequence} changes</h2>
      {changes.added_artifact_versions.length === 0 && changes.removed_artifact_versions.length === 0 ? (
        <p>All {record.dossier.version.artifacts.length} source pages carry forward from V{previous.sequence}.</p>
      ) : null}
      <VersionDiffCard versionLabel={`V${record.sequence}`} previousLabel={`V${previous.sequence}`} items={items} />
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
