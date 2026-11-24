import type { VersionDiffItem } from "@/components/ui/version-diff-card";
import type { Publication } from "./catalog-contract";

export const relationshipLabels: Record<Publication["relationships"][number]["kind"], string> = {
  explicit_hyperlink: "Explicit hyperlink",
  shared_text: "Identical text",
  topical_similarity: "Topical similarity",
  same_assertion: "Possible same assertion",
  opposing_stance: "Possible opposing stance",
};

function compare<T extends { id: string }>(
  previous: readonly T[], current: readonly T[], label: (item: T) => string
): VersionDiffItem[] {
  const before = new Map(previous.map((item) => [item.id, item]));
  const after = new Map(current.map((item) => [item.id, item]));
  const removed = previous.filter(({ id }) => !after.has(id)).map((item): VersionDiffItem => ({
    kind: "removed", summary: `Removed ${label(item)}`,
  }));
  const changed = current.flatMap((item): VersionDiffItem[] => {
    const older = before.get(item.id);
    if (!older) return [{ kind: "added", summary: `Added ${label(item)}` }];
    if (JSON.stringify(older) !== JSON.stringify(item)) {
      return [{ kind: "changed", summary: `Changed ${label(item)}` }];
    }
    return [];
  });
  return [...removed, ...changed];
}

export function publicDiff(previous: Publication, current: Publication): VersionDiffItem[] {
  const titles = new Map([...previous.sources, ...current.sources].map(({ id, title }) => [id, title]));
  const items = [
    ...compare(previous.sources, current.sources, ({ title }) => `source “${title}”`),
    ...compare(previous.relationships, current.relationships, ({ from, to, kind }) =>
      `relationship between “${titles.get(from)}” and “${titles.get(to)}” (${relationshipLabels[kind]})`
    ),
  ];
  if (JSON.stringify(previous.limitations) !== JSON.stringify(current.limitations)) {
    items.push({ kind: "changed", summary: "Coverage notes changed." });
  }
  if (previous.status !== current.status) {
    items.push({ kind: "changed", summary: "Collection status changed." });
  }
  const previousCorrections = new Set(previous.corrections.map((entry) => JSON.stringify(entry)));
  for (const correction of current.corrections) {
    if (previousCorrections.has(JSON.stringify(correction))) continue;
    const action = {
      reject: "Reviewer rejected a finding",
      supersede: "Reviewer superseded a correction",
      withdraw: "Reviewer withdrew a correction",
    }[correction.action];
    items.push({
      kind: correction.action === "reject" && correction.state === "included" ? "suppressed" : "changed",
      summary: `${action} from V${correction.target}.`,
      detail: correction.note,
    });
  }
  if (previous.requests && current.requests &&
    JSON.stringify(previous.requests.items) !== JSON.stringify(current.requests.items)) {
    items.push({ kind: "changed", summary: "The published evidence request list changed." });
  }
  return items;
}
