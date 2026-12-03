import type { VersionDiffItem } from "@/components/ui/version-diff-card";
import type { Translator } from "@/lib/i18n/translator";
import type { Publication } from "./catalog-contract";

/** A change between two published versions. `topic` lets the history group connection changes into counts. */
export type PublicDiffItem = VersionDiffItem & { topic?: "source" | "relationship" };

const RELATIONSHIP_LABELS = {
  explicit_hyperlink: "diff.relationship.explicit_hyperlink",
  shared_text: "diff.relationship.shared_text",
  topical_similarity: "diff.relationship.topical_similarity",
  same_assertion: "diff.relationship.same_assertion",
  opposing_stance: "diff.relationship.opposing_stance",
} as const satisfies Record<Publication["relationships"][number]["kind"], string>;

const CORRECTION_ACTIONS = {
  reject: "diff.correction.reject",
  supersede: "diff.correction.supersede",
  withdraw: "diff.correction.withdraw",
} as const;

function compare<T extends { id: string }>(
  tr: Translator, topic: PublicDiffItem["topic"], previous: readonly T[], current: readonly T[], label: (item: T) => string
): PublicDiffItem[] {
  const before = new Map(previous.map((item) => [item.id, item]));
  const after = new Map(current.map((item) => [item.id, item]));
  const removed = previous.filter(({ id }) => !after.has(id)).map((item): PublicDiffItem => ({
    kind: "removed", summary: tr.t("diff.removed", { item: label(item) }), topic,
  }));
  const changed = current.flatMap((item): PublicDiffItem[] => {
    const older = before.get(item.id);
    if (!older) return [{ kind: "added", summary: tr.t("diff.added", { item: label(item) }), topic }];
    if (JSON.stringify(older) !== JSON.stringify(item)) {
      return [{ kind: "changed", summary: tr.t("diff.changed", { item: label(item) }), topic }];
    }
    return [];
  });
  return [...removed, ...changed];
}

export function publicDiff(previous: Publication, current: Publication, tr: Translator): PublicDiffItem[] {
  const titles = new Map([...previous.sources, ...current.sources].map(({ id, title }) => [id, title]));
  const items = [
    ...compare(tr, "source", previous.sources, current.sources, ({ title }) => tr.t("diff.source", { title })),
    ...compare(tr, "relationship", previous.relationships, current.relationships, ({ from, to, kind }) =>
      tr.t("diff.relationshipBetween", {
        from: titles.get(from) ?? "",
        to: titles.get(to) ?? "",
        kind: tr.t(RELATIONSHIP_LABELS[kind]),
      })
    ),
  ];
  if (JSON.stringify(previous.limitations) !== JSON.stringify(current.limitations)) {
    items.push({ kind: "changed", summary: tr.t("diff.coverage") });
  }
  if (previous.status !== current.status) {
    items.push({ kind: "changed", summary: tr.t("diff.status") });
  }
  const previousCorrections = new Set(previous.corrections.map((entry) => JSON.stringify(entry)));
  for (const correction of current.corrections) {
    if (previousCorrections.has(JSON.stringify(correction))) continue;
    items.push({
      kind: correction.action === "reject" && correction.state === "included" ? "suppressed" : "changed",
      summary: tr.t(CORRECTION_ACTIONS[correction.action], { target: correction.target }),
      detail: correction.note,
    });
  }
  if (previous.requests && current.requests &&
    JSON.stringify(previous.requests.items) !== JSON.stringify(current.requests.items)) {
    items.push({ kind: "changed", summary: tr.t("diff.requests") });
  }
  return items;
}
