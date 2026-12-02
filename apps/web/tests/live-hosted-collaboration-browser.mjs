import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createHmac, randomBytes } from "node:crypto";
import { createServer, request as httpRequest } from "node:http";
import { join } from "node:path";
import axe from "axe-core";
import { chromium } from "playwright";

/**
 * End-to-end browser verification for the hosted live investigation frontend:
 * 1. Configuration-gated entry point on the redesigned public website (hosted/.next):
 *    - Hidden when CIVISCOPE_PUBLIC_INVESTIGATION_ORIGIN is unset
 *    - Visible (hero CTA + editorial callout) and WCAG AA clean when configured
 * 2. Two-citizen collaboration from separate browser sessions (Citizen A = owner, Citizen B = contributor):
 *    - Real invitation code exchange via POST /api/live/session setting __Host-civiscope-live
 *    - Branded invitation page + shared-link context (?job=...&v=1) + invalid invite alert
 *    - Citizen A creates V1 -> sees Investigation owner badge + share link + access controls
 *    - Citizen B opens shared link -> sees Access required card with copyable participant ID
 *    - Citizen A grants access to Citizen B -> Citizen B checks access -> sees Invited contributor badge
 *    - Citizen B hits source_already_present + seed_unavailable (V1 preserved), then publishes V2
 *      with Candidate received + Gap open together and A's bounded claim comparison
 *    - Citizen A hits 409 stale_version -> clicks Load latest version -> publishes V3 -> sees 3/3 version cap
 *    - Citizen A switches V1/V3 and revokes Citizen B -> Citizen B loses access cleanly
 *    - Quota and session states: run_budget_exhausted, actor_rate_limit, download_budget_exhausted,
 *      live_window_closed, live_sign_in_required (with Reload to sign in button)
 *    - Desktop + mobile (0 overflow) + axe (0 WCAG 2.1 AA violations) + screenshots
 */

const SCREENSHOT_DIR = process.env.CIVISCOPE_SCREENSHOT_DIR ?? "";
const LIVE_PUBLIC_HOST = "civiscope-live-web-667190067067.europe-west9.run.app";
const LIVE_PUBLIC_ORIGIN = `https://${LIVE_PUBLIC_HOST}`;
const LIVE_GATEWAY_ORIGIN = "https://civiscope-live-gateway-667190067067.europe-west9.run.app";
const WMO_URL =
  "https://public.wmo.int/media/news/wmo-confirms-2024-warmest-year-record-about-155degc-above-pre-industrial-level";
const COPERNICUS_URL =
  "https://climate.copernicus.eu/copernicus-2024-first-year-exceed-15degc-above-pre-industrial-level";
const MET_OFFICE_URL =
  "https://www.metoffice.gov.uk/about-us/news-and-media/media-centre/weather-and-climate-news/2025/2024-record-breaking-warmest-year-for-global-climate";
const FAILING_URL = "https://example.invalid/unreachable-primary-source";

function signToken(keyHex, purpose, actor, expiry) {
  const subject = `${actor}.${expiry}`;
  const sig = createHmac("sha256", Buffer.from(keyHex, "hex"))
    .update(`civiscope-live:${purpose}:${subject}`)
    .digest("hex");
  return `${subject}.${sig}`;
}

async function runAxe(page, label) {
  await page.addScriptTag({ content: axe.source });
  const result = await page.evaluate(async () => {
    return await window.axe.run(document, {
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
    });
  });
  assert.equal(
    result.violations.length,
    0,
    `Axe WCAG 2.1 AA violations on ${label}: ${JSON.stringify(
      result.violations.map((v) => ({
        id: v.id,
        impact: v.impact,
        nodes: v.nodes.map((n) => ({ html: n.html.slice(0, 120), summary: n.failureSummary })),
      }))
    )}`
  );
}

async function assertNoOverflow(page, label) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth
  );
  assert(overflow <= 1, `Horizontal overflow on ${label}: ${overflow}px`);
}

async function freePort() {
  const server = createServer();
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const port = server.address().port;
  await new Promise((resolve) => server.close(resolve));
  return port;
}

async function waitForHttp(url, timeoutMs = 20_000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const resp = await fetch(url, { redirect: "manual" });
      if (resp.status > 0) return;
    } catch {
      // retry
    }
    await new Promise((r) => setTimeout(r, 200));
  }
  throw new Error(`Timed out waiting for ${url}`);
}

function makeBundle(versionNumber, submittedUrl = null) {
  const claimText =
    "All six datasets place 2024 as the warmest year on record and all highlight the recent rate of warming.";
  const fullText =
    "There is a margin of uncertainty in all temperature assessments. " +
    claimText +
    " But not all show the temperature anomaly above 1.5 °C due to differing methodologies.";
  const claimStart = Array.from("There is a margin of uncertainty in all temperature assessments. ").length;
  const claimEnd = claimStart + Array.from(claimText).length;
  const recordIds = {
    1: "c535f5ce-1088-588b-92cd-da047fc7781a",
    2: "d64606df-2199-699c-a3de-eb158fd8892b",
    3: "e75717e0-32aa-7aad-b4ef-fc2690e99a3c",
  };
  const artifacts = [
    {
      artifact_id: "a1",
      version_id: "av_aec5e97a2496e0d8787be4d598bd74c7",
      source_url: WMO_URL,
      text_digest: "a".repeat(64),
      title: "WMO confirms 2024 as warmest year",
      text: fullText,
      passages: [{ passage_id: "p1", start: 0, end: Array.from(fullText).length }],
      provenance: {
        connector: "public",
        collected_at: "2026-12-01T14:00:00Z",
        discovery_method: "seed",
      },
      declared_published_at: "2025-01-10T10:00:00Z",
    },
  ];
  if (versionNumber >= 2) {
    const copText = "Copernicus confirms 2024 was the first calendar year to exceed 1.5 °C above pre-industrial levels.";
    artifacts.push({
      artifact_id: "a2",
      version_id: "av_bfd6f08b3507f1e9898cf5e6a9ce85d8",
      source_url: COPERNICUS_URL,
      text_digest: "b".repeat(64),
      title: "Copernicus 2024 global temperature release",
      text: copText,
      passages: [{ passage_id: "p2", start: 0, end: Array.from(copText).length }],
      provenance: {
        connector: "public",
        collected_at: "2026-12-01T14:05:00Z",
        discovery_method: "citizen_contribution",
      },
      declared_published_at: "2025-01-10T09:00:00Z",
    });
  }
  if (versionNumber >= 3) {
    const metText = "Met Office confirms 2024 was the warmest year in global temperature records going back to 1850.";
    artifacts.push({
      artifact_id: "a3",
      version_id: "av_c0e7019c461802fa9a9d06f7badf96e9",
      source_url: submittedUrl || MET_OFFICE_URL,
      text_digest: "c".repeat(64),
      title: "Met Office 2024 global climate summary",
      text: metText,
      passages: [{ passage_id: "p3", start: 0, end: Array.from(metText).length }],
      provenance: {
        connector: "public",
        collected_at: "2026-12-01T14:10:00Z",
        discovery_method: "citizen_contribution",
      },
      declared_published_at: "2025-01-10T03:00Z[Europe/London]",
    });
  }

  return {
    format: 1,
    analysis_seconds: 0.08,
    version_record_id: recordIds[versionNumber],
    machine_version: {
      generated_by: "machine",
      machine_version_id: `mv_hosted_000000000000000000000${versionNumber}`,
      investigation_id: "demo-hosted",
      run_id: `run-hosted-v${versionNumber}`,
      created_at: `2026-12-01T14:0${versionNumber}:00Z`,
      run_status: "partial",
      stop_reason: "page_budget_exhausted",
      artifacts: artifacts.map(({ artifact_id, version_id, source_url, text_digest }) => ({
        artifact_id,
        version_id,
        source_url,
        text_digest,
      })),
      chronology: artifacts.map(({ version_id, source_url, title, declared_published_at, provenance }) => ({
        version_id,
        source_url,
        title,
        declared_published_at,
        collected_at: provenance.collected_at,
      })),
      relationships: [],
      methods: [{ name: "seed-anchored-bm25", version: "1" }],
      coverage_limitations: [],
      analysis_limitations: [],
      suppressed_by_correction: [],
    },
    evidence_requests: {
      contract: "evidence-request-1",
      generated_by: "machine",
      state: "available",
      version_record_id: recordIds[versionNumber],
      machine_version_id: `mv_hosted_000000000000000000000${versionNumber}`,
      rules: { name: "claim-evidence-requests", version: "4" },
      incomplete: [],
      comparison:
        versionNumber > 1
          ? {
              contract: "evidence-request-1",
              investigation_id: "demo-hosted",
              current_machine_version_id: `mv_hosted_000000000000000000000${versionNumber}`,
              comparable: true,
              transitions: [
                {
                  request_id: "erq_11111111111111111111111111111111",
                  kind: "claim_primary_evidence",
                  change: "still_open",
                  detail: "Candidate received; primary dataset gap remains open for review.",
                },
              ],
            }
          : null,
      requests: [
        {
          request_id: "erq_11111111111111111111111111111111",
          kind: "claim_primary_evidence",
          type_label: "Claim primary evidence",
          title: "Primary temperature dataset release",
          reason: "Find the primary dataset release behind the six-dataset 2024 warmth claim.",
          action: "Submit a primary WMO, Copernicus, or Met Office dataset release URL.",
          limitation_codes: [],
          references: [
            {
              artifact_version_id: "av_aec5e97a2496e0d8787be4d598bd74c7",
              label: "WMO confirms 2024 as warmest year",
              role: "claim_passage",
              span: { start: claimStart, end: claimEnd },
              quote: claimText,
            },
          ],
          gap: {
            state: "open",
            detail: "Primary dataset release still needed for independent verification.",
          },
          candidate:
            versionNumber >= 2
              ? {
                  state: "received",
                  items: [
                    {
                      collection: "stored",
                      artifact_version_id: "av_bfd6f08b3507f1e9898cf5e6a9ce85d8",
                      label: "Copernicus 2024 global temperature release",
                    },
                  ],
                }
              : { state: "none", items: [] },
        },
        {
          request_id: "erq_22222222222222222222222222222222",
          kind: "independent_corroboration",
          type_label: "Independent corroboration",
          title: "Additional independent coverage",
          reason: "Collect another independent public source.",
          action: "Submit an independent public article.",
          limitation_codes: [],
          references: [],
          gap: { state: "open", detail: "Independent coverage not yet collected." },
          candidate: { state: "none", items: [] },
        },
      ],
    },
    claim_comparisons: {
      contract: "claim-comparison-1",
      version_record_id: recordIds[versionNumber],
      method: { name: "civiscope-bounded-claim-comparison", version: "1" },
      comparisons: [
        {
          claim: {
            claim_id: "hosted-demo-claim",
            text: "Every WMO dataset exceeded 1.5°C in 2024.",
            request_id: "erq_11111111111111111111111111111111",
            span: null,
          },
          status: "contradicts",
          reason: "matching_scope_with_difference",
          evidence: [
            {
              relationship: "contradicts",
              reason: "quantifier_conflict",
              detail: "The claim says 'every' and the source says 'not all'.",
              span: {
                artifact_version_id: "av_aec5e97a2496e0d8787be4d598bd74c7",
                start: 0,
                end: Array.from(fullText).length,
                quote: fullText,
              },
              uncertainty: null,
              source_independence: "unknown",
            },
          ],
        },
      ],
    },
    review_spans: [],
    source_overlap: [],
    run_result: {
      status: "partial",
      stop_reason: "page_budget_exhausted",
      request: { seed_url: WMO_URL },
      acquisitions: artifacts.map((art) => ({
        requested_url: art.source_url,
        final_url: art.source_url,
        fetch_status: "fetched",
        discovery_parent_url: art.source_url === WMO_URL ? null : WMO_URL,
      })),
      artifacts,
    },
  };
}

const processes = [];
function spawnServer(cmd, args, env) {
  const child = spawn(cmd, args, { env: { ...process.env, ...env }, stdio: "pipe" });
  processes.push(child);
  return child;
}

const browser = await chromium.launch();
try {
  // -------------------------------------------------------------------------
  // 1. Gated entry point on redesigned public Civiscope website (hosted/.next)
  // -------------------------------------------------------------------------
  {
    const portOff = await freePort();
    const serverOff = spawnServer(
      "npx",
      ["next", "start", "hosted", "-H", "127.0.0.1", "-p", String(portOff)],
      { CIVISCOPE_PUBLIC_INVESTIGATION_ORIGIN: "" }
    );
    await waitForHttp(`http://127.0.0.1:${portOff}/`);
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    await page.goto(`http://127.0.0.1:${portOff}/`, { waitUntil: "domcontentloaded" });
    assert.equal(await page.getByRole("link", { name: /Investigate a public article/i }).count(), 0);
    assert.equal(await page.getByRole("link", { name: /Open live investigation/i }).count(), 0);
    await page.close();
    serverOff.kill("SIGTERM");

    const portOn = await freePort();
    const serverOn = spawnServer(
      "npx",
      ["next", "start", "hosted", "-H", "127.0.0.1", "-p", String(portOn)],
      { CIVISCOPE_PUBLIC_INVESTIGATION_ORIGIN: LIVE_PUBLIC_ORIGIN }
    );
    await waitForHttp(`http://127.0.0.1:${portOn}/`);
    const pageOn = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    await pageOn.emulateMedia({ reducedMotion: "reduce" });
    await pageOn.goto(`http://127.0.0.1:${portOn}/`, { waitUntil: "domcontentloaded" });
    const heroLink = pageOn.getByRole("link", { name: "Investigate a public article" });
    const bandLink = pageOn.getByRole("link", { name: /Open live investigation/i });
    await heroLink.waitFor();
    await bandLink.waitFor();
    assert.equal(await heroLink.getAttribute("href"), `${LIVE_PUBLIC_ORIGIN}/live-demo`);
    assert.equal(await bandLink.getAttribute("href"), `${LIVE_PUBLIC_ORIGIN}/live-demo`);
    await runAxe(pageOn, "hosted-home-gated-live-entry");
    await pageOn.locator("footer").getByText(/time-lapse by NASA astronaut Jack Fischer/).waitFor();
    for (const width of [320, 360, 390, 1440]) {
      await pageOn.setViewportSize({ width, height: 844 });
      await assertNoOverflow(pageOn, `hosted-home-gated-live-entry at ${width}px`);
      for (const link of [heroLink, bandLink]) {
        const bounds = await link.boundingBox();
        assert(bounds && bounds.x >= -1 && bounds.x + bounds.width <= width + 1);
      }
    }
    if (SCREENSHOT_DIR) {
      await pageOn.screenshot({ path: join(SCREENSHOT_DIR, "hosted-home-gated-live-entry.png"), fullPage: false });
    }
    await pageOn.close();
    serverOn.kill("SIGTERM");
    console.log("PASS: Public website entry point gated by CIVISCOPE_PUBLIC_INVESTIGATION_ORIGIN (off vs on + axe)");
  }

  // -------------------------------------------------------------------------
  // 2. Hosted live web + two-citizen separate browser sessions
  // -------------------------------------------------------------------------
  const inviteKey = randomBytes(32).toString("hex");
  const proxyKey = randomBytes(32).toString("hex");
  const stopEpoch = Math.floor(Date.now() / 1000) + 3600;
  const actorA = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
  const actorB = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
  const inviteA = signToken(inviteKey, "invite", actorA, stopEpoch);
  const inviteB = signToken(inviteKey, "invite", actorB, stopEpoch);

  const webPort = await freePort();
  const webServer = spawnServer(
    "npx",
    ["next", "start", "-H", "127.0.0.1", "-p", String(webPort)],
    {
      NEXT_PUBLIC_DEMO_RUNNER_ORIGIN: "/api/live",
      LIVE_PUBLIC_ORIGIN,
      LIVE_GATEWAY_ORIGIN,
      LIVE_INVITE_KEY: inviteKey,
      LIVE_PROXY_KEY: proxyKey,
      LIVE_STOP_EPOCH: String(stopEpoch),
    }
  );
  await waitForHttp(`http://127.0.0.1:${webPort}/live-demo`);

  // In-process hosted gateway harness faithfully matching A3's public_web_live.py contract
  const jobs = new Map();
  let nextErrorOverride = null; // { status, detail, retryAfter? }

  function jobSummary(record, actor) {
    return {
      id: record.id,
      mode: record.mode,
      state: record.state,
      phase: record.phase,
      progress: { queued: 0, collecting: 25, analyzing: 75, finished: 100 }[record.phase],
      elapsed_seconds: 1.1,
      has_result: record.versions.length > 0,
      error: record.error,
      slot_held: record.slot_held,
      can_manage_access: actor === record.owner,
      can_cancel: actor === record.owner,
      max_versions: 3,
      max_contributors: 5,
      contributors: actor === record.owner ? [...record.contributors] : [],
      latest_version: record.versions.length || null,
      versions: record.versions.map((v) => ({
        version: v.version,
        version_record_id: v.bundle.version_record_id,
        machine_version_id: v.bundle.machine_version.machine_version_id,
        evidence_request_id: v.evidence_request_id,
        submitted_url: v.submitted_url,
      })),
    };
  }

  function handleGateway(method, path, actor, rawBody) {
    if (nextErrorOverride) {
      const err = nextErrorOverride;
      nextErrorOverride = null;
      return {
        status: err.status,
        headers: err.retryAfter ? { "Retry-After": err.retryAfter } : {},
        body: { detail: err.detail },
      };
    }
    if (method === "GET" && path === "/v1/demo/replays") {
      return { status: 200, body: { replays: [] } };
    }
    if (method === "POST" && path === "/v1/demo/jobs") {
      const id = "11112222333344445555666677778888";
      const v1Bundle = makeBundle(1);
      const record = {
        id,
        owner: actor,
        contributors: [],
        mode: "live",
        state: "partial",
        phase: "finished",
        error: null,
        slot_held: false,
        versions: [{ version: 1, evidence_request_id: null, submitted_url: null, bundle: v1Bundle }],
      };
      jobs.set(id, record);
      return { status: 202, body: jobSummary(record, actor) };
    }
    const jobMatch = /^\/v1\/demo\/jobs\/([a-f0-9]{32})(?:\/(.*))?$/.exec(path);
    if (!jobMatch) return { status: 404, body: { detail: "not_found" } };
    const [, jobId, tail = ""] = jobMatch;
    const record = jobs.get(jobId);
    if (!record || (actor !== record.owner && !record.contributors.includes(actor))) {
      return { status: 404, body: { detail: "unknown_job" } };
    }
    if (method === "GET" && tail === "") {
      return { status: 200, body: jobSummary(record, actor) };
    }
    if (method === "GET" && tail === "result") {
      return { status: 200, body: record.versions[record.versions.length - 1].bundle };
    }
    if (method === "GET" && tail.startsWith("versions/")) {
      const num = Number(tail.slice("versions/".length));
      const found = record.versions.find((v) => v.version === num);
      if (!found) return { status: 404, body: { detail: "unknown_version" } };
      return { status: 200, body: found.bundle };
    }
    if (method === "POST" && tail === "access") {
      if (actor !== record.owner) return { status: 403, body: { detail: "owner_required" } };
      const body = JSON.parse(rawBody || "{}");
      const target = body.participant;
      const action = body.action;
      if (action === "grant") {
        if (!record.contributors.includes(target) && target !== record.owner) {
          if (record.contributors.length >= 5) return { status: 409, body: { detail: "participant_limit" } };
          record.contributors.push(target);
        }
      } else if (action === "revoke") {
        record.contributors = record.contributors.filter((m) => m !== target);
      }
      return { status: 200, body: { contributors: [...record.contributors] } };
    }
    if (method === "POST" && tail === "contribute") {
      const body = JSON.parse(rawBody || "{}");
      if (record.versions.length >= 3) return { status: 409, body: { detail: "job_not_ready" } };
      const latest = record.versions[record.versions.length - 1];
      if (body.version_record_id !== latest.bundle.version_record_id) {
        return { status: 409, body: { detail: "stale_version" } };
      }
      const existingUrls = new Set(latest.bundle.run_result.artifacts.map((a) => a.source_url));
      if (existingUrls.has(body.url)) {
        return { status: 409, body: { detail: "source_already_present" } };
      }
      if (body.url === FAILING_URL) {
        record.mode = "contribute";
        record.state = "failed";
        record.phase = "finished";
        record.error = "seed_unavailable";
        record.slot_held = false;
        return { status: 202, body: jobSummary(record, actor) };
      }
      const nextVer = record.versions.length + 1;
      const nextBundle = makeBundle(nextVer, body.url);
      record.mode = "contribute";
      record.state = "partial";
      record.phase = "finished";
      record.error = null;
      record.slot_held = false;
      record.versions.push({
        version: nextVer,
        evidence_request_id: body.evidence_request_id,
        submitted_url: body.url,
        bundle: nextBundle,
      });
      return { status: 202, body: jobSummary(record, actor) };
    }
    return { status: 404, body: { detail: "not_found" } };
  }

  // Helper that wires a separate Playwright BrowserContext to the real local Next.js server
  // under the canonical https://...run.app origin, preserving per-context __Host-civiscope-live cookies!
  async function createHostedContext() {
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const jar = new Map(); // per-context cookie jar for __Host-civiscope-live

    await context.route(`${LIVE_PUBLIC_ORIGIN}/**`, async (route) => {
      const req = route.request();
      const url = new URL(req.url());
      const cookieHeader = Array.from(jar.entries())
        .map(([k, v]) => `${k}=${v}`)
        .join("; ");

      // Intercept /api/live/v1/demo/* after validating the real session cookie from this browser context
      if (url.pathname.startsWith("/api/live/v1/demo/")) {
        const sessionCookie = jar.get("__Host-civiscope-live");
        const actorMatch = /^([a-f0-9]{32})\./.exec(sessionCookie ?? "");
        if (!actorMatch) {
          await route.fulfill({
            status: 401,
            contentType: "application/json",
            body: JSON.stringify({ detail: "live_sign_in_required" }),
          });
          return;
        }
        const res = handleGateway(
          req.method(),
          url.pathname.slice("/api/live".length),
          actorMatch[1],
          req.postData() ?? ""
        );
        await route.fulfill({
          status: res.status,
          headers: { "Content-Type": "application/json", ...(res.headers ?? {}) },
          body: JSON.stringify(res.body),
        });
        return;
      }

      // Forward SSR pages, static assets, and POST /api/live/session to the real local Next.js server
      // using node:http so the exact Host header is preserved (undici fetch strips Host).
      const forwardHeaders = {
        host: LIVE_PUBLIC_HOST,
        ...(req.headers()["content-type"] ? { "content-type": req.headers()["content-type"] } : {}),
        ...(req.method() !== "GET" ? { origin: LIVE_PUBLIC_ORIGIN } : {}),
        ...(cookieHeader ? { cookie: cookieHeader } : {}),
      };
      const postBody =
        req.method() !== "GET" && req.method() !== "HEAD" ? req.postDataBuffer() ?? undefined : undefined;
      if (postBody) forwardHeaders["content-length"] = String(postBody.length);

      const upstream = await new Promise((resolve, reject) => {
        const out = httpRequest(
          {
            hostname: "127.0.0.1",
            port: webPort,
            path: `${url.pathname}${url.search}`,
            method: req.method(),
            headers: forwardHeaders,
          },
          (res) => {
            const chunks = [];
            res.on("data", (c) => chunks.push(c));
            res.on("end", () =>
              resolve({
                status: res.statusCode ?? 500,
                headers: res.headers,
                body: Buffer.concat(chunks),
              })
            );
          }
        );
        out.on("error", reject);
        if (postBody) out.write(postBody);
        out.end();
      });

      const setCookies = upstream.headers["set-cookie"] ?? [];
      for (const sc of Array.isArray(setCookies) ? setCookies : [setCookies]) {
        const [pair] = sc.split(";");
        const eq = pair.indexOf("=");
        if (eq > 0) jar.set(pair.slice(0, eq).trim(), pair.slice(eq + 1).trim());
      }
      const respHeaders = {};
      for (const [k, v] of Object.entries(upstream.headers)) {
        const lower = k.toLowerCase();
        if (
          lower === "set-cookie" ||
          lower === "content-encoding" ||
          lower === "transfer-encoding" ||
          lower === "connection" ||
          lower === "keep-alive" ||
          v === undefined
        ) {
          continue;
        }
        respHeaders[k] = Array.isArray(v) ? v.join(", ") : v;
      }
      if (upstream.status === 303 && typeof upstream.headers.location === "string") {
        if (req.resourceType() === "fetch" || req.resourceType() === "xhr") {
          const locUrl = new URL(upstream.headers.location, LIVE_PUBLIC_ORIGIN);
          if (locUrl.searchParams.get("access") === "invalid") {
            await route.fulfill({
              status: 401,
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ detail: "invalid_invite" }),
            });
            return;
          }
          await route.fulfill({
            status: 200,
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ok: true, redirect: locUrl.pathname + locUrl.search }),
          });
          return;
        }
        await route.fulfill({
          status: 200,
          headers: { "Content-Type": "text/html; charset=utf-8" },
          body: `<!doctype html><script>window.location.replace(${JSON.stringify(upstream.headers.location)});</script>`,
        });
        return;
      }
      await route.fulfill({
        status: upstream.status,
        headers: respHeaders,
        body: upstream.body,
      });
    });

    return context;
  }

  // Separate browser sessions for Citizen A (Owner) and Citizen B (Invited Contributor)
  const ctxA = await createHostedContext();
  const ctxB = await createHostedContext();
  const pageA = await ctxA.newPage();
  const pageB = await ctxB.newPage();

  // --- Citizen A: branded invitation screen (hosted title, 403 inline error, invalid -> valid) ---
  await pageA.goto(`${LIVE_PUBLIC_ORIGIN}/live-demo`, { waitUntil: "domcontentloaded" });
  await pageA.getByRole("heading", { name: "Sign in with an invitation code" }).waitFor();
  assert.equal(await pageA.title(), "Civiscope — Live investigation", "Hosted document title must not say development");
  await runAxe(pageA, "hosted-invite-screen-desktop");
  if (SCREENSHOT_DIR) {
    await pageA.screenshot({ path: join(SCREENSHOT_DIR, "hosted-invite-desktop.png"), fullPage: true });
  }

  // Verify a 403 invalid_origin JSON error from /api/live/session stays inline (never blank raw JSON)
  await pageA.route(`${LIVE_PUBLIC_ORIGIN}/api/live/session`, async (route) => {
    await route.fulfill({
      status: 403,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ detail: "invalid_origin" }),
    });
  }, { times: 1 });
  await pageA.locator("#live-invite").fill("origin-check-invite");
  await pageA.getByRole("button", { name: "Continue" }).click();
  await pageA.getByRole("alert").filter({ hasText: /request origin did not match/i }).waitFor();
  assert.equal(await pageA.getByRole("heading", { name: "Sign in with an invitation code" }).count(), 1);

  await pageA.locator("#live-invite").fill("bad-invite-code");
  await pageA.getByRole("button", { name: "Continue" }).click();
  await pageA.getByRole("alert").filter({ hasText: /invalid|could not sign in/i }).waitFor();

  await pageA.locator("#live-invite").fill(inviteA);
  await pageA.getByRole("button", { name: "Continue" }).click();
  await pageA.locator('[data-section="hosted-session-pill"]').getByText(actorA).waitFor();

  // Citizen A creates V1 investigation
  await pageA.getByRole("button", { name: "Investigate live" }).click();
  await pageA.locator('[data-section="hosted-access-panel"]').getByText("Investigation owner").waitFor();
  await pageA.getByText("Viewing V1 of 1 (max 3)", { exact: true }).waitFor();
  const sharedUrl = pageA.url();
  assert.match(sharedUrl, /\/live-demo\?job=11112222333344445555666677778888/);

  await runAxe(pageA, "hosted-owner-v1-desktop");
  await assertNoOverflow(pageA, "hosted-owner-v1-desktop");
  if (SCREENSHOT_DIR) {
    await pageA.screenshot({ path: join(SCREENSHOT_DIR, "hosted-owner-v1-desktop.png"), fullPage: true });
  }

  // --- Citizen B (separate browser session): opens shared link -> signs in -> Access required ---
  await pageB.goto(sharedUrl, { waitUntil: "domcontentloaded" });
  await pageB.getByText(/You are opening a shared investigation/i).waitFor();
  await pageB.locator("#live-invite").fill(inviteB);
  await pageB.getByRole("button", { name: "Continue" }).click();
  await pageB.locator('[data-section="hosted-access-required"]').waitFor();
  await pageB.locator('[data-section="hosted-access-required"]').getByText(actorB).waitFor();

  // --- Citizen A grants access to Citizen B ---
  await pageA.locator("#live-member").fill(actorB);
  await pageA.getByRole("button", { name: "Grant access" }).click();
  await pageA.getByText("1 / 5 contributors", { exact: true }).waitFor();
  await pageA.reload();
  await pageA.getByText("1 / 5 contributors", { exact: true }).waitFor();
  await pageA.getByRole("list", { name: "Authorized contributors" }).getByText(actorB).waitFor();
  await pageA.locator(".live-contributor-list").getByText(actorB).waitFor();

  // --- Citizen B checks access -> sees Invited contributor badge & NO owner form ---
  await pageB.getByRole("button", { name: "Check access again" }).click();
  await pageB.locator('[data-section="hosted-access-panel"]').getByText("Invited contributor").waitFor();
  assert.equal(await pageB.locator("#live-member").count(), 0, "Contributor must not see owner access form");
  await pageB.getByText("Viewing V1 of 1 (max 3)", { exact: true }).waitFor();

  // --- Citizen B tests source_already_present + seed_unavailable (V1 preserved), then publishes V2 ---
  await pageB.getByRole("button", { name: /Submit primary source/i }).first().click();
  await pageB.locator("#live-contrib-url").fill(WMO_URL);
  await pageB.getByRole("button", { name: "Collect source & create next version" }).click();
  await pageB.locator('[data-section="live-contribution-form"] [role="alert"]').filter({ hasText: /already stored/i }).waitFor();
  assert.equal(await pageB.getByRole("alert").filter({ hasText: /already stored/i }).count(), 1);

  await pageB.locator("#live-contrib-url").fill(FAILING_URL);
  await pageB.getByRole("button", { name: "Collect source & create next version" }).click();
  await pageB.locator('[data-section="live-contribution-form"] [role="alert"]').filter({ hasText: /previously published versions remain intact/i }).waitFor();
  assert.equal(await pageB.getByRole("alert").filter({ hasText: /previously published versions remain intact/i }).count(), 1);
  await pageB.getByText("Viewing V1 of 1 (max 3)", { exact: true }).waitFor();

  await pageB.locator("#live-contrib-url").fill(COPERNICUS_URL);
  await pageB.getByRole("button", { name: "Collect source & create next version" }).click();
  await pageB.getByText("Viewing V2 of 2 (max 3)", { exact: true }).waitFor({ timeout: 10_000 });
  await pageB.getByText("Candidate received", { exact: true }).first().waitFor();
  await pageB.getByText("Gap open", { exact: true }).first().waitFor();
  await pageB.locator('[data-section="bounded-claim-comparison"]').getByText("Bounded rule: contradicts").waitFor();
  await runAxe(pageB, "hosted-contributor-v2-desktop");
  if (SCREENSHOT_DIR) {
    await pageB.screenshot({ path: join(SCREENSHOT_DIR, "hosted-contributor-v2-desktop.png"), fullPage: true });
  }
  await pageB.setViewportSize({ width: 390, height: 844 });
  await assertNoOverflow(pageB, "hosted-contributor-v2-mobile");
  if (SCREENSHOT_DIR) {
    await pageB.screenshot({ path: join(SCREENSHOT_DIR, "hosted-contributor-v2-mobile.png"), fullPage: true });
  }
  await pageB.setViewportSize({ width: 1280, height: 800 });

  // --- Citizen A (still on V1) hits 409 stale_version -> Load latest version -> publishes V3 -> 3/3 cap ---
  await pageA.getByRole("button", { name: /Submit primary source/i }).first().click();
  await pageA.locator("#live-contrib-url").fill(MET_OFFICE_URL);
  await pageA.getByRole("button", { name: "Collect source & create next version" }).click();
  await pageA.getByRole("button", { name: "Load latest version" }).waitFor();
  await pageA.getByRole("button", { name: "Load latest version" }).click();
  await pageA.getByText("Viewing V2 of 2 (max 3)", { exact: true }).waitFor();

  await pageA.getByRole("button", { name: /Submit primary source/i }).first().click();
  await pageA.locator("#live-contrib-url").fill(MET_OFFICE_URL);
  await pageA.getByRole("button", { name: "Collect source & create next version" }).click();
  await pageA.getByText("Viewing V3 of 3 (max 3)", { exact: true }).waitFor({ timeout: 10_000 });
  await pageA.getByText("Version limit reached (3/3)", { exact: true }).waitFor();
  assert.equal(await pageA.getByRole("button", { name: /Submit primary source/i }).count(), 0);
  // Malformed Met Office date on V3 must be suppressed
  assert.equal((await pageA.locator("body").innerText()).includes("2025-01-10T03:00Z[Europe/London]"), false);

  // Switch V3 -> V1 -> V3
  await pageA.getByRole("button", { name: "Open V1" }).click();
  await pageA.getByText("Viewing V1 of 3 (max 3)", { exact: true }).waitFor();
  await pageA.getByRole("button", { name: "Back to latest (V3)" }).click();
  await pageA.getByText("Viewing V3 of 3 (max 3)", { exact: true }).waitFor();

  // --- Citizen A revokes Citizen B -> Citizen B loses access cleanly ---
  await pageA.locator(".live-contributor-item").getByRole("button", { name: "Revoke" }).click();
  await pageA.getByText("0 / 5 contributors", { exact: true }).waitFor();
  await pageB.goto(sharedUrl, { waitUntil: "domcontentloaded" });
  await pageB.locator('[data-section="hosted-access-required"]').waitFor();

  // --- Quota and session-expiry states ---
  nextErrorOverride = { status: 429, detail: "run_budget_exhausted" };
  await pageA.getByRole("button", { name: "Investigate live" }).click();
  await pageA.getByRole("alert").filter({ hasText: /run quota has been reached/i }).waitFor();

  nextErrorOverride = { status: 429, detail: "actor_rate_limit", retryAfter: "3600" };
  await pageA.getByRole("button", { name: "Investigate live" }).click();
  await pageA.getByRole("alert").filter({ hasText: /Retry after 3600 s/i }).waitFor();

  nextErrorOverride = { status: 429, detail: "download_budget_exhausted" };
  await pageA.getByRole("button", { name: "Open V1" }).click();
  await pageA.getByRole("alert").filter({ hasText: /evidence download quota/i }).waitFor();

  nextErrorOverride = { status: 503, detail: "live_window_closed" };
  await pageA.getByRole("button", { name: "Investigate live" }).click();
  await pageA.getByRole("alert").filter({ hasText: /window has closed/i }).waitFor();

  nextErrorOverride = { status: 401, detail: "live_sign_in_required" };
  await pageA.getByRole("button", { name: "Investigate live" }).click();
  await pageA.getByRole("button", { name: "Reload to sign in" }).waitFor();

  console.log("PASS: Two-citizen hosted collaboration (separate browser sessions), invitations, owner/contributor roles, V1-V3 cap, stale_version recovery, acquisition failure preservation, revocation, quota/window/session states, desktop/mobile + axe");
  await ctxA.close();
  await ctxB.close();
  webServer.kill("SIGTERM");
} finally {
  for (const child of processes) {
    try {
      child.kill("SIGTERM");
    } catch {
      // ignore
    }
  }
  await browser.close();
}
