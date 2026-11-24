# Citizen portal contract

**Proposed 23 November 2026. Migration order updated 25 November, after the review on #75 and
#76.** Owner: Abdel (sprint task from Anas, 22 November). Nothing in this file is implemented yet. The portal adds
read-only routes, web pages and one operator table. It changes no existing route, table, grant or
security rule. Items marked **To decide** are listed at the end for the sync.

## What the portal is for

The portal is the global view of CiviScope. A citizen discovers investigations, sees what is
happening in each one, sees which ones need evidence, and opens their updates.

Today every investigation read needs a credential with `investigation:read`, and there is no list
([M2 contract](m2-authorization-contract.md)). The private flow for one investigation (#63, the
`/demo` pages: invite, contribute, compare, correct) stays as it is. The portal links to it.

| In scope | Not in scope |
|---|---|
| List of investigations, with status, last activity and open evidence requests | Any write: contributions keep using invitations (#63) |
| One page per investigation: summary, activity, evidence needed, versions | User accounts: a separate prototype branch, not merged |
| Each version's dossier, its changes, and its source text | Changes to principals, grants, invitations, receipts or `review/` |
| A public projection with one allow-list | Computing evidence requests: that is #41 (Ilias) |

## Rules the portal follows

1. **Nothing is shown without a human decision.** An operator lists an investigation explicitly.
   An unlisted investigation does not exist for the portal. This follows the team rule "a human
   decision before anything is published" ([governance](../project/governance-and-abuse.md)).
2. **Read-only.** No portal route writes anything.
3. **One allow-list.** A single module, `portal/projection.py`, builds every response from allowed
   fields only. A field that is not on the list never leaves the server.
4. **Machine output stays labelled as machine output.** No endorsement exists yet (#18), so every
   version says "machine version, not reviewed by a person". A suggestion stays a suggestion, and
   relevance is not agreement ([evidence principles](../research/evidence-principles.md)).
5. **Volume is not credibility.** The list is sorted by last activity, never by the number of
   reports or contributions (#6). Counts are labelled as inputs, not as support.
6. **Synthetic only.** Only the `checkpoint-fixture` collection. Never the held-out `ville_a`
   family, never the GOV.UK pilot schema.
7. **Same local posture as the rest of the demo.** Off by default, development or test only,
   loopback API.

## How it fits

```text
existing tables + portal_listings          evidence requests (#41, Ilias)
               \                               /
        portal/projection.py: the allow-list, the only code that decides what is shown
                               |
              GET /portal/... (read-only, no credential, loopback)
                               |
        Next.js pages /investigations/...  --- link --->  existing /demo flows
```

## Who can read, and how an investigation gets listed

- New setting `PORTAL_ENABLED`, default `false`. Startup refuses it unless `CHECKPOINT_ENABLED=true`
  and `CHECKPOINT_ENVIRONMENT` is `development` or `test`. It does not need
  `DEVELOPMENT_IDENTITY_ENABLED`.
- No credential. The portal has its own guard, in its own code: a request with `Forwarded`,
  `X-Forwarded-For` or `X-Real-IP`, or from a non-loopback client, gets 403. The browser never calls
  the API: the Next.js server does.
- Listing uses a new table, written only by the operator (the migration owner) with a command line
  tool, like the review bootstrap. The runtime role gets `SELECT` only.

```sql
-- Migration 0010: revision = "0010_portal_listings", down_revision = "0009_hosted_identity".
-- Written after #76 (0009) merges. It only adds a table.
CREATE TABLE portal_listings (
    investigation_id uuid PRIMARY KEY REFERENCES investigations (id),
    title text NOT NULL CHECK (length(btrim(title)) BETWEEN 1 AND 120),
    summary text CHECK (summary IS NULL OR length(btrim(summary)) BETWEEN 1 AND 500),
    listed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    unlisted_at timestamptz
);
-- Not in the migration: the operator's grant script, like the existing runtime grants, adds
-- GRANT SELECT ON portal_listings TO <runtime role>;
```

```sh
uv run --locked python -m civiscope_api.portal.listing add <investigation_id> --title "..." [--summary "..."]
uv run --locked python -m civiscope_api.portal.listing remove <investigation_id>
```

`add` refuses an investigation outside `checkpoint-fixture` or seeded from a held-out family.
`remove` sets `unlisted_at`; the investigation then answers 404 everywhere in the portal. The
operator writes the title and summary in neutral words that describe the question and accuse
nobody, for example "Claims about blue sludge in a river".

**To decide:** this table, or an operator JSON file read at startup (no migration at all).

## Endpoints

All routes are `GET`, return JSON with `Cache-Control: no-store`, and use UUIDs. The `/portal`
prefix keeps them away from the private `/investigations/{id}` routes and their middleware.
`limit` is 1 to 50, default 20. `I` is `/portal/investigations/{investigation_id}`, `V` a
`version_record_id`.

| Route | Returns |
|---|---|
| `GET /portal/investigations?needs_evidence=&limit=&cursor=` | `{items: PortalInvestigation[], next_cursor: string \| null}`, newest activity first |
| `GET I` | `PortalInvestigationDetail` |
| `GET I/versions?after_sequence=0&limit=` | `{items: PortalVersionSummary[], next_after_sequence: int \| null}`, ascending |
| `GET I/versions/{V}` | `PortalVersion` |
| `GET I/versions/{V}/artifacts/{artifact_version_id}` | `PortalArtifact`, only if the artifact is in V |
| `GET I/activity?limit=&cursor=` | `{items: ActivityEvent[], next_cursor: string \| null}`, newest first |
| `GET I/requests?version={V}` | `EvidenceRequests` for V, or for the current version if omitted |

`needs_evidence=true` keeps investigations whose `open_request_count` is above 0. Cursors are
opaque strings; a client never builds them.

### Records

```text
PortalInvestigation = {investigation_id: UUID, title: string, summary: string | null,
  listed_at: datetime, status: "collecting" | "updating" | "up_to_date",
  current_version: PortalVersionSummary | null, last_activity_at: datetime,
  open_request_count: int | null}
PortalInvestigationDetail = PortalInvestigation + {version_count: int, input_count: int,
  active_correction_count: int, review: {state: "not_reviewed"}}
PortalVersionSummary = {version_record_id: UUID, sequence: int, published_at: datetime,
  previous_version_record_id: UUID | null, run_status: string, source_count: int,
  relationship_count: int, changes: ChangeCounts | null}
ChangeCounts = {added_sources: int, removed_sources: int, added_relationships: int,
  removed_relationships: int, changed_relationships: int}
PortalVersion = PortalVersionSummary + {machine_version_id: string,
  version: MachineInvestigationVersion without run_id, relationship_refs: RelationshipRef[]}
PortalArtifact = ArtifactVersion without provenance.run_id
ActivityEvent = {at: datetime} + one of
  {type: "investigation_started"}
  {type: "source_added"}
  {type: "version_published", version_record_id: UUID, sequence: int, changes: ChangeCounts | null}
  {type: "correction_recorded", action: "reject" | "withdraw" | "supersede",
   relationship_id: string, target_sequence: int, reason: string}
  {type: "evidence_requests_changed", sequence: int, opened: int, closed: int}
EvidenceRequests = {state: "unavailable"}
  | {state: "available", version_record_id: UUID, requests: PortalEvidenceRequest[]}
PortalEvidenceRequest = {request_id: string, kind: string, title: string, reason: string,
  sources: EvidenceSource[], limitations?: string[], candidate?: {sources: EvidenceSource[]},
  gap: "open" | "resolved" | "unknown", status_detail?: string}
EvidenceSource = {label: string, version_record_id: UUID, artifact_version_id: string,
  span?: {start: int, end: int}}
```

`MachineInvestigationVersion`, `ArtifactVersion` and `RelationshipRef` are the existing contracts
returned by the private reads today, with only the fields named above removed.

### Where each value comes from

| Value | Source |
|---|---|
| `title`, `summary`, `listed_at` | `portal_listings` |
| `status` | No current version: `collecting`. `revision != applied_revision`: `updating`. Otherwise `up_to_date` |
| `current_version`, versions | `machine_versions` and the pointer in `investigations` |
| `source_count`, `relationship_count` | Length of `version.artifacts` and `version.relationships` |
| `ChangeCounts` | Lengths of the lists in `version.changes`; null for V1 |
| `last_activity_at` | Latest of the investigation's `contributions.created_at`, `machine_versions.created_at` and `corrections.created_at` |
| `input_count` | Number of `contributions` rows. Inputs, never a measure of agreement |
| `active_correction_count` | Same rule as the private state read: reject or supersede events without a successor |
| `investigation_started`, `source_added` | The first contribution, then each later one: the time only |
| `version_published` | Each `machine_versions` row |
| `correction_recorded` | Each `corrections` row, with its reason and never its author |
| `evidence_requests_changed`, `open_request_count`, `/requests` | #41's output for each version. `null` or `unavailable` until it exists |

## What is shown, and what never is

| Data | In the portal |
|---|---|
| Listing title and summary | Yes |
| Status, counts and dates | Yes |
| Machine versions: sources, relationships, chronology, methods, limitations, changes, suppressed IDs | Yes, without `run_id` |
| Stored source text and its acquisition provenance | Yes, without `provenance.run_id` |
| Corrections: action, target, relationship, reason, time | Yes, never `author_id` |
| Contributions | Their time only |

Never, in any response or error:

- tokens and digests: receipt tokens, `private_token`, invitation tokens, `credential_digest`,
  `token_digest`;
- identities: principal IDs, `author_id`, `contributor_principal_id`,
  `attributed_by_principal_id`, invitation recipients, `attribution_kind`;
- internal IDs: report, receipt, contribution, invitation and job IDs, `run_id`;
- report submissions: the submitted URL before a version includes it, notes, session labels;
- idempotency keys and payload fingerprints;
- job internals: leases, attempts, failure reasons, `assembly_manifest`, snapshot fields;
- permissions and grants;
- any row from the GOV.UK pilot schema or the held-out family.

## Errors

| Status | When | Body |
|---|---|---|
| 404 | Portal disabled | `{"detail": "Portal disabled"}` |
| 404 | Unknown or unlisted investigation, or a version or artifact outside it | `{"detail": "Resource not found"}`, identical in every case |
| 403 | Forwarding header or non-loopback client | `{"detail": "Portal requires a direct local client"}` |
| 422 | Bad path or query value | `{"detail": "Invalid portal request"}`, never the submitted value |
| 503 | Database unavailable, or a stored version or artifact fails validation | `{"detail": "Portal unavailable"}` |

There is no 401, because the portal takes no credential.

## Data rules

- Each request reads in one `REPEATABLE READ, READ ONLY` transaction, so counts, pointers and
  events agree with each other.
- The portal runs as the existing non-owner runtime role. It needs `SELECT` on `investigations`,
  `contributions`, `machine_versions`, `corrections`, `investigation_jobs` (stored source text) and
  `portal_listings`. The role has all of these already except the new table.
- It runs the existing schema isolation check for synthetic reads, so it refuses a GOV.UK pilot
  schema. It imports `review.store.validated_version`, and repeats the stored-artifact query and
  checks of `review.access.read_artifact`. Neither file is modified.

## Evidence requests (#41)

- The portal reads requests through one function that #41 provides for a stored version. Until it
  exists, `/requests` answers `{state: "unavailable"}` and `open_request_count` is `null`. Tests use
  fixtures, like #65 does.
- The record mirrors `EvidenceRequestView` from #65 in snake case, so the #65 components work on
  portal data.
- What the portal needs from #41 tonight: a request ID that stays the same from V1 to V2, the list
  of kinds, which field carries safe wording, where a version carries its requests, and how a later
  version says a gap closed, stayed open or cannot be checked. Anas asked the same on #41.
- **To decide:** the [MVP](../project/mvp.md) says a request is "drafted automatically and published
  by a steward". Does the portal show every computed request, or only published ones?

## Web pages

| Page | Shows | Reuses |
|---|---|---|
| `/investigations` | One card per listed investigation: title, status, last activity, an "Evidence needed" badge; a "needs evidence" filter | `status-badge`, `page-label` |
| `/investigations/[id]` | Summary, status, current version, evidence needed, activity timeline, version list, how to contribute | `timeline-list`, #65's evidence-needed view |
| `/investigations/[id]/versions/[recordId]` | The dossier and its changes since the previous version | `investigation-dossier`, `version-diff-card` |
| `/investigations/[id]/versions/[recordId]/artifacts/[versionId]` | The stored source text with highlighted evidence | `evidence-reader-content` |

- Server components fetch the API from the Next.js server with `API_BASE_URL`. No credential exists
  anywhere in the portal.
- A new `lib/portal-api.ts` checks every response shape before rendering, like `receipt-parse.ts`.
- Every page says "Fictional demonstration data". Every version says "Machine version, not reviewed
  by a person".
- "How to contribute" explains that adding a source needs an invitation from the investigation's
  manager, and links to the existing `/demo/contribute` page.
- The home page gets one link to `/investigations`. The `/demo` pages do not change.

## What this does not change

`POST /reports`, receipts, every `/investigations/{id}` route, `review/` (access, store, bootstrap,
schema), principals, permissions, invitations, corrections, the worker, migrations 0001 to 0009, the
grants on existing tables, and the `/demo` and receipt pages.

## Tests

The portal is done when all of these pass on PostgreSQL 17:

- **Leak test.** Run the V1 → V2 → V3 journey, call every portal route, and fail if any response
  holds a forbidden key from the list above, or any known secret value: tokens, principal and
  invitation IDs from the bootstrap bundle, the contributor note.
- **Not found is uniform.** Unknown, unlisted and unlisted-later investigations, and foreign
  versions or artifacts, give the same 404 body.
- **Guards.** Disabled gives 404. Hosted mode refuses to start. Forwarding headers and non-loopback
  clients give 403.
- **Read-only.** Every route works as the runtime role, and table row counts are the same before
  and after.
- **Activity.** For V1 → V2 → V3 the events are, newest first: V3 published, correction recorded,
  V2 published, source added, V1 published, investigation started.
- **Pagination.** Pages do not repeat or skip items while new events arrive.
- **Listing tool.** It refuses `ville_a` and non-fixture collections. `remove` hides the
  investigation.
- **Requests.** `unavailable` without #41; the fixture requests render in the web test build.
- **Web.** A browser test goes list → investigation → V2 changes → source text, at desktop and
  phone width, plus the 404 and 503 states.
- `make lint`, the backend suite, the web tests and `make smoke`.

## Delivery

| Day | Work |
|---|---|
| Mon 23 Nov | This contract, agreed at the evening sync |
| Tue 24 to Wed 25 Nov | Table and listing tool, projection, routes and tests; web pages |
| Thu 26 Nov | Plug in #41 if ready, browser test, draft PR |
| Fri 27 Nov | Integration with Anas. Anything not tested enough stays out |

For the demo, list the bootstrapped `boue_bleue_toxique` investigation and two or three anonymous
reports from other training families. Never list `ville_a`.

## To decide tonight

1. Listing: a `portal_listings` table or an operator file. The migration number is settled on #76:
   0010, after `0009_hosted_identity`.
2. Is anonymous, loopback-only reading acceptable for the demo?
3. Are correction reasons public? Proposal: yes, never the author.
4. Requests: every computed request, or only those a steward published?
5. Does a listing cover later versions automatically? Proposal: yes, labelled as machine output.
   The alternative is that the operator publishes each version.
6. Are the `/portal` API prefix and the `/investigations` web routes fine?
7. Which investigations to list for the demo.
8. Accounts stay a separate prototype branch, not merged before the security review. Confirm.
