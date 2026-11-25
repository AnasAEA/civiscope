import { IDENTIFIER_RE, UUID_RE } from "./ids";

type JsonObject = Record<string, unknown>;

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

export function parseCorrection(value: unknown) {
  if (
    !object(value) ||
    !matches(value.correction_id, UUID_RE) || !matches(value.target_version_record_id, UUID_RE) ||
    !matches(value.author_id, UUID_RE) || !matches(value.relationship_id, IDENTIFIER_RE) ||
    (value.action !== "reject" && value.action !== "withdraw" && value.action !== "supersede") ||
    typeof value.reason !== "string" || !timestamp(value.created_at) ||
    !sequence(value.accepted_revision) || typeof value.active !== "boolean"
  ) {
    return null;
  }
  return {
    id: value.correction_id,
    targetId: value.target_version_record_id,
    authorId: value.author_id,
    relationshipId: value.relationship_id,
    action: value.action as "reject" | "withdraw" | "supersede",
    reason: value.reason,
    createdAt: value.created_at,
    revision: value.accepted_revision,
    active: value.active,
  };
}

export type CorrectionEvent = NonNullable<ReturnType<typeof parseCorrection>>;

export function parseCorrections(value: unknown) {
  if (!object(value) || !Array.isArray(value.items)) {
    return null;
  }
  const items = value.items.map(parseCorrection);
  return items.some((item) => item === null) ? null : items.filter((item) => item !== null);
}
