import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = resolve(HERE, "../../../../..");
const PROJECT_ID = process.env.CIVISCOPE_INT_PROJECT_ID ?? "demo-civiscope";
const AUTH_PORT = Number(process.env.CIVISCOPE_INT_AUTH_PORT ?? "19199");
const API_PORT = Number(process.env.CIVISCOPE_INT_API_PORT ?? "18888");
const WEB_PORT = Number(process.env.CIVISCOPE_INT_WEB_PORT ?? "13108");
const AUTH_URL = `http://127.0.0.1:${AUTH_PORT}`;
const API_URL = `http://127.0.0.1:${API_PORT}`;
const WEB_URL = `http://127.0.0.1:${WEB_PORT}`;
const DB_URL =
  process.env.CIVISCOPE_INT_DB_URL ??
  "postgresql://civiscope:int-placeholder@127.0.0.1:55119/civiscope_int";

const FIREBASE_TOOLS_SPEC = "firebase-tools@15.37.0";
const testAddress = (local) => [local, "example.invalid"].join("@");
const CITIZEN_EMAIL = testAddress("live-citizen-a");
const CITIZEN_PASS = "Civiscope#2026A";
const ADMIN_EMAIL = testAddress("live-admin-1");
const ADMIN_PASS = "Civiscope#2026Admin";

const tempDir = mkdtempSync(join(tmpdir(), "civiscope-live-emu-"));
const metaFile = join(tempDir, "live_meta.json");
writeFileSync(
  join(tempDir, "firebase.json"),
  JSON.stringify({ emulators: { auth: { host: "127.0.0.1", port: AUTH_PORT } } }),
);

async function waitForUrl(url, timeoutMs = 45_000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(url);
      if (res.status < 500) return;
    } catch {
      // retry
    }
    await delay(300);
  }
  throw new Error(`Timed out waiting for ${url}`);
}

async function getOobCode(email, requestType) {
  for (let i = 0; i < 30; i++) {
    const res = await fetch(`${AUTH_URL}/emulator/v1/projects/${PROJECT_ID}/oobCodes`);
    const data = await res.json();
    const match = (data.oobCodes ?? [])
      .filter((item) => item.email?.toLowerCase() === email.toLowerCase() && item.requestType === requestType)
      .at(-1);
    if (match?.oobCode) return match.oobCode;
    await delay(200);
  }
  throw new Error(`No ${requestType} oobCode found for ${email}`);
}

async function createVerifiedEmulatorUser(email, password) {
  const signUp = await fetch(
    `${AUTH_URL}/identitytoolkit.googleapis.com/v1/accounts:signUp?key=demo-civiscope-api-key`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password, returnSecureToken: true }),
    },
  );
  assert.equal(signUp.status, 200, await signUp.clone().text());
  const created = await signUp.json();

  const sendVerify = await fetch(
    `${AUTH_URL}/identitytoolkit.googleapis.com/v1/accounts:sendOobCode?key=demo-civiscope-api-key`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ requestType: "VERIFY_EMAIL", idToken: created.idToken }),
    },
  );
  assert.equal(sendVerify.status, 200, await sendVerify.clone().text());
  const code = await getOobCode(email, "VERIFY_EMAIL");

  const apply = await fetch(
    `${AUTH_URL}/identitytoolkit.googleapis.com/v1/accounts:update?key=demo-civiscope-api-key`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ oobCode: code }),
    },
  );
  assert.equal(apply.status, 200, await apply.clone().text());

  const signIn = await fetch(
    `${AUTH_URL}/identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key=demo-civiscope-api-key`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password, returnSecureToken: true }),
    },
  );
  assert.equal(signIn.status, 200, await signIn.clone().text());
  return await signIn.json();
}

async function apiJson(path, { method = "GET", token, body } = {}) {
  const headers = { Authorization: `Bearer ${token}`, Accept: "application/json", Origin: WEB_URL };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(`${WEB_URL}/api/workspace${path}`, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const text = await res.text();
  return { status: res.status, json: text ? JSON.parse(text) : null };
}

let emulatorProc;
let apiProc;
let webProc;
let browser;

try {
  emulatorProc = spawn(
    "npx",
    ["--yes", FIREBASE_TOOLS_SPEC, "emulators:start", "--only", "auth", "--project", PROJECT_ID],
    { cwd: tempDir, stdio: "pipe" },
  );
  await waitForUrl(`${AUTH_URL}/emulator/v1/projects/${PROJECT_ID}/oobCodes`, 60_000);
  console.log("1. Firebase Auth Emulator ready");

  const adminAuth = await createVerifiedEmulatorUser(ADMIN_EMAIL, ADMIN_PASS);
  const adminUid = adminAuth.localId;

  apiProc = spawn(
    "uv",
    ["run", "--locked", "--extra", "hosted", "python", join(HERE, "run_api.py")],
    {
      cwd: join(REPO_ROOT, "apps/api"),
      env: {
        ...process.env,
        CIVISCOPE_ALLOW_DISPOSABLE_DB: "1",
        CIVISCOPE_INT_DB_URL: DB_URL,
        CIVISCOPE_INT_AUTH_URL: AUTH_URL,
        CIVISCOPE_INT_META_FILE: metaFile,
        CIVISCOPE_INT_ADMIN_UID: adminUid,
        CIVISCOPE_INT_API_PORT: String(API_PORT),
        CIVISCOPE_INT_PROJECT_ID: PROJECT_ID,
      },
      stdio: ["ignore", "pipe", "pipe"],
    },
  );
  apiProc.stdout.on("data", (d) => process.stdout.write(`[api] ${d}`));
  apiProc.stderr.on("data", (d) => process.stderr.write(`[api-err] ${d}`));
  await waitForUrl(`${API_URL}/healthz`, 60_000);
  const meta = JSON.parse(readFileSync(metaFile, "utf8"));
  console.log("2. Integrated API ready:", meta.investigation_id);

  webProc = spawn(
    "corepack",
    ["pnpm", "exec", "next", "start", "hosted", "--hostname", "127.0.0.1", "--port", String(WEB_PORT)],
    {
      cwd: join(REPO_ROOT, "apps/web"),
      env: {
        ...process.env,
        HOSTED_CITIZEN_ENABLED: "true",
        HOSTED_PASSWORD_AUTH_ENABLED: "true",
        HOSTED_REGISTRATION_ENABLED: "true",
        HOSTED_FIREBASE_AUTH_EMULATOR_URL: AUTH_URL,
        HOSTED_CITIZEN_DEV_API_ORIGIN: API_URL,
        HOSTED_WEB_ORIGIN: WEB_URL,
        HOSTED_FIREBASE_PROJECT_ID: PROJECT_ID,
      },
      stdio: "pipe",
    },
  );
  await waitForUrl(`${WEB_URL}/healthz`, 30_000);
  console.log("3. Next.js hosted app ready");

  browser = await chromium.launch();
  const pageErrors = [];

  // Citizen registration, verification, and authorization
  const citizenCtx = await browser.newContext();
  const citizenPage = await citizenCtx.newPage();
  citizenPage.on("pageerror", (e) => pageErrors.push(`citizen: ${e.message}`));

  await citizenPage.goto(`${WEB_URL}/register`);
  await citizenPage.selectOption("#reg-locale", "fr");
  await citizenPage.getByLabel(/I accept the Civiscope citizen participation terms/).check();
  await citizenPage.fill("#reg-email", CITIZEN_EMAIL);
  await citizenPage.fill("#reg-password", CITIZEN_PASS);
  await citizenPage.fill("#reg-confirm", CITIZEN_PASS);
  await citizenPage.getByRole("button", { name: "Create citizen account" }).click();
  await citizenPage.getByRole("heading", { name: "Verify your email address" }).waitFor();

  const verifyCode = await getOobCode(CITIZEN_EMAIL, "VERIFY_EMAIL");
  await citizenPage.goto(`${WEB_URL}/account/action?mode=verifyEmail&oobCode=${encodeURIComponent(verifyCode)}`);
  await citizenPage.getByRole("heading", { name: "Email address verified" }).waitFor();

  await citizenPage.getByRole("link", { name: "Open citizen dashboard" }).click();
  await citizenPage.waitForURL("**/dashboard");
  await citizenPage.getByRole("heading", { name: "Complete your Civiscope citizen registration" }).waitFor();
  await citizenPage.selectOption("#dash-reg-locale", "fr");
  await citizenPage.getByLabel(/I accept the Civiscope citizen participation terms/).check();
  await citizenPage.getByRole("button", { name: "Complete registration" }).click();
  await citizenPage.getByText("Locale: fr").waitFor();

  await citizenPage.goto(`${WEB_URL}/admin`);
  await citizenPage.getByRole("heading", { name: "Administrator access required" }).waitFor();
  await citizenPage.goto(`${WEB_URL}/dashboard`);
  await citizenPage.getByText("Locale: fr").waitFor();

  const citizenSignIn = await fetch(
    `${AUTH_URL}/identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key=demo-civiscope-api-key`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: CITIZEN_EMAIL, password: CITIZEN_PASS, returnSecureToken: true }),
    },
  );
  const citizenToken = (await citizenSignIn.json()).idToken;
  const adminToken = adminAuth.idToken;

  // Create real reject and withdraw corrections
  const c1 = await apiJson(`/investigations/${meta.investigation_id}/corrections`, {
    method: "POST",
    token: citizenToken,
    body: {
      action: "reject",
      target_version_record_id: meta.version_record_id,
      relationship_id: meta.relationship_ids[0],
      reason: "Machine link conflates two separate events",
      expected_machine_version_id: meta.machine_version_id,
      expected_revision: meta.revision,
      idempotency_key: "live_corr_reject_01",
    },
  });
  assert.equal(c1.status, 202, JSON.stringify(c1));
  const rejectCorrId = c1.json.correction.correction_id;

  const c2 = await apiJson(`/investigations/${meta.investigation_id}/corrections`, {
    method: "POST",
    token: citizenToken,
    body: {
      action: "reject",
      target_version_record_id: meta.version_record_id,
      relationship_id: meta.relationship_ids[1],
      reason: "Initial concern on second relationship",
      expected_machine_version_id: meta.machine_version_id,
      expected_revision: c1.json.correction.accepted_revision,
      idempotency_key: "live_corr_reject_02",
    },
  });
  assert.equal(c2.status, 202, JSON.stringify(c2));

  const c2Withdraw = await apiJson(`/investigations/${meta.investigation_id}/corrections`, {
    method: "POST",
    token: citizenToken,
    body: {
      action: "withdraw",
      target_version_record_id: meta.version_record_id,
      relationship_id: meta.relationship_ids[1],
      prior_correction_id: c2.json.correction.correction_id,
      reason: "Withdrawing after checking primary source",
      expected_machine_version_id: meta.machine_version_id,
      expected_revision: c2.json.correction.accepted_revision,
      idempotency_key: "live_corr_withdraw_02",
    },
  });
  assert.equal(c2Withdraw.status, 202, JSON.stringify(c2Withdraw));
  const withdrawCorrId = c2Withdraw.json.correction.correction_id;

  // Inspect corrections: readable labels, withdrawal gating, 422 passthrough, live dispute + refresh
  await citizenPage.getByRole("tab", { name: /Explore/ }).click();
  await citizenPage.getByRole("button", { name: "Inspect corrections & comments" }).click();
  await citizenPage.getByText("Machine link conflates two separate events").waitFor();
  await citizenPage.getByText("Withdrawing after checking primary source").waitFor();

  const rejectCard = citizenPage.locator("li.citizen-card", {
    hasText: "Machine link conflates two separate events",
  });
  const withdrawCard = citizenPage.locator("li.citizen-card", {
    hasText: "Withdrawing after checking primary source",
  });
  await rejectCard.getByText("Rejection", { exact: true }).waitFor();
  await withdrawCard.getByText("Withdrawal", { exact: true }).waitFor();
  assert.equal(await rejectCard.getByRole("button", { name: "Dispute correction" }).count(), 1);
  assert.equal(await withdrawCard.getByRole("button", { name: "Dispute correction" }).count(), 0);
  assert.equal(await withdrawCard.getByRole("button", { name: "Flag correction" }).count(), 1);

  const withdrawDispute422 = await apiJson("/moderation-requests", {
    method: "POST",
    token: citizenToken,
    body: {
      kind: "dispute",
      target: { kind: "correction", id: withdrawCorrId },
      reason_code: "wrong_correction",
      idempotency_key: "live_withdraw_422_01",
    },
  });
  assert.equal(withdrawDispute422.status, 422);
  assert.equal(withdrawDispute422.json.detail, "Withdrawal corrections cannot be disputed");

  await rejectCard.getByRole("button", { name: "Dispute correction" }).click();
  await rejectCard.getByRole("button", { name: "Submit dispute" }).click();
  await citizenPage.getByText(/Dispute submitted/).waitFor();
  assert.equal(await rejectCard.getByRole("button", { name: "Submit dispute" }).count(), 0);
  await rejectCard.getByText("Disputed", { exact: true }).waitFor();

  const flagKey = "live_flag_withdraw_replay_01";
  const flagRes = await apiJson("/moderation-requests", {
    method: "POST",
    token: citizenToken,
    body: {
      kind: "flag",
      target: { kind: "correction", id: withdrawCorrId },
      reason_code: "other",
      note: "Checking withdrawal flag workflow",
      idempotency_key: flagKey,
    },
  });
  assert.equal(flagRes.status, 201, JSON.stringify(flagRes));
  assert.equal(flagRes.json.state, "open");

  // Admin session: nullable locale default, /admin tabs, dismiss flag, replay check
  const adminCtx = await browser.newContext();
  const adminPage = await adminCtx.newPage();
  adminPage.on("pageerror", (e) => pageErrors.push(`admin: ${e.message}`));

  await adminPage.goto(`${WEB_URL}/login`);
  await adminPage.fill("#login-email", ADMIN_EMAIL);
  await adminPage.fill("#login-password", ADMIN_PASS);
  await adminPage.getByRole("button", { name: "Sign in with email" }).click();
  await adminPage.waitForURL("**/dashboard");
  await adminPage.getByText("Locale: en").waitFor();

  await adminPage.goto(`${WEB_URL}/admin`);
  await adminPage.getByRole("heading", { name: "Civiscope platform operations" }).waitFor();
  await adminPage.getByText("@citizen-admin001").first().waitFor();

  await adminPage.getByRole("tab", { name: "Moderation queue" }).click();
  const flagItem = adminPage.locator("li.citizen-card", {
    hasText: "Checking withdrawal flag workflow",
  });
  await flagItem.waitFor();
  await flagItem.getByRole("button", { name: "Resolve request" }).click();
  const flagResolveForm = flagItem.getByRole("form", { name: "Resolve moderation request" });
  await flagResolveForm.locator("select").selectOption("dismissed");
  await flagResolveForm.locator("textarea").fill("Dismissed during live acceptance check");
  await flagResolveForm.getByRole("checkbox").check();
  await flagResolveForm.getByRole("button", { name: "Confirm resolution" }).click();
  await adminPage.getByText(/resolved as dismissed/i).waitFor();

  // Exercise P0 admin UI controls live:
  // 1) Active-correction dispute resolution journey (409 -> withdraw active correction -> overturn)
  const corrDisputeItem = adminPage.locator("li.citizen-card", {
    hasText: "Machine link conflates two separate events",
  });
  await corrDisputeItem.waitFor();
  await corrDisputeItem.getByRole("button", { name: "Resolve request" }).click();
  const disputeResolveForm = corrDisputeItem.getByRole("form", { name: "Resolve moderation request" });
  await disputeResolveForm.locator("select").selectOption("overturned");
  await disputeResolveForm.locator("textarea").fill("Attempting overturn before withdrawal");
  await disputeResolveForm.getByRole("checkbox").check();
  await disputeResolveForm.getByRole("button", { name: "Confirm resolution" }).click();
  await adminPage.getByText("Withdraw the active correction first before resolving this dispute as overturned.").waitFor();
  const disputeWorkflow = corrDisputeItem.locator("[aria-label='Correction dispute workflow']");
  await disputeWorkflow.locator("textarea").fill("Withdrawing disputed correction in live acceptance");
  await disputeWorkflow.getByRole("checkbox").check();
  await disputeWorkflow.getByRole("button", { name: "Withdraw active correction" }).click();
  await adminPage.getByText(/Withdrew active correction/).waitFor();
  await disputeWorkflow.getByRole("button", { name: "Resolve as overturned" }).click();
  await disputeResolveForm.locator("textarea").fill("Overturned after withdrawing active correction");
  await disputeResolveForm.getByRole("checkbox").check();
  await disputeResolveForm.getByRole("button", { name: "Confirm resolution" }).click();
  await adminPage.getByText(/resolved as overturned/i).waitFor();

  // 2) Account inspect, suspend with reason/note/confirm, active restriction view, and lift suspension
  await adminPage.getByRole("tab", { name: "Accounts" }).click();
  const citizenRow = adminPage.locator("tr", { hasText: "self_service" }).first();
  await citizenRow.waitFor();
  await citizenRow.getByRole("button", { name: "Inspect" }).click();
  const accountDetail = adminPage.getByRole("region", { name: "Account details" });
  await accountDetail.getByText("No active restrictions on this account.").waitFor();
  await citizenRow.getByRole("button", { name: "Suspend" }).click();
  const suspendForm = adminPage.getByRole("form", { name: "Suspend account" });
  await suspendForm.locator("#suspend-reason-code").selectOption("abuse");
  await suspendForm.locator("#suspend-note").fill("Temporary suspension for live acceptance");
  await suspendForm.getByRole("checkbox").check();
  await suspendForm.getByRole("button", { name: "Confirm suspension" }).click();
  await adminPage.getByText(/Suspended @citizen-/).waitFor();
  await accountDetail.getByText("Active restrictions (1)").waitFor();
  await accountDetail.getByRole("button", { name: "Lift suspension" }).click();
  const liftForm = adminPage.getByRole("form", { name: "Lift suspension" });
  await liftForm.locator("#lift-note").fill("Lifted after live acceptance check");
  await liftForm.getByRole("checkbox").check();
  await liftForm.getByRole("button", { name: "Confirm lift" }).click();
  await adminPage.getByText(/Lifted suspension for @citizen-/).waitFor();
  await accountDetail.getByText("Active restrictions (0)").waitFor();

  // 3) Lock and unlock investigation, hide and restore correction via UI
  await adminPage.getByRole("tab", { name: "Investigations" }).click();
  await adminPage.getByText("Integrated synthetic dossier").first().waitFor();
  await adminPage.getByRole("button", { name: "Lock investigation" }).first().click();
  let uiModForm = adminPage.getByRole("form", { name: "Moderation action" });
  await uiModForm.locator("#mod-action-reason").selectOption("other");
  await uiModForm.locator("#mod-action-note").fill("Locked via P0 admin UI");
  await uiModForm.getByRole("checkbox").check();
  await uiModForm.getByRole("button", { name: "Confirm lock" }).click();
  await adminPage.getByText(/Lock recorded for investigation/).waitFor();

  await adminPage.getByRole("button", { name: "Unlock investigation" }).first().click();
  uiModForm = adminPage.getByRole("form", { name: "Moderation action", exact: true });
  await uiModForm.locator("#mod-action-note").fill("Unlocked via P0 admin UI");
  await uiModForm.getByRole("checkbox").check();
  await uiModForm.getByRole("button", { name: "Confirm unlock" }).click();
  await adminPage.getByText(/Unlock recorded for investigation/).waitFor();

  await adminPage.getByRole("button", { name: "Inspect content" }).first().click();
  const inspectedInv = adminPage.getByRole("region", { name: "Inspected investigation" });
  await inspectedInv.getByRole("button", { name: "Hide correction" }).first().click();
  uiModForm = adminPage.getByRole("form", { name: "Moderation action", exact: true });
  await uiModForm.locator("#mod-action-reason").selectOption("personal_data");
  await uiModForm.locator("#mod-action-note").fill("Hidden via P0 admin UI");
  await uiModForm.getByRole("checkbox").check();
  await uiModForm.getByRole("button", { name: "Confirm hide" }).click();
  await adminPage.getByText(/Hide recorded for correction/).waitFor();

  await adminPage.getByRole("tab", { name: "Moderation actions" }).click();
  const hiddenActionRow = adminPage.locator("li.citizen-activity-item", {
    hasText: "Hidden via P0 admin UI",
  });
  await hiddenActionRow.getByRole("button", { name: "Restore correction" }).click();
  uiModForm = adminPage.getByRole("form", { name: "Moderation action", exact: true });
  await uiModForm.locator("#mod-action-note").fill("Restored via P0 admin UI");
  await uiModForm.getByRole("checkbox").check();
  await uiModForm.getByRole("button", { name: "Confirm restore" }).click();
  await adminPage.getByText(/Restore recorded for correction/).waitFor();

  const replayRes = await apiJson("/moderation-requests", {
    method: "POST",
    token: citizenToken,
    body: {
      kind: "flag",
      target: { kind: "correction", id: withdrawCorrId },
      reason_code: "other",
      note: "Checking withdrawal flag workflow",
      idempotency_key: flagKey,
    },
  });
  assert.equal(replayRes.status, 201);
  assert.equal(replayRes.json.request_id, flagRes.json.request_id);
  assert.equal(replayRes.json.state, "open");

  await citizenPage.getByRole("tab", { name: /Activity & follows/ }).click();
  await citizenPage.getByText("dismissed", { exact: true }).first().waitFor();

  // Lock investigation -> verify admin tabs -> unlock before citizen submits (stale 404)
  const lockRes = await apiJson("/admin/moderation-actions", {
    method: "POST",
    token: adminToken,
    body: {
      target: { kind: "investigation", id: meta.investigation_id },
      action: "lock",
      reason_code: "other",
      note: "Temporary lock for integration check",
      request_id: null,
    },
  });
  assert.equal(lockRes.status, 201, JSON.stringify(lockRes));

  await adminPage.getByRole("tab", { name: "Moderation actions" }).click();
  await adminPage.getByText("Integrated synthetic dossier").first().waitFor();
  await adminPage.getByRole("tab", { name: "Audit trail" }).click();
  await adminPage.getByText("investigation.locked").first().waitFor();
  await adminPage.getByRole("tab", { name: "Platform pauses" }).click();
  await adminPage.getByText("registration", { exact: true }).waitFor();

  await citizenPage.getByRole("tab", { name: /Reviews & corrections/ }).click();
  await citizenPage.getByRole("button", { name: "Load corrections & comments" }).click();
  const invStatus = citizenPage.getByLabel("Investigation moderation status");
  await invStatus.getByText("Locked", { exact: true }).waitFor();
  await invStatus.getByRole("button", { name: "Dispute lock decision" }).click();
  await invStatus.getByRole("button", { name: "Submit dispute" }).waitFor();

  const unlockRes = await apiJson("/admin/moderation-actions", {
    method: "POST",
    token: adminToken,
    body: {
      target: { kind: "investigation", id: meta.investigation_id },
      action: "unlock",
      reason_code: "other",
      note: "Unlocked before dispute submit",
      request_id: null,
    },
  });
  assert.equal(unlockRes.status, 201, JSON.stringify(unlockRes));

  await invStatus.getByRole("button", { name: "Submit dispute" }).click();
  await citizenPage.getByText(/no longer active or cannot be disputed/i).waitFor();
  assert.equal(await invStatus.getByRole("button", { name: "Submit dispute" }).count(), 0);
  await invStatus.getByText("Open", { exact: true }).waitFor();

  // Hide correction before citizen submits flag (stale 404) -> discover hide action in Activity & dispute
  await rejectCard.getByRole("button", { name: "Flag correction" }).click();
  await rejectCard.getByRole("button", { name: "Submit flag" }).waitFor();

  const hideCorrRes = await apiJson("/admin/moderation-actions", {
    method: "POST",
    token: adminToken,
    body: {
      target: { kind: "correction", id: rejectCorrId },
      action: "hide",
      reason_code: "personal_data",
      note: "Hidden before citizen flag submit",
      request_id: null,
    },
  });
  assert.equal(hideCorrRes.status, 201, JSON.stringify(hideCorrRes));

  await rejectCard.getByRole("button", { name: "Submit flag" }).click();
  await citizenPage.getByText("This correction is no longer available to flag. Refreshing the investigation.").waitFor();
  assert.equal(await citizenPage.getByRole("button", { name: "Submit flag" }).count(), 0);
  await citizenPage.waitForFunction(
    () => !document.body.innerText.includes("Machine link conflates two separate events"),
  );

  await citizenPage.getByRole("tab", { name: /Activity & follows/ }).click();
  await citizenPage.getByRole("button", { name: "Dispute hide decision" }).first().click();
  await citizenPage.getByRole("button", { name: "Submit dispute" }).click();
  await citizenPage.getByText(/Dispute submitted/).waitFor();

  assert.deepEqual(pageErrors, [], `Unexpected browser page errors: ${pageErrors.join("; ")}`);
  console.log("PASS: Live browser acceptance against integrated API + disposable PostgreSQL 17");
} finally {
  if (browser) await browser.close();
  if (webProc) webProc.kill("SIGTERM");
  if (apiProc) apiProc.kill("SIGTERM");
  if (emulatorProc) emulatorProc.kill("SIGTERM");
  rmSync(tempDir, { recursive: true, force: true });
}
