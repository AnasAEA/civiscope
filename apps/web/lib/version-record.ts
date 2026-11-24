import { IDENTIFIER_RE, UUID_RE } from "./ids";
import { parseInvestigation } from "./receipt-parse";

type JsonObject = Record<string, unknown>;

const CHANGE_KEYS = [
  "added_artifact_versions",
  "removed_artifact_versions",
  "added_relationships",
  "removed_relationships",
  "changed_relationships",
  "other_changes",
] as const;

type Changes = Record<(typeof CHANGE_KEYS)[number], string[]>;

function object(value: unknown): value is JsonObject {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function matches(value: unknown, pattern: RegExp): value is string {
  return typeof value === "string" && pattern.test(value);
}

function sequence(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}

function timestamp(value: unknown): value is string {
  return typeof value === "string" && Number.isFinite(Date.parse(value));
}

function strings(value: unknown, pattern: RegExp): value is string[] {
  return Array.isArray(value) && value.every((item) => matches(item, pattern));
}

function parseChanges(value: unknown): Changes | null {
  if (
    !object(value) ||
    !matches(value.previous_version_id, IDENTIFIER_RE) ||
    !CHANGE_KEYS.every((key) => strings(value[key], IDENTIFIER_RE))
  ) {
    return null;
  }
  return value as Changes;
}

type ReadableVersion = Extract<ReturnType<typeof parseInvestigation>, { kind: "ok" }>;

export type VersionRecord = {
  id: string;
  sequence: number;
  previousId: string | null;
  revision: number;
  publishedAt: string;
  relationshipIds: string[];
  dossier: ReadableVersion;
  changes: Changes | null;
};

export function parseVersion(value: unknown): VersionRecord | null {
  if (
    !object(value) ||
    !matches(value.version_record_id, UUID_RE) ||
    (value.previous_version_record_id !== null &&
      !matches(value.previous_version_record_id, UUID_RE)) ||
    !sequence(value.sequence) || value.sequence === 0 ||
    !sequence(value.input_revision) ||
    !timestamp(value.created_at) ||
    !object(value.version) || !Array.isArray(value.relationship_refs)
  ) {
    return null;
  }

  const dossier = parseInvestigation(value.version);
  if (
    dossier.kind !== "ok" || dossier.dropped.relationships > 0 ||
    dossier.version.machine_version_id !== value.machine_version_id ||
    value.relationship_refs.length !== dossier.version.relationships.length
  ) {
    return null;
  }

  const relationshipIds: string[] = [];
  for (const [index, ref] of value.relationship_refs.entries()) {
    if (!object(ref) || ref.relationship_index !== index || !matches(ref.relationship_id, IDENTIFIER_RE)) {
      return null;
    }
    relationshipIds.push(ref.relationship_id);
  }

  const changes = parseChanges(value.version.changes);
  if ((value.previous_version_record_id !== null || value.version.changes !== null) && !changes) {
    return null;
  }

  return {
    id: value.version_record_id,
    sequence: value.sequence,
    previousId: value.previous_version_record_id,
    revision: value.input_revision,
    publishedAt: value.created_at,
    relationshipIds,
    dossier,
    changes,
  };
}

export function parseState(value: unknown) {
  if (
    !object(value) || !sequence(value.revision) || !sequence(value.applied_revision) ||
    typeof value.update_pending !== "boolean" || !strings(value.active_correction_ids, UUID_RE)
  ) {
    return null;
  }
  const record = value.current_version === null ? null : parseVersion(value.current_version);
  if (value.current_version !== null && !record) {
    return null;
  }
  return {
    record,
    revision: value.revision,
    appliedRevision: value.applied_revision,
    pending: value.update_pending,
    activeCorrections: value.active_correction_ids,
  };
}

export function parseHistory(value: unknown) {
  if (
    !object(value) || !Array.isArray(value.items) ||
    (value.next_after_sequence !== null && !sequence(value.next_after_sequence))
  ) {
    return null;
  }
  const items = value.items.map(parseVersion);
  if (items.some((record) => record === null)) {
    return null;
  }
  return { items: items.filter((record) => record !== null), next: value.next_after_sequence };
}
