# Investigation workflow contract

**Proposed implementation contract, November 6, 2026.** Use this to resolve issues #2 and #4 before
migrations/features. It is not a claim of implemented behavior. Product direction is summarized in
the [MVP](../project/mvp.md); the detailed schema/API proposals remain in the
[report](../project/civiscope-project-and-implementation-report.md#13-concrete-data-model-and-consistency).

## Three independent lifecycles

| Resource | Proposed states | Important distinction |
|---|---|---|
| Acquisition/analysis run | queued, running, succeeded, partial, blocked, failed, cancelled | succeeded means scheduled work completed; it says nothing about truth or evidence sufficiency |
| Machine version | Immutable output of one completed/partial run | Can appear without endorsement; carries artifact manifest, method and limits |
| Human assessment | draft, endorsed, contested, superseded | Refers to a frozen evidence version; no worker/model endpoint can endorse |

A case has pointers to its latest machine version and any human assessment. They need not describe
the same version. Show their dates/statuses separately. New evidence produces an update; it does not
silently promote new machine findings into an existing endorsement.

## Branching rules

| Input / event | Required behavior |
|---|---|
| Valid new report | Authorize collection scope, persist receipt, enqueue idempotent work; return 202 without waiting |
| Repeated request/key | Return the same resource; reject a conflicting payload under the same key |
| Same artifact from other contributors | Keep distinct reports; reuse compatible fetch/analysis work and artifact versions |
| Disallowed URL/source | Do not fetch; explain source boundary and allow permitted context/excerpt contribution |
| Fetch/login/extraction failure | Record the failure; do not invent content; produce partial output when useful evidence exists |
| Explicit hyperlink or exact repeated passage | Record exact artifact version/span and relation type; do not infer causal copying |
| Similar passage | Record candidate, method/version, score type and limitation; no agreement or coordination verdict |
| Missing/conflicting dates | Retain values and acquisition methods separately; display unknown/conflict |
| Exhausted budget | Stop; persist counters/frontier/stop reason; finalize partial findings where possible |
| New evidence | Coalesce one update run; preserve previous versions and correction events |
| Corrected relationship | Record target/method scope/reason; invalidate dependent findings; preserve source observation |
| Contested assessment | Flag it, block its export as currently endorsed, resolve with reasons and a reviewed replacement if needed |

## Initial collection policy - to confirm in issue #2

- At most 20 new page-fetch attempts, depth 2, three concurrent requests and 120 seconds elapsed work.
- If a planner is enabled, at most two query rounds. Discovery requests, retries and feed polling
  also need explicit finite request quotas; do not hide them outside the page counter.
- Set domain rate limits, decompressed byte limits, text/model-input limits and DNS/redirect timeouts
  before enabling the collector. Deadline enforcement must stop/account for in-flight work.
- Record the exact policy version with every run. Pages skipped by policy remain visible as gaps.
- Scheduled refresh uses approved feeds and a configured topic; it does not choose political targets
  or call relevant content disinformation. The proposed pilot interval is 15 minutes; replay uses a
  labelled scenario clock.

These are planning defaults to evaluate, not approved optimal thresholds. No public connector,
provider credentials or model is enabled by this file.

## Source and network boundary

The public connector permits only reviewed source origins/paths, HTTP methods and reuse purposes.
Validate schemes, resolved addresses and every redirect, reject private/reserved destinations, and
use network egress restrictions as defense in depth. A supplied URL, canonical tag or model proposal
cannot expand the allowlist. No login bypass or automatic browser execution.

The fixture connector serves authored HTML/RSS through an isolated local test adapter. It must not
share a client-controlled private-address exception with the public connector. It is unavailable
through public requests and disabled in hosted configurations. Actual collection time and synthetic
availability/publication time remain separate.

## Durable execution and privacy

Use PostgreSQL jobs with short leases, bounded attempts/backoff and idempotent checkpoints. Execute
network/model work outside database locks. Recover expired leases after worker crashes; write the
machine version and current pointer transactionally. This is at-least-once execution with deduplication,
not an exactly-once promise. A user's request timeout must not delete the queued investigation.

Record collector/service identity, discovery parent/method, source-declared dates, collection time,
status, extraction version, content digest and cited spans. Source metadata is an assertion; a hash
preserves byte identity, not authenticity. Plain text/excerpts must not execute fetched HTML.

A contributor sees only their safe receipt and permitted outcome. Investigator access is collection/
case-scoped. Steward source-policy/role changes and human endorsement are different authorities.
A model receives neither unrelated case data nor secrets and cannot call those administrative actions.

## Completion and correction invariants

An empty frontier is not proof of complete internet coverage. An unreachable source is not proof that
it does not exist. A denial may be topically relevant without supporting the assertion. Report volume
and distinct domain counts do not establish independent corroboration.

Every finding references inspectable evidence. Rejected interpretations persist for the same artifact
and method scope across reruns. Changes affecting endorsed text create a visible stale/contested state;
new endorsement references a fresh frozen version. Audit/history remains compatible with future
rights-driven deletion, including excerpts, derived vectors and controlled exports.
