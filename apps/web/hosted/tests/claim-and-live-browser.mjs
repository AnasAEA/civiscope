import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { copyFile, mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import axe from "axe-core";
import { chromium } from "playwright";

/**
 * End-to-end browser verification for:
 * 1. Claim intelligence in CitizenDossierView (both v2 and v3 evidence-request rules,
 *    simultaneous Candidate received + Gap open, exact code-point span highlighting,
 *    contribution wiring, historical version preservation, desktop + mobile + axe).
 * 2. Isolated live investigation interface (/live):
 *    - Returns 404 when HOSTED_LIVE_INVESTIGATION_ENABLED is not set.
 *    - Renders format-1 analysis bundles (real WMO bundle when provided via arg/env,
 *      or synthetic WMO-shaped format-1 fallback) through InvestigationDossier,
 *      EvidenceNeeded, and EvidenceReaderContent.
 *    - Verifies explicit Offline replay labelling, publisher/acquisition table,
 *      source overlap, exact passage highlighting, desktop + mobile + axe.
 */

const SCREENSHOT_DIR = process.env.CIVISCOPE_SCREENSHOT_DIR || "";
const REPLAY_BUNDLE_PATH = process.argv[2] || process.env.CIVISCOPE_LIVE_REPLAY_BUNDLE || "";

const PROJECT_ID = "demo-civiscope";
const UUID_PRINCIPAL = "8cfe424a-f9e2-49ba-a8d9-73237524aebb";
const UUID_INV = "5e6f7081-1111-4222-8333-444455559999";
const UUID_VER_1 = "7d1c5f0e-0001-4a41-8e41-000000000001";
const UUID_VER_2 = "7d1c5f0e-0002-4a41-8e41-000000000002";
const MACHINE_VER_1 = "mv_11111111111111111111111111111111";
const MACHINE_VER_2 = "mv_22222222222222222222222222222222";
const ART_SEED = "av_689f096158ca617f41e40035ea324ba7";
const ART_RELATED = "av_443045c9b2ca3383241344d07851e359";
const ART_REPEATED = "av_2eed1d6b2efac4cf21b96975ecec2fdf";
const ART_CANDIDATE = "av_5e3f7fcba2e4df1ccee9e52fa6833b30";
const ERQ_CLAIM = "erq_7573e69a60ee45851f27b7ea2d870d95";
const ERQ_GENERAL = "erq_11111111111111111111111111111111";
const NOW_V1 = "2026-12-01T10:00:00+00:00";
const NOW_V2 = "2026-12-01T10:15:00+00:00";

const SEED_PREFIX = "Alerte locale 🌊 — ";
const CLAIM_QUOTE =
  "Depuis 48 heures, l'usine chimique Chem-Industrie relâche illégalement des milliers de litres d'une boue visqueuse d'un bleu fluorescent directement dans le cours d'eau local.";
const SEED_TEXT = `${SEED_PREFIX}${CLAIM_QUOTE} Les riverains attendent les résultats d'analyse.`;
const CLAIM_START = Array.from(SEED_PREFIX).length;
const CLAIM_END = CLAIM_START + Array.from(CLAIM_QUOTE).length;

function makeSyntheticLiveBundle() {
  const wmoUrl =
    "https://public.wmo.int/media/news/wmo-confirms-2024-warmest-year-record-about-155degc-above-pre-industrial-level";
  const copernicusUrl =
    "https://climate.copernicus.eu/copernicus-2024-first-year-exceed-15degc-above-pre-industrial-level";
  const wmoText =
    "WMO confirms 2024 as warmest year on record at about 1.55°C above pre-industrial level. While the consolidated figure is 1.55°C, not all show the temperature anomaly above 1.5 °C across the six international datasets.";
  const quote = "not all show the temperature anomaly above 1.5 °C";
  const start = Array.from(wmoText.slice(0, wmoText.indexOf(quote))).length;
  const end = start + Array.from(quote).length;

  return {
    format: 1,
    analysis_seconds: 0.084,
    version_record_id: "3d088655-1f4d-432d-9e91-fde718a14ed2",
    run_result: {
      contract_version: "1",
      status: "complete",
      stop_reason: "page_budget_exhausted",
      started_at: "2026-12-01T14:00:00Z",
      finished_at: "2026-12-01T14:00:09Z",
      request: { seed_url: wmoUrl },
      budget: {
        page_fetches: 5,
        max_page_fetches: 5,
        elapsed_seconds: 9.6,
        max_elapsed_seconds: 22,
      },
      acquisitions: [
        {
          requested_url: wmoUrl,
          final_url: wmoUrl,
          fetch_status: "fetched",
          discovery_parent_url: null,
        },
        {
          requested_url: copernicusUrl,
          final_url: copernicusUrl,
          fetch_status: "fetched",
          discovery_parent_url: wmoUrl,
        },
        {
          requested_url: "https://doi.org/10.1007/s00376-025-4541-3",
          final_url: null,
          fetch_status: "blocked_by_robots",
          discovery_parent_url: wmoUrl,
        },
      ],
      artifacts: [
        {
          artifact_id: "a_wmo",
          version_id: "av_wmo_seed",
          source_url: wmoUrl,
          text_digest: "a".repeat(64),
          title: "WMO confirms 2024 as warmest year on record",
          text: wmoText,
          passages: [{ passage_id: "p1", start: 0, end: Array.from(wmoText).length }],
          provenance: {
            connector: "public",
            collected_at: "2026-12-01T14:00:02Z",
            discovery_method: "seed",
          },
          declared_published_at: null,
        },
      ],
    },
    machine_version: {
      generated_by: "machine",
      machine_version_id: "mv_wmo_synthetic_0000000000000001",
      investigation_id: "demo-wmo-synthetic",
      run_id: "run-wmo-synthetic",
      created_at: "2026-12-01T14:00:09Z",
      run_status: "complete",
      stop_reason: "page_budget_exhausted",
      artifacts: [
        {
          artifact_id: "a_wmo",
          version_id: "av_wmo_seed",
          source_url: wmoUrl,
          text_digest: "a".repeat(64),
        },
      ],
      chronology: [
        {
          version_id: "av_wmo_seed",
          source_url: wmoUrl,
          title: "WMO confirms 2024 as warmest year on record",
          declared_published_at: null,
          collected_at: "2026-12-01T14:00:02Z",
        },
      ],
      relationships: [],
      methods: [{ name: "seed-anchored-bm25", version: "1" }],
      coverage_limitations: [],
      analysis_limitations: [],
      suppressed_by_correction: [],
    },
    evidence_requests: {
      contract: "evidence-request-1",
      generated_by: "machine",
      rules: { name: "civiscope-evidence-rules", version: "2" },
      investigation_id: "demo-wmo-synthetic",
      machine_version_id: "mv_wmo_synthetic_0000000000000001",
      version_record_id: "3d088655-1f4d-432d-9e91-fde718a14ed2",
      applied_revision: 1,
      state: "available",
      unavailable_reason: null,
      incomplete: [],
      requests: [
        {
          request_id: "erq_a2d4a3cda4dffaaca040caa2b8a34ff1",
          kind: "insufficient_independent_corroboration",
          type_label: "Independent corroboration",
          title: "Find an independently sourced account",
          reason: "No stored page is established as independent of the reported page.",
          action: "Submit a primary record from an independent dataset or archive.",
          target: null,
          references: [
            {
              role: "reported_page",
              artifact_version_id: "av_wmo_seed",
              label: "Reported page",
              span: null,
            },
          ],
          attempts: [],
          limitation_codes: [],
          gap: {
            state: "open",
            rule: "needs_review",
            detail: "Someone needs to check whether an independent record addresses the report.",
          },
          candidate: { state: "none", items: [] },
        },
      ],
      comparison: null,
    },
    review_spans: [
      {
        source_url: wmoUrl,
        span: { artifact_version_id: "av_wmo_seed", start, end, quote },
      },
    ],
    source_overlap: [
      {
        kind: "common_outbound_link",
        version_ids: ["av_wmo_seed"],
        url: copernicusUrl,
      },
    ],
  };
}

function makeFakeJwt(uid, email) {
  const nowSec = Math.floor(Date.now() / 1000);
  const b64 = (obj) => Buffer.from(JSON.stringify(obj)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({
    iss: `https://securetoken.google.com/${PROJECT_ID}`,
    aud: PROJECT_ID,
    sub: uid,
    user_id: uid,
    email,
    email_verified: true,
    auth_time: nowSec,
    firebase: { sign_in_provider: "password" },
    iat: nowSec,
    exp: nowSec + 3600,
  })}.`;
}

function makeCitizenVersion(sequence, recordId, machineVersionId, includeCandidate) {
  const artifacts = [
    {
      artifact_id: "a1",
      version_id: ART_SEED,
      source_url: "http://eco-lanceur.example/scandale_boue_bleue.html",
      text_digest: "a".repeat(64),
    },
    {
      artifact_id: "a2",
      version_id: ART_RELATED,
      source_url: "http://chem-industrie.example/communique.html",
      text_digest: "b".repeat(64),
    },
    {
      artifact_id: "a3",
      version_id: ART_REPEATED,
      source_url: "http://archives.eco-lanceur.example/reprise.html",
      text_digest: "c".repeat(64),
    },
    ...(includeCandidate
      ? [
          {
            artifact_id: "a4",
            version_id: ART_CANDIDATE,
            source_url: "http://global-eco.example/english_paraphrase.html",
            text_digest: "d".repeat(64),
          },
        ]
      : []),
  ];

  const chronology = [
    {
      version_id: ART_SEED,
      source_url: "http://eco-lanceur.example/scandale_boue_bleue.html",
      title: "Scandale de la Boue Bleue",
      declared_published_at: null,
      collected_at: NOW_V1,
    },
    {
      version_id: ART_RELATED,
      source_url: "http://chem-industrie.example/communique.html",
      title: "Communiqué technique Chem-Industrie",
      declared_published_at: null,
      collected_at: NOW_V1,
    },
    {
      version_id: ART_REPEATED,
      source_url: "http://archives.eco-lanceur.example/reprise.html",
      title: "Archive Boue Bleue",
      declared_published_at: null,
      collected_at: NOW_V1,
    },
    ...(includeCandidate
      ? [
          {
            version_id: ART_CANDIDATE,
            source_url: "http://global-eco.example/english_paraphrase.html",
            title: "Ecological Disaster: Toxic Blue Mud",
            declared_published_at: null,
            collected_at: NOW_V2,
          },
        ]
      : []),
  ];

  return {
    version_record_id: recordId,
    investigation_id: UUID_INV,
    sequence,
    machine_version_id: machineVersionId,
    previous_version_record_id: sequence === 2 ? UUID_VER_1 : null,
    input_revision: sequence,
    created_at: sequence === 2 ? NOW_V2 : NOW_V1,
    version: {
      generated_by: "machine",
      machine_version_id: machineVersionId,
      investigation_id: UUID_INV,
      run_id: `run_${sequence}`,
      created_at: sequence === 2 ? NOW_V2 : NOW_V1,
      run_status: "complete",
      stop_reason: "frontier_exhausted",
      artifacts,
      chronology,
      relationships: [],
      methods: [{ name: "seed-anchored-bm25", version: "1" }],
      coverage_limitations: [],
      analysis_limitations: [],
      suppressed_by_correction: [],
      changes:
        sequence === 2
          ? {
              previous_version_id: MACHINE_VER_1,
              added_artifact_versions: [ART_CANDIDATE],
              removed_artifact_versions: [],
              added_relationships: [],
              removed_relationships: [],
              changed_relationships: [],
              other_changes: [],
            }
          : null,
    },
    relationship_refs: [],
  };
}

function makeEvidenceRequestsBody(rulesVersion, includeCandidate) {
  const recordId = includeCandidate ? UUID_VER_2 : UUID_VER_1;
  const machineVersionId = includeCandidate ? MACHINE_VER_2 : MACHINE_VER_1;
  const generalRequest = {
    request_id: ERQ_GENERAL,
    kind: "insufficient_independent_corroboration",
    type_label: "Independent corroboration",
    title: "Find an independently sourced account",
    reason: "No stored page is established as independent of the reported page.",
    action: "Submit a primary record from an independent publisher.",
    target: null,
    references: [
      {
        role: "reported_page",
        artifact_version_id: ART_SEED,
        label: "Reported page",
        span: null,
      },
    ],
    attempts: [],
    limitation_codes: [],
    gap: {
      state: "open",
      rule: "needs_review",
      detail: "Independent corroboration requires human review.",
    },
    candidate: { state: "none", items: [] },
  };

  if (rulesVersion === "2") {
    return {
      contract: "evidence-request-1",
      generated_by: "machine",
      rules: { name: "civiscope-evidence-rules", version: "2" },
      investigation_id: UUID_INV,
      machine_version_id: machineVersionId,
      version_record_id: recordId,
      applied_revision: includeCandidate ? 2 : 1,
      state: "available",
      unavailable_reason: null,
      incomplete: [],
      requests: [generalRequest],
      comparison: null,
    };
  }

  return {
    contract: "evidence-request-1",
    generated_by: "machine",
    rules: { name: "civiscope-evidence-rules", version: "3" },
    investigation_id: UUID_INV,
    machine_version_id: machineVersionId,
    version_record_id: recordId,
    applied_revision: includeCandidate ? 2 : 1,
    state: "available",
    unavailable_reason: null,
    incomplete: [],
    requests: [
      {
        request_id: ERQ_CLAIM,
        kind: "claim_primary_evidence",
        type_label: "Primary evidence for a claim",
        title: "Find the source of this figure",
        reason: "The reported page states a quantitative claim.",
        action:
          "Submit the original report, dataset or measurement record that gives the figure and its scope.",
        target: null,
        references: [
          {
            role: "claim_passage",
            artifact_version_id: ART_SEED,
            label: "Reported page",
            span: { start: CLAIM_START, end: CLAIM_END },
            quote: CLAIM_QUOTE,
            connections: [],
          },
          {
            role: "related_passage",
            artifact_version_id: ART_RELATED,
            label: "chem-industrie.example",
            span: { start: 0, end: 40 },
            connections: ["direct_hyperlink"],
          },
          {
            role: "repeated_claim",
            artifact_version_id: ART_REPEATED,
            label: "archives.eco-lanceur.example",
            span: { start: 0, end: 40 },
            connections: ["shared_passage"],
          },
        ],
        attempts: [],
        limitation_codes: [],
        gap: {
          state: "open",
          rule: "needs_review",
          detail: "Someone needs to check whether a primary record addresses the claim.",
        },
        candidate: includeCandidate
          ? {
              state: "received",
              items: [
                {
                  basis: "addressed",
                  collection: "stored",
                  artifact_version_id: ART_CANDIDATE,
                  label: "global-eco.example",
                },
              ],
            }
          : { state: "none", items: [] },
      },
      generalRequest,
    ],
    comparison: includeCandidate
      ? {
          contract: "evidence-request-1",
          investigation_id: UUID_INV,
          previous_machine_version_id: MACHINE_VER_1,
          current_machine_version_id: MACHINE_VER_2,
          comparable: true,
          transitions: [
            {
              request_id: ERQ_CLAIM,
              kind: "claim_primary_evidence",
              change: "candidate_received",
              previous_gap: "open",
              current_gap: "open",
              detail: "A submitted source arrived; the claim gap remains open for review.",
            },
          ],
        }
      : null,
  };
}

async function waitForReady(url) {
  for (let i = 0; i < 60; i++) {
    try {
      const res = await fetch(url);
      if (res.ok) return;
    } catch {
      // retry
    }
    await delay(250);
  }
  throw new Error(`Server did not become ready at ${url}`);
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
      result.violations.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length }))
    )}`
  );
}

async function assertNoOverflow(page, label) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth
  );
  assert(overflow <= 1, `Horizontal overflow on ${label}: ${overflow}px`);
}

const TEST_CITIZEN_EMAIL = ["citizen-claim", "example.invalid"].join("@");

function startStubServers() {
  const state = {
    rulesVersion: "3",
    hasCandidate: true,
    contributedRequestId: null,
  };

  const authServer = createServer((req, res) => {
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => {
      const url = new URL(req.url || "/", "http://127.0.0.1");
      res.setHeader("Access-Control-Allow-Origin", "*");
      res.setHeader("Access-Control-Allow-Headers", "*");
      res.setHeader("Access-Control-Allow-Methods", "GET,POST,OPTIONS");
      if (req.method === "OPTIONS") {
        res.writeHead(204);
        res.end();
        return;
      }
      const token = makeFakeJwt("uid_citizen_1", TEST_CITIZEN_EMAIL);
      if (url.pathname.includes("accounts:signInWithPassword") || url.pathname.includes("accounts:signInWithIdp")) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            localId: "uid_citizen_1",
            email: TEST_CITIZEN_EMAIL,
            idToken: token,
            refreshToken: "refresh_1",
            expiresIn: "3600",
            registered: true,
          })
        );
        return;
      }
      if (url.pathname.includes("accounts:lookup")) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            users: [
              {
                localId: "uid_citizen_1",
                email: TEST_CITIZEN_EMAIL,
                emailVerified: true,
                providerUserInfo: [{ providerId: "password", email: TEST_CITIZEN_EMAIL, rawId: TEST_CITIZEN_EMAIL }],
              },
            ],
          })
        );
        return;
      }
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ id_token: token, access_token: token, expires_in: "3600" }));
    });
  });

  const apiServer = createServer((req, res) => {
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => {
      const url = new URL(req.url || "/", "http://127.0.0.1");
      const json = (status, body) => {
        res.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store" });
        res.end(JSON.stringify(body));
      };
      if (url.pathname === "/ready") return json(200, { ok: true });
      if (url.pathname === "/me") {
        return json(200, {
          principal_id: UUID_PRINCIPAL,
          handle: "citizen-claim01",
          locale: "en",
          account_type: "citizen",
          admin_permissions: [],
          status: "active",
          restriction: null,
          trust: "standard",
          access_mode: "read_write",
          stage: "rehearsal",
          controls: {
            registration: true,
            investigations: true,
            contributions: true,
            corrections: true,
            comments: true,
          },
          limits: {
            investigations: { used: 0, limit: 10, resets_at: null },
            contributions: { used: 0, limit: 20, resets_at: null },
            corrections: { used: 0, limit: 20, resets_at: null },
            comments: { used: 0, limit: 50, resets_at: null },
            moderation_requests: { used: 0, limit: 20, resets_at: null },
          },
          collections: [{ collection_id: "citizen-fixture", work: "synthetic" }],
        });
      }
      if (
        url.pathname === "/me/activity" ||
        url.pathname === "/me/moderation-requests" ||
        url.pathname === "/me/follows" ||
        url.pathname === "/me/receipts"
      ) {
        return json(200, { items: [], next_before: null, next_cursor: null });
      }
      if (url.pathname === "/investigations" && req.method === "GET") {
        return json(200, {
          items: [
            {
              investigation_id: UUID_INV,
              title: "Scandale de la Boue Bleue",
              collection_id: "citizen-fixture",
              work: "synthetic",
              created_at: NOW_V1,
              created_by: { handle: "citizen-author01" },
              current_version: {
                version_record_id: state.hasCandidate ? UUID_VER_2 : UUID_VER_1,
                sequence: state.hasCandidate ? 2 : 1,
                created_at: state.hasCandidate ? NOW_V2 : NOW_V1,
              },
              open_requests: 2,
              locked: false,
              following: false,
            },
          ],
          next_before: null,
        });
      }
      if (url.pathname === `/investigations/${UUID_INV}` && req.method === "GET") {
        const currentVersion = state.hasCandidate
          ? makeCitizenVersion(2, UUID_VER_2, MACHINE_VER_2, true)
          : makeCitizenVersion(1, UUID_VER_1, MACHINE_VER_1, false);
        return json(200, {
          investigation_id: UUID_INV,
          title: "Scandale de la Boue Bleue",
          created_by: { handle: "citizen-author01" },
          revision: state.hasCandidate ? 2 : 1,
          applied_revision: state.hasCandidate ? 2 : 1,
          update_pending: false,
          locked: false,
          lock_action_id: null,
          following: false,
          active_correction_ids: [],
          current_version: currentVersion,
        });
      }
      if (
        url.pathname === `/investigations/${UUID_INV}/corrections` ||
        url.pathname === `/investigations/${UUID_INV}/comments`
      ) {
        return json(200, { items: [], next_before: null });
      }
      if (url.pathname === `/investigations/${UUID_INV}/versions`) {
        return json(200, {
          items: [
            makeCitizenVersion(1, UUID_VER_1, MACHINE_VER_1, false),
            ...(state.hasCandidate
              ? [makeCitizenVersion(2, UUID_VER_2, MACHINE_VER_2, true)]
              : []),
          ],
          next_after_sequence: null,
        });
      }
      if (url.pathname === `/investigations/${UUID_INV}/versions/${UUID_VER_1}`) {
        return json(200, makeCitizenVersion(1, UUID_VER_1, MACHINE_VER_1, false));
      }
      if (url.pathname === `/investigations/${UUID_INV}/evidence-requests`) {
        return json(200, makeEvidenceRequestsBody(state.rulesVersion, state.hasCandidate));
      }
      if (
        url.pathname ===
        `/investigations/${UUID_INV}/versions/${UUID_VER_1}/evidence-requests`
      ) {
        return json(200, makeEvidenceRequestsBody(state.rulesVersion, false));
      }
      if (
        url.pathname.startsWith(`/investigations/${UUID_INV}/versions/`) &&
        url.pathname.includes("/artifacts/")
      ) {
        const artifactId = url.pathname.split("/artifacts/")[1];
        return json(200, {
          artifact_id: "a1",
          version_id: artifactId,
          source_url: "http://eco-lanceur.example/scandale_boue_bleue.html",
          text_digest: "a".repeat(64),
          title: "Scandale de la Boue Bleue",
          text: SEED_TEXT,
          passages: [{ passage_id: "p1", start: 0, end: Array.from(SEED_TEXT).length }],
          provenance: {
            connector: "fixture",
            collected_at: NOW_V1,
            discovery_method: "seed",
          },
          declared_published_at: null,
        });
      }
      if (url.pathname.endsWith("/contributions")) {
        const parsed = JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}");
        state.contributedRequestId = parsed.evidence_request_id ?? null;
        return json(202, { receipt_id: "b4c5d6e7-1111-4222-8333-444455550000", status: "queued" });
      }
      return json(404, { detail: `Unhandled path ${url.pathname}` });
    });
  });

  return { state, authServer, apiServer };
}

function listenServer(server) {
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address();
      resolve(`http://127.0.0.1:${addr.port}`);
    });
  });
}

async function startHostedWeb(port, extraEnv) {
  const child = spawn("npx", ["next", "start", "hosted", "-H", "127.0.0.1", "-p", String(port)], {
    env: {
      ...process.env,
      HOSTNAME: "127.0.0.1",
      NEXT_TELEMETRY_DISABLED: "1",
      ...extraEnv,
    },
    stdio: "ignore",
  });
  await waitForReady(`http://127.0.0.1:${port}/healthz`);
  return child;
}

const tempReplayDir = await mkdtemp(join(tmpdir(), "civiscope-live-replay-"));
if (REPLAY_BUNDLE_PATH) {
  await copyFile(REPLAY_BUNDLE_PATH, join(tempReplayDir, "wmo-2024.json"));
} else {
  await writeFile(
    join(tempReplayDir, "wmo-2024.json"),
    JSON.stringify(makeSyntheticLiveBundle(), null, 2)
  );
}

if (SCREENSHOT_DIR) {
  await mkdir(SCREENSHOT_DIR, { recursive: true });
}

const { state, authServer, apiServer } = startStubServers();
const authUrl = await listenServer(authServer);
const apiUrl = await listenServer(apiServer);

let isolatedWeb;
let demoWeb;
let browser;

try {
  // 1. Verify /live and /api/live/config return 404 when disabled
  const isolatedPort = 13121;
  isolatedWeb = await startHostedWeb(isolatedPort, {
    HOSTED_LIVE_INVESTIGATION_ENABLED: "false",
  });
  const liveOffPage = await fetch(`http://127.0.0.1:${isolatedPort}/live`);
  assert.equal(liveOffPage.status, 404, "/live must return 404 when disabled");
  const liveOffApi = await fetch(`http://127.0.0.1:${isolatedPort}/api/live/config`);
  assert.equal(liveOffApi.status, 404, "/api/live/config must return 404 when disabled");
  console.log("PASS: /live and /api/live/* return 404 when disabled");
  isolatedWeb.kill();
  isolatedWeb = undefined;

  // 2. Start hosted app with citizen emulator + isolated live replay enabled
  const demoPort = 13122;
  const webUrl = `http://127.0.0.1:${demoPort}`;
  demoWeb = await startHostedWeb(demoPort, {
    HOSTED_CITIZEN_ENABLED: "true",
    HOSTED_WORKSPACE_WRITES_ENABLED: "true",
    HOSTED_PASSWORD_AUTH_ENABLED: "true",
    HOSTED_CITIZEN_DEV_API_ORIGIN: apiUrl,
    HOSTED_WEB_ORIGIN: webUrl,
    HOSTED_FIREBASE_PROJECT_ID: PROJECT_ID,
    HOSTED_FIREBASE_AUTH_EMULATOR_URL: authUrl,
    HOSTED_LIVE_INVESTIGATION_ENABLED: "true",
    HOSTED_LIVE_REPLAY_DIR: tempReplayDir,
  });

  browser = await chromium.launch();

  // --- PART A: Claim Intelligence in Citizen Dossier (v3 + v2) ---
  {
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const page = await context.newPage();

    await page.goto(`${webUrl}/login`, { waitUntil: "domcontentloaded" });
    await page.fill("#login-email", TEST_CITIZEN_EMAIL);
    await page.fill("#login-password", "TestPass123!");
    await page.getByRole("button", { name: "Sign in with email" }).click();
    await page.waitForURL("**/dashboard");
    await page.getByRole("heading", { name: "@citizen-claim01" }).waitFor();

    // Open the investigation dossier via Explore -> Inspect corrections & comments
    await page.getByRole("tab", { name: /Explore/ }).click();
    await page.getByRole("button", { name: "Inspect corrections & comments" }).click();

    // v3 claim intelligence checks
    const claimsBand = page.locator('[data-section="extracted-claims"]');
    await claimsBand.waitFor();
    await claimsBand.getByText(CLAIM_QUOTE, { exact: false }).waitFor();
    await claimsBand.getByRole("heading", { name: "Related passages (lexical overlap)" }).waitFor();
    await claimsBand.getByRole("heading", { name: "Repeated claim wording (observation)" }).waitFor();
    await claimsBand
      .getByText("Lexical overlap does not establish factual support or contradiction.", {
        exact: false,
      })
      .waitFor();

    // Simultaneous Candidate received + Gap open badges on claim card
    const claimCard = claimsBand.locator(`[data-request-id="${ERQ_CLAIM}"]`);
    await claimCard.getByText("Candidate received", { exact: true }).waitFor();
    await claimCard.getByText("Gap open", { exact: true }).waitFor();

    // Click claim quote source link -> opens stored source with exact code-point highlight
    await claimCard.locator('[data-section="claim-passage"] a.quote-link').click();
    const mark = page.locator("mark.evidence-highlight-mark");
    await mark.waitFor();
    assert.equal(await mark.innerText(), CLAIM_QUOTE);

    await runAxe(page, "citizen-claim-intelligence-desktop");
    await assertNoOverflow(page, "citizen-claim-intelligence-desktop");
    if (SCREENSHOT_DIR) {
      await page.screenshot({
        path: join(SCREENSHOT_DIR, "claim-intelligence-desktop.png"),
        fullPage: true,
      });
    }

    // Mobile viewport check
    await page.setViewportSize({ width: 390, height: 844 });
    await assertNoOverflow(page, "citizen-claim-intelligence-mobile");
    if (SCREENSHOT_DIR) {
      await page.screenshot({
        path: join(SCREENSHOT_DIR, "claim-intelligence-mobile.png"),
        fullPage: true,
      });
    }
    await page.setViewportSize({ width: 1280, height: 800 });

    // Switch to historical V1: no submit button on historical version
    await page.getByRole("button", { name: "Open V1", exact: true }).click();
    await page.getByText("Version 1", { exact: false }).waitFor();
    assert.equal(
      await page.getByRole("button", { name: /Submit primary source/i }).count(),
      0,
      "Historical version must not expose Submit primary source"
    );
    assert.equal(
      await page.getByRole("button", { name: `Contribute to ${ERQ_CLAIM}` }).count(),
      0,
      "Historical version must not expose Contribute button"
    );

    // Return to current V2 and test citizen contribution wiring from claim card
    await page.getByRole("button", { name: "Back to current version" }).click();
    await claimCard.getByRole("button", { name: /Submit primary source/i }).click();
    const reqInput = page.locator("#contrib-req-id");
    await reqInput.waitFor();
    assert.equal(await reqInput.inputValue(), ERQ_CLAIM);

    // Test v2 evidence-request version (claim rules disabled -> no extracted-claims band)
    state.rulesVersion = "2";
    await page.goto(`${webUrl}/dashboard`, { waitUntil: "domcontentloaded" });
    await page.getByRole("tab", { name: /Explore/ }).click();
    await page.getByRole("button", { name: "Inspect corrections & comments" }).click();
    await page.getByRole("heading", { name: "Find an independently sourced account" }).waitFor();
    assert.equal(await page.locator('[data-section="extracted-claims"]').count(), 0);
    console.log("PASS: Claim intelligence (v3 + v2, simultaneous badges, exact highlight, historical V1, contribution wiring, desktop + mobile + axe)");
    await context.close();
  }

  // --- PART B: Isolated Live Investigation Interface (/live) ---
  {
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const page = await context.newPage();

    await page.goto(`${webUrl}/live`, { waitUntil: "domcontentloaded" });
    await page.getByRole("heading", { name: "Trace a public article across the web" }).waitFor();
    const urlValue = await page.locator("#live-seed-url").inputValue();
    assert(urlValue.includes("public.wmo.int"), "WMO seed URL should be pre-populated");

    // Load offline WMO replay
    await page.getByRole("button", { name: /Load WMO 2024 temperature report/i }).click();
    const provenance = page.locator('[data-live-mode="offline_replay"]');
    await provenance.waitFor();
    await provenance.getByText("Offline replay (saved snapshot)", { exact: true }).waitFor();

    // Verify discovered publishers & acquisition outcomes table
    await page.getByRole("heading", { name: /Discovered publishers/i }).waitFor();
    await page.getByText("blocked by robots", { exact: true }).waitFor();

    // Verify review span click opens inline EvidenceReaderContent with exact highlight
    await page.locator('[data-section="review-spans"] button').first().click();
    const liveReader = page.locator('[data-section="live-evidence-reader"]');
    await liveReader.waitFor();
    await liveReader.locator("mark.evidence-highlight").first().waitFor();

    await runAxe(page, "live-investigation-desktop");
    await assertNoOverflow(page, "live-investigation-desktop");
    if (SCREENSHOT_DIR) {
      await page.screenshot({
        path: join(SCREENSHOT_DIR, "live-wmo-desktop.png"),
        fullPage: true,
      });
    }

    // Mobile viewport check
    await page.setViewportSize({ width: 390, height: 844 });
    await assertNoOverflow(page, "live-investigation-mobile");
    if (SCREENSHOT_DIR) {
      await page.screenshot({
        path: join(SCREENSHOT_DIR, "live-wmo-mobile.png"),
        fullPage: true,
      });
    }

    console.log("PASS: Isolated /live interface (WMO replay, explicit offline badge, publisher outcomes, exact reader highlight, desktop + mobile + axe)");
    await context.close();
  }
} finally {
  if (browser) await browser.close();
  if (isolatedWeb) isolatedWeb.kill();
  if (demoWeb) demoWeb.kill();
  authServer.close();
  apiServer.close();
  await rm(tempReplayDir, { recursive: true, force: true });
}
