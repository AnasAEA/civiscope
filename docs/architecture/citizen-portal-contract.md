# Citizen portal contract

**Proposed 23 November 2026. Updated 25 November after the review on #75 and #76: migration
order, and the public rules of the hosted reader (#71).** Owner: Abdel (sprint task from Anas,
22 November). Nothing in this file is implemented yet. The portal adds read-only routes, web pages
and two operator tables. It changes no existing route, table, grant or security rule. The
decisions taken so far and the points still open are listed at the end.

## What the portal is for

The portal is the global view of CiviScope. A citizen discovers investigations, sees what is
happening in each one, sees which ones need evidence, and opens their updates.

Today every investigation read needs a credential with `investigation:read`, and there is no list
([M2 contract](m2-authorization-contract.md)). The private flow for one investigation (#63, the
`/demo` pages: invite, contribute, compare, correct) stays as it is. The portal links to it.

| In scope | Not in scope |
|---|---|
| List of listed cases, with their latest approved version and open evidence requests | Any write: contributions keep using invitations (#63) |
| One page per case: question, summary, activity, evidence needed, approved versions | User accounts: sign-in and the personal space belong to the hosted workspace (#75, #76, #82) |
| Each approved version's dossier, its changes, and its source text | Changes to principals, grants, invitations, receipts or `review/` |
| A public projection with one allow-list | Computing evidence requests: that is #41 and #69 (Ilias) |

## Rules the portal follows

1. **Nothing is shown without a human decision.** An operator lists a case and approves each
   version, as in the hosted reader (#71). A new machine version stays invisible until it is
   approved, and an unlisted case does not exist for the portal. Public version numbers can skip
   a withheld version. This follows the team rule "a human decision before anything is published"
   ([governance](../project/governance-and-abuse.md)).
2. **Read-only.** No portal route writes anything.
3. **One allow-list.** A single module, `portal/projection.py`, builds every response from allowed
   fields only. A field that is not on the list never leaves the server.
4. **Machine output stays labelled as machine output.** No endorsement exists yet (#18), so every
   version says "machine version, not reviewed by a person". Approving a version for the portal is
   a publication decision, not a review of its findings. A suggestion stays a suggestion, and
   relevance is not agreement ([evidence principles](../research/evidence-principles.md)).
5. **Volume is not credibility.** The list is sorted by the latest approval, never by the number
   of reports or contributions (#6). The portal shows no contribution counts at all (#76).
6. **Synthetic only.** Only the `checkpoint-fixture` collection. Never the held-out `ville_a`
   family, never the GOV.UK pilot schema.
7. **Same local posture as the rest of the demo.** Off by default, development or test only,
   loopback API.
8. **Same public names as the hosted reader.** A case is a `slug` and a version is its public
   `number`, as in #71's `/cases/{slug}/versions/{number}`. Internal UUIDs never leave the server.

## How it fits

```text
existing tables + portal_cases, portal_versions     evidence requests (#41, #69, #70)
               \                                       /
        portal/projection.py: the allow-list, the only code that decides what is shown
                               |
              GET /portal/cases/... (read-only, no credential, loopback)
                               |
        Next.js pages /cases/...  --- link --->  existing /demo flows
```

## Who can read, and how a case gets listed

- New setting `PORTAL_ENABLED`, default `false`. Startup refuses it unless `CHECKPOINT_ENABLED=true`
  and `CHECKPOINT_ENVIRONMENT` is `development` or `test`. It does not need
  `DEVELOPMENT_IDENTITY_ENABLED`.
- No credential. The portal has its own guard, in its own code: a request with `Forwarded`,
  `X-Forwarded-For` or `X-Real-IP`, or from a non-loopback client, gets 403. The browser never calls
  the API: the Next.js server does.
- Listing uses two new tables, written only by the operator (the migration owner) with a command
  line tool, like the review bootstrap. The runtime role gets `SELECT` only.

```sql
-- Migration 0010: revision = "0010_portal_listings", down_revision = "0009_hosted_identity".
-- Written after #76 (0009) merges. It only adds tables.
CREATE TABLE portal_cases (
    investigation_id uuid PRIMARY KEY REFERENCES investigations (id),
    slug text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9][a-z0-9-]{0,63}$'),
    title text NOT NULL CHECK (length(btrim(title)) BETWEEN 1 AND 120),
    question text NOT NULL CHECK (length(btrim(question)) BETWEEN 1 AND 200),
    summary text NOT NULL CHECK (length(btrim(summary)) BETWEEN 1 AND 460),
    listed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    unlisted_at timestamptz
);
-- One row per approved version. Its public number is machine_versions.sequence, as in #71.
CREATE TABLE portal_versions (
    version_record_id uuid PRIMARY KEY REFERENCES machine_versions (version_record_id),
    investigation_id uuid NOT NULL REFERENCES portal_cases (investigation_id),
    request_ids text[] NOT NULL DEFAULT '{}' CHECK (cardinality(request_ids) <= 25),
    correction_ids uuid[] NOT NULL DEFAULT '{}' CHECK (cardinality(correction_ids) <= 32),
    approved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    unlisted_at timestamptz
);
-- Not in the migration: the operator's grant script, like the existing runtime grants, adds
-- GRANT SELECT ON portal_cases, portal_versions TO <runtime role>;
```

```sh
uv run --locked python -m civiscope_api.portal.listing add <investigation_id> --slug <slug> \
    --title "..." --question "..." --summary "..."
uv run --locked python -m civiscope_api.portal.listing approve <slug> <version_record_id> \
    [--request <request_id>]... [--correction <correction_id>]...
uv run --locked python -m civiscope_api.portal.listing unlist <slug> [--version <number>]
```

`add` refuses an investigation outside `checkpoint-fixture` or seeded from a held-out family, and
a slug that was already used. `approve` refuses a version of another case, and a request or
correction that is not part of that version, like #71's exporter. It approves the whole version's
sources and relationships: unlike #71's GOV.UK pages, the data is synthetic and needs no licence
review. Requests and corrections are approved one by one, as in #71. `unlist` sets `unlisted_at`
on the case or on one version; what is unlisted then answers 404 everywhere in the portal. The
operator writes the title, question and summary in neutral words that describe the question and
accuse nobody, for example "Claims about blue sludge in a river".

## Endpoints

All routes are `GET` and return JSON with `Cache-Control: no-store`. They take the public names
of the hosted reader (#71): a case `slug` and a version `number`, never a UUID. The `/portal`
prefix keeps them away from the private `/investigations/{id}` routes and their middleware.
`limit` is 1 to 50, default 20. `C` is `/portal/cases/{slug}`.

| Route | Returns |
|---|---|
| `GET /portal/cases?needs_evidence=&limit=&cursor=` | `{items: PortalCase[], next_cursor: string \| null}`, latest approval first |
| `GET C` | `PortalCaseDetail` |
| `GET C/versions?after=0&limit=` | `{items: PortalVersionSummary[], next_after: int \| null}`, approved versions only, ascending number |
| `GET C/versions/{number}` | `PortalVersion` |
| `GET C/versions/{number}/evidence/{source}` | `PortalArtifact`, only if the source (`av_…`) is in that version |
| `GET C/activity?limit=&cursor=` | `{items: ActivityEvent[], next_cursor: string \| null}`, newest first |
| `GET C/requests?version={number}` | `EvidenceRequests` for that version, or for the current approved version if omitted |

`needs_evidence=true` keeps cases whose `open_request_count` is above 0. Cursors are opaque
strings; a client never builds them.

### Records

```text
PortalCase = {slug: string, title: string, question: string, summary: string,
  listed_at: datetime, updated_at: datetime, current_version: PortalVersionSummary | null,
  open_request_count: int | null}
PortalCaseDetail = PortalCase + {version_count: int, review: {state: "not_reviewed"}}
PortalVersionSummary = {number: int, published_at: datetime, approved_at: datetime,
  previous_number: int | null, run_status: string, source_count: int,
  relationship_count: int, changes: ChangeCounts | null}
ChangeCounts = {added_sources: int, removed_sources: int, added_relationships: int,
  removed_relationships: int, changed_relationships: int}
PortalVersion = PortalVersionSummary + {machine_version_id: string,
  version: MachineInvestigationVersion without investigation_id, run_id, changes and
    suppressed_by_correction,
  relationship_refs: RelationshipRef[], corrections: PortalCorrection[]}
PortalArtifact = ArtifactVersion without provenance.run_id
PortalCorrection = {action: "reject" | "supersede" | "withdraw", state: "included" | "recorded",
  at: datetime, target: int}
ActivityEvent = {at: datetime} + one of
  {type: "case_listed"}
  {type: "version_approved", number: int, changes: ChangeCounts | null}
  {type: "correction_recorded", action: "reject" | "withdraw" | "supersede", target: int}
  {type: "evidence_requests_changed", number: int, opened: int, closed: int}
EvidenceRequests = {state: "unavailable"}
  | {state: "available", number: int, requests: PortalEvidenceRequest[]}
PortalEvidenceRequest = {kind: string, gap: "open" | "resolved" | "unknown",
  sources: string[], candidates: string[], ref?: string}
```

`MachineInvestigationVersion`, `ArtifactVersion` and `RelationshipRef` are the existing contracts
returned by the private reads today, with only the fields named above removed.
`PortalCorrection` and `PortalEvidenceRequest` have the fields of #71's catalog
(`apps/web/hosted/lib/catalog-contract.ts`). `target` is a public version number. `sources` and
`candidates` are source IDs (`av_…`) of the same version.

### Where each value comes from

| Value | Source |
|---|---|
| `slug`, `title`, `question`, `summary`, `listed_at` | `portal_cases` |
| `approved_at`, approved requests and corrections | `portal_versions` |
| `number`, `previous_number` | `machine_versions.sequence` of this approved version and of the previous approved one, as in #71 |
| `published_at` | `machine_versions.created_at` |
| `current_version` | The approved, not unlisted version with the highest number |
| `updated_at` | The latest `approved_at` of the case, or `listed_at` before any approval |
| `source_count`, `relationship_count` | Length of `version.artifacts` and `version.relationships` |
| `ChangeCounts` | Computed by the portal between this approved version and the previous approved one, like #71's version diffs; null for the first. Never `version.changes`, which can describe a withheld version |
| `case_listed` | `portal_cases.listed_at` |
| `version_approved` | Each `portal_versions` row, at `approved_at` |
| `correction_recorded`, `PortalCorrection` | Each correction the operator approved on a version: action, time, target version and state (`included` when that version's assembly applied it, otherwise `recorded`), as in #71's `correction_projection`. Never its reason or its author |
| `evidence_requests_changed`, `open_request_count`, `/requests` | The approved requests of each version, read with #69's `gaps.store.read_requests` |

## What is shown, and what never is

| Data | In the portal |
|---|---|
| Listing slug, title, question and summary | Yes |
| Version numbers, approval and publication dates, counts of sources and relationships | Yes |
| Approved machine versions: sources, relationships, chronology, methods, limitations | Yes, without `investigation_id`, `run_id`, `changes` and suppressed IDs |
| Stored source text and its acquisition provenance | Yes, without `provenance.run_id` |
| Approved corrections: action, state, target version number, time | Yes, never the reason, the author or the relationship ID |
| Approved evidence requests: kind, gap, source and candidate IDs | Yes, plus `ref` once it exists (#76); never the `erq_` ID |
| Contributions | Nothing: no count, no time (#76 keeps contribution counts private) |
| Versions, requests and corrections the operator has not approved | Nothing |

Never, in any response or error:

- tokens and digests: receipt tokens, `private_token`, invitation tokens, `credential_digest`,
  `token_digest`;
- identities: principal IDs, `author_id`, `contributor_principal_id`,
  `attributed_by_principal_id`, invitation recipients, `attribution_kind`;
- internal IDs: investigation and version record UUIDs, evidence request IDs (`erq_…`),
  correction, report, receipt, contribution, invitation and job IDs, `run_id`;
- report submissions: the submitted URL before a version includes it, notes, session labels;
- correction reasons;
- idempotency keys and payload fingerprints;
- job internals: leases, attempts, failure reasons, `assembly_manifest`, snapshot fields;
- permissions and grants;
- anything that exists only in a version, request or correction the operator has not approved;
- any row from the GOV.UK pilot schema or the held-out family.

## Errors

| Status | When | Body |
|---|---|---|
| 404 | Portal disabled | `{"detail": "Portal disabled"}` |
| 404 | Unknown, malformed or unlisted case, a version that is not approved or is unlisted, or a source outside the version | `{"detail": "Resource not found"}`, identical in every case |
| 403 | Forwarding header or non-loopback client | `{"detail": "Portal requires a direct local client"}` |
| 422 | Bad query value | `{"detail": "Invalid portal request"}`, never the submitted value |
| 503 | Database unavailable, or a stored version or artifact fails validation | `{"detail": "Portal unavailable"}` |

There is no 401, because the portal takes no credential.

## Data rules

- Each request reads in one `REPEATABLE READ, READ ONLY` transaction, so counts, pointers and
  events agree with each other.
- The portal runs as the existing non-owner runtime role. It needs `SELECT` on `investigations`,
  `machine_versions`, `corrections`, `investigation_jobs` (stored source text), what
  `gaps.store.read_requests` reads, and `portal_cases` and `portal_versions`. The role has all of
  these already except the two new tables.
- It runs the existing schema isolation check for synthetic reads, so it refuses a GOV.UK pilot
  schema. It imports `review.store.validated_version`, and repeats the stored-artifact query and
  checks of `review.access.read_artifact`. Neither file is modified.
- Where it can, it follows the projection rules of #71's `publication_export.py` for corrections
  and requests instead of writing new ones.

## Evidence requests (#41, #69, #70)

- #69 and #70 are on main. The portal reads a stored version's requests with #69's
  `gaps.store.read_requests`, and keeps only the requests the operator approved for that version
  (`portal_versions.request_ids`). An approved version with no stored set answers
  `{state: "unavailable"}`, and `open_request_count` is then `null`.
- Each item has the fields of #71's catalog request item: `kind`, `gap`, `sources`, `candidates`.
  The web pages word each kind the way #71's reader does.
- The engine's `erq_` ID stays on the server. It is a hash of the investigation ID and a URL, so
  publishing it would let someone confirm guesses about private IDs (#76).
- The stable public key of a request across versions is `ref` (`prq_…`), proposed on #76. Once
  Anas's `0011_public_request_refs` exists, the portal reads `public_request_refs` (`SELECT` only)
  and adds `ref` to each approved item, never for a request outside the version's approved set.
  Until then items have no `ref`, and "how to contribute" links to the case.

## Web pages

The pages use the same paths as the hosted reader (#71), so a link to a case works in both.

| Page | Shows | Reuses |
|---|---|---|
| `/cases` | One card per listed case: title, question, latest approved version, an "Evidence needed" badge; a "needs evidence" filter | `status-badge`, `page-label` |
| `/cases/[slug]` | Question, summary, current version, evidence needed, activity timeline, version list, how to contribute | `timeline-list`, the evidence-request views (#73) |
| `/cases/[slug]/versions/[version]` | The dossier and its changes since the previous approved version | `investigation-dossier`, `version-diff-card` |
| `/cases/[slug]/versions/[version]/evidence/[source]` | The stored source text with highlighted evidence | `evidence-reader-content` |

- Server components fetch the API from the Next.js server with `API_BASE_URL`. No credential exists
  anywhere in the portal.
- A new `lib/portal-api.ts` checks every response shape before rendering, like `receipt-parse.ts`.
- Every page says "Fictional demonstration data". Every version says "Machine version, not reviewed
  by a person".
- "How to contribute" says that contributions are by invitation, and shows nothing that suggests
  anyone can contribute or that an invitation exists. In the local demo it links to the existing
  `/demo/contribute` page. The signed-in path from a published request (`ref`) to the personal
  space is the hosted workspace's (#76, #82); the portal has no sign-in.
- The home page gets one link to `/cases`. The `/demo` pages do not change.

## What this does not change

`POST /reports`, receipts, every `/investigations/{id}` route, `review/` (access, store, bootstrap,
schema), principals, permissions, invitations, corrections, the worker, migrations 0001 to 0009, the
grants on existing tables, the hosted reader and its exporter (#71), the request engine (#69), and
the `/demo` and receipt pages.

## Tests

The portal is done when all of these pass on PostgreSQL 17:

- **Leak test.** Run the V1 → V2 → V3 journey, approve V1 and V3 only, call every portal route,
  and fail if any response holds a forbidden key from the list above, a UUID, an `erq_` ID, a
  correction reason, anything that exists only in V2, or any known secret value: tokens, principal
  and invitation IDs from the bootstrap bundle, the contributor note.
- **Not found is uniform.** Unknown, malformed, unlisted and unlisted-later cases, unapproved and
  unlisted versions, and foreign sources give the same 404 body.
- **Guards.** Disabled gives 404. Hosted mode refuses to start. Forwarding headers and non-loopback
  clients give 403.
- **Read-only.** Every route works as the runtime role, and table row counts are the same before
  and after.
- **Activity.** With V1 and V3 approved and V2 withheld, the events are, newest first: V3 approved
  (number 3), V1 approved (number 1), case listed, plus each approved correction at its own time.
  Nothing about V2 and nothing about contributions.
- **Changes.** V3's changes are counted against V1, not against the withheld V2.
- **Pagination.** Pages do not repeat or skip items while new events arrive.
- **Listing tool.** It refuses `ville_a` and non-fixture collections, a bad or reused slug, a
  version of another case, and a request or correction that is not in the version. `unlist` hides
  the case or the version.
- **Requests.** `unavailable` without a stored set; only approved requests appear; no `erq_` in any
  response; the fixture requests render in the web test build.
- **Web.** A browser test goes list → case → V3 changes → source text, at desktop and phone width,
  plus the 404 and 503 states.
- `make lint`, the backend suite, the web tests and `make smoke`.

## Delivery

| Day | Work |
|---|---|
| Mon 23 Nov | First version of this contract |
| Wed 25 Nov | This update: migration order and #71's public rules; the public request reference confirmed on #76 |
| Wed 25 to Thu 26 Nov | Listing tool, projection, routes and tests; web pages |
| After #76 merges | Migration `0010_portal_listings` on top of `0009_hosted_identity` |
| Fri 27 Nov | Integration with Anas. Anything not tested enough stays out |

For the demo, list the bootstrapped `boue_bleue_toxique` investigation (slug `boue-bleue-toxique`,
V1 to V3 approved) and two or three anonymous reports from other training families. Never list
`ville_a`.

## Decisions (25 November)

Settled on #75 and #76, or by following the hosted reader (#71):

1. **Listing:** two operator tables, `portal_cases` and `portal_versions`, in migration
   `0010_portal_listings` after `0009_hosted_identity` (#76). Written after #76 merges.
2. **Correction reasons:** not public. Only the action, state, time and target version, as in
   #71. An operator-written note (#71's `note`) is left out of the first version.
3. **Requests:** only those the operator approved for that version, as in #71.
4. **Later versions:** each version is approved separately, as in #71. A listing never covers a
   later version by itself.
5. **Routes:** `/portal/cases/{slug}/...` for the API and `/cases/...` for the web pages, the
   same paths as #71.
6. **Accounts:** the portal adds none. Sign-in and the personal space are the hosted workspace
   (#75, #76, #82).
7. **Contributions:** no count and no time in the portal, because #76 keeps contribution counts
   private. The case status (`collecting`, `updating`, `up_to_date`) is dropped for the same
   reason: it showed activity that no one had approved.

Still open:

8. Is anonymous, loopback-only reading acceptable for the local demo?
9. Which cases to list for the demo.
10. Confirm with Anas that the portal may read `public_request_refs` (`SELECT` only) once 0011
    exists.
