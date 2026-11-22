# M2 authorization and API contract

Proposed, 17 November 2026, for #18/#38 review before implementation. All endpoints in this file
are proposed unless explicitly labelled existing. Schema and serialization rules are in
[update-loop.md](update-loop.md). [ADR 0003](../decisions/0003-m2-authorization.md) records the
trade-offs. No handlers, tables, accounts or credentials are added by this documentation.

## Three independent capabilities

| Credential | Allowed | Never allowed |
|---|---|---|
| Existing receipt bearer | `GET /receipts/{receipt_id}` and its own `/artifacts/{version_id}` | Contributions, invitations, aggregate/history reads, corrections, endorsements |
| Investigation invitation bearer | Create contributions for exactly its bound investigation; receive a separate receipt for accepted work | Any reads using the invitation itself, invitation management, correction, endorsement, policy changes |
| Server-authenticated human principal | Explicit server-stored permissions for one investigation or its collection | Choosing identity/roles in a payload, inheriting authority from a receipt/invitation |

Existing receipts use HMAC-SHA256 over `receipt:{receipt_id}` with the server signing key, store
the token's SHA256 digest, and compare in constant time. Keep token derivation, isolation and
endpoint behavior unchanged. A receipt forwarded to someone else still conveys read access only.
`contributor.session_ref`, notes, page text and model outputs are never identity or permission proof.

An operator provisions principals and permissions outside the HTTP API. `invitation:manage` plus
`investigation:read` allows issuing/revoking invites; `correction:write` or `endorsement:write`
also requires read access. A collection grant applies only to investigations in that collection.
No endpoint in M2 grants roles or permissions. A normal contributor and a worker/model have no
management or reviewer credentials.

For the hackathon, recommend individually provisioned opaque bearer credentials (32 random bytes,
`prn_` plus base64url), stored only as SHA256 digests and compared in constant time, mapped to
fixed human principal IDs and grants in trusted local setup. Disabling the principal revokes access.
This proposed mechanism requires `DEVELOPMENT_IDENTITY_ENABLED=true` (default false),
`CHECKPOINT_ENABLED=true`, development/test mode and
loopback-only API access. Reject startup/use in hosted mode; never accept a `reviewer_id`, role,
environment flag or identity header supplied by an arbitrary client/proxy. Verify credential,
enabled, identity-verified human principal and permission on every action. In development this
verification is the operator's fixed fixture mapping, not proof of real-world identity. All proposed
endpoints retain the checkpoint's development/test availability guards. Do not create shared credentials.

This is a restricted demonstration, not proof of real-world independence. Hosted reviewer writes
stay disabled until verified identities and conflict attribution are chosen. For self-review,
compare server-attributed input contributors and correction authors with the reviewer, never
client session labels. For correction, affected inputs are contributions supplying either target
artifact; for endorsement, they are all contributions supplying the version's artifacts. Reject
correction of one's own affected inputs, and endorsement of a version one contributed evidence to
or whose applied correction events one authored. The endorsement statement itself is written by the
reviewer; there is no separate draft-assessment workflow here. Unknown attribution of affected
inputs fails closed for correction and endorsement (403). The bootstrap below binds the demo's
first report before any worker can publish it; anonymous legacy reports remain unattributed.
Invitation possession identifies a capability, not the person currently holding a shared token.

## Development identity bootstrap for 20 November

This is a proposed local fixture operation, to implement with #18/#38. No bootstrap command or
identity-bearing session exists today. The demo starts from a report created by this operation;
submitting the normal anonymous web form does not create a reviewable identity. This choice keeps
the existing HTTP intake contract unchanged and avoids retrospectively claiming who submitted it.

The operator runs the bootstrap locally against a fresh, dedicated, migrated demo database/schema,
before starting the API or workers. Require the proposed local-only
`DEVELOPMENT_IDENTITY_ENABLED=true`, `CHECKPOINT_ENABLED=true`, `CHECKPOINT_ENVIRONMENT=development`
(`test` only for acceptance fixtures) and a loopback database target. Refuse hosted mode, any
pre-existing product rows or an idempotency collision. Do not clear an existing database or attach
identities to existing reports. Use only the configured `boue_bleue_toxique` synthetic family.

Create five distinct UUID principals in a single transaction. The aliases below are local fixture
labels, never values accepted as authentication. Each principal is enabled, `kind=human` and
`identity_verified=true` only for this operator-controlled development fixture. The operator assigns
different participants and keeps credentials separate; five aliases held by one person do not
establish independence. Hosted authentication must never accept this fixture verification.

| Alias | Purpose | Grants on this investigation only | Private handoff |
|---|---|---|---|
| R | First reporter | None | Its own receipt credential; principal credential has no review rights |
| C | Invited contributor | None | Its own bound contribution invitation; no manager/reviewer credential |
| M | Invitation manager | `investigation:read`, `invitation:manage` | Its individual principal credential |
| Q | Correcting reviewer | `investigation:read`, `correction:write` | Its individual principal credential |
| E | Endorsing reviewer | `investigation:read`, `endorsement:write` | Its individual principal credential |

Q and E must be different: the correction author cannot endorse the corrected version. M is the
provisioning authority, not an evidence contributor merely because it creates the fixture.

1. Generate a new UUID and independent 32-byte `prn_` credential for each principal. Keep only
   digests in PostgreSQL. Prepare a private local credential bundle outside the repository with
   directory mode 0700/file mode 0600; never print secrets. It is usable only after database commit.
2. In the same transaction as those principals and grants, run the normal report validation and
   intake writes with the registered family seed and a fresh idempotency key. Create the report,
   investigation, first contribution, acquisition job, aggregate reassembly job and receipt.
   Bind `contributions.contributor_principal_id=R`, `attribution_kind=development_bootstrap`,
   `attributed_by_principal_id=M` and a database attribution time at creation. Initialize revision 1,
   applied_revision 0, current/applied-job pointers null. Create no machine version or invitation yet.
3. This binding is trusted local process context, not part of `ReportSubmission`, a query/header,
   a browser cookie value or the receipt token. The future bootstrap must share validation/intake
   logic and its transaction; calling today's separately committing `checkpoint_store.submit`
   and then patching attribution is not acceptable. A collision/validation failure rolls back all
   bootstrap rows and removes the unused credential bundle. A successful run refuses a second
   bootstrap against that nonempty schema. If handoff is lost, the operator inspects/revokes locally;
   there is no HTTP recovery that reveals credentials or blesses an anonymous report.
4. After commit, hand each participant only its credential and the necessary opaque resource IDs.
   R receives the first receipt token using the existing HMAC mechanism. Keep principal secrets
   server-side if Next.js is used; do not add a public role selector, login-by-alias route, default
   reporter identity or identity derived from `session_ref`. Start API/workers only after commit.
5. M authenticates normally and issues an invitation with `recipient_principal_id=C`, then hands
   that secret privately to C. On submission, the server copies C from the stored invitation,
   records `attribution_kind=invitation`, issuer M and the database time. The contributor body
   cannot supply/replace that attribution. Every invitation names its recipient: one without it
   would add an unknown supplier to each page it submits, including pages already in evidence,
   and the fail-closed self-review check would then block review of those pages for good. For this
   controlled demo, do not forward a bound invitation to another participant; bearer possession
   alone still does not verify who uses a shared token.
   The stored recipient is who M said should use the token, not proof that C submitted: M receives
   the secret and nothing records who presented it. So self-review counts both C and M as possible
   suppliers of every page admitted by that invitation (C could not review it, and neither could M
   with a reviewer grant).
6. Wait for V1, then choose a permitted fixture document absent from V1's manifest for C's update
   (confirm one is available without changing corpus/policy/retrieval defaults). Wait until V2 is
   current and `applied_revision == revision`. Q reads its relationship references and submits a
   reasoned reject against the current hash/revision: 202. Both affected inputs have known
   attribution (R from the bootstrap, C and M from the invitation) and none of them is Q, so normal
   correction succeeds. Wait for the new current
   record with that relationship suppressed; a rerun must retain suppression. E then reads fresh
   preconditions and endorses that exact clean record: 201. It has no contributed inputs or authored
   correction events. Nothing is publicly released.

All attribution fields become immutable with contribution acceptance. Freeze the server-derived
contribution-to-principal attribution in the assembly input manifest, including every contribution
supplying a deduplicated artifact. Eligibility uses the investigation's latest applied-job manifest,
even when an unchanged content hash creates no new version record. Pending contributions give
correction 409 until their attribution is processed; pending inputs already block endorsement.
Never infer authorship from the globally reused artifact row or a prior publication's input list.
Anonymous HTTP reports remain null-attributed even if session labels match R/C, and are still
accepted with their own private receipt. Existing anonymous reports/backfills cannot be upgraded
by a receipt, an invitation, replaying a key or editing a session label. Review of affected unknown
inputs fails with 403 even when the caller has read/reviewer grants and fresh preconditions.

## Invitation and evidence rules

- Issue only on an existing investigation, by a principal with management/read authority. No
  automatic invitation in `POST /reports`; its response stays `{receipt_id, private_token}`.
- Generate 32 random bytes with a cryptographically secure generator; encode as `inv_` plus
  unpadded base64url (43 characters). Store SHA256 of the complete token with the invitation's
  ID, investigation, issuer and expiry, never the secret. Compare digests in constant time.
  Use a separate token namespace from receipt and principal credentials.
- Default lifetime is 24 hours; explicit `expires_in_seconds` is an integer from 60 to 86400.
  Expiry uses the server clock. The invitation permits up to 8 contributions (8 distinct
  idempotency keys, enough for every page of the bootstrap family once) until expiry or
  revocation. A ninth key gets the same 401 as a revoked invitation; a retry of a key already
  accepted still returns its original 202, and a changed body under it still gets 409. The count
  is taken under the invitation's row lock, so concurrent uses cannot go past it. Without a bound,
  one token could keep a contribution collecting until it expired, and while one is collecting the
  investigation is not republished and every correction gets 409. It cannot delegate, extend
  itself or revoke anything. Reissue to rotate it, or to allow more contributions.
- Each use rechecks the issuer: it must still be an enabled, identity-verified human with read
  and management on the investigation (directly or through its collection). Otherwise the
  contribution gets the same 401 as a revoked invitation. Contributions accepted before keep their
  attribution and stay in later versions. Restoring the issuer's grants makes its unexpired
  invitations usable again, so revoke the invitation itself to stop it for good.
- Return the secret once on creation. The caller supplies a fresh UUID `invitation_id`, so it
  can revoke that ID after a lost response. Reusing that ID gives 409; it never recovers the secret.
  Deletion is soft revocation and is idempotent while the manager remains authorized.
- Send secrets only in `Authorization: Bearer ...`, never URLs, logs, analytics or model input.
  Next.js keeps them on the server behind HttpOnly cookies; any cookie-backed write also needs
  same-origin/CSRF checks. Sharing an invite is an explicit secure handoff, not a query-string link.
- M2 contributions require a URL exactly registered as a permitted HTML document in the
  investigation's configured synthetic family and approved source policy. No cross-family,
  held-out, negative-control, feed-as-evidence or arbitrary public URL. Bind family/policy from the
  investigation; do not use a new URL to choose another policy. Recheck policy at intake and fetch,
  including normalization, address/redirect checks, fixture isolation and existing finite budgets.
  An invitation never widens network/source access. `POST /reports` keeps its current seed-only rule.
- `excerpt` is not accepted by the new contribution endpoint in M2. A later excerpt-only extension
  needs consent/reuse scope, contributor-supplied provenance and observation time labelled unverified,
  separate artifact typing and verification status. It cannot stand in for fetched source text,
  establish publication time/authorship, or bypass URL policy. It needs its own review and tests.

## HTTP conventions and schemas

All new paths below use `/investigations/{investigation_id}` (`I` in the table), with UUID IDs.
`V` is a UUID `version_record_id`, not a content hash.
`machine_version_id` is the existing `mv_...` content ID. `revision` is a nonnegative integer,
incremented on accepted input changes and current-version advancement. This prevents A → B → A
from satisfying an old precondition merely because the hash matches again.

JSON requests reject unknown fields with 422. `idempotency_key` follows existing
`[A-Za-z0-9_-]{8,128}` rules. Reasons are trimmed, nonempty, at most 2000 characters; statements
and uncertainty are trimmed, nonempty, at most 4000 and 2000 respectively. Datetimes are UTC ISO
8601 strings. `expected_machine_version_id` and `expected_revision` are required for every
correction/endorsement mutation; they refer to the current state read by the reviewer. Additive
contributions and invitation management do not use machine-version preconditions.

| Method/path | Required credential | Request JSON | Success JSON/status |
|---|---|---|---|
| `POST I/invitations` | management + read | `{invitation_id: UUID, recipient_principal_id: UUID, expires_in_seconds?: int=86400}` | 201 `InvitationIssued`; `Location: I/invitations/{id}` |
| `DELETE I/invitations/{id}` | management + read | none | 204, empty; already revoked is also 204 |
| `POST I/contributions` | active invitation bound to I | `{submitted_url: string, note?: string<=2000, idempotency_key: string}` | 202 `ContributionAccepted`; `Location: /receipts/{receipt_id}` |
| `GET I` | investigation read | none | 200 `InvestigationState` |
| `GET I/versions?after_sequence=0&limit=20` | investigation read | none | 200 `{items: VersionRecord[], next_after_sequence: int|null}`; ascending, limit 1–100 |
| `GET I/versions/{V}` | investigation read | none | 200 `VersionRecord` |
| `GET I/versions/{V}/artifacts/{artifact_version_id}` | investigation read | none | 200 existing `ArtifactVersion`, scoped to V's manifest and acquisition provenance |
| `POST I/corrections` | correction + read, eligible human | `CorrectionRequest` | 202 `CorrectionAccepted`; `Location: I/corrections/{id}` |
| `GET I/corrections?state=active` | investigation read | none | 200 `{items: CorrectionEvent[]}`; `state=all` includes withdrawal/supersession events |
| `GET I/corrections/{id}` | investigation read | none | 200 `CorrectionEvent` |
| `POST I/versions/{V}/endorsements` | endorsement + read, eligible human | `EndorsementRequest` | 201 `Endorsement`; `Location: I/versions/{V}/endorsements/{id}` |
| `GET I/versions/{V}/endorsements` | investigation read | none | 200 `{items: Endorsement[]}` |
| `GET I/versions/{V}/endorsements/{id}` | investigation read | none | 200 `Endorsement` |

`recipient_principal_id` is required. It must reference an enabled, identity-verified human with
no `correction:write`, `endorsement:write` or `invitation:manage` grant on the investigation or its
collection (`investigation:read` is fine); otherwise 422 "Invitation recipient is unavailable" and
nothing is stored. This stops an issuer from naming a reviewer, or itself, and so barring that
reviewer through attribution it never agreed to. Each use checks the recipient again, like the
issuer: a recipient that gained such a grant, or was disabled or unverified, gets the same 401 as
a revoked invitation, and its accepted contributions keep their attribution. An invitation row
without a recipient (only possible from before this rule) is refused at use. Naming a recipient
does not grant it any permission. The submission cannot change it. It is the issuer's statement,
not an authenticated submitter. Anonymous `POST /reports` keeps null attribution; such a report is
its own investigation and is never reviewable.

Response records (all listed fields required unless `?`; `| null` means explicitly nullable):

```text
InvitationIssued = {invitation_id: UUID, investigation_id: UUID, token: string,
  permission: "contribution:create", expires_at: datetime}
ContributionAccepted = {contribution_id: UUID, investigation_id: UUID,
  receipt_id: UUID, private_token: string, accepted_revision: int}
VersionRecord = {version_record_id: UUID, investigation_id: UUID, sequence: int,
  machine_version_id: string, previous_version_record_id: UUID | null,
  input_revision: int, created_at: datetime, version: MachineInvestigationVersion,
  relationship_refs: {relationship_id: string, content_fingerprint: string, relationship_index: int}[]}
InvestigationState = {investigation_id: UUID, revision: int, applied_revision: int,
  update_pending: bool, current_version: VersionRecord | null,
  active_correction_ids: UUID[], endorsements: Endorsement[]}
CorrectionRequest = {action: "reject" | "withdraw" | "supersede",
  target_version_record_id: UUID, relationship_id: string, prior_correction_id?: UUID,
  reason: string, expected_machine_version_id: string, expected_revision: int,
  idempotency_key: string}
CorrectionEvent = {correction_id: UUID, investigation_id: UUID, action: string,
  target_version_record_id: UUID, relationship_id: string, prior_correction_id: UUID | null,
  reason: string, author_id: UUID, created_at: datetime, accepted_revision: int,
  active: bool, successor_id: UUID | null}
CorrectionAccepted = {correction: CorrectionEvent, update_pending: true}
EndorsementRequest = {statement: string, uncertainty: string, evidence_refs: EvidenceSpan[],
  expected_machine_version_id: string, expected_revision: int, idempotency_key: string}
Endorsement = {endorsement_id: UUID, investigation_id: UUID, version_record_id: UUID,
  machine_version_id: string, reviewer_id: UUID, statement: string, uncertainty: string,
  evidence_refs: EvidenceSpan[], created_at: datetime, accepted_revision: int,
  status: "endorsed" | "stale" | "contested"}
```

`EvidenceSpan` is the existing `{artifact_version_id, start, end, quote}` contract: exact quote,
Unicode code-point offsets, within the target version's manifest/text. Endorsement requires at
least one span. Read responses omit all tokens, contributor notes/session labels, request
fingerprints and private contributor identities; reviewer author IDs are opaque audit references.
`update_pending` means `revision != applied_revision`; it is not a promise of immediate completion.
Read state/pointer/permissions in one database snapshot. Paginated version history is append-only;
newer commits appear on subsequent pages. `changes` remains inside each immutable version JSON.
`relationship_refs` is derived server-side, one entry per `version.relationships` index. The
existing relationship ID is a Python property, absent from today's receipt JSON; this new envelope
exposes it without changing the hashed relationship payload. The UI uses it when submitting a
correction. State `endorsements` includes historical records too, with their exact version/status.

### Corrections and endorsements

For every correction action, require all committed contributions to be represented in the latest
applied-job attribution manifest; otherwise return 409 and require refresh/retry after processing.
This prevents a review decision using an older list of contributors while new evidence is pending.
For `reject`, omit `prior_correction_id` and target a relationship actually present in the exact
current record. Derive its logical ID server-side from that version; do not trust a supplied method,
artifact scope or reason author. Keep acquisition observations and old versions. Recompute dependent
findings, and suppress active rejected IDs on every later run, including rescored candidates.

For `withdraw`/`supersede`, require `prior_correction_id` pointing to the active reject/supersede
event, the same relationship and its original target record. Only its author or a human with
scoped management + correction permissions may do this. Withdrawal removes that rejection;
supersession replaces its reason with a new rejection for the same scope. A changed target needs
a separately reasoned reject against a current relationship. An active event is a reject/supersede
with no successor; a withdrawal is never active. Require increasing event revisions along a chain.
Event history is never edited.
The expected hash/revision still refer to the *current* investigation for these operations.

The logical ID includes artifact versions and method version. A new page text or method creates
a new scope requiring fresh review; a score/span change alone does not. Retain active corrections
even when their relationship is absent from the latest candidates. `suppressed_by_correction`
lists only matching candidates actually suppressed in that run; it is not the correction registry.

Endorse only the exact current record V after checking both expected fields and no pending inputs.
Freeze statement, uncertainty and evidence references; no automatic generation/endorsement by a
model or worker. Status precedence: `contested` if a later accepted reject/supersede targets a
relationship present or suppressed in the endorsed record; otherwise `stale` if its accepted
revision differs from the investigation revision or its record is no longer current; otherwise
`endorsed`. This applies immediately while reassembly is pending. The frozen assessment is never
edited. Withdrawal does not reactivate it: a fresh independent review/endorsement is needed.
New records are unendorsed.
These endpoints produce an internal synthetic assessment, never public release or accusations.
Sensitive/contested outward release, dispute resolution and additional independent review remain
separate gated work in #18; no outward release endpoint is introduced here.

### Retries, errors and caching

Contributions deduplicate by `(investigation_id, invitation_id, idempotency_key)`. Corrections and
endorsements deduplicate by `(investigation_id, authenticated_principal_id, idempotency_key)`
within their respective resource type. Hash the validated body excluding the key, including all
target/precondition fields. Authorize the credential and scope *before* replay lookup. Same
key/body returns the same IDs, status code and frozen data (202 or 201), with no revision change,
new event or job; derived read status can have changed. Changed body gives 409. Check replay
before stale-version checks, so a committed operation can be retried safely. Expired/revoked
credentials still fail; receipt tokens on a successful contribution retry are recovered with the
existing server HMAC mechanism, never recovered from the invitation digest.

| Status | New endpoint rule |
|---|---|
| 400 | Malformed HTTP framing; JSON/body validation uses FastAPI's 422 |
| 422 | Invalid JSON, schema/type/range failure, unknown fields, unsupported URL/excerpt, bad reason/span or invalid action/target combination; never fetch unsupported evidence |
| 401 | Missing, malformed, unknown, expired, revoked, used-up or disabled credential, and an invitation whose issuer or recipient no longer qualifies; `WWW-Authenticate: Bearer` |
| 403 | Recognized receipt/invitation used for a forbidden action; or readable scope but missing management/reviewer permission, self-review or unknown affected-input attribution |
| 404 | Unknown resource or valid credential outside its authorized investigation/read scope; identical generic response before any resource data. V/artifact/correction must belong to I |
| 409 | Same scoped key with changed payload, reused invitation ID, stale expected hash/revision/target, unprocessed contribution attribution for correction, pending endorsement inputs, conflicting active correction or concurrent state change |
| 503 | Disabled/unconfigured reviewer mechanism or unavailable database; new fixture endpoints retain the checkpoint's 404-disabled / 503-wrong-environment guards |

For existing receipt reads, preserve today's distinction: missing bearer is 401, wrong bearer,
unknown receipt or foreign artifact is the same 404. On new routes, check invalid credentials (401),
then forbidden credential types (403, without resource lookup), then scope (404), then missing
operation permission (403). A valid invitation on the contribution route for another investigation
gets 404. A valid receipt never establishes investigation authority. Authorized but stale targets
get 409; unknown/cross-investigation targets get 404.

Every response from every new endpoint above MUST have `Cache-Control: no-store`, including
201/202/204, replay responses, validation/auth/not-found/conflict errors and 503s. Existing
`POST /reports` and receipt/artifact *successes* already set it; their errors currently do not
consistently do so. Require the same header on those error paths in the later implementation.
No redirects/cacheable token responses. Use FastAPI's `{"detail": ...}` shape, with sanitized
static messages or validation locations; never echo token/body values in errors. This is a future
requirement, not a claim that existing Pydantic validation errors already redact all input.

### Synthetic request examples

Issue an invitation with the manager credential; the new token is returned only by this request:

```http
POST /investigations/10000000-0000-4000-8000-000000000001/invitations
Authorization: Bearer <manager-credential>
Content-Type: application/json

{"invitation_id":"20000000-0000-4000-8000-000000000001",
 "recipient_principal_id":"50000000-0000-4000-8000-000000000003","expires_in_seconds":3600}
```

Submit with that invitation (this URL still must pass the configured family policy):

```json
{"submitted_url":"http://archives.eco-lanceur.example/date_contradictoire.html",
 "note":"Synthetic byline has a different year.","idempotency_key":"source-update-0001"}
```

`202` returns, for example:

```json
{"contribution_id":"30000000-0000-4000-8000-000000000001",
 "investigation_id":"10000000-0000-4000-8000-000000000001",
 "receipt_id":"40000000-0000-4000-8000-000000000001",
 "private_token":"<receipt-secret>","accepted_revision":2}
```

With a separately authenticated eligible reviewer, reject a current suggestion using IDs from
`GET I` (illustrative hash/relationship placeholders below):

```json
{"action":"reject","target_version_record_id":"50000000-0000-4000-8000-000000000001",
 "relationship_id":"rel_<current-relationship>","reason":"The two bylines refer to different years.",
 "expected_machine_version_id":"mv_<current-content>","expected_revision":3,
 "idempotency_key":"review-reject-0001"}
```

Endorsement uses `/versions/{V}/endorsements` with the exact current V, not a floating "latest":

```json
{"statement":"This synthetic version records a year mismatch, not proof of copying.",
 "uncertainty":"The stated publication dates are source claims.",
 "evidence_refs":[{"artifact_version_id":"av_<from-current-version>","start":0,"end":9,"quote":"Synthetic"}],
 "expected_machine_version_id":"mv_<current-content>","expected_revision":5,
 "idempotency_key":"endorsement-0001"}
```

The span is illustrative; actual offsets/quotes must match stored text. An author of the correction
cannot perform this endorsement. Revoke with `DELETE I/invitations/{invitation_id}` and the manager
credential, receiving 204; the next invitation-authenticated request fails with 401.

## Acceptance matrix before implementation

Existing tests are foundations, not end-to-end coverage of these proposed routes. Paths are under
`apps/api/tests/`; PostgreSQL tests require `CIVISCOPE_TEST_DATABASE_URL` and otherwise skip.

| Case | Existing evidence | Proposed acceptance test |
|---|---|---|
| Receipt is read-only | `test_checkpoint.py::test_receipt_requires_bearer_and_has_uniform_not_found` covers reads only | Receipt bearer on contribution/correction/endorsement returns 403; no writes |
| Invitation scope | No invitation routes/tests | Invitation A cannot read A or B, submit to B (404), or read B's evidence; no disclosure |
| Invitation cannot review | None | Valid invitation on correction/endorsement returns 403 |
| Contributor cannot manage invitations | None | Invitation on issue/revoke returns 403; unchanged capability rows |
| Source boundary | `test_checkpoint.py::test_invalid_or_out_of_scope_report_never_reaches_persistence`; acquisition security tests | Valid invitation cannot submit arbitrary/cross-family/control/held-out URL or excerpt; 422 and no network/work |
| Expiry/revocation | None | Expired/revoked invitation gives 401, including replay; race with revoke follows commit order |
| Idempotent contribution | Legacy concurrent `test_checkpoint_integration.py::test_post_worker_receipt_real_stack` | Parallel same key/body yields one contribution/job/receipt; changed payload 409; keys isolated across invitations |
| Concurrent additions | Existing lease tests cover jobs, not an investigation pointer | Two distinct concurrent contributions both survive in next union; stale worker cannot publish, including crash/retry |
| Stale correction | None | Both stale hash and stale revision give 409; A → B → A cannot bypass revision check |
| Durable rejection | `investigation/test_update_foundation.py::test_a_correction_keeps_applying_when_the_rejected_finding_is_rescored` (pure function) | Reject via API, rerun/restart, rescore: absent relationship and matching suppression ID; raw observation retained |
| Withdrawal/supersession | None | Reason/history retained, one active successor, concurrent duplicate reject 409; withdrawal restores candidate in a new immutable record |
| Unauthorized reviewer | None | Invalid credential 401; readable scope without role 403; foreign scope 404; payload-selected role/identity 422 |
| Immutable endorsement | No endpoint tests; version integrity unit tests only | Endorse V1, create V2: V1 unchanged, V2 unendorsed; recurrence of V1 hash does not transfer endorsement |
| Self-review/endorsement | None | Known contributor/corrector and unknown affected-input attribution fail with 403; worker/invitation cannot endorse; pending inputs 409 |
| Demo bootstrap guards | None; bootstrap does not exist | Without opt-in, in hosted mode, on a non-loopback target, nonempty schema or colliding report key: refuse without binding/overwriting rows or exposing credentials |
| Atomic demo attribution | None | Five distinct principals, exact scoped grants and first report attributed to R commit together before work is claimable; injected failure leaves no report/jobs/grants or usable credential bundle |
| Normal demo correction and endorsement | None | R creates seeded V1, M issues C-bound invite, C adds new permitted evidence, Q rejects on V2 (202), rerun stays suppressed, independent E endorses the exact clean record (201) |
| Self-review reaches conflict checks | None | In separate test fixtures give R/C valid read and reviewer grants, use fresh preconditions: review of their own inputs is 403 with no event/job/revision change; give Q endorsement permission and still reject endorsement of its correction with 403 |
| Anonymous input remains unknown | Existing intake has no identity binding | Anonymous report with R/C-like session label, or unbound invitation: authorized reviewer with fresh fields gets 403 for affected correction/endorsement; receipt reads still work |
| Identity spoofing/rebinding | None | Body/query/header alias or principal/role fields cannot bind identity; new route unknown fields 422, client session labels have no effect; receipt/retry cannot reattribute a legacy report |
| Attribution survives deduplication | None | Same artifact supplied by R and C retains both input attributions even on a no-new-version rerun; neither may self-review by relying on the other contributor's artifact copy or the older version manifest |
| Contribution races reviewer attribution | None | Contribution commits first: correction gets 409 until the latest attribution is applied; correction commits first: contribution is accepted and reassembly fences the older snapshot; neither accepted input is lost |
| Evidence isolation | `test_family_integration.py::test_receipts_and_their_evidence_need_their_own_token` | Aggregate/history/artifact/correction IDs from another investigation give 404; no other job's provenance/private notes |
| Atomic finish/history | Existing `test_family_integration.py::test_finish_stores_everything_or_nothing` | Rollback leaves neither row nor pointer; expired lease stores neither; unchanged rerun adds no version; history JSON never rewritten |
| Cache/error privacy | Success header assertions in checkpoint/family tests | Every listed status has no-store; errors/logs contain no token, notes, text or unredacted validation input |
