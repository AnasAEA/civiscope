import type { VersionDiffItem } from "../components/ui/version-diff-card";
import type { VersionRecord } from "./version-record";

type CorrectionRationale = {
  action: "reject" | "withdraw" | "supersede";
  relationshipId: string;
  reason: string;
  revision: number;
};

const RELATIONSHIP_LABELS: Record<string, string> = {
  explicit_hyperlink: "Observed link",
  shared_text: "Observed shared text",
  topical_similarity: "Suggested topical similarity",
  same_assertion: "Suggested same assertion",
  opposing_stance: "Suggested opposing stance",
};

const OTHER_CHANGES: Record<string, string> = {
  chronology: "The source chronology changed.",
  methods: "The analysis methods changed.",
  run_status: "The collection outcome changed.",
  stop_reason: "The collection stop reason changed.",
  coverage_limitations: "Collection coverage notes changed.",
  analysis_limitations: "Analysis limitations changed.",
};

function sourceLabel(record: VersionRecord, id: string) {
  const { chronology, artifacts } = record.dossier.version;
  return chronology.find((item) => item.version_id === id)?.title ??
    artifacts.find((item) => item.version_id === id)?.source_url ?? "Stored source";
}

function relationshipName(record: VersionRecord, id: string) {
  const entry = record.dossier.version.relationships[record.relationshipIds.indexOf(id)];
  if (!entry) return "Stored relationship";
  const type = RELATIONSHIP_LABELS[entry.relationship_type] ?? entry.relationship_type.replaceAll("_", " ");
  return `${type} between “${sourceLabel(record, entry.source_version_id)}” and “${sourceLabel(record, entry.target_version_id)}”`;
}

export function reviewerOptions(record: VersionRecord) {
  const options = record.dossier.version.relationships.flatMap((relationship, index) => {
    if (relationship.basis !== "machine_inferred") return [];
    const target = sourceLabel(record, relationship.target_version_id);
    const source = sourceLabel(record, relationship.source_version_id);
    const kind = relationship.relationship_type.replaceAll("_", " ");
    return [{ id: record.relationshipIds[index], label: `${target} ← ${source} · ${kind}` }];
  });
  const counts = new Map<string, number>();
  for (const { label } of options) {
    const prefix = label.slice(0, 40);
    counts.set(prefix, (counts.get(prefix) ?? 0) + 1);
  }
  return options.map((option, index) => counts.get(option.label.slice(0, 40)) === 1
    ? option : { ...option, label: `${index + 1}. ${option.label}` });
}

export function compareVersions(
  record: VersionRecord,
  previous: VersionRecord,
  corrections: readonly CorrectionRationale[],
  sourceHref: (recordId: string, sourceId: string) => string | undefined,
) {
  const changes = record.changes;
  if (!changes || record.previousId !== previous.id) return null;

  const comparableCorrections = corrections.filter(({ revision }) =>
    revision > previous.revision && revision <= record.revision,
  );
  const rationaleByRelationship = new Map<string, CorrectionRationale>();
  for (const correction of comparableCorrections) {
    const earlier = rationaleByRelationship.get(correction.relationshipId);
    if (!earlier || earlier.revision < correction.revision) {
      rationaleByRelationship.set(correction.relationshipId, correction);
    }
  }

  const items: VersionDiffItem[] = [
    ...changes.added_artifact_versions.map((id): VersionDiffItem => ({
      kind: "added", summary: `Source added. ${sourceLabel(record, id)}`, href: sourceHref(record.id, id),
    })),
    ...changes.removed_artifact_versions.map((id): VersionDiffItem => ({
      kind: "removed", summary: `Source removed. ${sourceLabel(previous, id)}`, href: sourceHref(previous.id, id),
    })),
    ...changes.added_relationships.map((id): VersionDiffItem => ({
      kind: "added", summary: `Relationship added. ${relationshipName(record, id)}`,
    })),
    ...changes.removed_relationships.map((id): VersionDiffItem => {
      const suppressed = record.dossier.version.suppressed_by_correction.includes(id);
      const rationale = rationaleByRelationship.get(id);
      return {
        kind: suppressed ? "suppressed" : "removed",
        summary: `${suppressed ? "Suggestion removed by reviewer correction" : "Relationship removed"}. ${relationshipName(previous, id)}`,
        detail: suppressed && rationale?.action !== "withdraw" ? rationale?.reason : undefined,
      };
    }),
  ];

  const recalculated: string[] = [];
  for (const id of changes.changed_relationships) {
    const before = previous.dossier.version.relationships[previous.relationshipIds.indexOf(id)];
    const after = record.dossier.version.relationships[record.relationshipIds.indexOf(id)];
    const label = relationshipName(record, id);
    if (before?.basis === "machine_inferred" && after?.basis === "machine_inferred") {
      const { score: previousScore, ...previousDetails } = before;
      const { score: currentScore, ...currentDetails } = after;
      if (previousScore !== currentScore && JSON.stringify(previousDetails) === JSON.stringify(currentDetails)) {
        recalculated.push(label);
        continue;
      }
    }
    items.push({ kind: "changed", summary: `Relationship details changed. ${label}` });
  }
  for (const field of changes.other_changes) {
    if (field === "suppressed_by_correction" && items.some(({ kind }) => kind === "suppressed")) continue;
    items.push({
      kind: "changed",
      summary: OTHER_CHANGES[field] ?? `${field.replaceAll("_", " ")} changed.`,
    });
  }
  return { items, recalculated };
}
