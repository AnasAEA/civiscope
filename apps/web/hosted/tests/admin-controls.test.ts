import assert from "node:assert/strict";
import test from "node:test";

import {
  canAccessAdminSection,
  canApplyModerationAction,
  canManageTargetAccount,
  canWithdrawCorrectionAsModerator,
  defaultAdminSection,
  findCorrectionChainHead,
  isRestrictionActive,
  moderationActionTargetForRequest,
  partitionRestrictions,
  validateAdminNote,
  validateFutureEndsAt,
  withdrawCorrectionAsModerator,
} from "../lib/admin-controls.ts";
import { CitizenApiError, type CitizenCorrection } from "../lib/citizen-api.ts";

const UUID1 = "8cfe424a-f9e2-49ba-a8d9-73237524aebb";
const UUID2 = "1a2b3c4d-1111-4222-8333-444455556666";
const UUID3 = "2b3c4d5e-1111-4222-8333-444455557777";
const UUID4 = "3c4d5e6f-1111-4222-8333-444455558888";
const NOW = "2026-12-02T10:00:00+00:00";

function makeCorrection(overrides: Partial<CitizenCorrection> = {}): CitizenCorrection {
  return {
    correction_id: UUID1,
    investigation_id: UUID2,
    action: "reject",
    target_version_record_id: UUID3,
    relationship_id: "rel_01",
    prior_correction_id: null,
    reason: "Initial rejection",
    author: { handle: "citizen-author01" },
    authority: "citizen",
    disputed: false,
    created_at: NOW,
    accepted_revision: 2,
    active: true,
    successor_id: null,
    ...overrides,
  };
}

test("admin permission gating selects the first allowed tab and gates actions by permission", () => {
  assert.equal(defaultAdminSection(["admin:investigations"]), "investigations");
  assert.equal(defaultAdminSection(["admin:config", "admin:audit"]), "controls");
  assert.equal(defaultAdminSection(["admin:moderation"]), "moderation");

  assert.equal(canAccessAdminSection("investigations", ["admin:investigations"]), true);
  assert.equal(canAccessAdminSection("moderation", ["admin:investigations"]), false);
  assert.equal(canAccessAdminSection("accounts", ["admin:investigations"]), false);

  assert.equal(canApplyModerationAction("lock", "investigation", ["admin:investigations"]), true);
  assert.equal(canApplyModerationAction("lock", "investigation", ["admin:moderation"]), false);
  assert.equal(canApplyModerationAction("lock", "correction", ["admin:investigations"]), false);
  assert.equal(canApplyModerationAction("hide", "correction", ["admin:moderation"]), true);
  assert.equal(canApplyModerationAction("restore", "comment", ["admin:moderation"]), true);
  assert.equal(canApplyModerationAction("hide", "investigation", ["admin:investigations"]), false);

  assert.equal(canManageTargetAccount({ account_type: "citizen" }), true);
  assert.equal(canManageTargetAccount({ account_type: "administrator" }), false);
});

test("moderator correction withdrawal is permitted only for active non-withdrawal corrections with admin:moderation", () => {
  assert.equal(
    canWithdrawCorrectionAsModerator({ active: true, action: "reject" }, ["admin:moderation"]),
    true,
  );
  assert.equal(
    canWithdrawCorrectionAsModerator({ active: true, action: "supersede" }, ["admin:moderation"]),
    true,
  );
  assert.equal(
    canWithdrawCorrectionAsModerator({ active: false, action: "reject" }, ["admin:moderation"]),
    false,
  );
  assert.equal(
    canWithdrawCorrectionAsModerator({ active: true, action: "withdraw" }, ["admin:moderation"]),
    false,
  );
  assert.equal(
    canWithdrawCorrectionAsModerator({ active: true, action: "reject" }, ["admin:investigations"]),
    false,
  );
});

test("restriction partitioning separates active suspensions from lifted or expired ones", () => {
  const nowMs = Date.parse("2026-12-02T12:00:00Z");
  const activeIndefinite = {
    restriction_id: UUID1,
    kind: "suspended" as const,
    reason_code: "abuse",
    note: "Indefinite",
    ends_at: null,
    actor: { handle: "citizen-admin001" },
    created_at: NOW,
    lifted_at: null,
    lifted_by: null,
  };
  const activeFuture = {
    ...activeIndefinite,
    restriction_id: UUID2,
    ends_at: "2026-12-03T12:00:00Z",
  };
  const lifted = {
    ...activeIndefinite,
    restriction_id: UUID3,
    lifted_at: "2026-12-02T11:00:00Z",
    lifted_by: { handle: "citizen-admin001" },
  };
  const expired = {
    ...activeIndefinite,
    restriction_id: UUID4,
    ends_at: "2026-12-02T11:00:00Z",
  };

  assert.equal(isRestrictionActive(activeIndefinite, nowMs), true);
  assert.equal(isRestrictionActive(activeFuture, nowMs), true);
  assert.equal(isRestrictionActive(lifted, nowMs), false);
  assert.equal(isRestrictionActive(expired, nowMs), false);

  const parted = partitionRestrictions([activeIndefinite, lifted, activeFuture, expired], nowMs);
  assert.deepEqual(
    parted.active.map((r) => r.restriction_id),
    [UUID1, UUID2],
  );
  assert.deepEqual(
    parted.historical.map((r) => r.restriction_id),
    [UUID3, UUID4],
  );
});

test("findCorrectionChainHead walks reject -> supersede -> withdraw chains to their head", () => {
  const c1 = makeCorrection({ correction_id: UUID1, active: false, successor_id: UUID2 });
  const c2 = makeCorrection({
    correction_id: UUID2,
    action: "supersede",
    prior_correction_id: UUID1,
    active: false,
    successor_id: UUID3,
  });
  const c3 = makeCorrection({
    correction_id: UUID3,
    action: "withdraw",
    prior_correction_id: UUID2,
    active: false,
    successor_id: null,
  });

  assert.equal(findCorrectionChainHead([c1, c2, c3], UUID1)?.correction_id, UUID3);
  assert.equal(findCorrectionChainHead([c1, c2, c3], UUID2)?.correction_id, UUID3);
  assert.equal(findCorrectionChainHead([c1, c2], UUID1)?.correction_id, UUID2);
  assert.equal(findCorrectionChainHead([c1, c2], UUID4), null);
});

test("moderationActionTargetForRequest maps direct targets and contribution flags to investigation hide", () => {
  assert.deepEqual(
    moderationActionTargetForRequest({ target: { kind: "comment", id: UUID1 }, investigation_id: UUID2 }),
    { kind: "comment", id: UUID1, viaInvestigation: false },
  );
  assert.deepEqual(
    moderationActionTargetForRequest({ target: { kind: "contribution", id: UUID1 }, investigation_id: UUID2 }),
    { kind: "investigation", id: UUID2, viaInvestigation: true },
  );
  assert.equal(
    moderationActionTargetForRequest({ target: { kind: "moderation_action", id: UUID1 }, investigation_id: UUID2 }),
    null,
  );
});

test("validation helpers enforce trimmed notes and future UTC ends_at timestamps", () => {
  assert.equal(validateAdminNote("   ").ok, false);
  assert.deepEqual(validateAdminNote("  Valid note  "), { ok: true, value: "Valid note" });

  const nowMs = Date.parse("2026-12-02T12:00:00Z");
  assert.deepEqual(validateFutureEndsAt("", nowMs), { ok: true, value: null });
  assert.equal(validateFutureEndsAt("2026-12-02T11:00:00Z", nowMs).ok, false);
  const future = validateFutureEndsAt("2026-12-03T12:00:00Z", nowMs);
  assert.equal(future.ok, true);
  if (future.ok) assert.equal(future.value, "2026-12-03T12:00:00.000Z");
});

test("withdrawCorrectionAsModerator reads current revision and machine_version_id before posting withdraw", async () => {
  const submitted: unknown[] = [];
  const api = {
    async getInvestigation() {
      return {
        investigation_id: UUID2,
        revision: 7,
        applied_revision: 7,
        update_pending: false,
        current_version: {
          version_record_id: UUID3,
          sequence: 2,
          created_at: NOW,
        },
        active_correction_ids: [UUID1],
        title: "Case",
        created_by: { handle: "citizen-author01" },
        locked: false,
        lock_action_id: null,
        following: false,
      };
    },
    async submitCorrection(_invId: string, body: unknown) {
      submitted.push(body);
      return { ok: true };
    },
  };

  const mockFetch: typeof fetch = async (input) => {
    assert.equal(String(input), `/api/workspace/investigations/${UUID2}/versions/${UUID3}`);
    return Response.json({ machine_version_id: "mv_live_007" });
  };

  await withdrawCorrectionAsModerator(
    api,
    async () => "tok",
    {
      investigationId: UUID2,
      correction: makeCorrection(),
      reason: "  Dispute overturned after review  ",
      idempotencyKey: "cor_fixed_test_key",
    },
    mockFetch,
    (s, d, r) => new CitizenApiError(s, d, r),
  );

  assert.deepEqual(submitted, [
    {
      action: "withdraw",
      target_version_record_id: UUID3,
      relationship_id: "rel_01",
      prior_correction_id: UUID1,
      reason: "Dispute overturned after review",
      expected_machine_version_id: "mv_live_007",
      expected_revision: 7,
      idempotency_key: "cor_fixed_test_key",
    },
  ]);
});
