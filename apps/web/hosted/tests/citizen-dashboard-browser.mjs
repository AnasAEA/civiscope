import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { setTimeout as delay } from "node:timers/promises";
import { chromium } from "playwright";

/**
 * Permanent browser regression test for CitizenDashboard moderation mutations:
 * 1. Stale 404 closes the correction moderation form (mutation: stale keeps form open).
 * 2. Stale 404 refreshes the inspected investigation so hidden corrections disappear
 *    (mutation: no investigation refresh after stale).
 * 3. Successful dispute refreshes the inspected investigation so the Disputed badge
 *    appears immediately (mutation: no investigation refresh after success).
 * 4. Withdrawal corrections show "Withdrawal" with Flag only (no Dispute button),
 *    while Rejection corrections show "Rejection" with both Dispute and Flag.
 * 5. Moderation-action stale 404 closes the lock dispute form and refreshes the lock status.
 */

const PROJECT_ID = "demo-civiscope";
const WEB_PORT = 13104;
const WEB_URL = `http://127.0.0.1:${WEB_PORT}`;

const UUID_PRINCIPAL = "8cfe424a-f9e2-49ba-a8d9-73237524aebb";
const UUID_INV = "5e6f7081-1111-4222-8333-444455559999";
const UUID_VER = "1a2b3c4d-1111-4222-8333-444455556666";
const UUID_CORR_REJECT = "2b3c4d5e-1111-4222-8333-444455551111";
const UUID_CORR_WITHDRAW = "3c4d5e6f-1111-4222-8333-444455552222";
const UUID_CORR_OWN = "4d5e6f70-1111-4222-8333-444455553333";
const UUID_CORR_SUPERSEDE = "5e6f7081-1111-4222-8333-444455554444";
const UUID_CORR_OWN_WITHDRAW = "6f708192-1111-4222-8333-444455555555";
const UUID_LOCK_ACTION = "708192a3-1111-4222-8333-44445555bbbb";
const UUID_REQ_1 = "8192a3b4-1111-4222-8333-44445555cccc";
const UUID_COMMENT_OWN = "92a3b4c5-1111-4222-8333-44445555eeee";
const UUID_COMMENT_OTHER = "a3b4c5d6-1111-4222-8333-44445555ffff";
const UUID_RECEIPT_1 = "b4c5d6e7-1111-4222-8333-444455550000";
const MACHINE_VER_ID = "mv_11111111111111111111111111111111";
const ARTIFACT_ID = "art_11111111111111111111111111111111";
const ARTIFACT_ID_2 = "art_22222222222222222222222222222222";
const REL_OBSERVED_ID = "rel_obs_0000000000000000000000000001";
const REL_INFERRED_ID = "rel_inf_0000000000000000000000000002";
const ERQ_ID = "erq_11111111111111111111111111111111";
const NOW = "2026-12-02T10:00:00+00:00";

function makeVersionPayload(state = {}) {
  const dropInferred = Boolean(state.dropInferred);
  const analysisLimitations = state.analysisLimitations ?? [];
  return {
    version_record_id: UUID_VER,
    investigation_id: UUID_INV,
    sequence: 1,
    machine_version_id: MACHINE_VER_ID,
    previous_version_record_id: null,
    input_revision: 1,
    created_at: NOW,
    version: {
      generated_by: "machine",
      machine_version_id: MACHINE_VER_ID,
      investigation_id: UUID_INV,
      run_id: "run_11111111111111111111111111111111",
      created_at: NOW,
      run_status: "succeeded",
      stop_reason: "completed",
      artifacts: [
        {
          artifact_id: "a1",
          version_id: ARTIFACT_ID,
          source_url: "https://sources.example.invalid/tender-notice",
          text_digest: "a".repeat(64),
        },
        {
          artifact_id: "a2",
          version_id: ARTIFACT_ID_2,
          source_url: "https://sources.example.invalid/tender-addendum",
          text_digest: "d".repeat(64),
        },
      ],
      chronology: [
        {
          version_id: ARTIFACT_ID,
          source_url: "https://sources.example.invalid/tender-notice",
          title: "Municipal tender notice",
          declared_published_at: null,
          collected_at: NOW,
        },
        {
          version_id: ARTIFACT_ID_2,
          source_url: "https://sources.example.invalid/tender-addendum",
          title: "Municipal tender addendum",
          declared_published_at: null,
          collected_at: NOW,
        },
      ],
      relationships: [
        {
          relationship_type: "explicit_hyperlink",
          basis: "observed",
          source_version_id: ARTIFACT_ID,
          target_version_id: ARTIFACT_ID_2,
          supporting_spans: [
            {
              artifact_version_id: ARTIFACT_ID,
              start: 0,
              end: 13,
              quote: "tender notice",
            },
          ],
          method: { name: "html_link", version: "1.0" },
          limitations: [],
        },
        ...(dropInferred
          ? []
          : [
              {
                relationship_type: "same_story",
                basis: "machine_inferred",
                source_version_id: ARTIFACT_ID,
                target_version_id: ARTIFACT_ID_2,
                supporting_spans: [
                  {
                    artifact_version_id: ARTIFACT_ID,
                    start: 0,
                    end: 16,
                    quote: "municipal tender",
                  },
                ],
                method: { name: "bm25_similarity", version: "1.0" },
                limitations: ["Lexical overlap alone does not confirm shared authorship."],
                score: 0.72,
                score_semantics: "cosine_similarity",
              },
            ]),
      ],
      methods: [{ name: "html_link", version: "1.0" }],
      coverage_limitations: [],
      analysis_limitations: analysisLimitations,
      suppressed_by_correction: [],
      changes: null,
    },
    relationship_refs: [
      { relationship_id: REL_OBSERVED_ID, content_fingerprint: "b".repeat(64), relationship_index: 0 },
      ...(dropInferred
        ? []
        : [{ relationship_id: REL_INFERRED_ID, content_fingerprint: "c".repeat(64), relationship_index: 1 }]),
    ],
  };
}

function makeUnsignedJwt(claims) {
  const header = Buffer.from(JSON.stringify({ alg: "none", typ: "JWT" })).toString("base64url");
  const payload = Buffer.from(JSON.stringify(claims)).toString("base64url");
  return `${header}.${payload}.`;
}

function startAuthStub() {
  const uid = "uid-browser-regression-1";
  const email = ["citizen-browser", "example.invalid"].join("@");
  const nowSec = Math.floor(Date.now() / 1000);
  const idToken = makeUnsignedJwt({
    iss: `https://securetoken.google.com/${PROJECT_ID}`,
    aud: PROJECT_ID,
    sub: uid,
    user_id: uid,
    email,
    email_verified: true,
    auth_time: nowSec,
    iat: nowSec,
    exp: nowSec + 3600,
    firebase: { sign_in_provider: "password" },
  });

  const server = createServer((req, res) => {
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => {
      const url = new URL(req.url ?? "/", "http://127.0.0.1");
      res.setHeader("Access-Control-Allow-Origin", "*");
      res.setHeader("Access-Control-Allow-Headers", "*");
      res.setHeader("Access-Control-Allow-Methods", "GET,POST,OPTIONS");
      if (req.method === "OPTIONS") {
        res.writeHead(204);
        res.end();
        return;
      }

      if (url.pathname.endsWith("/accounts:signInWithPassword")) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            localId: uid,
            email,
            idToken,
            refreshToken: "refresh-browser-regression-1",
            expiresIn: "3600",
            registered: true,
          }),
        );
        return;
      }

      if (url.pathname.endsWith("/accounts:lookup")) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            users: [
              {
                localId: uid,
                email,
                emailVerified: true,
                providerUserInfo: [{ providerId: "password", email, rawId: email }],
              },
            ],
          }),
        );
        return;
      }

      if (url.pathname.endsWith("/token")) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            access_token: idToken,
            id_token: idToken,
            refresh_token: "refresh-browser-regression-1",
            expires_in: "3600",
            user_id: uid,
            project_id: PROJECT_ID,
          }),
        );
        return;
      }

      res.writeHead(404, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ error: { message: "NOT_FOUND" } }));
    });
  });

  return { server, email };
}

function startApiStub() {
  const state = {
    locked: true,
    lockActionId: UUID_LOCK_ACTION,
    revision: 2,
    rejectDisputed: false,
    rejectHidden: false,
    withdrawHidden: false,
    ownCorrections: [],
    ownCommentRetracted: false,
    extraInvestigation: false,
    extraActivity: false,
    myRequests: [],
    correctionReads: 0,
    investigationReads: 0,
    investigationsListReads: 0,
    activityReads: 0,
    myRequestsReads: 0,
    holdNextCorrectionsRead: false,
    releaseCorrectionsRead: null,
  };

  const server = createServer((req, res) => {
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", async () => {
      const url = new URL(req.url ?? "/", "http://127.0.0.1");
      const bodyRaw = Buffer.concat(chunks).toString("utf8");
      const body = bodyRaw ? JSON.parse(bodyRaw) : null;

      if (req.method === "GET" && url.pathname === "/me") {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            principal_id: UUID_PRINCIPAL,
            handle: "citizen-reg00001",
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
              moderation_requests: { used: state.myRequests.length, limit: 20, resets_at: null },
            },
            collections: [{ collection_id: "citizen-fixture", work: "synthetic" }],
          }),
        );
        return;
      }

      if (req.method === "GET" && url.pathname === "/investigations") {
        state.investigationsListReads += 1;
        const items = [
          {
            investigation_id: UUID_INV,
            title: "Municipal contracts review",
            collection_id: "citizen-fixture",
            work: "synthetic",
            created_at: NOW,
            created_by: { handle: "citizen-author01" },
            current_version: {
              version_record_id: UUID_VER,
              sequence: 1,
              created_at: NOW,
            },
            open_requests: 0,
            locked: state.locked,
            following: false,
          },
        ];
        if (state.extraInvestigation) {
          items.push({
            investigation_id: "92a3b4c5-1111-4222-8333-44445555dddd",
            title: "Newly added dossier",
            collection_id: "citizen-fixture",
            work: "synthetic",
            created_at: NOW,
            created_by: { handle: "citizen-author01" },
            current_version: {
              version_record_id: UUID_VER,
              sequence: 1,
              created_at: NOW,
            },
            open_requests: 0,
            locked: false,
            following: false,
          });
        }
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ items, next_before: null }));
        return;
      }

      if (req.method === "GET" && url.pathname === `/investigations/${UUID_INV}`) {
        state.investigationReads += 1;
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            investigation_id: UUID_INV,
            revision: state.revision,
            applied_revision: state.revision,
            update_pending: false,
            current_version: makeVersionPayload(state),
            active_correction_ids: state.rejectHidden ? [] : [UUID_CORR_REJECT],
            title: "Municipal contracts review",
            created_by: { handle: "citizen-author01" },
            locked: state.locked,
            lock_action_id: state.locked ? state.lockActionId : null,
            following: false,
          }),
        );
        return;
      }

      if (req.method === "GET" && url.pathname === `/investigations/${UUID_INV}/versions`) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ items: [makeVersionPayload()], next_after_sequence: null }));
        return;
      }

      if (req.method === "GET" && url.pathname === `/investigations/${UUID_INV}/versions/${UUID_VER}`) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify(makeVersionPayload()));
        return;
      }

      if (
        req.method === "GET" &&
        url.pathname === `/investigations/${UUID_INV}/versions/${UUID_VER}/artifacts/${ARTIFACT_ID}`
      ) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify(state.storedSource ?? {
            version_id: ARTIFACT_ID,
            source_url: "https://sources.example.invalid/tender-notice",
            provenance: { connector: "fixture", collected_at: NOW },
            title: "Municipal tender notice",
            text: "Stored municipal tender text for browser verification.",
          }),
        );
        return;
      }

      if (
        req.method === "GET" &&
        (url.pathname === `/investigations/${UUID_INV}/evidence-requests` ||
          url.pathname === `/investigations/${UUID_INV}/versions/${UUID_VER}/evidence-requests`)
      ) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            contract: "evidence-request-1",
            generated_by: "machine",
            state: "available",
            investigation_id: UUID_INV,
            version_record_id: UUID_VER,
            machine_version_id: MACHINE_VER_ID,
            applied_revision: state.revision,
            incomplete: [],
            comparison: null,
            requests: [
              {
                request_id: ERQ_ID,
                kind: "missing_primary_source",
                type_label: "Original document needed",
                title: "Need primary contract PDF",
                reason: "The tender notice refers to a contract PDF that was not retrieved.",
                action: "Provide the primary municipal contract document.",
                references: [
                  {
                    artifact_version_id: ARTIFACT_ID,
                    label: "Municipal tender notice",
                  },
                ],
                limitation_codes: [],
                gap: {
                  state: "open",
                  detail: "Primary municipal contract document not yet stored.",
                },
                candidate: {
                  state: "none",
                  items: [],
                },
              },
            ],
          }),
        );
        return;
      }

      if (req.method === "POST" && url.pathname === `/investigations/${UUID_INV}/corrections`) {
        assert.equal(body?.expected_machine_version_id, MACHINE_VER_ID);
        assert.equal(body?.expected_revision, state.revision);
        state.revision += 1;
        let id = UUID_CORR_OWN;
        if (body.action === "supersede") {
          id = UUID_CORR_SUPERSEDE;
          for (const c of state.ownCorrections) {
            if (c.correction_id === body.prior_correction_id) {
              c.active = false;
              c.successor_id = id;
            }
          }
        } else if (body.action === "withdraw") {
          id = UUID_CORR_OWN_WITHDRAW;
          for (const c of state.ownCorrections) {
            if (c.correction_id === body.prior_correction_id) {
              c.active = false;
              c.successor_id = id;
            }
          }
        }
        const created = {
          correction_id: id,
          investigation_id: UUID_INV,
          action: body.action,
          target_version_record_id: body.target_version_record_id,
          relationship_id: body.relationship_id,
          prior_correction_id: body.prior_correction_id ?? null,
          reason: body.reason,
          author: { handle: "citizen-reg00001" },
          authority: "citizen",
          disputed: false,
          created_at: NOW,
          accepted_revision: state.revision,
          active: body.action !== "withdraw",
          successor_id: null,
        };
        state.ownCorrections.push(created);
        res.writeHead(202, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ correction: created, update_pending: false }));
        return;
      }

      if (req.method === "GET" && url.pathname === `/investigations/${UUID_INV}/corrections`) {
        state.correctionReads += 1;
        if (state.holdNextCorrectionsRead) {
          state.holdNextCorrectionsRead = false;
          await new Promise((resolve) => {
            state.releaseCorrectionsRead = resolve;
          });
          state.releaseCorrectionsRead = null;
        }
        const items = [];
        if (!state.rejectHidden) {
          items.push({
            correction_id: UUID_CORR_REJECT,
            investigation_id: UUID_INV,
            action: "reject",
            target_version_record_id: UUID_VER,
            relationship_id: "rel_contract_01",
            prior_correction_id: null,
            reason: "Different tender reference",
            author: { handle: "citizen-author01" },
            authority: "citizen",
            disputed: state.rejectDisputed,
            created_at: NOW,
            accepted_revision: 2,
            active: true,
            successor_id: null,
          });
        }
        if (!state.withdrawHidden) {
          items.push({
            correction_id: UUID_CORR_WITHDRAW,
            investigation_id: UUID_INV,
            action: "withdraw",
            target_version_record_id: UUID_VER,
            relationship_id: "rel_contract_02",
            prior_correction_id: UUID_CORR_REJECT,
            reason: "Withdrawing earlier objection",
            author: { handle: "citizen-author01" },
            authority: "citizen",
            disputed: false,
            created_at: NOW,
            accepted_revision: 2,
            active: false,
            successor_id: null,
          });
        }
        for (const own of state.ownCorrections) {
          items.push(own);
        }
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ items }));
        return;
      }

      if (req.method === "GET" && url.pathname === `/investigations/${UUID_INV}/comments`) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            items: [
              {
                comment_id: UUID_COMMENT_OWN,
                author: { handle: "citizen-reg00001" },
                target: { kind: "version", version_record_id: UUID_VER },
                reply_to: null,
                stance: "context",
                body: "My own comment to retract.",
                created_at: NOW,
                state: state.ownCommentRetracted ? "retracted" : "visible",
              },
              {
                comment_id: UUID_COMMENT_OTHER,
                author: { handle: "citizen-author01" },
                target: { kind: "version", version_record_id: UUID_VER },
                reply_to: null,
                stance: "supports",
                body: "Another citizen comment.",
                created_at: NOW,
                state: "visible",
              },
            ],
            next_before: null,
          }),
        );
        return;
      }

      if (req.method === "POST" && url.pathname === `/comments/${UUID_COMMENT_OWN}/retract`) {
        state.ownCommentRetracted = true;
        res.writeHead(204);
        res.end();
        return;
      }

      if (req.method === "GET" && url.pathname === "/me/receipts") {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            items: [
              {
                receipt_id: UUID_RECEIPT_1,
                investigation_id: UUID_INV,
                kind: "report",
                status: "succeeded",
                work: "synthetic",
                created_at: NOW,
              },
            ],
            next_before: null,
          }),
        );
        return;
      }

      if (req.method === "GET" && url.pathname === `/receipts/${UUID_RECEIPT_1}`) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(
          JSON.stringify({
            receipt_id: UUID_RECEIPT_1,
            status: "succeeded",
            failure_reason: null,
            machine_version: {
              fixture: true,
              pages: [
                {
                  version_id: ARTIFACT_ID,
                  requested_url: "https://sources.example.invalid/tender-notice",
                  source_url: "https://sources.example.invalid/tender-notice",
                  discovered_from_url: null,
                  discovery_method: "submitted",
                  depth: 0,
                  fetched_at: NOW,
                },
              ],
            },
            investigation: null,
            incorporation: {
              investigation_id: UUID_INV,
              state: "included",
              addresses_request: false,
              reader: {
                state: "included",
                version: { version_record_id: UUID_VER, sequence: 1 },
                evidence_request_id: null,
              },
            },
          }),
        );
        return;
      }

      if (req.method === "GET" && url.pathname === "/me/follows") {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ items: [], next_before: null }));
        return;
      }

      if (req.method === "GET" && url.pathname === "/me/activity") {
        state.activityReads += 1;
        const items = state.extraActivity
          ? [
              {
                kind: "investigation",
                id: UUID_INV,
                investigation_id: UUID_INV,
                title: "Updated activity item",
                created_at: NOW,
                receipt_id: null,
                state: "completed",
                moderation_action_id: null,
              },
            ]
          : [];
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ items, next_before: null }));
        return;
      }

      if (req.method === "GET" && url.pathname === "/me/moderation-requests") {
        state.myRequestsReads += 1;
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ items: state.myRequests, next_before: null }));
        return;
      }

      if (req.method === "POST" && url.pathname === "/moderation-requests") {
        if (body?.target?.kind === "moderation_action") {
          if (!state.locked || body.target.id !== state.lockActionId) {
            res.writeHead(404, { "Content-Type": "application/json" });
            res.end(JSON.stringify({ detail: "Resource not found" }));
            return;
          }
          res.writeHead(201, { "Content-Type": "application/json" });
          res.end(JSON.stringify({ request_id: UUID_REQ_1, state: "open" }));
          return;
        }

        if (body?.target?.kind === "correction") {
          if (body.target.id === UUID_CORR_REJECT && state.rejectHidden) {
            res.writeHead(404, { "Content-Type": "application/json" });
            res.end(JSON.stringify({ detail: "Resource not found" }));
            return;
          }
          if (body.target.id === UUID_CORR_WITHDRAW && state.withdrawHidden) {
            res.writeHead(404, { "Content-Type": "application/json" });
            res.end(JSON.stringify({ detail: "Resource not found" }));
            return;
          }
          if (body.target.id === UUID_CORR_WITHDRAW && body.kind === "dispute") {
            res.writeHead(422, { "Content-Type": "application/json" });
            res.end(JSON.stringify({ detail: "Withdrawal corrections cannot be disputed" }));
            return;
          }
          if (body.target.id === UUID_CORR_REJECT && body.kind === "dispute") {
            state.rejectDisputed = true;
          }
          state.myRequests.unshift({
            request_id: UUID_REQ_1,
            kind: body.kind,
            target: body.target,
            investigation_id: UUID_INV,
            reason_code: body.reason_code,
            note: body.note ?? null,
            state: "open",
            resolution_note: null,
            resolved_at: null,
            created_at: NOW,
          });
          res.writeHead(201, { "Content-Type": "application/json" });
          res.end(JSON.stringify({ request_id: UUID_REQ_1, state: "open" }));
          return;
        }
      }

      res.writeHead(404, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ detail: "Resource not found" }));
    });
  });

  return { server, state };
}

async function listen(server) {
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const addr = server.address();
  assert(addr && typeof addr === "object");
  return `http://127.0.0.1:${addr.port}`;
}

async function waitForUrl(url, timeoutMs = 30_000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(url);
      if (res.status < 500) return;
    } catch {
      // retry
    }
    await delay(250);
  }
  throw new Error(`Timed out waiting for ${url}`);
}

async function checkStoredEvidence(page, card, state) {
  const sourceUrl = "https://www.gov.uk/government/news/example-winter-travel-update-for-local-councils";
  const licenceName = "Open Government Licence v3.0";
  const licenceUrl = "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/";
  const sampleText = "The sample notice sets out how councils could prepare for winter travel disruption. It describes the information they would collect and how they would share updates with residents.";
  const source = {
    version_id: ARTIFACT_ID,
    source_url: sourceUrl,
    title: "Winter travel update (sample evidence)",
    text: sampleText,
    provenance: {
      connector: "public",
      source_policy: { policy_id: "govuk-news-hosted", version: "2026-11-24" },
      requested_url: "https://www.gov.uk/government/news/old-address",
      collected_at: NOW,
    },
    declared_published_at: {
      raw: "2026-11-30T09:00:00Z", parsed: "2026-11-30T09:00:00Z", source_field: "meta:article:published_time",
    },
  };
  const open = async (overrides = {}) => {
    state.storedSource = { ...source, ...overrides };
    await card.getByRole("button", { name: "Read stored text" }).click();
    await card.getByRole("button", { name: "Close stored text" }).waitFor();
  };
  const close = () => card.getByRole("button", { name: "Close stored text" }).click();
  const licence = card.getByRole("link", { name: licenceName });
  const text = card.getByText(sampleText, { exact: true });

  await card.getByText(/Fictional source address/).waitFor();
  assert.equal(await card.getByRole("link").count(), 0);
  await close();
  await open();
  await text.waitFor();
  await card.getByText(/^Contains public sector information licensed under the/).waitFor();
  assert.equal(await licence.getAttribute("href"), licenceUrl);
  assert.equal(await card.getByRole("link", { name: sourceUrl }).getAttribute("href"), sourceUrl);
  await card.getByText("2026-12-02 10:00:00 UTC", { exact: true }).waitFor();
  await card.getByText("2026-11-30 09:00:00 UTC", { exact: true }).waitFor();
  await card.getByText(/from page metadata/).waitFor();

  const screenshotDir = process.env.CIVISCOPE_SCREENSHOT_DIR;
  if (screenshotDir) await card.screenshot({ path: `${screenshotDir}/citizen-evidence-desktop.png` });
  const desktop = page.viewportSize();
  await page.setViewportSize({ width: 390, height: 844 });
  await licence.waitFor();
  assert(await card.evaluate((element) => element.scrollWidth <= element.clientWidth), "Source card must fit on mobile");
  if (screenshotDir) await card.screenshot({ path: `${screenshotDir}/citizen-evidence-mobile.png` });
  await page.setViewportSize(desktop);
  await close();

  const externalUrl = "https://creativecommons.org/about/";
  await open({ source_url: externalUrl, declared_published_at: null });
  assert.equal(await card.getByRole("link", { name: externalUrl }).getAttribute("href"), externalUrl);
  await card.getByText("No declared date in metadata").waitFor();
  assert.equal(await licence.count(), 0);
  await close();

  const explicitUrl = "https://creativecommons.org/licenses/by/4.0/";
  await open({
    license_name: "Creative Commons Attribution 4.0", license_url: explicitUrl,
    declared_published_at: { raw: "November 2026", parsed: null, source_field: "html:time" },
  });
  assert.equal(await card.getByRole("link", { name: "Creative Commons Attribution 4.0" }).getAttribute("href"), explicitUrl);
  await card.getByText(/November 2026.*no exact time.*page time element/).waitFor();
  assert.equal(await licence.count(), 0);
  await close();

  await open({ redistribution: "link_only" });
  await card.getByText(/^Link-only reference/).waitFor();
  assert.equal(await card.getByRole("link", { name: sourceUrl }).getAttribute("href"), sourceUrl);
  assert.equal(await card.locator(".workspace-source-text").count(), 0);
  assert.equal(await licence.count(), 0);
  await close();

  await open({ redistribution: "restricted" });
  await card.getByText("Stored text is unavailable.").waitFor();
  assert.equal(await card.getByRole("link").count(), 0);
  assert.equal(await text.count(), 0);
  await close();
  delete state.storedSource;
  console.log("PASS: citizen stored evidence attribution (desktop and mobile)");
}

const authStub = startAuthStub();
const apiStub = startApiStub();
let webProc;
let browser;

try {
  const authUrl = await listen(authStub.server);
  const apiUrl = await listen(apiStub.server);

  webProc = spawn(
    process.execPath,
    ["node_modules/next/dist/bin/next", "start", "hosted", "--hostname", "127.0.0.1", "--port", String(WEB_PORT)],
    {
      cwd: process.cwd(),
      env: {
        ...process.env,
        HOSTED_CITIZEN_ENABLED: "true",
        HOSTED_PASSWORD_AUTH_ENABLED: "true",
        HOSTED_FIREBASE_AUTH_EMULATOR_URL: authUrl,
        HOSTED_CITIZEN_DEV_API_ORIGIN: apiUrl,
        HOSTED_WEB_ORIGIN: WEB_URL,
        HOSTED_FIREBASE_PROJECT_ID: PROJECT_ID,
      },
      stdio: "pipe",
    },
  );
  await waitForUrl(`${WEB_URL}/healthz`);

  browser = await chromium.launch();
  const context = await browser.newContext();
  const page = await context.newPage();
  const pageErrors = [];
  page.on("pageerror", (err) => pageErrors.push(err.message));

  // Sign in and open dashboard
  await page.goto(`${WEB_URL}/login`);
  // Verify dead /workspace navigation is suppressed in open citizen mode
  await delay(200);
  assert.equal(await page.locator('a[href="/workspace"]').count(), 0, "No /workspace links allowed in citizen mode");
  await page.fill("#login-email", authStub.email);
  await page.fill("#login-password", "Civiscope#2026A");
  await page.getByRole("button", { name: "Sign in with email" }).click();
  await page.waitForURL("**/dashboard");
  await page.getByRole("heading", { name: "@citizen-reg00001" }).waitFor();
  assert.equal(await page.locator('a[href="/workspace"]').count(), 0, "No /workspace links allowed on /dashboard");

  // Navigate to Explore -> Inspect corrections & comments
  await page.getByRole("tab", { name: /Explore/ }).click();
  await page.getByRole("button", { name: "Inspect corrections & comments" }).click();
  await page.getByText("rel_contract_01").waitFor();
  await page.getByText("rel_contract_02").waitFor();

  // Verify readable correction action labels and withdrawal dispute omission
  const rejectCard = page.locator("li.citizen-card", { hasText: "rel_contract_01" });
  const withdrawCard = page.locator("li.citizen-card", { hasText: "rel_contract_02" });
  await rejectCard.getByText("Rejection", { exact: true }).waitFor();
  await withdrawCard.getByText("Withdrawal", { exact: true }).waitFor();
  assert.equal(await rejectCard.getByRole("button", { name: "Dispute correction" }).count(), 1);
  assert.equal(await rejectCard.getByRole("button", { name: "Flag correction" }).count(), 1);
  assert.equal(await withdrawCard.getByRole("button", { name: "Dispute correction" }).count(), 0);
  assert.equal(await withdrawCard.getByRole("button", { name: "Flag correction" }).count(), 1);

  // Mutations M3 & M4 (H's review): successful dispute closes form (<form> removed after busy clears)
  // AND refreshes investigation so Disputed badge appears immediately.
  const readsBeforeSuccess = apiStub.state.correctionReads;
  await rejectCard.getByRole("button", { name: "Dispute correction" }).click();
  await rejectCard.locator("form").waitFor();
  await rejectCard.getByRole("button", { name: "Submit dispute" }).click();
  await page.getByText(/Dispute submitted/).waitFor();
  await rejectCard.getByText("Disputed", { exact: true }).waitFor();
  assert.equal(
    await rejectCard.locator("form").count(),
    0,
    "Successful submit must close the correction moderation form",
  );
  assert(apiStub.state.correctionReads > readsBeforeSuccess, "Expected investigation corrections refresh after success");

  // Mutations 1 & 2: stale 404 closes form independently BEFORE refresh removes the card,
  // shows neutral notice, and refreshes investigation so hidden card disappears once refresh returns.
  await withdrawCard.getByRole("button", { name: "Flag correction" }).click();
  await withdrawCard.getByRole("button", { name: "Submit flag" }).waitFor();
  // Hide the withdrawal correction before the citizen submits, and hold the subsequent
  // corrections refresh so we can assert form closure while withdrawCard is still mounted.
  apiStub.state.withdrawHidden = true;
  apiStub.state.holdNextCorrectionsRead = true;
  const readsBeforeStale = apiStub.state.correctionReads;
  await withdrawCard.getByRole("button", { name: "Submit flag" }).click();
  await page.getByText("This correction is no longer available to flag. Refreshing the investigation.").waitFor();
  // Wait for the held corrections refresh to arrive while withdrawCard is still mounted.
  const holdDeadline = Date.now() + 5_000;
  while (!apiStub.state.releaseCorrectionsRead && Date.now() < holdDeadline) {
    await delay(25);
  }
  assert.equal(await withdrawCard.count(), 1, "Card should still be mounted while corrections refresh is held");
  assert.equal(
    await withdrawCard.locator("form").count(),
    0,
    "Stale 404 must close the form independently of card removal",
  );
  // Release the held refresh and verify the hidden card drops out of the DOM.
  assert(apiStub.state.releaseCorrectionsRead, "Expected investigation corrections refresh to be in flight");
  apiStub.state.releaseCorrectionsRead();
  await page.waitForFunction(() => !document.body.innerText.includes("rel_contract_02"));
  assert(apiStub.state.correctionReads > readsBeforeStale, "Expected investigation corrections refresh after stale 404");

  // Also verify stale 404 on investigation lock dispute closes form and refreshes lock state
  const invStatus = page.getByLabel("Investigation moderation status");
  await invStatus.getByRole("button", { name: "Dispute lock decision" }).click();
  await invStatus.getByRole("button", { name: "Submit dispute" }).waitFor();
  apiStub.state.locked = false;
  const invReadsBeforeStale = apiStub.state.investigationReads;
  await invStatus.getByRole("button", { name: "Submit dispute" }).click();
  await page.getByText(/no longer active or cannot be disputed/i).waitFor();
  assert.equal(await invStatus.getByRole("button", { name: "Submit dispute" }).count(), 0);
  await invStatus.getByText("Open", { exact: true }).waitFor();
  assert(apiStub.state.investigationReads > invReadsBeforeStale, "Expected investigation detail refresh after stale lock 404");

  // Assembled dossier: relationships (observed vs machine_inferred gating), stored source, live evidence requests,
  // and full citizen correction lifecycle (reject -> supersede -> withdraw) now that investigation is unlocked.
  const dossier = page.getByLabel("Assembled dossier");
  const observedCard = dossier.locator("li.citizen-card", { hasText: REL_OBSERVED_ID });
  const inferredCard = dossier.locator("li.citizen-card", { hasText: REL_INFERRED_ID });
  await observedCard.getByText("Observed", { exact: true }).waitFor();
  await inferredCard.getByText("Machine suggestion", { exact: true }).waitFor();
  await observedCard.getByText(/Method: html_link \(1\.0\)/).waitFor();
  await inferredCard.getByText(/Method: bm25_similarity \(1\.0\)/).waitFor();
  assert.equal(await observedCard.getByRole("button", { name: "Reject suggestion" }).count(), 0);
  assert.equal(await inferredCard.getByRole("button", { name: "Reject suggestion" }).count(), 1);

  // Read stored source text and verify live evidence request button
  const storedSource = dossier.locator(`#citizen-stored-${ARTIFACT_ID}`);
  await storedSource.getByRole("button", { name: "Read stored text" }).click();
  await dossier.getByText("Stored municipal tender text for browser verification.").waitFor();
  await checkStoredEvidence(page, storedSource, apiStub.state);
  await dossier.getByRole("button", { name: `Contribute to ${ERQ_ID}` }).waitFor();

  // Reject machine_inferred suggestion -> Supersede own correction -> Withdraw own correction
  await inferredCard.getByRole("button", { name: "Reject suggestion" }).click();
  await inferredCard.locator("textarea").fill("Unrelated municipal contract");
  await inferredCard.getByRole("button", { name: "Submit rejection" }).click();
  await dossier.getByText(/Citizen correction recorded/).waitFor();

  const ownRejectCard = page.locator("li.citizen-card", { hasText: "Unrelated municipal contract" });
  await ownRejectCard.getByRole("button", { name: "Supersede correction" }).click();
  await ownRejectCard.locator("textarea").fill("Updated rationale with contract ID");
  await ownRejectCard.getByRole("button", { name: "Submit supersession" }).click();
  await page.getByText(/Correction superseded/).waitFor();

  const ownSuperCard = page.locator("li.citizen-card", { hasText: "Updated rationale with contract ID" });
  await ownSuperCard.getByText("Replacement", { exact: true }).waitFor();
  await ownSuperCard.getByRole("button", { name: "Withdraw correction" }).click();
  await ownSuperCard.locator("textarea").fill("Withdrawing after verifying source");
  await ownSuperCard.getByRole("button", { name: "Confirm withdrawal" }).click();
  await page.getByText(/Correction withdrawn/).waitFor();

  // Comment retraction: shown ONLY on own visible comment, not on another citizen's comment
  assert.equal(await page.getByRole("button", { name: "Retract comment" }).count(), 1);
  await page.getByRole("button", { name: "Retract comment" }).click();
  await page.getByText("Comment retracted by author.").waitFor();
  assert.equal(await page.getByRole("button", { name: "Retract comment" }).count(), 0);

  // Mutation 4: switching to Activity & follows and Explore refreshes lists without a full page reload
  apiStub.state.extraActivity = true;
  apiStub.state.myRequests = [
    {
      request_id: UUID_REQ_1,
      kind: "dispute",
      target: { kind: "correction", id: UUID_CORR_REJECT },
      investigation_id: UUID_INV,
      reason_code: "wrong_correction",
      note: null,
      state: "dismissed",
      resolution_note: "Reviewed after tab switch",
      resolved_at: NOW,
      created_at: NOW,
    },
  ];
  const actReadsBefore = apiStub.state.activityReads;
  const reqReadsBefore = apiStub.state.myRequestsReads;
  await page.getByRole("tab", { name: /Activity & follows/ }).click();
  await page.getByText("Updated activity item").waitFor();
  await page.getByText(/Reviewed after tab switch/).waitFor();
  assert(apiStub.state.activityReads > actReadsBefore, "Expected GET /me/activity refresh on Activity tab switch");
  assert(apiStub.state.myRequestsReads > reqReadsBefore, "Expected GET /me/moderation-requests refresh on Activity tab switch");

  // Private receipts listing + individual receipt detail view
  await page.getByRole("button", { name: "Open report receipt" }).click();
  const receiptDetail = page.getByLabel("Receipt detail");
  await receiptDetail.getByText("https://sources.example.invalid/tender-notice").waitFor();
  await receiptDetail.getByText(/Included in the investigation\. \(Version 1\)/).waitFor();

  apiStub.state.extraInvestigation = true;
  const invListReadsBefore = apiStub.state.investigationsListReads;
  await page.getByRole("tab", { name: /Explore/ }).click();
  await page.getByText("Newly added dossier").waitFor();
  assert(apiStub.state.investigationsListReads > invListReadsBefore, "Expected GET /investigations refresh on Explore tab switch");

  // Transparency regression: timeout fallback renders visible citizen-facing analysis limitation notice.
  apiStub.state.dropInferred = true;
  apiStub.state.analysisLimitations = [
    "Retrieval did not finish within its time limit and was stopped. Related material may exist that is not suggested here.",
  ];
  await page.getByRole("button", { name: "Inspect corrections & comments" }).first().click();
  const timeoutNotice = page.locator('[data-analysis-status="timeout"]');
  await timeoutNotice.waitFor();
  await timeoutNotice.getByText("Automated analysis timed out").waitFor();
  await timeoutNotice.getByText("Analysis timed out", { exact: true }).waitFor();
  await timeoutNotice.getByText(/Retrieval did not finish within its time limit/).waitFor();
  if (process.env.CIVISCOPE_SCREENSHOT_DIR) {
    const outPath = `${process.env.CIVISCOPE_SCREENSHOT_DIR}/citizen-analysis-timeout-notice.png`;
    await page.getByLabel("Assembled dossier").screenshot({ path: outPath });
  }

  assert.deepEqual(pageErrors, [], `Unexpected page errors: ${pageErrors.join("; ")}`);
  console.log("PASS: CitizenDashboard browser regression tests (all P0 citizen flows, M1-M4 form closure + refresh, tab refresh, no /workspace links)");
} finally {
  if (browser) await browser.close();
  if (webProc) webProc.kill("SIGTERM");
  authStub.server.close();
  apiStub.server.close();
}
