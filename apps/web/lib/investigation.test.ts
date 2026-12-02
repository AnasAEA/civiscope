import assert from "node:assert/strict";
import { test } from "node:test";

import {
  buildHighlightedPassages,
  buildPageLookup,
  cardLimitations,
  classifyArtifactProvenance,
  classifyLiveBundleProvenance,
  formatUtc,
  hostAndPath,
  parseSpanQuery,
  partitionChronology,
  partitionRelationships,
  placeLimitations,
  resolvePage,
  sourceFieldLabel,
  validLanguage,
  verifyDossierEvidence,
  verifyEvidenceSpan,
} from "./investigation.ts";
import type {
  ChronologyEntry,
  MachineInvestigationVersion,
  MachineSummary,
  Relationship,
} from "./receipt-types.ts";

function makeBaseVersion(
  overrides: Partial<MachineInvestigationVersion> = {}
): MachineInvestigationVersion {
  return {
    machine_version_id: "mv_1",
    investigation_id: "inv_1",
    run_id: "run_1",
    created_at: "2026-11-16T09:57:52.023051Z",
    run_status: "complete",
    stop_reason: "frontier_exhausted",
    artifacts: [
      {
        artifact_id: "art_a",
        version_id: "av_a",
        source_url: "http://a.example/first.html",
        text_digest: "sha256:aaa",
      },
      {
        artifact_id: "art_seed",
        version_id: "av_seed",
        source_url: "http://seed.example/article.html?ref=1",
        text_digest: "sha256:bbb",
      },
      {
        artifact_id: "art_no_chrono",
        version_id: "av_no_chrono",
        source_url: "http://c.example/missing_chrono.html",
        text_digest: "sha256:ccc",
      },
    ],
    relationships: [],
    chronology: [
      {
        version_id: "av_a",
        source_url: "http://a.example/first.html",
        title: "First article",
        declared_published_at: {
          raw: "Mon, 02 Dec 2024 08:00:00 +0000",
          parsed: "2024-12-02T08:00:00Z",
          source_field: "feed:pubdate",
        },
        collected_at: "2026-11-16T09:57:51.900000Z",
      },
      {
        version_id: "av_seed",
        source_url: "http://seed.example/article.html?ref=1",
        title: "Seed article",
        declared_published_at: null,
        collected_at: "2026-11-16T09:57:51.800000Z",
      },
    ],
    methods: [],
    coverage_limitations: [],
    analysis_limitations: [],
    suppressed_by_correction: [],
    hasChanges: false,
    ...overrides,
  };
}

test("7. hostAndPath extracts host, pathname and search on valid URLs and returns malformed URLs as-is", () => {
  assert.equal(
    hostAndPath("http://eco-lanceur.example/scandale_boue_bleue.html?lang=fr#top"),
    "eco-lanceur.example/scandale_boue_bleue.html?lang=fr"
  );
  assert.equal(hostAndPath("not a valid url"), "not a valid url");
});

test("8 & 9. buildPageLookup joins 3 lists, keeps first duplicate page, handles missing chronology and unknown IDs, and finds seed from provenance", () => {
  const version = makeBaseVersion();
  const summary: MachineSummary = {
    fixture: true,
    pages: [
      // Not first in list: av_a is hyperlink, av_seed is the seed at index 1
      {
        version_id: "av_a",
        requested_url: "http://a.example/redirect",
        source_url: "http://a.example/first.html",
        discovered_from_url: "http://seed.example/article.html?ref=1",
        discovery_method: "hyperlink",
        depth: 1,
        fetched_at: "2026-11-16T09:57:51.900000Z",
      },
      // Duplicate entry for av_a from another redirecting URL; must be ignored in favor of the first
      {
        version_id: "av_a",
        requested_url: "http://a.example/second-redirect",
        source_url: "http://a.example/first.html",
        discovered_from_url: "http://other.example/feed.xml",
        discovery_method: "feed",
        depth: 2,
        fetched_at: "2026-11-16T09:57:51.950000Z",
      },
      {
        version_id: "av_seed",
        requested_url: "http://seed.example/article.html?ref=1",
        source_url: "http://seed.example/article.html?ref=1",
        discovered_from_url: null,
        discovery_method: "seed",
        depth: 0,
        fetched_at: "2026-11-16T09:57:51.800000Z",
      },
    ],
  };

  const { pages, submittedVersionId } = buildPageLookup(version, summary);
  assert.equal(submittedVersionId, "av_seed");

  const pageA = resolvePage(pages, "av_a");
  assert.equal(pageA.title, "First article");
  assert.equal(pageA.hostAndPath, "a.example/first.html");
  assert.equal(pageA.isSubmitted, false);
  assert.equal(pageA.declared.kind, "exact");
  assert.deepEqual(pageA.discovery, {
    kind: "known",
    method: "hyperlink",
    depth: 1,
    parentUrl: "http://seed.example/article.html?ref=1",
  });

  const seedPage = resolvePage(pages, "av_seed");
  assert.equal(seedPage.isSubmitted, true);
  assert.equal(seedPage.declared.kind, "none");

  const noChronoPage = resolvePage(pages, "av_no_chrono");
  assert.equal(noChronoPage.declared.kind, "unknown");
  assert.equal(noChronoPage.discovery.kind, "unknown");

  const unknownPage = resolvePage(pages, "av_missing_everywhere");
  assert.equal(unknownPage.isUnknown, true);
  assert.equal(unknownPage.title, "Unknown page");
  assert.equal(unknownPage.declared.kind, "unknown");
});

test("10. partitionRelationships groups, re-ranks type-first orders, pairs submitted page on left, and keeps hyperlinks directed", () => {
  const relationships: Relationship[] = [
    {
      basis: "observed",
      source_version_id: "av_other",
      target_version_id: "av_seed",
      relationship_type: "explicit_hyperlink",
      supporting_spans: [
        { artifact_version_id: "av_other", start: 0, end: 4, quote: "Link" },
      ],
      method: { name: "civiscope-link-extractor", version: "1" },
      limitations: [],
    },
    {
      basis: "observed",
      source_version_id: "av_other",
      target_version_id: "av_seed",
      relationship_type: "shared_text",
      supporting_spans: [
        { artifact_version_id: "av_other", start: 0, end: 6, quote: "Shared" },
        { artifact_version_id: "av_seed", start: 10, end: 16, quote: "Shared" },
      ],
      method: { name: "civiscope-exact-passage", version: "1" },
      limitations: ["Identical wording only."],
    },
    // Verified mode orders by stance type first, so higher score can arrive second
    {
      basis: "machine_inferred",
      source_version_id: "av_other",
      target_version_id: "av_seed",
      relationship_type: "opposing_stance",
      supporting_spans: [
        { artifact_version_id: "av_other", start: 0, end: 4, quote: "Non!" },
        { artifact_version_id: "av_seed", start: 0, end: 4, quote: "Oui!" },
      ],
      method: { name: "verified-e5", version: "1" },
      limitations: ["Model suggestion."],
      score: 0.72,
      score_semantics: "cosine_similarity",
    },
    {
      basis: "machine_inferred",
      source_version_id: "av_third",
      target_version_id: "av_seed",
      relationship_type: "same_assertion",
      supporting_spans: [
        { artifact_version_id: "av_third", start: 0, end: 4, quote: "Vrai" },
        { artifact_version_id: "av_seed", start: 0, end: 4, quote: "Oui!" },
      ],
      method: { name: "verified-e5", version: "1" },
      limitations: ["Model suggestion."],
      score: 0.91,
      score_semantics: "cosine_similarity",
    },
    // Tie on score with different endpoints to verify deterministic tie-break
    {
      basis: "machine_inferred",
      source_version_id: "av_a",
      target_version_id: "av_seed",
      relationship_type: "topical_similarity",
      supporting_spans: [
        { artifact_version_id: "av_a", start: 0, end: 4, quote: "Mot1" },
      ],
      method: { name: "verified-e5", version: "1" },
      limitations: ["Model suggestion."],
      score: 0.72,
      score_semantics: "cosine_similarity",
    },
  ];

  const { observed, inferred } = partitionRelationships(relationships, "av_seed");
  assert.equal(observed.length, 2);

  const link = observed[0]!;
  assert.equal(link.kind, "explicit_hyperlink");
  assert.equal(link.fromVersionId, "av_other");
  assert.equal(link.toVersionId, "av_seed");

  const shared = observed[1]!;
  assert.equal(shared.kind, "undirected");
  assert.equal(shared.leftVersionId, "av_seed");
  assert.equal(shared.rightVersionId, "av_other");
  assert.equal(shared.leftIsSubmitted, true);
  assert.equal(shared.leftSpans[0]?.start, 10);
  assert.equal(shared.rightSpans[0]?.start, 0);

  assert.equal(inferred.length, 3);
  assert.equal(inferred[0]?.rank, 1);
  assert.equal(inferred[0]?.of, 3);
  assert.equal(inferred[0]?.relationship.score, 0.91);
  assert.equal(inferred[0]?.leftVersionId, "av_seed");
  assert.equal(inferred[0]?.rightVersionId, "av_third");

  // Tie at 0.72 broken by source_version_id ("av_a" < "av_other")
  assert.equal(inferred[1]?.rank, 2);
  assert.equal(inferred[1]?.relationship.source_version_id, "av_a");
  assert.equal(inferred[2]?.rank, 3);
  assert.equal(inferred[2]?.relationship.source_version_id, "av_other");
});

test("11 & 12. partitionChronology separates exact, notExact, and none without merging collected_at, and formatUtc uses seconds precision", () => {
  const entries: ChronologyEntry[] = [
    {
      version_id: "av_none_b",
      source_url: "http://z.example/undated.html",
      title: "Undated Z",
      declared_published_at: null,
      collected_at: "2026-11-16T09:57:51.100000Z",
    },
    {
      version_id: "av_none_a",
      source_url: "http://a.example/undated.html",
      title: "Undated A",
      declared_published_at: null,
      collected_at: "2026-11-16T09:57:51.999000Z",
    },
    {
      version_id: "av_raw_only",
      source_url: "http://b.example/date-only.html",
      title: "Date only",
      declared_published_at: {
        raw: "2026-12-02",
        parsed: null,
        source_field: "meta:publication_date",
      },
      collected_at: "2026-11-16T09:57:51.500000Z",
    },
    {
      version_id: "av_bad_parsed",
      source_url: "http://a.example/bad-parsed.html",
      title: "Unparseable parsed",
      declared_published_at: {
        raw: "December 2026",
        parsed: "not-a-timestamp",
        source_field: "meta:date",
      },
      collected_at: "2026-11-16T09:57:51.600000Z",
    },
    {
      version_id: "av_2026",
      source_url: "http://a.example/2026.html",
      title: "2026 item",
      declared_published_at: {
        raw: "2026-12-02T09:30:00Z",
        parsed: "2026-12-02T09:30:00Z",
        source_field: "feed:pubdate",
      },
      collected_at: "2026-11-16T09:57:51.200000Z",
    },
    {
      version_id: "av_2024",
      source_url: "http://z.example/2024.html",
      title: "2024 item",
      declared_published_at: {
        raw: "2024-12-02T08:00:00Z",
        parsed: "2024-12-02T08:00:00Z",
        source_field: "feed:pubdate",
      },
      collected_at: "2026-11-16T09:57:51.900000Z",
    },
  ];

  const grouped = partitionChronology(entries);
  assert.deepEqual(
    grouped.exact.map((item) => item.entry.version_id),
    ["av_2024", "av_2026"]
  );
  assert.deepEqual(
    grouped.notExact.map((item) => item.entry.version_id),
    ["av_bad_parsed", "av_raw_only"]
  );
  assert.deepEqual(
    grouped.none.map((item) => item.entry.version_id),
    ["av_none_a", "av_none_b"]
  );

  assert.equal(formatUtc("2026-11-16T09:57:51.920688Z"), "2026-11-16 09:57:51 UTC");
  assert.equal(formatUtc("invalid-date"), "invalid-date");
  assert.equal(sourceFieldLabel("feed:pubdate"), "feed");
  assert.equal(sourceFieldLabel("meta:publication_date"), "page metadata");
  assert.equal(sourceFieldLabel("json-ld:datePublished"), "structured data");
  assert.equal(sourceFieldLabel("html:time"), "page time element");
  assert.equal(sourceFieldLabel("custom:field"), "custom:field");

  // Malformed unparsed publication metadata should be suppressed as "none"
  for (const raw of [
    "2025-01-10T03:00Z[Europe/London]",
    "0000-00-00",
    "PT5M",
    "Invalid Date",
    "today",
  ]) {
    const res = partitionChronology([
      {
        version_id: "av_malformed",
        source_url: "https://example.invalid/page",
        title: "Malformed date page",
        declared_published_at: { raw, parsed: null, source_field: "html:time[datetime]" },
        collected_at: "2026-11-16T09:57:51Z",
      },
    ]);
    assert.equal(res.notExact.length, 0, `Malformed raw date ${raw} must not appear in notExact`);
    assert.equal(res.none.length, 1, `Malformed raw date ${raw} should fall into none`);
  }
});

test("13 & 14. parseSpanQuery and buildHighlightedPassages handle non-BMP code points, cross-passage spans, invalid ranges, and gaps", () => {
  assert.deepEqual(parseSpanQuery(undefined, undefined), { span: null, requested: false });
  assert.deepEqual(parseSpanQuery(["0"], "10"), { span: null, requested: true });
  assert.deepEqual(parseSpanQuery("-1", "10"), { span: null, requested: true });
  assert.deepEqual(parseSpanQuery("0", "12345678"), { span: null, requested: true });
  assert.deepEqual(parseSpanQuery("10", "10"), { span: null, requested: true });
  assert.deepEqual(parseSpanQuery("80", "144"), {
    span: { start: 80, end: 144 },
    requested: true,
  });

  // Text with non-BMP emoji 🌊 (1 code point, 2 UTF-16 code units) before the span,
  // plus a non-whitespace gap between p0000 and p0001, and a span crossing p0000 -> gap -> p0001.
  // Code points:
  // 0..4: "A🌊BC" (length 4)
  // 4..8: " GAP" (length 4, non-whitespace gap)
  // 8..13: "12345" (length 5)
  const text = "A🌊BC GAP12345";
  const passages = [
    { passage_id: "p0000", start: 0, end: 4 },
    { passage_id: "p0001", start: 8, end: 13 },
  ];

  // Span [2, 10) covers "BC" in p0000, " GAP" in the unlabelled gap block, and "12" in p0001
  const highlighted = buildHighlightedPassages(text, passages, { start: 2, end: 10 });
  assert.equal(highlighted.highlightApplied, true);
  assert.equal(highlighted.highlightedText, "BC GAP12");
  assert.equal(highlighted.blocks.length, 3);

  assert.equal(highlighted.blocks[0]?.passageId, "p0000");
  assert.deepEqual(highlighted.blocks[0]?.segments, [
    { text: "A🌊", highlighted: false, anchor: false },
    { text: "BC", highlighted: true, anchor: true },
  ]);

  assert.equal(highlighted.blocks[1]?.passageId, null);
  assert.deepEqual(highlighted.blocks[1]?.segments, [
    { text: " GAP", highlighted: true, anchor: false },
  ]);

  assert.equal(highlighted.blocks[2]?.passageId, "p0001");
  assert.deepEqual(highlighted.blocks[2]?.segments, [
    { text: "12", highlighted: true, anchor: false },
    { text: "345", highlighted: false, anchor: false },
  ]);

  // Out-of-bounds span beyond n (13) is not applied
  const outOfBounds = buildHighlightedPassages(text, passages, { start: 0, end: 99 });
  assert.equal(outOfBounds.highlightApplied, false);
  assert.equal(outOfBounds.highlightedText, null);

  // No usable passages falls back to one full-text block [0, n)
  const fallbackBlocks = buildHighlightedPassages("Simple", [], { start: 1, end: 4 });
  assert.equal(fallbackBlocks.blocks.length, 1);
  assert.equal(fallbackBlocks.blocks[0]?.passageId, null);
  assert.equal(fallbackBlocks.highlightedText, "imp");
});

test("15. placeLimitations routes unknown codes to sources, cardLimitations deduplicates header strings, and validLanguage checks BCP-47", () => {
  const placed = placeLimitations({
    coverage_limitations: [
      { code: "bounded_scope", detail: "Scope 1" },
      { code: "missing_dates", detail: "4 missing dates" },
      { code: "bounded_scope", detail: "Depth skipped" },
      { code: "future_unknown_code", detail: "Future note" },
    ],
    analysis_limitations: ["Header limit A", "Shared BM25 limit"],
  });

  assert.deepEqual(
    placed.sources.map((item) => item.key),
    ["bounded_scope-0", "bounded_scope-2", "future_unknown_code-3"]
  );
  assert.deepEqual(
    placed.chronology.map((item) => item.key),
    ["missing_dates-1"]
  );

  const deduped = cardLimitations(
    { limitations: ["Shared BM25 limit", "Card-specific limit"] },
    placed.suggestionsHeader
  );
  assert.deepEqual(deduped, ["Card-specific limit"]);

  assert.equal(validLanguage("fr"), "fr");
  assert.equal(validLanguage("en-US"), "en-US");
  assert.equal(validLanguage("invalid_lang!"), undefined);
  assert.equal(validLanguage(null), undefined);
});

test("16. verifyEvidenceSpan and verifyDossierEvidence detect equal-length quote mismatches against stored artifact text", () => {
  const storedText = "Préfecture: aucun rejet bleu signalé.";

  // Exact match (including non-ASCII é)
  assert.deepEqual(
    verifyEvidenceSpan(
      { artifact_version_id: "av_1", start: 0, end: 10, quote: "Préfecture" },
      storedText
    ),
    { kind: "verified" }
  );

  // Equal-length mismatch: "aucun rejet" (11 code points) vs "autre texte" (11 code points)
  assert.deepEqual(
    verifyEvidenceSpan(
      { artifact_version_id: "av_1", start: 12, end: 23, quote: "autre texte" },
      storedText
    ),
    { kind: "mismatch", storedQuote: "aucun rejet" }
  );

  // Out-of-bounds range against stored text
  assert.deepEqual(
    verifyEvidenceSpan(
      { artifact_version_id: "av_1", start: 30, end: 50, quote: "01234567890123456789" },
      storedText
    ),
    { kind: "out_of_range" }
  );

  // Missing stored artifact text
  assert.deepEqual(
    verifyEvidenceSpan(
      { artifact_version_id: "av_missing", start: 0, end: 4, quote: "Note" },
      null
    ),
    { kind: "unverified" }
  );

  const relationships: Relationship[] = [
    {
      basis: "observed",
      source_version_id: "av_1",
      target_version_id: "av_2",
      relationship_type: "explicit_hyperlink",
      supporting_spans: [
        { artifact_version_id: "av_1", start: 0, end: 10, quote: "Préfecture" },
        { artifact_version_id: "av_1", start: 12, end: 23, quote: "autre texte" },
        { artifact_version_id: "av_2", start: 0, end: 4, quote: "Lien" },
      ],
      method: { name: "civiscope-link-extractor", version: "1" },
      limitations: [],
    },
  ];
  const lookup = new Map<string, string | null>([
    ["av_1", storedText],
    ["av_2", null],
  ]);

  assert.deepEqual(verifyDossierEvidence(relationships, lookup), {
    mismatchCount: 1,
    unverifiedCount: 1,
  });
});

test("17. buildHighlightedPassages highlights a valid in-bounds range inside a whitespace-only gap and preserves repeated passage_ids", () => {
  // Two passages separated by a 2-character whitespace gap "\n\n" at [5, 7),
  // plus a trailing newline at [12, 13), and repeated passage_id "p0000".
  const text = "Hello\n\nWorld\n";
  const passages = [
    { passage_id: "p0000", start: 0, end: 5 },
    { passage_id: "p0000", start: 7, end: 12 },
  ];

  // Without a span targeting the whitespace gap, the whitespace-only gap is not emitted as a separate block
  const unhighlighted = buildHighlightedPassages(text, passages, null);
  assert.equal(unhighlighted.blocks.length, 2);
  assert.equal(unhighlighted.blocks[0]?.passageId, "p0000");
  assert.equal(unhighlighted.blocks[1]?.passageId, "p0000");

  // A valid in-bounds span [5, 7) that falls entirely inside the whitespace-only gap must still be highlighted
  const gapHighlighted = buildHighlightedPassages(text, passages, { start: 5, end: 7 });
  assert.equal(gapHighlighted.highlightApplied, true);
  assert.equal(gapHighlighted.highlightedText, "\n\n");
  assert.equal(gapHighlighted.blocks.length, 3);
  assert.equal(gapHighlighted.blocks[1]?.passageId, null);
  assert.deepEqual(gapHighlighted.blocks[1]?.segments, [
    { text: "\n\n", highlighted: true, anchor: true },
  ]);

  // A valid in-bounds span [12, 13) in the trailing whitespace gap is also highlighted
  const trailingHighlighted = buildHighlightedPassages(text, passages, { start: 12, end: 13 });
  assert.equal(trailingHighlighted.highlightApplied, true);
  assert.equal(trailingHighlighted.highlightedText, "\n");
});

test("18. explicit_hyperlink without source-side anchor spans yields empty anchorSpans", () => {
  // Target-side span only (valid in _RelationshipBase when parsed tolerantly, no source-side anchor span)
  const relationships: Relationship[] = [
    {
      basis: "observed",
      source_version_id: "av_source",
      target_version_id: "av_target",
      relationship_type: "explicit_hyperlink",
      supporting_spans: [
        { artifact_version_id: "av_target", start: 0, end: 6, quote: "Target" },
      ],
      method: { name: "civiscope-link-extractor", version: "1" },
      limitations: [],
    },
  ];

  const { observed } = partitionRelationships(relationships, "av_source");
  assert.equal(observed.length, 1);
  assert.equal(observed[0]?.kind, "explicit_hyperlink");
  if (observed[0]?.kind === "explicit_hyperlink") {
    assert.equal(observed[0].anchorSpans.length, 0);
  }
});

test("19. classifyLiveBundleProvenance and classifyArtifactProvenance distinguish live, cached, replay, and synthetic", () => {
  assert.equal(
    classifyLiveBundleProvenance({ connector: "public", artifactConnectors: ["public"], jobMode: "live" }),
    "live"
  );
  assert.equal(
    classifyLiveBundleProvenance({ connector: "public", artifactConnectors: ["public"], jobMode: "contribute" }),
    "live"
  );
  assert.equal(
    classifyLiveBundleProvenance({ connector: "public", artifactConnectors: ["public"], jobMode: "replay" }),
    "replay"
  );
  assert.equal(
    classifyLiveBundleProvenance({ connector: "cached", artifactConnectors: ["public"], jobMode: "live" }),
    "cached"
  );
  assert.equal(
    classifyLiveBundleProvenance({ connector: "public", artifactConnectors: ["public"], cached: true }),
    "cached"
  );
  assert.equal(
    classifyLiveBundleProvenance({ connector: "fixture", artifactConnectors: ["public"], jobMode: "live" }),
    "synthetic"
  );
  assert.equal(
    classifyLiveBundleProvenance({ connector: "public", artifactConnectors: ["public", "fixture"], jobMode: "live" }),
    "synthetic"
  );
  assert.equal(
    classifyLiveBundleProvenance({ connector: null, artifactConnectors: [], jobMode: "live" }),
    "synthetic"
  );

  assert.equal(classifyArtifactProvenance("public"), "live");
  assert.equal(classifyArtifactProvenance("public", "replay"), "replay");
  assert.equal(classifyArtifactProvenance("public", "cached"), "cached");
  assert.equal(classifyArtifactProvenance("cached"), "cached");
  assert.equal(classifyArtifactProvenance("replay"), "replay");
  assert.equal(classifyArtifactProvenance("fixture", "live"), "synthetic");
  assert.equal(classifyArtifactProvenance(null), "synthetic");
});
