"use server";

import { randomUUID } from "node:crypto";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import {
  demoError,
  getDemoVersion,
  INVITATION_RE,
  issueDemoInvitation,
  rejectDemoSuggestion,
  submitDemoContribution,
} from "@/lib/demo-api";
import { setReceiptToken } from "@/lib/cookies";
import { demoConfig, demoRole, endDemoSession, localDemoRequest, startDemoSession } from "@/lib/demo-session";
import { IDENTIFIER_RE, REQUEST_ID_RE, TOKEN_RE, UUID_RE } from "@/lib/ids";

const KEY_RE = /^[A-Za-z0-9_-]{8,128}$/;

export type ActionState = {
  status?: number;
  error?: string;
  nextKey?: string;
  invitation?: { token: string; expiresAt: string; evidenceRequestId: string | null };
};

function field(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === "string" ? value.replace(/\r\n?/g, "\n").trim() : "";
}

async function localWrite() {
  const config = await demoConfig();
  if (!config) {
    return demoError(404);
  }
  if (!(await localDemoRequest(config, true))) {
    return demoError(403, "Open the demo directly at its configured loopback address.");
  }
  return { ok: true as const, config };
}

export async function signIn(_previous: ActionState, form: FormData): Promise<ActionState> {
  const local = await localWrite();
  if (!local.ok) {
    return local;
  }
  const code = field(form, "access_code");
  if (!TOKEN_RE.test(code) || !(await startDemoSession(local.config, code))) {
    return demoError(401, "That local operator code is invalid.");
  }
  redirect("/demo");
}

export async function signOut(): Promise<void> {
  const local = await localWrite();
  if (local.ok) {
    await endDemoSession();
  }
  redirect("/demo");
}

export async function invite(_previous: ActionState, form: FormData): Promise<ActionState> {
  const local = await localWrite();
  if (!local.ok) {
    return local;
  }
  const role = await demoRole(local.config);
  if (role !== "manager") {
    return demoError(role ? 403 : 401);
  }

  const requestId = field(form, "evidence_request_id");
  if (requestId && !REQUEST_ID_RE.test(requestId)) {
    return demoError(422, "Choose an open evidence request from the latest publication.");
  }

  const result = await issueDemoInvitation(
    local.config,
    local.config.bundle.principals.manager.credential,
    randomUUID(),
    requestId || undefined
  );
  return result.ok ? { invitation: result.data } : result;
}

export async function contribute(_previous: ActionState, form: FormData): Promise<ActionState> {
  const local = await localWrite();
  if (!local.ok) {
    return local;
  }

  const token = field(form, "invitation");
  const url = field(form, "submitted_url");
  const note = field(form, "note");
  const key = field(form, "idempotency_key");
  const requestId = field(form, "evidence_request_id");

  if (!INVITATION_RE.test(token)) {
    return demoError(401, "Enter a valid development invitation from the manager.");
  }
  if (!/^https?:\/\//i.test(url) || url.length > 2048 || Array.from(note).length > 2000 ||
      !KEY_RE.test(key) || (requestId !== "" && !REQUEST_ID_RE.test(requestId))) {
    return demoError(422);
  }

  const result = await submitDemoContribution(
    local.config,
    token,
    url,
    note,
    key,
    requestId || undefined
  );
  if (!result.ok) {
    return result.status === 409 ? { ...result, nextKey: randomUUID() } : result;
  }

  await setReceiptToken(result.data.id, result.data.token);
  redirect(`/receipts/${result.data.id}`);
}

export async function rejectSuggestion(_previous: ActionState, form: FormData): Promise<ActionState> {
  const local = await localWrite();
  if (!local.ok) {
    return local;
  }
  const role = await demoRole(local.config);
  if (role !== "reviewer") {
    return demoError(role ? 403 : 401);
  }

  const recordId = field(form, "record_id");
  const machineVersionId = field(form, "machine_version_id");
  const relationshipId = field(form, "relationship_id");
  const submittedRevision = field(form, "revision");
  const revision = Number(submittedRevision);
  const reason = field(form, "reason");
  const key = field(form, "idempotency_key");
  if (
    !UUID_RE.test(recordId) || !IDENTIFIER_RE.test(machineVersionId) ||
    !IDENTIFIER_RE.test(relationshipId) || !/^\d+$/.test(submittedRevision) ||
    !Number.isSafeInteger(revision) || !reason || Array.from(reason).length > 2000 ||
    !KEY_RE.test(key)
  ) {
    return demoError(422, "Choose a machine suggestion and enter a reason of up to 2,000 characters.");
  }

  const token = local.config.bundle.principals.reviewer.credential;
  const target = await getDemoVersion(local.config, token, recordId);
  if (!target.ok) {
    return target;
  }
  const index = target.data.relationshipIds.indexOf(relationshipId);
  if (target.data.dossier.version.relationships[index]?.basis !== "machine_inferred") {
    return demoError(422, "Choose a machine suggestion from the selected version.");
  }

  const result = await rejectDemoSuggestion(local.config, token, {
    recordId, machineVersionId, relationshipId, revision, reason, key,
  });
  if (!result.ok) {
    return result;
  }

  revalidatePath("/demo");
  redirect("/demo#corrections");
}
