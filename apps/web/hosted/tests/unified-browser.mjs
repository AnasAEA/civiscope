import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { readFileSync, unlinkSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "playwright";

const [mode, output] = process.argv.slice(2);
const { HOSTED_WEB_ORIGIN: origin, HOSTED_PRIVATE_API_ORIGIN: api, REHEARSAL_SCRATCH } = process.env;
assert(origin && api && output && REHEARSAL_SCRATCH);
assert([origin, api].every((value) => new URL(value).hostname === "127.0.0.1"));
const tokens = JSON.parse(readFileSync(join(REHEARSAL_SCRATCH, "tokens.json"), "utf8"));
const browser = await chromium.launch({ channel: process.env.CIVISCOPE_BROWSER_CHANNEL ?? "chrome" });
const sizes = [{ width: 1280, height: 800 }, { width: 390, height: 844 }, { width: 320, height: 568 }];
const scriptErrors = [];
const holdReassembly = join(REHEARSAL_SCRATCH, "hold-reassembly");
const heldRef = "prq_aaaaaaaaaaaaaaaaaaaaaaaaaa";

async function visitAs(identity) {
  const context = await browser.newContext({
    viewport: sizes[0], ignoreHTTPSErrors: true, reducedMotion: "reduce",
    extraHTTPHeaders: { "X-Rehearsal-Identity": identity },
  });
  await context.route("**/*", (route) => {
    const url = new URL(route.request().url());
    const popupProbe = url.origin === api && url.pathname === "/ready" && route.request().resourceType() === "document";
    return url.origin === origin || popupProbe ? route.continue() : route.abort();
  });
  const page = await context.newPage();
  await page.addInitScript(() => {
    window.policyViolations = [];
    document.addEventListener("securitypolicyviolation", (event) => {
      window.policyViolations.push(event.effectiveDirective);
    });
  });
  page.on("pageerror", (error) => scriptErrors.push(error.message));
  await page.goto(origin);
  await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Workspace" }).click();
  return page;
}

async function signIn(page) {
  await page.getByRole("button", { name: "Continue with Google" }).click();
  await page.getByRole("heading", { name: "Private receipts" }).waitFor();
}

async function capture(page, name, target) {
  for (const size of sizes) {
    await page.setViewportSize(size);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
      `${name} overflows at ${size.width}px`);
    if (size.width <= 390) {
      const touched = await page.evaluate(() => Array.from(document.querySelectorAll(
        ".cs-nav-link, .workspace-toolbar button, .workspace-card button, .workspace-card summary",
      )).filter((element) => element.getClientRects().length)
        .every((element) => element.getBoundingClientRect().height >= 43.5));
      assert(touched, `${name} has an undersized primary control at ${size.width}px`);
    }
    const path = join(output, `${name}-${size.width}.png`);
    if (target) await target.screenshot({ path, animations: "disabled" });
    else await page.screenshot({ path, animations: "disabled" });
  }
  await page.setViewportSize(sizes[0]);
}

function headers(actor) {
  return {
    Authorization: `Bearer ${tokens[actor]}`,
    "X-Civiscope-Workload-Authorization": `Bearer ${tokens.workload}`,
  };
}

function report() {
  return {
    collection_id: "govuk-news",
    submitted_url: tokens.seed,
    contributor: { session_ref: randomUUID() },
    idempotency_key: randomUUID(),
  };
}

function requestPost(page, url, actor, body, extraHeaders = {}) {
  return page.request.post(url, { headers: { ...headers(actor), Origin: origin, ...extraHeaders }, data: body });
}

async function checkSyntheticPolicy(page) {
  const nonces = [];
  for (const path of ["/mission", "/workspace"]) {
    const response = await page.goto(origin + path);
    assert.equal(response?.status(), 200);
    const responseHeaders = response.headers();
    assert.equal(responseHeaders["cross-origin-opener-policy"], "same-origin-allow-popups");
    assert.equal(responseHeaders["cache-control"], "no-store");
    const csp = responseHeaders["content-security-policy"];
    const nonce = csp?.match(/script-src [^;]*'nonce-([^']+)'/)?.[1];
    assert(nonce);
    assert(!/unsafe-eval|strict-dynamic|\*/.test(csp));
    const scripts = await page.locator("script").evaluateAll((nodes) => nodes.map((node) => node.nonce));
    assert(scripts.length && scripts.every((value) => value === nonce));
    assert.deepEqual(await page.evaluate(() => window.policyViolations), []);
    nonces.push(nonce);
  }
  assert.notEqual(nonces[0], nonces[1]);
  const alias = await page.request.get(origin + "/workspace", {
    headers: { Host: "alias.invalid", "X-Forwarded-Host": new URL(origin).host },
  });
  assert.equal(alias.status(), 404);

  const blocked = await page.evaluate((url) => new Promise((resolve) => {
    function onViolation(event) {
      if (event.effectiveDirective === "script-src-elem" && event.blockedURI.startsWith(new URL(url).origin)) {
        document.removeEventListener("securitypolicyviolation", onViolation);
        resolve(true);
      }
    }
    document.addEventListener("securitypolicyviolation", onViolation);
    const script = document.createElement("script");
    script.src = url;
    document.head.append(script);
    setTimeout(() => resolve(false), 2000);
  }), api + "/unlisted-script.js");
  assert.equal(blocked, true, "The browser should enforce the external script allowlist");

  const opened = page.waitForEvent("popup");
  await page.evaluate((url) => { window.open(url); }, api + "/ready");
  const popup = await opened;
  await popup.waitForURL(api + "/ready", { waitUntil: "domcontentloaded" });
  assert(await popup.evaluate(() => window.opener !== null));
  await popup.close();
}

try {
  const signedOut = await browser.newPage({ viewport: sizes[2], ignoreHTTPSErrors: true });
  try {
    for (const [path, status] of [["/mission", 200], ["/missing-hosted-page", 404]]) {
      assert.equal((await signedOut.goto(origin + path))?.status(), status);
      const footer = signedOut.getByRole("navigation", { name: "Footer" });
      await footer.getByRole("link", { name: "Workspace" }).waitFor();
      await signedOut.getByRole("button", { name: "Menu", exact: true }).press("Enter");
      const primary = signedOut.getByRole("navigation", { name: "Primary" });
      await primary.getByRole("link", { name: "Workspace" }).waitFor();
    }
  } finally {
    await signedOut.close();
  }

  const alice = await visitAs("alice");
  await checkSyntheticPolicy(alice);
  await alice.getByRole("heading", { name: "Citizen workspace" }).waitFor();
  const main = alice.getByRole("main");
  await main.getByText("Workspace participation currently requires enrollment.", { exact: false }).waitFor();
  await main.getByText("You can read public investigations without an account.").waitFor();
  assert.equal(await main.getByRole("link", { name: "Browse public investigations" }).getAttribute("href"), "/cases");
  assert.equal(await main.getByRole("link", { name: "How participation works" }).getAttribute("href"), "/mission#participation");
  assert.equal(await alice.getByRole("navigation", { name: "Footer" }).getByRole("link", { name: "Workspace" })
    .getAttribute("href"), "/workspace");
  const layout = [];
  for (const size of sizes) {
    await alice.setViewportSize(size);
    const header = await alice.locator(".cs-header").boundingBox();
    const cta = await main.getByRole("button", { name: "Continue with Google" }).boundingBox();
    assert(header && cta && cta.y + cta.height <= size.height, `Sign-in is below the fold at ${size.width}px`);
    if (size.width <= 390) assert(header.height <= 72, `Header wraps at ${size.width}px`);
    layout.push({ size, header: header.height, signInBottom: cta.y + cta.height });
  }
  writeFileSync(join(output, "signed-out-layout.json"), JSON.stringify(layout, null, 2) + "\n");
  await capture(alice, "sign-in");
  await alice.setViewportSize(sizes[2]);
  const menu = alice.getByRole("button", { name: "Menu", exact: true });
  await menu.press("Enter");
  const destinations = alice.getByRole("navigation", { name: "Primary" }).getByRole("link");
  assert.deepEqual(await destinations.allTextContents(), ["Investigations", "How it works", "Mission & team", "Workspace"]);
  assert(await destinations.evaluateAll((links) => links.every((link) => link.getBoundingClientRect().height >= 44)));
  await alice.screenshot({ path: join(output, "mobile-menu-320.png"), animations: "disabled" });
  await menu.press("Escape");
  assert.equal(await menu.getAttribute("aria-expanded"), "false");
  await alice.setViewportSize(sizes[0]);
  const unavailable = [];
  for (const ref of [heldRef, "malformed-reference"]) {
    const response = await alice.goto(origin + `/workspace/contribute/${ref}`);
    assert.equal(response?.status(), 404);
    await main.getByRole("heading", { name: "Contribution unavailable" }).waitFor();
    assert.equal(await alice.title(), "Contribution unavailable | Civiscope");
    unavailable.push(await main.innerText());
  }
  assert.equal(unavailable[0], unavailable[1]);
  await capture(alice, "contribution-404");
  await alice.goto(origin + "/workspace");
  await signIn(alice);
  const navigation = alice.getByRole("navigation", { name: "Primary" });
  await navigation.getByRole("link", { name: "Investigations", exact: true }).click();
  await alice.getByRole("heading", { level: 1, name: "Published investigations" }).waitFor();
  await navigation.getByRole("link", { name: "Workspace" }).click();
  await alice.getByRole("heading", { name: "Private receipts" }).waitFor();

  const noWorkload = await alice.request.get(api + "/me", {
    headers: { Authorization: headers("alice").Authorization },
  });
  assert.equal(noWorkload.status(), 403);
  const spoofed = await alice.request.get(origin + "/api/workspace/me", {
    headers: { ...headers("alice"), "X-Civiscope-Workload-Authorization": "Bearer forged.browser.header" },
  });
  assert.equal(spoofed.status(), 200);
  assert.equal(spoofed.headers()["cache-control"], "no-store");
  assert.equal((await alice.request.get(origin + `/workspace/contribute/${heldRef}`)).status(), 404);
  assert.equal((await alice.request.get(origin + `/api/workspace/public-requests/${heldRef}`, {
    headers: headers("alice"),
  })).status(), 404);

  if (mode === "read-only") {
    await alice.getByText("Submissions and review actions are closed.", { exact: false }).waitFor();
    assert.equal(await alice.getByRole("link", { name: "Submit a report" }).count(), 0);
    assert.equal((await requestPost(alice, origin + "/api/workspace/reports", "alice", report())).status(), 404);
    const refused = await requestPost(alice, api + "/reports", "alice", report());
    assert.equal(refused.status(), 403);
    assert.deepEqual(await refused.json(), { detail: "Hosted access is read-only" });
    assert.equal(refused.headers()["cache-control"], "no-store");
    await alice.getByRole("button", { name: "Open report receipt" }).click();
    const receipt = alice.getByRole("region", { name: "Selected private receipt" });
    await receipt.getByText("Source collected", { exact: true }).waitFor();
    await receipt.getByText("Investigation version V1", { exact: true }).waitFor();
    await receipt.getByRole("button", { name: "Refresh receipt", exact: true }).click();
    await alice.getByRole("button", { name: "Open linked investigation" }).click();
    assert(await alice.getByRole("heading", { name: "Authorized investigations" })
      .evaluate((node) => node === document.activeElement));
    await alice.getByText("V1 is current.", { exact: false }).waitFor();
    await capture(alice, "read-only-workspace", receipt);
    console.log("Read-only browser acceptance passed. The edge and private API separately refused mutations.");
  } else {
    assert.equal(mode, "synthetic-write");
    const absentOrigin = await alice.request.post(origin + "/api/workspace/reports", {
      headers: headers("alice"), data: report(),
    });
    assert.equal(absentOrigin.status(), 403);
    for (const foreign of ["https://read-only.invalid", "null", ""]) {
      const response = await requestPost(alice, origin + "/api/workspace/reports", "alice", report(), { Origin: foreign });
      assert.equal(response.status(), 403);
      assert.equal(response.headers()["cache-control"], "no-store");
    }
    const preflight = await alice.request.fetch(origin + "/api/workspace/reports", {
      method: "OPTIONS",
      headers: { Origin: "https://read-only.invalid", "Access-Control-Request-Method": "POST" },
    });
    assert.equal(preflight.headers()["access-control-allow-origin"], undefined);
    writeFileSync(holdReassembly, "");
    const start = alice.getByText("Start an investigation", { exact: true });
    await start.click();
    assert.equal(await start.locator("..").getByLabel("Collection").locator("option:checked").textContent(), "GOV.UK news");
    await start.locator("..").getByLabel("Source URL").fill(tokens.seed);
    await alice.getByRole("button", { name: "Submit report" }).click();
    await alice.getByText("Submission received.", { exact: false }).waitFor();
    const selectedReceipt = alice.getByRole("region", { name: "Selected private receipt" });
    await selectedReceipt.getByText("Source collected", { exact: true }).waitFor();
    await selectedReceipt.getByText("Waiting to be included in the investigation.", { exact: true }).waitFor();
    await selectedReceipt.getByText("An investigation update is in progress.", { exact: true }).waitFor();
    assert.equal(await selectedReceipt.getByText("Investigation version V1", { exact: true }).count(), 0);
    await selectedReceipt.getByText("does not verify the claim", { exact: false }).waitFor();
    unlinkSync(holdReassembly);
    await selectedReceipt.getByText("Included in the investigation.", { exact: true }).waitFor();
    await selectedReceipt.getByText("Investigation version V1", { exact: true }).waitFor();
    await selectedReceipt.getByText(/^Investigation · /).waitFor();
    const bookmark = await selectedReceipt.getByRole("link", { name: "Bookmarkable receipt link" }).getAttribute("href");
    assert.match(bookmark, /^\/workspace#receipt=[a-f0-9-]+$/);
    await selectedReceipt.getByRole("button", { name: "Close receipt" }).click();
    assert(await alice.getByRole("heading", { name: "Private receipts" })
      .evaluate((node) => node === document.activeElement));
    await alice.setViewportSize(sizes[2]);
    await alice.getByRole("link", { name: "Open your private receipt" }).press("Enter");
    await selectedReceipt.getByText("Included in the investigation.", { exact: true }).waitFor();
    assert(await selectedReceipt.evaluate((node) => node === document.activeElement));
    await alice.setViewportSize(sizes[0]);
    await selectedReceipt.getByRole("button", { name: "Open linked investigation" }).click();
    await alice.getByText("V1 is current.", { exact: false }).waitFor();
    await capture(alice, "owned-receipt", selectedReceipt);
    await alice.getByRole("button", { name: "Sign out" }).click();
    await alice.goto(origin + bookmark);
    await signIn(alice);
    await selectedReceipt.getByText("Source collected", { exact: true }).waitFor();

    const manager = await visitAs("manager");
    await manager.context().grantPermissions(["clipboard-read", "clipboard-write"], { origin });
    await signIn(manager);
    await manager.getByRole("button", { name: /^Open investigation / }).scrollIntoViewIfNeeded();
    await manager.getByRole("button", { name: /^Open investigation · / }).click();
    await manager.getByText("V1 is current.", { exact: false }).waitFor();
    const invitationManagement = manager.getByText("Manage invitations", { exact: true });
    await invitationManagement.click();
    const invitationPanel = invitationManagement.locator("..");
    await invitationPanel.getByRole("button", { name: "Find eligible recipients" }).click();
    await manager.getByLabel("Recipient", { exact: true }).selectOption({ label: "bob" });
    const requestSelect = manager.getByLabel("Evidence request", { exact: true });
    await requestSelect.locator("option").nth(1).waitFor({ state: "attached" });
    await requestSelect.selectOption({ index: 1 });
    const issuedResponse = manager.waitForResponse((response) =>
      response.request().method() === "POST" && new URL(response.url()).pathname.endsWith("/invitations"));
    await manager.getByRole("button", { name: "Issue invitation" }).click();
    const issued = await (await issuedResponse).json();
    const codeField = invitationPanel.getByLabel("Invitation code", { exact: true });
    await codeField.waitFor();
    await manager.setViewportSize(sizes[2]);
    const codeDimensions = await codeField.evaluate((node) => ({
      width: node.clientWidth, scrollWidth: node.scrollWidth, height: node.clientHeight, scrollHeight: node.scrollHeight,
    }));
    assert(codeDimensions.scrollWidth <= codeDimensions.width && codeDimensions.scrollHeight <= codeDimensions.height,
      `Invitation code is clipped at 320px: ${JSON.stringify(codeDimensions)}`);
    assert.deepEqual(await manager.evaluate(() => window.policyViolations), []);
    await manager.setViewportSize(sizes[0]);
    const code = await codeField.inputValue();
    assert.match(code, /^inv_[A-Za-z0-9_-]{43}$/);
    await manager.getByRole("button", { name: "Copy invitation" }).click();
    assert.equal(await manager.evaluate(() => navigator.clipboard.readText()), code);
    const { investigation_id: caseId, evidence_request_id: requestId } = issued;
    assert(caseId && requestId);
    assert.equal(await invitationPanel.getByText(caseId, { exact: false }).count(), 0);
    assert.equal(await invitationPanel.getByText(requestId, { exact: false }).count(), 0);
    await manager.getByText("Manage invitations", { exact: true }).click();

    const bob = await visitAs("bob");
    await signIn(bob);
    await bob.goto(origin + bookmark);
    await bob.getByRole("alert").filter({ hasText: "This receipt is unavailable." }).waitFor();
    const ownedByAlice = bookmark.split("=").at(-1);
    const denied = await Promise.all([ownedByAlice, randomUUID()].map((id) =>
      bob.request.get(origin + `/api/workspace/receipts/${id}`, { headers: headers("bob") })));
    for (const response of denied) {
      assert.equal(response.status(), 404);
      assert.equal(response.headers()["cache-control"], "no-store");
    }
    assert.deepEqual(await denied[0].json(), await denied[1].json());
    const wrongActor = await requestPost(bob, origin + `/api/workspace/investigations/${caseId}/contributions`,
      "alice", { submitted_url: tokens.seed, idempotency_key: randomUUID(), evidence_request_id: requestId },
      { "Civiscope-Invitation": code });
    assert.equal(wrongActor.status(), 403);

    // The real API handles the contribution independently of the pending public reference data.
    writeFileSync(holdReassembly, "");
    const collected = await requestPost(bob, origin + `/api/workspace/investigations/${caseId}/contributions`,
      "bob", { submitted_url: tokens.seed, idempotency_key: randomUUID(), evidence_request_id: requestId },
      { "Civiscope-Invitation": code });
    assert.equal(collected.status(), 202);
    const { receipt_id: collectedId } = await collected.json();
    await bob.clock.install();
    await bob.goto(origin + `/workspace#receipt=${collectedId}`);
    const bobReceipt = bob.getByRole("region", { name: "Selected private receipt" });
    await bobReceipt.getByText("Waiting to be included in the investigation.", { exact: true }).waitFor();
    await bobReceipt.getByText("Submitted for an evidence request.", { exact: true }).waitFor();
    assert.equal(await bobReceipt.getByText(/Investigation version|investigation update|Evidence request ·/).count(), 0);
    assert.equal(await bobReceipt.getByRole("button", { name: "Open linked investigation" }).count(), 0);
    const pendingText = await bobReceipt.innerText();
    assert(!pendingText.includes(caseId));
    assert(!pendingText.includes(requestId));
    const pending = await bob.request.get(origin + `/api/workspace/receipts/${collectedId}`, {
      headers: headers("bob"),
    });
    assert.equal(pending.headers()["cache-control"], "no-store");
    const pendingReceipt = await pending.json();
    assert.equal(pendingReceipt.incorporation.state, "pending");
    assert.equal(pendingReceipt.incorporation.reader, null);
    await capture(bob, "non-reader-pending", bobReceipt);
    const receiptPath = `/api/workspace/receipts/${collectedId}`;
    let checks = 0;
    bob.on("request", (request) => {
      if (new URL(request.url()).pathname === receiptPath) checks += 1;
    });
    await bob.clock.fastForward(181000);
    await bobReceipt.getByText("Automatic checks paused.", { exact: false }).waitFor();
    const checksAtPause = checks;
    await bob.clock.fastForward(60000);
    assert.equal(checks, checksAtPause);
    unlinkSync(holdReassembly);
    await bobReceipt.getByRole("button", { name: "Refresh receipt", exact: true }).click();
    await bobReceipt.getByText("Included in the investigation.", { exact: true }).waitFor();
    assert.equal(await bobReceipt.getByText(/Investigation version|investigation update|Evidence request ·/).count(), 0);
    await capture(bob, "non-reader-included", bobReceipt);

    const aliceAccess = await alice.request.get(origin + "/api/workspace/me", { headers: headers("alice") });
    const aliceInvite = await requestPost(manager, origin + `/api/workspace/investigations/${caseId}/invitations`,
      "manager", {
        invitation_id: randomUUID(), recipient_principal_id: (await aliceAccess.json()).principal_id,
        evidence_request_id: requestId,
      });
    assert.equal(aliceInvite.status(), 201);
    const readerContribution = await requestPost(alice, origin + `/api/workspace/investigations/${caseId}/contributions`,
      "alice", { submitted_url: tokens.seed, idempotency_key: randomUUID(), evidence_request_id: requestId },
      { "Civiscope-Invitation": (await aliceInvite.json()).token });
    assert.equal(readerContribution.status(), 202);
    const { receipt_id: readerContributionId } = await readerContribution.json();
    await alice.goto(origin + `/workspace#receipt=${readerContributionId}`);
    await selectedReceipt.getByText("Included in the investigation.", { exact: true }).waitFor();
    await selectedReceipt.getByText(/^Investigation version V\d+$/).waitFor();
    await selectedReceipt.getByText(/^Evidence request · /).waitFor();
    await capture(alice, "reader-request-included", selectedReceipt);

    const accepted = await requestPost(bob, origin + `/api/workspace/investigations/${caseId}/contributions`,
      "bob", {
        submitted_url: "https://www.gov.uk/government/speeches/rehearsal-unavailable",
        idempotency_key: randomUUID(),
        evidence_request_id: requestId,
      }, { "Civiscope-Invitation": code });
    assert.equal(accepted.status(), 202);
    const { receipt_id: contributionReceipt } = await accepted.json();
    await bob.goto(origin + `/workspace#receipt=${contributionReceipt}`);
    assert.equal(await bob.getByLabel("Investigation reference").count(), 0);
    assert.equal(await bob.getByLabel("Request reference").count(), 0);
    await bobReceipt.getByText("Collection failed", { exact: true }).waitFor();
    await bobReceipt.getByText("There is no new source from this submission to add.", { exact: true }).waitFor();
    assert.equal(await bobReceipt.getByRole("button", { name: "Open linked investigation" }).count(), 0);
    await capture(bob, "failed-collection", bobReceipt);

    const reviewer = await visitAs("reviewer");
    await signIn(reviewer);
    await reviewer.getByRole("button", { name: /^Open investigation / }).click();
    const review = reviewer.getByText("Review machine suggestions", { exact: true });
    await review.waitFor();
    await review.click();
    const choices = await reviewer.getByLabel("Machine suggestion").locator("option").allTextContents();
    assert.equal(new Set(choices.slice(1).map((text) => text.slice(0, 40))).size, choices.length - 1);
    await reviewer.getByLabel("Machine suggestion").selectOption({ index: 1 });
    const reason = "The saved passages use these terms in different contexts.";
    await reviewer.getByLabel("Reason for rejection").fill(reason);
    await reviewer.getByRole("button", { name: "Record rejection" }).click();
    await reviewer.getByText("Suggestion removed by reviewer correction.", { exact: false }).waitFor();
    await reviewer.getByText(reason, { exact: true }).waitFor();
    await capture(reviewer, "review-comparison");
    await reviewer.getByRole("button", { name: "Open V1", exact: true }).click();
    await reviewer.getByRole("heading", { name: "Version 1" }).waitFor();
    assert.equal(await reviewer.getByText(reason, { exact: true }).count(), 0);
    console.log("Synthetic workspace browser acceptance passed. Reports, private receipts, invitations, failed collection and reviewer corrections used the real API and worker.");
  }
  assert.deepEqual(scriptErrors, []);
} finally {
  for (const context of browser.contexts()) await context.close();
  await browser.close();
}
