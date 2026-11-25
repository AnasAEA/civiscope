import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { closeSync, mkdirSync, openSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const apiDir = fileURLToPath(new URL("../../api/", import.meta.url));
const webDir = fileURLToPath(new URL("../", import.meta.url));
const python = join(apiDir, ".venv/bin/python");
const { API_BASE_URL: api, CIVISCOPE_DEMO_ORIGIN: web,
  CIVISCOPE_DEMO_MANAGER_CODE: managerCode, CIVISCOPE_DEMO_REVIEWER_CODE: reviewerCode,
  CIVISCOPE_DEMO_BUNDLE: bundlePath, CIVISCOPE_DEMO_SCREENSHOTS: screenshots } = process.env;
assert(api && web && managerCode && reviewerCode && bundlePath && screenshots,
  "Load the demo environment and set CIVISCOPE_DEMO_SCREENSHOTS. See the citizen demo runbook.");
assert.equal(process.env.CHECKPOINT_ENVIRONMENT, "development");
assert.equal(process.env.RETRIEVAL_MODE, "bm25");
assert.equal(process.env.LIVE_PILOT_ENABLED, "false");
assert.equal(new URL(process.env.DATABASE_URL).hostname, "127.0.0.1");
assert([api, web].every((origin) => /^http:\/\/127\.0\.0\.1:\d+$/.test(origin)));
const bundle = JSON.parse(readFileSync(bundlePath, "utf8"));
const investigationPath = `${api}/investigations/${bundle.investigation_id}`;
const browserSecrets = [
  managerCode, reviewerCode, ...["manager", "reviewer"].map((role) => bundle.principals[role].credential),
];
mkdirSync(screenshots, { recursive: true });
const logs = [
  join(screenshots, "api.log"),
  join(screenshots, "web.log"),
];

function service(executable, args, cwd, log, env = process.env) {
  const fd = openSync(log, "a", 0o600);
  const child = spawn(executable, args, { cwd, env, stdio: ["ignore", fd, fd] });
  closeSync(fd);
  return child;
}

function launchApi(developmentIdentity) {
  return service(python, [
    "-m", "uvicorn", "civiscope_api.main:create_app", "--factory", "--host", "127.0.0.1",
    "--port", new URL(api).port, "--no-proxy-headers", "--no-access-log",
  ], apiDir, logs[0], { ...process.env, DEVELOPMENT_IDENTITY_ENABLED: String(developmentIdentity) });
}

async function stop(child) {
  if (child && child.exitCode === null && child.signalCode === null) {
    await new Promise((resolve) => {
      child.once("exit", resolve);
      child.kill();
    });
  }
}

async function ready(url, child) {
  for (let attempt = 0; attempt < 80; attempt += 1) {
    assert.equal(child.exitCode, null, "A demo service exited. See the logs.");
    const response = await fetch(url, { signal: AbortSignal.timeout(500) }).catch(() => null);
    if (response?.ok) return;
    await delay(250);
  }
  assert.fail("The demo service did not start. See the logs.");
}

function work(count) {
  for (let step = 0; step < count; step += 1) {
    const result = spawnSync(python, ["-m", "civiscope_api.worker", "--once"], {
      cwd: apiDir, env: process.env, encoding: "utf8", timeout: 30_000,
    });
    assert.equal(result.status, 0, "The real worker failed.");
  }
}

const responses = [];
const scriptErrors = [];
async function openTab(context) {
  const page = await context.newPage();
  page.on("pageerror", () => scriptErrors.push("Unexpected browser script error"));
  page.on("response", (response) => {
    if (response.url().startsWith(web) && response.ok() &&
        /text|javascript|json/.test(response.headers()["content-type"] ?? "")) {
      responses.push(response.text().then((body) =>
        browserSecrets.some((secret) => body.includes(secret))
      ).catch(() => false));
    }
  });
  return page;
}

async function visible(locator) {
  await locator.waitFor({ state: "visible", timeout: 10_000 });
}

async function signIn(page, code) {
  await page.goto(web + "/demo");
  await page.getByLabel("Local operator code").fill(code);
  await page.getByRole("button", { name: "Open investigation" }).click();
}

async function check(page) {
  await page.getByRole("button", { name: "Check for updates" }).click();
}

async function error(page, status, text) {
  const alert = page.locator(`[role="alert"][data-error-status="${status}"]`);
  await visible(alert);
  assert.match(await alert.innerText(), text);
}

async function shot(page, name, options = {}) {
  await page.screenshot({ path: join(screenshots, name), animations: "disabled", ...options });
}

async function readRequests(recordId) {
  const path = recordId ? `/versions/${recordId}/evidence-requests` : "/evidence-requests";
  const response = await fetch(investigationPath + path, {
    headers: { Authorization: `Bearer ${bundle.principals.manager.credential}` },
  });
  assert.equal(response.status, 200);
  return response.json();
}

let backend;
let frontend;
let browser;
try {
  backend = launchApi(true);
  frontend = service(process.execPath, [
    "node_modules/next/dist/bin/next", "start", "--hostname", "127.0.0.1",
    "--port", new URL(web).port,
  ], webDir, logs[1]);
  await Promise.all([ready(api + "/ready", backend), ready(web + "/", frontend)]);
  browser = await chromium.launch(process.env.CIVISCOPE_BROWSER_CHANNEL
    ? { channel: process.env.CIVISCOPE_BROWSER_CHANNEL } : {});
  const managerContext = await browser.newContext({ viewport: { width: 1200, height: 1100 } });
  const reviewerContext = await browser.newContext({ viewport: { width: 1200, height: 1100 } });
  const citizenContext = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true });
  const manager = await openTab(managerContext);
  const reviewer = await openTab(reviewerContext);
  const citizen = await openTab(citizenContext);

  await signIn(manager, "0".repeat(64));
  await error(manager, 401, /operator code is invalid/);
  await manager.getByLabel("Local operator code").fill(managerCode);
  await manager.getByLabel("Local operator code").press("Enter");
  await visible(manager.getByRole("heading", { name: "Waiting for the first publication" }));
  work(2);
  await visible(manager.getByRole("heading", { name: "V1 published" }));
  assert.match(await manager.locator("[data-section=dossier-summary]").innerText(), /6 pages/);
  await shot(manager, "01-v1.png");

  const evidence = manager.getByRole("region", { name: "Evidence needed" });
  const requestCard = (section, title) => section.getByRole("article").filter({
    has: manager.getByRole("heading", { name: title, exact: true }),
  });
  const dateTitle = "Find where this passage was first published";
  const corrTitle = "Find an independently sourced account";
  const inaccTitle = "Find a readable copy of a page on premium.eco-lanceur.example";
  const dateRequest = requestCard(evidence, dateTitle);
  const corroboration = requestCard(evidence, corrTitle);

  await visible(dateRequest.getByText("Gap open", { exact: true }));
  await visible(corroboration.getByText("Gap open", { exact: true }));
  assert.equal(await dateRequest.getByText("Candidate evidence received").count(), 0);
  assert.equal(await corroboration.getByText("Candidate evidence received").count(), 0);
  const dateRequestId = await dateRequest.getAttribute("data-request-id");
  const corrRequestId = await corroboration.getAttribute("data-request-id");
  assert.match(dateRequestId ?? "", /^erq_[0-9a-f]{32}$/);
  assert.match(corrRequestId ?? "", /^erq_[0-9a-f]{32}$/);
  await evidence.screenshot({ path: join(screenshots, "07-evidence-v1.png"), animations: "disabled" });

  await manager.setViewportSize({ width: 390, height: 844 });
  assert(await manager.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    "The evidence requests overflow the mobile viewport.");
  await dateRequest.screenshot({ path: join(screenshots, "08-evidence-mobile.png"), animations: "disabled" });
  const archiveLink = dateRequest.getByRole("link", { name: /archives\.eco-lanceur\.example/ });
  const lastDateLink = dateRequest.locator("ul a").last();
  await lastDateLink.focus();
  await manager.keyboard.press("Tab");
  const dateAction = dateRequest.getByRole("link", { name: `Contribute a source for “${dateTitle}”` });
  assert(await dateAction.evaluate((link) => link === document.activeElement));
  const dateContextPath = await dateAction.getAttribute("href");
  await manager.keyboard.press("Enter");
  await visible(manager.getByRole("heading", { name: dateTitle }));
  assert.equal(await manager.getByLabel("Contributor note").inputValue(), dateTitle);
  assert.equal(await manager.getByLabel("Source URL").inputValue(), "");
  await manager.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
  await shot(manager, "11-contextual-contribution.png", { fullPage: true });

  await manager.setViewportSize({ width: 1200, height: 1100 });
  await manager.goto(web + "/demo");
  await archiveLink.click();
  await visible(manager.locator("[data-section=evidence-reader]"));
  await visible(manager.locator("mark#evidence-highlight"));
  await manager.goto(web + "/demo");

  await signIn(reviewer, reviewerCode);
  await visible(reviewer.getByText("Local reviewer", { exact: true }));
  const v1 = await manager.getByRole("link", { name: "Open V1", exact: true }).getAttribute("href");
  const v1Requests = await readRequests(v1.split("/").at(-1));
  await citizen.goto(web + v1);
  await citizen.waitForURL(web + "/demo");
  await visible(citizen.getByLabel("Local operator code"));
  assert.equal(await citizen.getByRole("heading", { name: "Investigation dossier" }).count(), 0);
  assert.equal(await citizen.getByRole("heading", { name: "Evidence needed" }).count(), 0);
  await citizen.goto(web + dateContextPath);
  assert.equal(await citizen.getByRole("heading", { name: dateTitle }).count(), 0);
  assert.equal(await citizen.getByLabel("Contributor note").inputValue(), "");
  await citizen.goto(web + "/demo");

  const stale = await openTab(reviewerContext);
  await stale.goto(web + "/demo");
  await stale.getByText("Reject a machine suggestion in V1", { exact: true }).click();
  await stale.getByLabel("Machine suggestion", { exact: true }).selectOption({ index: 1 });
  await stale.getByLabel("Reason for rejection").fill("Review submitted against the earlier version.");

  // Manager binds corrRequestId when issuing the invitation for V2.
  await manager.getByLabel("Evidence request").selectOption(corrRequestId);
  await manager.getByRole("button", { name: "Issue invitation" }).click();
  const issued = manager.getByLabel("Invitation for the second citizen");
  await visible(issued);
  const invitation = await issued.inputValue();
  assert.match(invitation, /^inv_[A-Za-z0-9_-]{43}$/);
  const forbidden = await citizenContext.request.get(investigationPath, {
    headers: { Authorization: `Bearer ${invitation}` },
  });
  assert.equal(forbidden.status(), 403);
  const forbiddenRequests = await citizenContext.request.get(`${investigationPath}/evidence-requests`, {
    headers: { Authorization: `Bearer ${invitation}` },
  });
  assert.equal(forbiddenRequests.status(), 403);
  // Drop the one-time invitation from the manager view before taking more screenshots.
  await manager.reload();

  await citizen.getByRole("link", { name: "I have a contribution invitation" }).click();
  await visible(citizen.getByRole("heading", { name: "Contribute a source" }));
  assert(await citizen.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    "The contribution form overflows the mobile viewport.");
  const inviteField = citizen.getByLabel("Development invitation");
  await inviteField.focus();
  await citizen.keyboard.press("Tab");
  assert(await citizen.getByLabel("Source URL").evaluate((field) => field === document.activeElement));
  await inviteField.fill("inv_" + "A".repeat(43));
  await citizen.getByRole("button", { name: "Submit source" }).click();
  await error(citizen, 401, /invitation is invalid or expired/);

  const url = citizen.getByLabel("Source URL");
  const registered = await url.inputValue();
  await inviteField.fill(invitation);
  await url.fill("https://example.org/unregistered");
  await citizen.getByRole("button", { name: "Submit source" }).click();
  await error(citizen, 422, /outside .* synthetic source collection/);

  // Citizen submits without specifying evidence_request_id and inherits corrRequestId from the invitation.
  await citizen.reload();
  await inviteField.fill(invitation);
  await url.fill(registered);
  await citizen.getByLabel("Contributor note").fill("I found this English-language version of the story.");
  await citizen.evaluate(() => {
    document.activeElement.blur();
    window.scrollTo({ top: 0, behavior: "instant" });
  });
  await shot(citizen, "02-contribution.png", { fullPage: true });
  await citizen.getByRole("button", { name: "Submit source" }).click();
  await citizen.waitForURL(/\/receipts\/[0-9a-f-]+$/);
  await visible(citizen.locator("[data-receipt-status=queued]"));

  await check(manager);
  await visible(manager.getByText("V1 remains current while the worker processes the update."));
  await visible(corroboration.getByText("Gap open", { exact: true }));
  assert.equal(await corroboration.getByText("Candidate evidence received").count(), 0);
  assert.equal(await manager.getByRole("link", { name: "Open V2", exact: true }).count(), 0);
  await shot(manager, "03-processing.png");

  const bounded = await openTab(managerContext);
  await bounded.clock.install();
  await bounded.goto(web + "/demo");
  await visible(bounded.getByText("Processing an accepted update"));
  await bounded.clock.fastForward(46_000);
  await visible(bounded.getByText(/Automatic checks stopped after 45 seconds/));
  await bounded.close();

  work(2);
  await check(manager);
  await visible(manager.getByRole("heading", { name: "V2 published" }));
  assert.match(await manager.locator("[data-section=dossier-summary]").innerText(), /7 pages/);
  await visible(corroboration.getByRole("heading", { name: "Candidate evidence received" }));
  await visible(corroboration.locator("[data-section=candidate-evidence]").getByRole("link", { name: /Ecological Disaster: Toxic Blue Mud/ }));
  await visible(corroboration.getByText("Gap open", { exact: true }));
  await visible(dateRequest.getByText("Gap open", { exact: true }));
  assert.equal(await dateRequest.getByText("Candidate evidence received").count(), 0);
  await visible(evidence.locator('[data-request-change="candidate_received"]'));
  const v2BeforeRerun = await readRequests();
  const v2Requests = await readRequests(v2BeforeRerun.version_record_id);
  assert.equal(v2Requests.comparison.comparable, true);
  assert.equal(await evidence.getByText(/complete evidence request comparison/).count(), 0);
  await evidence.screenshot({ path: join(screenshots, "09-evidence-v2.png"), animations: "disabled" });

  await manager.getByRole("link", { name: "Compare V1 ↔ V2" }).click();
  await visible(manager.getByRole("heading", { name: "V1 ↔ V2 changes" }));
  await visible(manager.getByRole("link", { name: /Source added/ }));
  await visible(manager.getByText(/Relationship added\. Suggested topical similarity/));
  await manager.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
  await shot(manager, "04-v1-v2.png");
  await manager.setViewportSize({ width: 390, height: 844 });
  assert(await manager.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    "The version comparison overflows the mobile viewport.");
  await manager.setViewportSize({ width: 1200, height: 1100 });
  await manager.getByRole("link", { name: /Source added/ }).click();
  await visible(manager.locator("[data-section=evidence-reader]"));
  await visible(manager.locator(".reader-source-url").getByText(registered, { exact: true }));

  await stale.getByRole("button", { name: "Record rejection" }).click();
  await error(stale, 409, /investigation or submission changed/);

  // Re-submit the already-stored English source for the OTHER open request (dateTitle)
  // via the contextual page, where the form explicitly echoes evidence_request_id.
  // Verify immediate candidate visibility on /demo when applied_revision advances
  // without changing machine_version_id or creating V3 yet.
  await manager.goto(web + "/demo");
  const v2DateAction = dateRequest.getByRole("link", { name: `Contribute a source for “${dateTitle}”` });
  const v2DateContextPath = await v2DateAction.getAttribute("href");
  await v2DateAction.click();
  await manager.waitForURL(web + v2DateContextPath);
  await visible(manager.getByRole("heading", { name: dateTitle }));
  await manager.getByRole("button", { name: "Issue invitation" }).click();
  const dateIssued = manager.getByLabel("Invitation for the second citizen");
  await visible(dateIssued);
  const dateInvitation = await dateIssued.inputValue();
  await manager.getByLabel("Development invitation").fill(dateInvitation);
  await manager.getByLabel("Source URL").fill(registered);
  await manager.getByRole("button", { name: "Submit source" }).click();
  await manager.waitForURL(/\/receipts\/[0-9a-f-]+$/);
  await visible(manager.locator("[data-receipt-status=queued]"));
  await manager.goto(web + "/demo");
  const pendingRerun = manager.getByText("V2 remains current while the worker processes the update.");
  await visible(pendingRerun);
  assert.equal(await dateRequest.getByText("Candidate evidence received").count(), 0);

  await manager.getByLabel("Evidence request").selectOption(corrRequestId);
  await manager.getByRole("button", { name: "Issue invitation" }).click();
  await visible(issued);
  const pendingInvitation = await issued.inputValue();
  assert(/^inv_[A-Za-z0-9_-]{43}$/.test(pendingInvitation));
  await visible(pendingRerun);

  work(2);
  await pendingRerun.waitFor({ state: "hidden", timeout: 10_000 });
  await visible(manager.getByRole("heading", { name: "V2 published" }));
  assert.equal(await manager.getByRole("link", { name: "Open V3", exact: true }).count(), 0);
  await visible(dateRequest.getByRole("heading", { name: "Candidate evidence received" }));
  await visible(dateRequest.locator("[data-section=candidate-evidence]").getByRole("link", { name: /Ecological Disaster: Toxic Blue Mud/ }));
  await visible(dateRequest.getByText("Gap open", { exact: true }));
  const v2AfterRerun = await readRequests();
  assert(v2AfterRerun.applied_revision > v2BeforeRerun.applied_revision);
  assert.equal(v2AfterRerun.version_record_id, v2BeforeRerun.version_record_id);
  assert.equal(v2AfterRerun.machine_version_id, v2BeforeRerun.machine_version_id);
  assert(await issued.isVisible() && await issued.inputValue() === pendingInvitation,
    "The issued invitation must survive the automatic refresh after the applied revision advances.");

  // Historical V2 publication view uses GET /versions/{recordId}/evidence-requests and remains stable
  // (no candidate on dateRequest in the frozen V2 publication snapshot).
  await manager.getByRole("link", { name: "Open V2", exact: true }).click();
  await visible(manager.getByRole("heading", { name: "Boue bleue toxique · V2" }));
  const v2Snapshot = manager.getByRole("region", { name: "Evidence needed" });
  const v2SnapshotDate = v2Snapshot.getByRole("article").filter({
    has: manager.getByRole("heading", { name: dateTitle, exact: true }),
  });
  const v2SnapshotCorr = v2Snapshot.getByRole("article").filter({
    has: manager.getByRole("heading", { name: corrTitle, exact: true }),
  });
  await visible(v2SnapshotCorr.getByRole("heading", { name: "Candidate evidence received" }));
  assert.equal(await v2SnapshotDate.getByText("Candidate evidence received").count(), 0);
  const v2EvidenceText = await v2Snapshot.innerText();
  await manager.goto(web + "/demo");

  await reviewer.goto(web + "/demo");
  await reviewer.getByText("Reject a machine suggestion in V2", { exact: true }).click();
  const options = reviewer.getByLabel("Machine suggestion", { exact: true });
  const option = options.locator("option").filter({ hasText: /Ecological Disaster: Toxic Blue Mud/i });
  assert.equal(await option.count(), 1, "Expected one suggestion involving the contributed source.");
  const rejectedId = await option.getAttribute("value");
  await options.selectOption(rejectedId);
  const reason = "The excerpts cover the same topic but do not support this connection on their own.";
  await reviewer.getByLabel("Reason for rejection").fill(reason);

  const managerCookie = (await managerContext.cookies()).find((cookie) => cookie.name === "civiscope_demo_session");
  const reviewerCookie = (await reviewerContext.cookies()).find((cookie) => cookie.name === "civiscope_demo_session");
  assert(managerCookie?.httpOnly && reviewerCookie?.httpOnly);
  await reviewerContext.addCookies([managerCookie]);
  await reviewer.getByRole("button", { name: "Record rejection" }).click();
  await error(reviewer, 403, /local role does not have permission/);
  await reviewerContext.addCookies([reviewerCookie]);
  assert.equal(await options.inputValue(), rejectedId, "The failed review cleared the selected suggestion.");
  assert.equal(await reviewer.getByLabel("Reason for rejection").inputValue(), reason);
  await reviewer.getByRole("button", { name: "Record rejection" }).click();
  await visible(reviewer.getByText("Awaiting publication", { exact: true })).catch(async (failure) => {
    const alert = await reviewer.locator("[data-error-status]").first().textContent({ timeout: 500 }).catch(() => "");
    assert.fail(alert || failure.message);
  });
  await visible(reviewer.getByText("V2 remains current while the worker processes the update."));
  assert.equal(await reviewer.getByRole("link", { name: "Open V3", exact: true }).count(), 0);

  work(1);
  await visible(reviewer.getByRole("heading", { name: "V3 published" }));
  await visible(reviewer.getByText("Applied in V3", { exact: true }));
  await visible(reviewer.getByText(reason, { exact: true }));
  await reviewer.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
  await shot(reviewer, "05-v3.png");
  await reviewer.getByRole("link", { name: "Compare V2 ↔ V3" }).click();
  await visible(reviewer.getByText("All 7 source pages carry forward from V2."));
  await visible(reviewer.getByText(/Suggestion removed by reviewer correction/));
  await reviewer.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
  await shot(reviewer, "06-v2-v3.png");

  await reviewer.getByRole("link", { name: "Open V2 dossier" }).click();
  await visible(reviewer.getByRole("heading", { name: "Boue bleue toxique · V2" }));
  const v2Dossier = await reviewer.locator("[data-section=dossier-summary]").innerText();
  assert.match(v2Dossier, /7 pages/);
  await reviewer.getByRole("link", { name: "Open V1 dossier" }).click();
  await visible(reviewer.getByRole("heading", { name: "Boue bleue toxique · V1" }));
  assert.match(await reviewer.locator("[data-section=dossier-summary]").innerText(), /6 pages/);
  const v1Snapshot = reviewer.getByRole("region", { name: "Evidence needed" });
  await visible(v1Snapshot.getByRole("heading", { name: dateTitle }));
  assert.equal(await v1Snapshot.getByText("Candidate evidence received").count(), 0);
  assert.equal(await v1Snapshot.getByRole("link", { name: /Contribute a source/ }).count(), 0);

  // Stale V1 and V2 context links show unavailable request details once V3 is current.
  for (const staleContext of [dateContextPath, v2DateContextPath]) {
    await manager.goto(web + staleContext);
    await visible(manager.getByText("Request details are unavailable."));
    assert.equal(await manager.getByLabel("Contributor note").inputValue(), "");
  }
  await reviewer.locator('a[href*="start="]').first().click();
  await visible(reviewer.locator("mark#evidence-highlight"));

  const missingVersion = await reviewer.goto(web + "/demo/version/00000000-0000-0000-0000-000000000001");
  assert.equal(missingVersion.status(), 404);
  await visible(reviewer.getByRole("heading", { name: "Version unavailable" }));
  await visible(citizen.locator("[data-receipt-status=succeeded]"));
  const receipt = (await citizenContext.cookies()).find((cookie) => cookie.name.startsWith("civiscope_receipt_"));
  assert(receipt?.httpOnly);
  for (const restrictedPath of [
    `${investigationPath}/versions`,
    `${investigationPath}/evidence-requests`,
    `${investigationPath}/versions/${v1Requests.version_record_id}/evidence-requests`,
  ]) {
    const denied = await citizenContext.request.get(restrictedPath, {
      headers: { Authorization: `Bearer ${receipt.value}` },
    });
    assert.equal(denied.status(), 403);
  }
  await citizen.locator("[data-section=sources] a").first().click();
  await visible(citizen.locator("[data-section=evidence-reader]"));

  // Failed collection on the paywalled URL: private receipt shows failed (seed_unavailable) with
  // no stored sources, while the live investigation view shows the new inaccessible_document request
  // alongside the recorded not_collected candidate on dateRequest.
  await citizen.goto(web + "/demo/contribute");
  await inviteField.fill(dateInvitation);
  await url.fill("http://premium.eco-lanceur.example/source_cassee.html");
  await citizen.getByRole("button", { name: "Submit source" }).click();
  await citizen.waitForURL(/\/receipts\/[0-9a-f-]+$/);
  await visible(citizen.locator("[data-receipt-status=queued]"));
  work(2);
  await visible(citizen.locator("[data-receipt-status=failed]").getByText("seed_unavailable"));
  await visible(citizen.getByText("This collection attempt produced no evidence dossier for the submitted source."));
  assert.equal(await citizen.locator("[data-section=sources]").count(), 0);
  const failedReceiptPath = new URL(citizen.url()).pathname;
  const otherReceipt = await citizenContext.request.get(api + failedReceiptPath, {
    headers: { Authorization: `Bearer ${receipt.value}` },
  });
  assert.equal(otherReceipt.status(), 404);
  const outsideReceipt = await openTab(managerContext);
  const missingReceipt = await outsideReceipt.goto(web + failedReceiptPath);
  assert.equal(missingReceipt.status(), 404);
  await visible(outsideReceipt.getByRole("heading", { name: "Receipt unavailable" }));
  await outsideReceipt.close();
  await shot(citizen, "10-contribution-failed.png");

  await manager.goto(web + "/demo");
  await visible(manager.getByRole("heading", { name: "V4 published" }));
  const inaccessible = requestCard(evidence, inaccTitle);
  await visible(inaccessible.getByText("Gap open", { exact: true }));
  await visible(inaccessible.getByText("No stored source is available for this request."));
  await visible(dateRequest.getByText("1 addressed submission could not be collected."));
  await visible(dateRequest.getByText("Gap open", { exact: true }));
  await visible(corroboration.getByText("Gap open", { exact: true }));

  // Historical V1 and V2 publications remain strictly unchanged after V4.
  await reviewer.goto(web + v1);
  const v1After = reviewer.getByRole("region", { name: "Evidence needed" });
  assert.equal(await v1After.getByRole("article").count(), 2);
  assert.equal(await v1After.getByText("Candidate evidence received").count(), 0);
  await reviewer.goto(`${web}/demo/version/${v2Requests.version_record_id}`);
  assert.equal(await reviewer.getByRole("region", { name: "Evidence needed" }).innerText(), v2EvidenceText);
  for (const snapshot of [v1Requests, v2Requests]) {
    assert.deepEqual(await readRequests(snapshot.version_record_id), snapshot);
  }

  const report = await openTab(await browser.newContext());
  await report.goto(web + "/");
  await report.getByRole("button", { name: /Town A water notice/ }).click();
  await report.getByRole("button", { name: /Start investigation/ }).click();
  await report.waitForURL(/\/receipts\/[0-9a-f-]+$/);
  await visible(report.locator("[data-receipt-status=queued]"));
  work(2);
  await visible(report.locator("[data-section=dossier-summary]"));
  await report.locator('a[href*="start="]').first().click();
  await visible(report.locator("mark#evidence-highlight"));

  await manager.goto(web + "/demo");
  await manager.getByRole("button", { name: "Sign out" }).click();
  await visible(manager.getByLabel("Local operator code"));

  await stop(backend);
  backend = launchApi(false);
  await ready(api + "/ready", backend);
  await reviewer.goto(web + "/demo");
  await error(reviewer, 503, /Development identity is disabled/);

  const storage = await reviewer.evaluate(() =>
    [document.cookie, JSON.stringify(localStorage), JSON.stringify(sessionStorage)].join(" ")
  );
  const browserStates = await Promise.all([managerContext, reviewerContext, citizenContext]
    .map((context) => context.storageState()));
  assert(!browserSecrets.some((secret) => storage.includes(secret) || JSON.stringify(browserStates).includes(secret)),
    "A privileged credential leaked into browser storage.");
  assert(!(await Promise.all(responses)).some(Boolean), "A privileged credential leaked into an HTTP response.");
  assert(!logs.some((path) => browserSecrets.some((secret) => readFileSync(path, "utf8").includes(secret))),
    "A privileged credential leaked into a service log.");
  assert.deepEqual(scriptErrors, []);
  console.log("Passed V1 → V2 → V3 → V4 with live evidence requests, invitation-bound and echoed request addressing, immediate candidate visibility on unchanged reruns, historical stability, failed collection, private receipt isolation, mobile/keyboard checks, and 401/403/404/409/422/503/credential checks.");
} finally {
  await browser?.close();
  await Promise.all([stop(backend), stop(frontend)]);
}
