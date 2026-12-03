import assert from "node:assert/strict";
import { test } from "node:test";

import { insufficientQuestionFindingsFixture, questionFindingsFixture } from "../hosted/tests/fixtures/question-findings.ts";
import { parseEvidenceRequests } from "./evidence-requests.ts";
import { parseArtifact, parseInvestigation } from "./receipt-parse.ts";
import {
  LIVE_SEED_PRESETS,
  parseLiveAnalysisBundle,
  validateLiveSeedUrl,
} from "./live-bundle.ts";

const PARSERS = { parseArtifact, parseInvestigation, parseEvidenceRequests };

test("validateLiveSeedUrl accepts canonical HTTPS URLs and rejects query strings, HTTP, and private hosts", () => {
  for (const preset of LIVE_SEED_PRESETS) {
    const res = validateLiveSeedUrl(preset.url);
    assert.equal(res.ok, true, `Preset ${preset.id} should be valid`);
  }
  assert.equal(validateLiveSeedUrl("http://public.wmo.int/media/news/test").ok, false);
  assert.equal(validateLiveSeedUrl("https://public.wmo.int/media/news/test?ref=1").ok, false);
  assert.equal(validateLiveSeedUrl("https://public.wmo.int/media/news/test#top").ok, false);
  assert.equal(validateLiveSeedUrl("https://127.0.0.1/internal").ok, false);
  assert.equal(validateLiveSeedUrl("https://localhost/internal").ok, false);
  assert.equal(validateLiveSeedUrl("https://10.0.0.1/internal").ok, false);
  assert.equal(validateLiveSeedUrl(`https://user:pass${"@"}public.wmo.int/news`).ok, false);
});

test("parseLiveAnalysisBundle parses format-1 bundles and filters mismatched review spans", () => {
  const text = "WMO confirms 2024 as warmest year; not all show the temperature anomaly above 1.5 °C.";
  const quote = "not all show the temperature anomaly above 1.5 °C";
  const start = Array.from(text.slice(0, text.indexOf(quote))).length;
  const end = start + Array.from(quote).length;

  const raw = {
    format: 1,
    analysis_seconds: 0.084,
    version_record_id: "3d088655-1f4d-432d-9e91-fde718a14ed2",
    run_result: {
      status: "complete",
      stop_reason: "page_budget_exhausted",
      started_at: "2026-12-01T14:00:00Z",
      finished_at: "2026-12-01T14:00:09Z",
      request: {
        seed_url: LIVE_SEED_PRESETS[0].url,
      },
      budget: {
        page_fetches: 5,
        max_page_fetches: 5,
        elapsed_seconds: 9.6,
        max_elapsed_seconds: 22,
      },
      acquisitions: [
        {
          requested_url: LIVE_SEED_PRESETS[0].url,
          final_url: LIVE_SEED_PRESETS[0].url,
          fetch_status: "fetched",
          discovery_method: "seed",
          discovery_parent_url: null,
          artifact_version_id: "av_wmo",
          outgoing_links: [{ url: "https://doi.org/10.1007/s00376-025-4541-3" }, {}, "bad link"],
        },
        {
          requested_url: "https://doi.org/10.1007/s00376-025-4541-3",
          final_url: null,
          fetch_status: "blocked_by_robots",
          discovery_parent_url: LIVE_SEED_PRESETS[0].url,
        },
      ],
      artifacts: [
        {
          artifact_id: "a1",
          version_id: "av_wmo",
          source_url: LIVE_SEED_PRESETS[0].url,
          text_digest: "a".repeat(64),
          title: "WMO confirms 2024 as warmest year",
          text,
          passages: [{ passage_id: "p1", start: 0, end: Array.from(text).length }],
          provenance: {
            connector: "public",
            collected_at: "2026-12-01T14:00:02Z",
            discovery_method: "seed",
          },
          declared_published_at: null,
        },
      ],
    },
    machine_version: null,
    evidence_requests: null,
    review_spans: [
      {
        source_url: LIVE_SEED_PRESETS[0].url,
        span: { artifact_version_id: "av_wmo", start, end, quote },
      },
      {
        source_url: LIVE_SEED_PRESETS[0].url,
        span: { artifact_version_id: "av_wmo", start: 0, end: 5, quote: "WRONG" },
      },
    ],
    source_overlap: [
      {
        kind: "common_outbound_link",
        version_ids: ["av_wmo", "av_wmo_2"],
        url: "https://climate.copernicus.eu/copernicus-2024-first-year-exceed-15degc-above-pre-industrial-level",
      },
    ],
  };

  const parsed = parseLiveAnalysisBundle(raw, PARSERS);
  assert(parsed);
  assert.equal(parsed.publishers.length, 2);
  assert.equal(parsed.acquisitions[0]?.discoveryMethod, "seed");
  assert.equal(parsed.acquisitions[0]?.artifactVersionId, "av_wmo");
  assert.deepEqual(parsed.acquisitions[0]?.outgoingLinkUrls, [raw.run_result.acquisitions[1].requested_url]);
  assert.equal(parsed.acquisitions[1]?.fetchStatus, "blocked_by_robots");
  assert.equal(parsed.acquisitions[1]?.discoveryMethod, null);
  assert.equal(parsed.acquisitions[1]?.discoveryParentUrl, LIVE_SEED_PRESETS[0].url);
  assert.deepEqual(parsed.acquisitions[1]?.outgoingLinkUrls, []);
  assert.equal(parsed.reviewSpans.length, 1);
  assert.equal(parsed.reviewSpans[0]?.span.quote, quote);
  assert.equal(parsed.sourceOverlap.length, 1);
  assert.equal(parseLiveAnalysisBundle({ format: 2 }, PARSERS), null);
});

test("question findings require the selected version and exact saved spans", () => {
  const { artifact, bundle: { question_findings: sidecar } } = questionFindingsFixture;
  // An astral character keeps this check sensitive to UTF-16 offsets.
  const raw = {
    format: 1,
    version_record_id: sidecar.version_record_id,
    run_result: { request: { seed_url: artifact.source_url }, artifacts: [{ ...artifact, text: `🏆${artifact.text}` }] },
    machine_version: {
      generated_by: "machine",
      machine_version_id: sidecar.machine_version_id,
      investigation_id: "inv_fixture",
      run_id: "run_fixture",
      created_at: "2026-12-01T14:00:00Z",
      run_status: "complete",
      stop_reason: "frontier_exhausted",
      artifacts: [],
      relationships: [],
      chronology: [],
      methods: [],
      coverage_limitations: [],
      analysis_limitations: [],
      suppressed_by_correction: [],
    },
  };
  const { role, span } = sidecar.passages[0];
  const exact = {
    ...sidecar,
    passages: [{ role, span: { ...span, start: span.start + 1, end: span.end + 1 } }],
  };
  const parse = (question_findings: unknown) => parseLiveAnalysisBundle({ ...raw, question_findings }, PARSERS)?.questionFindings;
  assert.equal(parseLiveAnalysisBundle(raw, PARSERS)?.questionFindings, undefined);
  assert.deepEqual(parse(exact), exact);
  assert.equal(parse(sidecar), null);
  assert.equal(parse({ ...exact, version_record_id: "wrong_record" }), null);
  assert.equal(parse({ ...exact, machine_version_id: "wrong_machine_version" }), null);
  assert.equal(parse({ ...exact, passages: [] }), null);
  const partial = { ...exact, status: "partial", reason: "scope_incomplete", passages: [{ ...exact.passages[0], role: "context" }] };
  assert.deepEqual(parse(partial), partial);
  const conflicting = { ...exact, status: "conflicting", reason: "incompatible_passages" };
  assert.equal(parse(conflicting), null);
  const secondSpan = { ...span, start: 1, end: 10, quote: "Résultats" };
  const withSecondSpan = { ...conflicting, passages: [...exact.passages, { role, span: secondSpan }] };
  assert.deepEqual(parse(withSecondSpan), withSecondSpan);
  const insufficient = insufficientQuestionFindingsFixture.question_findings;
  assert.deepEqual(parse(insufficient), insufficient);
  assert.equal(parse({ ...insufficient, reason: "retrieval_unavailable" })?.reason, "retrieval_unavailable");
});
