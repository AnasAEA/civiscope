// Pure domain types for receipts, machine investigation dossiers, and stored artifacts.
// Contains no runtime imports so both server code and node:test suites can import it.

export type Open<T extends string> = T | (string & {});

export type JobStatus = "queued" | "running" | "succeeded" | "partial" | "blocked" | "failed";

export type ReportSubmission = {
  collection_id: "checkpoint-fixture";
  submitted_url: string;
  contributor: {
    session_ref: string;
    note: string | null;
  };
  idempotency_key: string;
};

export type ReportAccepted = {
  receipt_id: string;
  private_token: string;
};

export type DiscoveryMethod = Open<"seed" | "hyperlink" | "feed" | "search_index">;

export type RunStatus = Open<"complete" | "partial" | "blocked" | "failed">;

export type StopReason = Open<
  | "frontier_exhausted"
  | "page_budget_exhausted"
  | "time_budget_exhausted"
  | "seed_not_permitted"
  | "unknown_source_policy"
  | "seed_unavailable"
  | "cancelled"
>;

export type CoverageCode = Open<
  | "bounded_scope"
  | "budget_exhausted"
  | "out_of_policy_links"
  | "fetch_failures"
  | "extraction_failures"
  | "discovery_unavailable"
  | "missing_dates"
  | "relevance_filter"
  | "trace_truncated"
>;

export type ScoreSemantics = Open<
  | "lexical_bm25"
  | "cosine_similarity"
  | "token_overlap"
  | "calibrated_probability"
  | "uncalibrated_model_score"
>;

export type MethodRef = {
  readonly name: string;
  readonly version: string;
};

export type DeclaredDate = {
  readonly raw: string;
  readonly parsed: string | null;
  readonly source_field: string;
};

export type EvidenceSpan = {
  readonly artifact_version_id: string;
  readonly start: number;
  readonly end: number;
  readonly quote: string;
};

export type RelationshipBase = {
  readonly source_version_id: string;
  readonly target_version_id: string;
  readonly supporting_spans: readonly EvidenceSpan[];
  readonly method: MethodRef;
  readonly limitations: readonly string[];
};

export type ArtifactTextLookup = ReadonlyMap<string, string | null>;

export type ObservedRelationship = RelationshipBase & {
  readonly basis: "observed";
  readonly relationship_type: Open<"explicit_hyperlink" | "shared_text">;
};

export type InferredRelationship = RelationshipBase & {
  readonly basis: "machine_inferred";
  readonly relationship_type: Open<"topical_similarity" | "same_assertion" | "opposing_stance">;
  readonly score: number;
  readonly score_semantics: ScoreSemantics;
};

export type Relationship = ObservedRelationship | InferredRelationship;

export type ArtifactRef = {
  readonly artifact_id: string;
  readonly version_id: string;
  readonly source_url: string;
  readonly text_digest: string;
};

export type ChronologyEntry = {
  readonly version_id: string;
  readonly source_url: string;
  readonly title: string | null;
  readonly declared_published_at: DeclaredDate | null;
  readonly collected_at: string;
};

export type CoverageLimitation = {
  readonly code: CoverageCode;
  readonly detail: string;
};

export type MachineInvestigationVersion = {
  readonly machine_version_id: string;
  readonly investigation_id: string;
  readonly run_id: string;
  readonly created_at: string;
  readonly run_status: RunStatus;
  readonly stop_reason: StopReason;
  readonly artifacts: readonly ArtifactRef[];
  readonly relationships: readonly Relationship[];
  readonly chronology: readonly ChronologyEntry[];
  readonly methods: readonly MethodRef[];
  readonly coverage_limitations: readonly CoverageLimitation[];
  readonly analysis_limitations: readonly string[];
  readonly suppressed_by_correction: readonly string[];
  readonly hasChanges: boolean;
};

export type StoredPage = {
  readonly version_id: string;
  readonly requested_url: string;
  readonly source_url: string;
  readonly discovered_from_url: string | null;
  readonly discovery_method: DiscoveryMethod;
  readonly depth: number;
  readonly fetched_at: string;
};

export type MachineSummary = {
  readonly fixture: boolean;
  readonly pages: readonly StoredPage[];
};

export type DroppedCounts = {
  readonly artifacts: number;
  readonly relationships: number;
  readonly chronology: number;
  readonly coverageLimitations: number;
  readonly analysisLimitations: number;
  readonly pages: number;
  readonly other: number;
};

export type InvestigationState =
  | { readonly kind: "absent" }
  | { readonly kind: "unreadable" }
  | {
      readonly kind: "ok";
      readonly version: MachineInvestigationVersion;
      readonly dropped: DroppedCounts;
    };

export type Receipt = {
  readonly receipt_id: string;
  readonly status: JobStatus;
  readonly failure_reason: string | null;
  readonly machineVersion: MachineSummary | null;
  readonly investigation: InvestigationState;
};

export type Passage = {
  readonly passage_id: string;
  readonly start: number;
  readonly end: number;
};

export type DeclaredField =
  | { readonly kind: "none" }
  | { readonly kind: "unreadable" }
  | { readonly kind: "declared"; readonly value: DeclaredDate };

export type ArtifactVersion = {
  readonly version_id: string;
  readonly source_url: string;
  readonly title: string | null;
  readonly language: string | null;
  readonly text: string;
  readonly passages: readonly Passage[];
  readonly extraction: MethodRef | null;
  readonly text_digest: string | null;
  readonly declared: DeclaredField;
  readonly provenance: {
    readonly requested_url: string | null;
    readonly collected_at: string | null;
    readonly connector: string | null;
    readonly discovery_method: DiscoveryMethod | null;
    readonly source_policy: { readonly policy_id: string; readonly version: string } | null;
  };
};

