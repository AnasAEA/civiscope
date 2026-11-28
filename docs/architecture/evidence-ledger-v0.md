# Claim evidence ledger V0 (proposal)

17 November 2026. Conditional design, not implemented or approved. Read the
[decision report](../research/evidence-ledger-research-audit.md) and
[registered protocol](../evaluation/evidence-ledger-experiment-protocol.md).
The accepted [M2 contract](m2-authorization-contract.md) takes precedence.

## Integration decision

Recommend **A, a deterministic read-time projection**, after M2 passes its real worker tests.
No network, model calls, migrations, new review authority or change to `machine_version_id`.
A deployment retains the algorithm package and configuration for historical reproduction.
If an old package is unavailable, return unavailable, never silently substitute the newest.

| Option | Reproducibility, corrections and cache | Cost and compatibility |
|---|---|---|
| A: read-time | Exact publication + algorithm + input digest; historical corrections fixed by publication; cache disposable | Smallest change; bounded CPU per read; needs retained code and immutable claim selection |
| B: stored derivation | Same key, append-only payload and digest; cannot overwrite older algorithm output | Best later for expensive derivations/export; requires storage ownership, retention and migration review |
| C: hashed machine content | New schema/hash scheme and worker publication for ledger changes | Most intrusive to #38/#43; changes identity, diffs and backward reads; reject for V0 |

An algorithm upgrade creates a different projection, not a machine publication. New evidence or
an accepted relationship correction goes through #38's durable worker and may publish a new
record. A later integrated design would require both. Never use the content hash alone: A → B → A
can repeat `machine_version_id` but has different `version_record_id`, history and endorsement.

## Selecting claims for a publication

1. After the worker commits a VersionRecord, a trusted demo operator with investigation read
   access opens that exact record. The operator selects one or two contiguous assertions and
   their context in the stored evidence reader. Selection records what to examine. Any human
   endorsement still requires the separate M2 review process.
2. The operator prepares a private configuration file containing the schema version,
   investigation UUID, publication UUID (`version_record_id`), `machine_version_id`, and the
   selections. Each selection carries its purpose, selection method/version, source EvidenceSpan,
   and context EvidenceSpans. Only the operator can install the file in trusted demo configuration.
   Receipt and invitation holders have no configuration write path.
3. Before installation and on replay, validate the binding against the immutable VersionRecord.
   For every source and context span, resolve the artifact version through that record's manifest.
   Require `0 <= start < end <= len(text)` in Unicode code points and exact equality between
   `text[start:end]` and the saved quote. Validate selection count, span limits and purpose.
   Any failure rejects the whole file before any claim, assessment or request is displayed.
4. Install the validated file by SHA-256 of its exact UTF-8 bytes. A private, versioned demo
   manifest pins the digest for this publication. Retain each manifest revision, configuration
   file and algorithm package for as long as its historical projection is available. Changing a
   selection creates a new file, digest and manifest revision. It leaves earlier pins intact.
   To reproduce a projection, load its exact publication, configuration digest, algorithm version
   and cutoff, verify the input digest, then derive the view again.
5. A new publication starts without a selection, including P3 when its machine hash repeats P1.
   To carry a claim forward, the operator checks its scope in the new record and installs a newly
   bound configuration after full validation. An unchanged rerun that produces no publication
   keeps the existing binding.
6. After checking read permission, return `claim_not_selected` if the publication has no pin.
   A missing pinned file or algorithm returns `projection_unavailable`. A digest, binding or
   span mismatch returns `invalid_configuration` and suppresses the view. These are diagnostic
   outcomes outside LedgerProjection. None falls back to the previous publication or latest file.

## Contract

These are JSON records, not seven proposed database tables. Required fields are listed below;
nullable fields must be explicit. Unknown fields fail validation. UTC timestamps use ISO 8601.
Strings use existing `Identifier`, `MethodRef`, `EvidenceSpan`, and bounded limitation conventions.
References are scoped to the same investigation and exact publication. All arrays are sorted by ID
for canonical serialization; duplicates fail. Bounds below are proposed limits, not current defaults.

| Record | Fields and types | Cardinality / invariant |
|---|---|---|
| LedgerProjection | `schema_version: "ledger-v0"`, `projection_id: Identifier`, `investigation_id: UUID`, `version_record_id: UUID`, `machine_version_id: Identifier`, `algorithm: MethodRef`, `config_digest: SHA256`, `input_digest: SHA256`, `scenario_as_of: UTC|null`, `claims`, `items`, `relations`, `provenance`, `requirements`, `assessments`, `limitations: string[]` | One exact publication; 0–2 claims; at most 64 evidence items, 256 relation/provenance records; overflow is explicit truncation and precludes adequacy |
| Claim | `claim_id`, `source_span: EvidenceSpan`, `text: string<=2000`, `purpose: event_assertion|propagation`, `context_spans: EvidenceSpan[]`, `selection: MethodRef`, `ambiguities: string[]` | Text equals source span quote; one source span, 0–4 context spans; changed scope/text/purpose creates a new ID |
| EvidenceItem | `item_id`, `span: EvidenceSpan`, `context_spans: EvidenceSpan[]`, `occurrence: {run_id, artifact_version_id}`, `declared_published_at: DeclaredDate|null`, `collected_at: UTC`, `availability: {status: eligible|ineligible|unknown, established_at: UTC|null, basis_ref: string|null}`, `event_time_spans: EvidenceSpan[]` | One exact span; occurrence must resolve in publication input manifest, not global artifact row; at most 4 context/event spans each |
| EvidenceRelation | `relation_id`, `claim_id`, `item_id`, `stance: supports|contradicts|mentions|unclear|not_evaluated`, `basis: machine_inferred`, `method: MethodRef`, `relationship_ref: {relationship_id, content_fingerprint}|null`, `limitations: string[]` | 0–1 per claim/item/method; never infer support from BM25 or E5 score; V0 emits only mentions/not_evaluated |
| ProvenanceRelation | `provenance_id`, `claim_id`, `from_item_id`, `to_item_id: Identifier|null`, `kind` (table below), `basis: observed|machine_inferred`, `evidence_refs: EvidenceSpan[]`, `relationship_ref: {relationship_id, content_fingerprint}|null`, `upstream_locator: string|null`, `method`, `limitations` | Directed only for explicit attribution/derivation; observed equal wording is symmetric; unresolved upstream is a locator, never an invented artifact |
| EvidenceRequirement | `requirement_id`, `claim_id`, `kind: cited_source|date_resolution|primary_observation|measurement|access`, `trigger_refs: Identifier[]`, `predicate: MethodRef`, `status: open|satisfied|unresolved`, `satisfied_by: Identifier[]`, `availability_reason` (below), `policy_ref: SourcePolicyRef`, `reason: string<=500`, `contribution_kind: string<=500` | At least one trigger; satisfied requires eligible evidence satisfying the registered predicate, not mere receipt of a URL |
| SufficiencyAssessment | `claim_id`, `coverage: insufficient|requirements_met|unresolved`, `stance: not_evaluated|support_only|contradiction_only|mixed|unclear`, `dependence: observed_overlap|distinct_documented_lineages|independence_unknown`, `temporal: eligible|unresolved|conflicting`, `requirement_ids`, `basis_refs`, `limitations` | Exactly one per selected claim; no truth score, majority vote or endorsement field |

Use existing `derive_id` / `content_fingerprint` serialization, with new prefixes and explicit
schema domain separation. Claim ID covers investigation, source span, context spans and purpose.
Item ID covers occurrence and span. Relation IDs cover claim/item/type/method; fingerprints cover
all fields. Requirement ID covers claim/kind/trigger IDs/predicate version. Projection ID covers
schema, publication UUID, hash, algorithm, config/input digests and cutoff. Do not manufacture an
existing `relationship_id` for a new ledger edge. V0 adds no `RelationshipType` to machine content.
Input digest covers the selected claims, publication JSON, exact run-scoped artifacts and relevant
acquisition limitations. Runtime wall clock is not an input. No floats or model randomness in V0.

An atomic claim here is one scoped proposition with entities, polarity, quantities, date and modality
intact. “The lab measured 4 mg/L on Tuesday” differs from “the river is unsafe.” Keep the whole quote
when qualifiers are needed. Refuse decomposition across negation, attribution, comparison,
conditionals or unresolved pronouns. A longer ambiguous statement remains one unresolved claim.
V1 decomposition must retain the original and prove each proposed subclaim is entailed by it;
changing a date or dropping “allegedly” fails. A quote proves that text occurs, not that its content
is true. Source assertion and ledger interpretation have separate records.

## Provenance semantics

Never infer independence from domains, authors, different wording or absence of a detected edge.
Do not compute independent-source counts from connected components. A single article can have
several upstream sources for different claims; dependency is claim/purpose scoped. Graphs can have
cycles. Only exact equality is an equivalence relation; near similarity and citations are not.

| Case / kind | Establishing evidence and basis | Safe conclusion; likely error and correction |
|---|---|---|
| Byte identity / `same_response_digest` | Equal stored response digest, observed at each run occurrence | Same fetched bytes, not first publication or copying direction; wrong occurrence binding invalidates derivation |
| Exact extracted text / `same_text` | Equal text digests AND verified text; observed | Same extracted wording, not byte identity; extraction may omit an archive warning |
| Near text / `near_text_candidate` | Aligned substantial spans with pinned threshold; inferred, V1 | Possible reuse; boilerplate false positives; reject backing relationship where supported, otherwise withhold display pending V1 correction contract |
| Edited derivative / `derivative_candidate` | Attribution plus aligned changes; inference about derivation | Cannot infer direction from timestamps alone; retained evidence must show edits, not merely shared topic |
| Translation / `translated_derivative_candidate` | Explicit translation attribution plus bilingual aligned spans; inferred | Semantic similarity alone does not establish copying; bilingual review needed; defer detector |
| Quotation / `explicit_citation` | Exact attribution span or explicit hyperlink; observed citation marker | Source says it cites another source; hyperlink alone can be rebuttal/navigation; not event support |
| Common upstream / `common_attribution` | Claim-specific attribution spans with matching unambiguous locator | Observed common attribution, not proof citation is honest; ambiguous source names stay unknown |
| Wire reuse / `syndication_attribution` | Wire credit/licensing/byline and matching claim spans | Attributed reuse, not coordination; a generic footer is insufficient |
| Separate observations / `distinct_observation_attribution` | Distinct measurement/report IDs, named observers and methods in spans | Distinct documented accounts only; hidden shared collection remains possible; no positive global independence assertion |
| Conflicting accounts | Same event/scope and incompatible assertions, inferred stance | Record contradiction separately from provenance; different dates/events can be false contradiction |
| Opaque sourcing / `dependency_unknown` | No sufficient dependency evidence after bounded inspection | Abstain; no graph edge does not prove independence; new evidence creates a new derivation |

V0 emits existing shared-text/hyperlink observations and whole-text/digest equality, plus explicit
unknown. The V0 acceptance walkthrough checks that readers can inspect those observations and
identify where sourcing remains unresolved. Experiment A evaluates the proposed V1 detector.

If the collector finds the same passage at five URLs, show the observed URLs and the collection
occurrences separately. Mirrors, aliases and repeated fetches can all expose the same material.
Counting original publications or separately sourced event reports requires other provenance evidence.
A shared passage about one fact must not collapse unrelated measurements elsewhere in an article.

## Sufficiency and time

The candidate single enum mixes incompatible dimensions. Use the four axes above, always relative
to explicit requirements and bounded evidence. `requirements_met` means registered requirements
were met, not that the claim is true or that the requirements are exhaustive. V0 leaves semantic
requirements unresolved and stance not_evaluated. Exact duplicates may yield observed_overlap
while temporal remains conflicting and coverage insufficient. Human review is displayed separately
through the existing publication-bound records, never by changing `basis` on a machine relation.

Deterministically validate spans, occurrence membership, explicit dates, availability and requirement
predicates. Support/contradiction, event equivalence, citation scope and observation independence
need interpretation and cannot follow from similarity. Human review is needed before accepting a
contested interpretation; V0 does not invent such a review capability. Zero evidence, bad spans,
missing claim context, truncation or unsupported algorithm requires abstention with a reason.

Keep declared publication, collection, event time and scenario availability separate. At a historical
cutoff, only evidence with externally established scenario availability at/before cutoff is eligible.
A late collection can qualify only through an independently recorded prior availability witness.
Declared date alone never qualifies. Missing availability is unknown and excluded from historical
assessment; contradictory availability witnesses remain unresolved. Different event dates are a
conflict to investigate, not automatically different publication dates. Later evidence belongs to a
later scenario/projection; never retrospectively improve an old result.

## Corrections, requests and security

#43 only targets existing relationship IDs. V0 derived facts reference their exact backing
relationship fingerprint where present. Rejection causes worker reassembly; the new publication's
projection must not reconstruct a suppressed observation by independently rerunning its detector.
For equality whose ID is not an existing machine relationship, show only a diagnostic observation
without an actionable provenance conclusion. Corrections to new claim/stance/provenance record
kinds need a separate reviewed contract, and are deferred. Never overload the existing endpoint.

Synthetic example: publication P1 contains shared text relationship R for two headlines. A reviewer
rejects R as misleading evidence for the selected event. P2 omits R after durable reassembly. Once the operator binds the claim to P2, its
ledger removes the R-backed overlap summary and returns independence_unknown. Both texts and
P1 remain unchanged. Rejecting the finding does not make the texts unequal. Withdrawing the
correction appends an event and allows retained R to return through the worker in P3, with a new
publication UUID even if its content hash repeats P1. Old projections/endorsements stay bound to P1.
A new contextual document likewise changes interpretation only in a new publication.

Requests use deterministic templates, never unconstrained generated prose. Each request carries
`requirement_id`, `projection_id`, publication UUID, motivating item/limitation refs, missing predicate,
reason, contribution kind, policy version and `availability_reason`:
`not_collected` (known candidate, budget/skip), `not_found` (bounded search completed),
`policy_blocked`, `inaccessible` (attempt recorded), `not_evaluated` (collected), or
`existence_unknown` (no witness). Preserve attempts and scope; “not found” is not nonexistence.
For an observed citation say “This passage names report X; its contents were not collected.”
With no citation say “Does a measurement exist for this claim?” Never assert an original exists.

Request lifecycle is derived per publication: open; resolved only by satisfied predicate; superseded
by replacement requirement; stale while inputs await publication or algorithm/config changes;
withdrawn when the motivating finding is rejected. Keep prior request snapshots inspectable.
A contribution alone does not resolve anything. V0 exposes requests only in the existing authorized
private surface; no publishing, invitations, fetches or source-policy expansion. Requests for new
policies require independent policy review and cannot be answered by bypassing intake restrictions.

Read-time caching must authorize before lookup and scope keys by investigation/publication; never
expose aggregate evidence to an old receipt bearer. Invitation grants contribution only. Latest
applied attribution, revision/parent/lease fences and server-side reviewer permission checks remain
#38/#43 responsibilities. Do not authorize from a projection cache or old publication manifest.

## Illustrative serialization

Synthetic fragment, deliberately shortened IDs; not an existing receipt or a complete payload.
Full records must satisfy the table and existing identifier validators.

```json
{
  "schema_version": "ledger-v0",
  "version_record_id": "00000000-0000-4000-8000-000000000001",
  "machine_version_id": "mv_example",
  "algorithm": {"name": "claim-ledger", "version": "0.1"},
  "scenario_as_of": "2026-11-17T12:00:00Z",
  "claim": {
    "claim_id": "cl_example",
    "text": "The gate closed.",
    "purpose": "event_assertion",
    "source_span": {"artifact_version_id": "av_example", "start": 0, "end": 16, "quote": "The gate closed."}
  },
  "assessment": {
    "coverage": "insufficient",
    "stance": "not_evaluated",
    "dependence": "observed_overlap",
    "temporal": "unresolved"
  }
}
```

Legacy receipts retain their existing shape. No synthesized publication UUID for old hashes: wait
for #38 backfill or label a separate receipt-scoped diagnostic that cannot be confused with an
aggregate ledger. Future B storage is additive with exact composite references; no migration is
part of this proposal. Before implementation, independently review selection ownership, bounds,
historical availability witnesses and new correction targets.
