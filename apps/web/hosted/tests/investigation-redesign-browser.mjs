import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { cp, mkdir, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const here = dirname(fileURLToPath(import.meta.url));
const webRoot = join(here, "..", "..");
const hostedRoot = join(webRoot, "hosted");
const standaloneDir = join(hostedRoot, ".next", "standalone");
const shotsDir = process.env.REDESIGN_SHOTS_DIR || "";

const JOB_CAN2025 = "55555555555555555555555555555555";

// The two passages of the published CAN V1 that cite "articles 82 et 84" (K's #180 F3), with
// their published request IDs and wording, plus an English plural and an English figure control.
const CAN_FR_CLAIM_1 =
  "La FRMF a estimé qu’en quittant le terrain momentanément, l’équipe du Sénégal avait violé les articles 82 et 84 des Règlements de la CAN, ce qui aurait dû conduire l’arbitre à arrêter le match de manière anticipée.";
const CAN_FR_CLAIM_2 =
  "Les articles 82 et 84 des Règlements de la CAN étant uniquement destinés à déterminer l’issue d’un match lorsque le comportement d’une équipe conduit l’arbitre à constater l’arrêt définitif de la partie, ils ne sont pas applicables dans cette affaire.";
const EN_PLURAL_CLAIM = "Articles 82 and 84 of the CAN Regulations only apply when the referee ends a match.";
const EN_FIGURE_CONTROL = "The article was shared 84,000 times in the week after the final.";
const PUBLISHED_FIGURE_TITLE = "Find the source of this figure";
const PUBLISHED_FIGURE_ACTION = "Submit the original report, dataset or measurement record that gives the figure and its scope.";
const LEGAL_CASES = [
  { id: "erq_49280afb077209c5d6f1496b2200a8ba", quote: CAN_FR_CLAIM_1, legal: true },
  { id: "erq_851baf991ed4858d4091219961f359ac", quote: CAN_FR_CLAIM_2, legal: true },
  { id: "erq_00000000000000000000000000000020", quote: EN_PLURAL_CLAIM, legal: true },
  { id: "erq_00000000000000000000000000000021", quote: EN_FIGURE_CONTROL, legal: false },
];
const VR_V1 = "a1111111-1111-5111-8111-111111111111";
const MV_V1 = "mv_can2025_000000000000000001";

function makeCan2025Bundle() {
  const base = "https://cafonline.example.org/can-2025";
  const seedText =
    "The CAF Disciplinary Board imposed a fine of $50,000 following the quarter-final incident. Pursuant to Article 45, Article 82, Article 104, and Article 131 of the CAF Disciplinary Code, the federation may appeal within three days." +
    " " + CAN_FR_CLAIM_1 + " " + CAN_FR_CLAIM_2 + " " + EN_PLURAL_CLAIM + " " + EN_FIGURE_CONTROL;
  const quoteFine = "The CAF Disciplinary Board imposed a fine of $50,000 following the quarter-final incident.";

  const pageSpecs = [
    {
      id: "av_can_1",
      url: `${base}/disciplinary-decision-2025`,
      title: "CAN 2025 Disciplinary Board Decision on Quarter-Final Incident",
      method: "seed",
      text: seedText,
    },
    {
      id: "av_can_2",
      url: `${base}/appeal-procedure-overview`,
      title: "CAF Disciplinary Code — Appeal Procedure Summary",
      method: "hyperlink",
      text: "The CAF Disciplinary Board imposed a fine of $50,000 following the quarter-final incident. Appeals follow standard procedure.",
    },
    {
      id: "av_can_3",
      url: `${base}/schedule-matchday-5`,
      title: "CAN 2025 Match Schedule & Stadium Guide (unrelated footer link)",
      method: "hyperlink",
      text: "Full stadium guide and kickoff times for Matchday 5 across host cities.",
    },
    {
      id: "av_can_4",
      url: `${base}/ticketing-faq`,
      title: "CAN 2025 Ticketing FAQ (unrelated navigation link)",
      method: "hyperlink",
      text: "Frequently asked questions about digital match tickets and gate entry.",
    },
    {
      id: "av_can_5",
      url: `${base}/media-accreditation`,
      title: "Media Accreditation Portal Notice (unrelated link)",
      method: "hyperlink",
      text: "Press accreditation deadlines for tournament photographers and broadcasters.",
    },
  ];

  const requests = [
    {
      request_id: "erq_00000000000000000000000000000001",
      kind: "claim_primary_evidence",
      type_label: "Claim primary evidence",
      title: "Primary signed disciplinary ruling confirming the $50,000 fine",
      reason: "Article states a $50,000 disciplinary fine without linking the official signed ruling PDF.",
      action: "Submit the official CAF Disciplinary Board decision PDF or an independent federation release.",
      limitation_codes: [],
      gap: { state: "open", detail: "Awaiting primary source" },
      references: [
        {
          artifact_version_id: "av_can_1",
          label: pageSpecs[0].title,
          role: "claim_passage",
          quote: quoteFine,
          span: { start: 0, end: Array.from(quoteFine).length },
        },
      ],
      candidate: { state: "none", items: [] },
    },
    {
      request_id: "erq_00000000000000000000000000000002",
      kind: "claim_primary_evidence",
      type_label: "Claim primary evidence",
      title: "Three-day appeal deadline confirmation from official regulations",
      reason: "Article cites a three-day appeal window without linking the current edition of the code.",
      action: "Submit the published CAF Disciplinary Code text showing the appeal window.",
      limitation_codes: [],
      gap: { state: "open", detail: "Awaiting primary source" },
      references: [
        {
          artifact_version_id: "av_can_1",
          label: pageSpecs[0].title,
          role: "claim_passage",
          quote: "the federation may appeal within three days.",
          span: {
            start: seedText.indexOf("the federation"),
            end: seedText.indexOf("the federation") + "the federation may appeal within three days.".length,
          },
        },
      ],
      candidate: { state: "none", items: [] },
    },
    ...[45, 82, 104, 131, 148].map((artNum, idx) => {
      const q =
        artNum === 148
          ? "Pursuant to Article 45, Article 82, Article 104, and Article 131"
          : `Article ${artNum}`;
      const start = Math.max(0, seedText.indexOf(q));
      return {
        request_id: `erq_0000000000000000000000000000001${idx}`,
        kind: "claim_primary_evidence",
        type_label: "Claim primary evidence",
        title: `Figure verification: Article ${artNum}`,
        reason: `Automated extractor flagged Article ${artNum} as a numeric figure.`,
        action: "Submit primary regulatory text if this statutory citation is disputed.",
        limitation_codes: [],
        gap: { state: "open", detail: "Awaiting primary source" },
        references: [
          {
            artifact_version_id: "av_can_1",
            label: pageSpecs[0].title,
            role: "claim_passage",
            quote: q,
            span: { start, end: start + Array.from(q).length },
          },
        ],
        candidate: { state: "none", items: [] },
      };
    }),
    ...LEGAL_CASES.map(({ id, quote }) => {
      const start = Array.from(seedText.slice(0, seedText.indexOf(quote))).length;
      return {
        request_id: id,
        kind: "claim_primary_evidence",
        type_label: "Primary evidence for a claim",
        title: PUBLISHED_FIGURE_TITLE,
        reason: "The search of stored passages found no distinct related passage for this claim.",
        action: PUBLISHED_FIGURE_ACTION,
        limitation_codes: [],
        gap: { state: "open", detail: "Someone needs to check whether a primary record addresses the claim." },
        references: [
          {
            artifact_version_id: "av_can_1",
            label: pageSpecs[0].title,
            role: "claim_passage",
            quote,
            span: { start, end: start + Array.from(quote).length },
          },
        ],
        candidate: { state: "none", items: [] },
      };
    }),
  ];

  return {
    format: 1,
    analysis_seconds: 0.42,
    version_record_id: VR_V1,
    comparison_profile: {
      profile: "semantic",
      method: "semantic-nli-v1",
      model: "deberta-v3-nli-onnx",
      fallback: false,
      description: "Hybrid deterministic rules with model-assisted passage comparison.",
    },
    claim_comparisons: {
      contract: "claim-comparison-1",
      version_record_id: VR_V1,
      machine_version_id: MV_V1,
      items: [
        {
          request_id: "erq_00000000000000000000000000000001",
          claim_text: quoteFine,
          finding_origin: "repeated",
          verdict: "insufficient",
          reason: "shared_wording_only",
          source_independence: "shared_wording",
          detail: "The linked appeal summary repeats the same sentence verbatim from the same publisher; not independent corroboration.",
          sources: [
            {
              record_id: VR_V1,
              version_id: "av_can_2",
              label: pageSpecs[1].title,
              role: "compared_passage",
            },
          ],
        },
      ],
    },
    machine_version: {
      generated_by: "machine",
      machine_version_id: MV_V1,
      investigation_id: `demo-${JOB_CAN2025}`,
      run_id: "run-can2025-1",
      created_at: "2026-12-02T10:00:00Z",
      run_status: "partial",
      stop_reason: "page_budget_exhausted",
      artifacts: pageSpecs.map((p, i) => ({
        artifact_id: `a${i + 1}`,
        version_id: p.id,
        source_url: p.url,
        text_digest: "c".repeat(64),
      })),
      chronology: pageSpecs.map((p) => ({
        version_id: p.id,
        source_url: p.url,
        title: p.title,
        declared_published_at: "2026-12-01T14:00:00Z",
        collected_at: "2026-12-02T10:00:00Z",
      })),
      relationships: [
        {
          source_version_id: "av_can_1",
          target_version_id: "av_can_2",
          relationship_type: "explicit_hyperlink",
          basis: "observed",
          supporting_spans: [],
          method: { name: "html-links", version: "1" },
          limitations: [],
        },
        {
          source_version_id: "av_can_1",
          target_version_id: "av_can_2",
          relationship_type: "shared_text",
          basis: "observed",
          supporting_spans: [],
          method: { name: "exact-passage", version: "1" },
          limitations: [],
        },
        {
          source_version_id: "av_can_1",
          target_version_id: "av_can_3",
          relationship_type: "explicit_hyperlink",
          basis: "observed",
          supporting_spans: [],
          method: { name: "html-links", version: "1" },
          limitations: [],
        },
        {
          source_version_id: "av_can_1",
          target_version_id: "av_can_4",
          relationship_type: "topical_similarity",
          basis: "machine_inferred",
          score: 0.64,
          score_semantics: "ordinal_rank_only",
          supporting_spans: [],
          method: { name: "seed-anchored-bm25", version: "1" },
          limitations: [],
        },
      ],
      methods: [{ name: "seed-anchored-bm25", version: "1" }],
      coverage_limitations: [
        { code: "robots_disallowed", message: "1 external press link was skipped due to robots.txt." },
      ],
      analysis_limitations: [],
      suppressed_by_correction: [],
    },
    evidence_requests: {
      contract: "evidence-request-1",
      generated_by: "machine",
      state: "available",
      version_record_id: VR_V1,
      machine_version_id: MV_V1,
      rules: { name: "claim-evidence-requests", version: "4" },
      incomplete: [],
      comparison: null,
      requests,
    },
    run_result: {
      connector: "public",
      status: "partial",
      stop_reason: "page_budget_exhausted",
      started_at: "2026-12-02T10:00:00Z",
      finished_at: "2026-12-02T10:00:12Z",
      request: { seed_url: pageSpecs[0].url },
      acquisitions: [
        ...pageSpecs.map((p) => ({
          requested_url: p.url,
          final_url: p.url,
          fetch_status: "fetched",
          discovery_parent_url: p.method === "seed" ? null : pageSpecs[0].url,
        })),
        {
          requested_url: "https://independent-sports.example.net/can-2025-ruling",
          final_url: null,
          fetch_status: "blocked_by_robots",
          discovery_parent_url: pageSpecs[0].url,
        },
      ],
      artifacts: pageSpecs.map((p, i) => ({
        artifact_id: `a${i + 1}`,
        version_id: p.id,
        source_url: p.url,
        text_digest: "c".repeat(64),
        title: p.title,
        text: p.text,
        passages: [{ passage_id: "p1", start: 0, end: Array.from(p.text).length }],
        provenance: { connector: "public", collected_at: "2026-12-02T10:00:00Z", discovery_method: p.method },
        declared_published_at: "2026-12-01T14:00:00Z",
      })),
    },
  };
}

async function startHostedServer() {
  await cp(join(hostedRoot, ".next", "static"), join(standaloneDir, "hosted", ".next", "static"), {
    recursive: true,
    force: true,
  });
  await cp(join(hostedRoot, "public"), join(standaloneDir, "hosted", "public"), {
    recursive: true,
    force: true,
  });
  const catalogFile = join(standaloneDir, "test-redesign-catalog.json");
  await writeFile(
    catalogFile,
    JSON.stringify({ contract: "civiscope-publication-1", investigations: [] }),
    "utf8"
  );
  const port = 36500 + Math.floor(Math.random() * 1000);
  const child = spawn("node", ["hosted/server.js"], {
    cwd: standaloneDir,
    env: {
      ...process.env,
      PORT: String(port),
      HOSTNAME: "127.0.0.1",
      NODE_ENV: "production",
      CIVISCOPE_PUBLICATION_FILE: catalogFile,
      HOSTED_CITIZEN_ENABLED: "true",
      HOSTED_FIREBASE_PROJECT_ID: "demo-civiscope",
      HOSTED_FIREBASE_WEB_API_KEY: "AIzaSyDemoKeyForRedesignTest12345",
      HOSTED_FIREBASE_AUTH_DOMAIN: "demo-civiscope.firebaseapp.com",
      HOSTED_FIREBASE_AUTH_EMULATOR_URL: "http://127.0.0.1:9099",
      HOSTED_LIVE_DEV_GATEWAY_ORIGIN: "http://127.0.0.1:8787",
    },
    stdio: ["ignore", "pipe", "pipe"],
  });
  const origin = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 60; i++) {
    try {
      const r = await fetch(`${origin}/healthz`);
      if (r.ok) return { child, origin };
    } catch {
      // wait
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  child.kill();
  throw new Error("Hosted standalone server did not become ready");
}

async function main() {
  if (shotsDir) await mkdir(shotsDir, { recursive: true });
  const { child, origin } = await startHostedServer();
  const browser = await chromium.launch();

  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();

    await page.route(`${origin}/api/investigations/**`, async (route) => {
      const url = new URL(route.request().url());
      const path = url.pathname.replace(/^\/api\/investigations\//, "");
      if (path === `v1/demo/jobs/${JOB_CAN2025}`) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            id: JOB_CAN2025,
            mode: "live",
            state: "partial",
            phase: "finished",
            progress: 100,
            elapsed_seconds: 12,
            has_result: true,
            error: null,
            slot_held: false,
            visibility: "public_open",
            can_contribute: true,
            can_manage_visibility: false,
            latest_version: 1,
            directory: {
              title: "CAN 2025 Disciplinary Committee Decision ($50,000 fine)",
              question: "Is the reported $50,000 fine backed by an official signed ruling outside CAF press summaries?",
              publisher: "cafonline.example.org",
              open_request_count: 7,
            },
            versions: [
              {
                version: 1,
                version_record_id: VR_V1,
                machine_version_id: MV_V1,
                contributed_by: "owner",
                created_at: 1796200000,
              },
            ],
          }),
        });
      }
      if (path.startsWith(`v1/demo/jobs/${JOB_CAN2025}/`)) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify(makeCan2025Bundle()),
        });
      }
      return route.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ detail: "not_found" }) });
    });

    // 1. Load CAN 2025 investigation at desktop 1440px: Findings by default, process metrics and
    // the graph under Connections.
    await page.goto(`${origin}/investigations/${JOB_CAN2025}`, { waitUntil: "domcontentloaded" });
    await page.locator('[data-section="findings-summary"]').waitFor({ timeout: 10000 });
    assert.equal(await page.getByRole("tab", { name: "Findings" }).getAttribute("aria-selected"), "true");
    assert.equal(await page.locator('[data-section="citizen-findings"]').getAttribute("data-findings-state"), "not_compared");
    assert.equal(await page.locator('[data-section="open-question"][data-question-kind="claim"]').count(), 11);
    await page.getByRole("tab", { name: /^Connections/ }).click();
    await page.locator('[data-section="investigation-overview"]').waitFor({ timeout: 10000 });
    await page.locator('[data-section="coverage-callout"]').getByText("Single-publisher concentration").waitFor({ timeout: 5000 });
    await page.locator('[data-section="version-timeline"]').waitFor({ timeout: 5000 });
    await page.locator('[data-section="evidence-graph"]').waitFor({ timeout: 5000 });
    if (shotsDir) await page.screenshot({ path: join(shotsDir, "can2025-connections-graph-1440.png"), fullPage: true });
    console.log("PASS 1: CAN 2025 findings by default; overview, single-publisher callout, version timeline and graph under Connections");

    // 2. Test interactive graph node inspection + accessible list toggle
    await page.locator('[data-section="evidence-graph"] svg g[role="button"]').nth(1).click();
    await page.locator('[data-section="graph-inspector"]').getByRole("button", { name: /Read saved copy/i }).click();
    await page.locator('[data-section="saved-passage-reader"]').waitFor({ timeout: 5000 });
    await page.locator('[data-section="saved-passage-reader"]').getByRole("button", { name: "Close reader" }).click();
    await page.getByRole("button", { name: "Accessible list" }).click();
    await page.locator('[data-section="graph-accessible-list"]').waitFor({ timeout: 5000 });
    await page.getByRole("button", { name: "Graph", exact: true }).click();
    console.log("PASS 2: Interactive graph node inspector, passage reader, and accessible list toggle work");

    // 3. Help investigate tab: prioritized grouping (2 featured + 5 expandable statutory refs)
    await page.getByRole("tab", { name: /Help investigate/i }).click();
    await page.locator('[data-section="grouped-evidence-requests"]').waitFor({ timeout: 5000 });
    const initialCards = await page.locator('[data-section="grouped-evidence-requests"] article[data-request-id]').count();
    assert.equal(initialCards, 2, `Expected 2 prioritized featured cards initially, got ${initialCards}`);
    const expandBtn = page.getByRole("button", { name: /Show 9 more requests in this group/i });
    await expandBtn.waitFor({ timeout: 5000 });
    if (shotsDir) await page.screenshot({ path: join(shotsDir, "can2025-evidence-grouped-1440.png"), fullPage: true });
    await expandBtn.click();
    const expandedCards = await page.locator('[data-section="grouped-evidence-requests"] article[data-request-id]').count();
    assert.equal(expandedCards, 11, `Expected all 11 cards after expanding, got ${expandedCards}`);
    console.log("PASS 3: CAN 2025 repetitive statutory-article requests cleanly grouped (2 featured + 9 expandable)");

    // 3b. K's F3: plural "articles 82 et 84" asks for the legal text, not a dataset. Published IDs,
    // the exact quoted span and the published wording stay on the card.
    for (const { id, quote, legal } of LEGAL_CASES) {
      const card = page.locator(`article[data-request-id="${id}"]`);
      await card.waitFor({ timeout: 5000 });
      assert.match(await card.locator("blockquote").innerText(), new RegExp(quote.slice(0, 40).replace(/[.*+?^${}()|[\]\\]/g, "\\$&")));
      const helps = await card.locator('[data-field="what-helps"]').innerText();
      if (legal) {
        assert.equal(await card.getByText("Legal reference", { exact: true }).count(), 1, `${id} not flagged as a legal reference`);
        assert.match(helps, /published text of the cited (articles|provisions)/i, `${id}: ${helps}`);
        assert.doesNotMatch(helps, /dataset|measurement/i, `${id} still asks for a dataset: ${helps}`);
        const published = card.locator('[data-field="published-request-wording"]');
        assert.match(await published.textContent(), new RegExp(PUBLISHED_FIGURE_ACTION.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")));
      } else {
        assert.equal(await card.getByText("Legal reference", { exact: true }).count(), 0, `${id} wrongly flagged as legal`);
        assert.match(helps, /dataset or measurement record/);
      }
    }
    const frenchCard = page.locator(`article[data-request-id="${LEGAL_CASES[0].id}"]`);
    await frenchCard.scrollIntoViewIfNeeded();
    if (shotsDir) await frenchCard.screenshot({ path: join(shotsDir, "can2025-legal-plural-guidance-1440.png") });
    await frenchCard.getByRole("button", { name: "Read exact passage" }).click();
    const reader = page.locator('[data-section="saved-passage-reader"]');
    await reader.waitFor({ timeout: 5000 });
    assert.equal((await reader.locator("mark").allTextContents()).join(""), CAN_FR_CLAIM_1);
    await page.waitForTimeout(400);
    const markBox = await reader.locator("mark").first().boundingBox();
    assert.ok(markBox && markBox.y >= 0 && markBox.y < 900, `exact passage highlight at y=${markBox?.y}`);
    await reader.getByRole("button", { name: "Close reader" }).click();
    console.log("PASS 3b: French plural and English article references ask for legal records, English figure control unchanged, exact span opens in view");

    // 4. Sources, Connections, and Methodology tabs
    await page.getByRole("tab", { name: /^Sources/i }).click();
    await page.locator('[data-section="saved-sources"]').waitFor({ timeout: 5000 });
    assert.equal(await page.locator('[data-section="saved-sources"] li').count(), 5);

    await page.getByRole("tab", { name: /^Connections/i }).click();
    await page.locator('[data-section="connections-panel"]').getByText("Observed connections").waitFor({ timeout: 5000 });
    await page.locator('[data-section="connections-panel"]').getByText("Model suggestions (kept separate)").waitFor({ timeout: 5000 });

    await page.getByRole("tab", { name: /^Methodology/i }).click();
    await page.locator('[data-section="methodology-panel"]').getByText("blocked by robots").waitFor({ timeout: 5000 });
    console.log("PASS 4: Sources, Observed-vs-Suggested Connections, and Methodology tabs verified");

    // 5. Responsive check: 0px horizontal overflow across 320, 360, 390, 768, 1440px
    for (const width of [320, 360, 390, 768, 1440]) {
      await page.setViewportSize({ width, height: 844 });
      await page.goto(`${origin}/investigations/${JOB_CAN2025}`, { waitUntil: "domcontentloaded" });
      await page.locator('[data-section="findings-summary"]').waitFor({ timeout: 10000 });
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      assert.ok(overflow <= 1, `Horizontal overflow ${overflow}px at ${width}px`);
      await page.goto(`${origin}/investigations/${JOB_CAN2025}?tab=connections`, { waitUntil: "domcontentloaded" });
      await page.locator('[data-section="investigation-overview"]').waitFor({ timeout: 10000 });
      const graphOverflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      assert.ok(graphOverflow <= 1, `Horizontal overflow ${graphOverflow}px at ${width}px on Connections`);
      if (width === 390 && shotsDir) {
        await page.screenshot({ path: join(shotsDir, "can2025-findings-390.png"), fullPage: true });
      }
    }
    console.log("PASS 5: 0px horizontal overflow on redesigned investigation page at 320/360/390/768/1440px");
  } finally {
    await browser.close();
    child.kill("SIGTERM");
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
