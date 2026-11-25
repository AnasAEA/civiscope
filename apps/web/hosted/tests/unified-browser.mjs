import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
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

async function visitAs(identity) {
  const context = await browser.newContext({
    viewport: sizes[0], ignoreHTTPSErrors: true, reducedMotion: "reduce",
    extraHTTPHeaders: { "X-Rehearsal-Identity": identity },
  });
  await context.route("**/*", (route) => new URL(route.request().url()).origin === origin
    ? route.continue() : route.abort());
  const page = await context.newPage();
  page.on("pageerror", (error) => scriptErrors.push(error.message));
  await page.goto(origin);
  await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Workspace" }).click();
  return page;
}

async function signIn(page) {
  await page.getByRole("button", { name: "Continue with Google" }).click();
  await page.getByRole("heading", { name: "Private receipts" }).waitFor();
}

async function capture(page, name) {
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
    await page.screenshot({ path: join(output, `${name}-${size.width}.png`), animations: "disabled" });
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

try {
  const alice = await visitAs("alice");
  await alice.getByRole("heading", { name: "Citizen workspace" }).waitFor();
  await capture(alice, "sign-in");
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

  if (mode === "read-only") {
    await alice.getByText("Submissions and review actions are closed.", { exact: false }).waitFor();
    assert.equal(await alice.getByRole("link", { name: "Submit a report" }).count(), 0);
    assert.equal((await requestPost(alice, origin + "/api/workspace/reports", "alice", report())).status(), 404);
    const refused = await requestPost(alice, api + "/reports", "alice", report());
    assert.equal(refused.status(), 403);
    assert.deepEqual(await refused.json(), { detail: "Hosted access is read-only" });
    assert.equal(refused.headers()["cache-control"], "no-store");
    await alice.getByRole("button", { name: "Open report receipt" }).click();
    await alice.getByRole("region", { name: "Selected private receipt" })
      .getByText("Source collected", { exact: true }).waitFor();
    await alice.getByRole("button", { name: "Open linked investigation" }).click();
    await alice.getByText("V1 is current.", { exact: false }).waitFor();
    await capture(alice, "read-only-workspace");
    console.log("Read-only browser acceptance passed. The edge and private API separately refused mutations.");
  } else {
    assert.equal(mode, "synthetic-write");
    const start = alice.getByText("Start an investigation", { exact: true });
    await start.click();
    await start.locator("..").getByLabel("Source URL").fill(tokens.seed);
    await alice.getByRole("button", { name: "Submit report" }).click();
    await alice.getByText("Submission received.", { exact: false }).waitFor();
    const selectedReceipt = alice.getByRole("region", { name: "Selected private receipt" });
    await selectedReceipt.getByText("Source collected", { exact: true }).waitFor();
    await selectedReceipt.getByText("It does not verify the claim", { exact: false }).waitFor();
    const bookmark = await selectedReceipt.getByRole("link", { name: "Bookmarkable receipt link" }).getAttribute("href");
    assert.match(bookmark, /^\/workspace#receipt=[a-f0-9-]+$/);
    await selectedReceipt.getByRole("button", { name: "Open linked investigation" }).click();
    await alice.getByText("V1 is current.", { exact: false }).waitFor();
    await capture(alice, "owned-receipt");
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
    const bobReceipt = bob.getByRole("region", { name: "Selected private receipt" });
    await bobReceipt.getByText("This submission did not produce a new collection result.").waitFor();
    assert.equal(await bobReceipt.getByRole("button", { name: "Open linked investigation" }).count(), 0);
    await capture(bob, "failed-collection");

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
