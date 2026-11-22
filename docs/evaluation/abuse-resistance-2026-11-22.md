# Abuse resistance and governance audit, 22 November 2026

Tested commit: `53e9284` (tip of draft PR #64, the integration candidate), then `0346eb4` with the
two invitation limits from this branch. The attacks are deterministic tests in
[`apps/api/tests/abuse/`](../../apps/api/tests/abuse/test_abuse_resistance_integration.py), and what
each one observed is in [results/abuse-resistance-2026-11-22/](results/abuse-resistance-2026-11-22/)
(one file per commit). The answers for the pitch are in
[project/governance-and-abuse.md](../project/governance-and-abuse.md).

Short answer: most of what the pitch claims holds. Report volume, repeated pages and copied text do
not make a finding stronger, private records stay out of shared reads, stale or replayed reviewer
writes are refused, and revoked or expired invitations stop working. Two attacks break the
correction workflow, and each needs only one request:

1. An invitation issued without a recipient lets whoever holds it make almost the whole investigation
   uncorrectable. Re-submitting the seed page once was enough: 12 of 13 relationships, including
   all 5 machine suggestions, were refused with "Affected input attribution is unknown". Revoking
   the invitation does not undo it, because contributions are append-only.
2. A manager can name the reviewer as the recipient of an invitation and use the token itself. The
   reviewer is recorded as the supplier of a page it never saw, and is then refused on the same
   12 of 13 relationships with "Self-review is not permitted".

The third problem is availability: one invitation accepts any number of contributions until it
expires, and while contributions keep arriving every correction gets 409 and no new version is
published.

This branch closes the first two and bounds the third (see [Mitigation](#mitigation)). The tables
below describe `53e9284`.

The five bootstrap principals are local fixture aliases, not verified citizens. So everything here
is about what the mechanism does with those identities. It says nothing about how hard it would be
to get such an identity in a real deployment.

## How it was run

- A separate worktree detached at `53e9284`. A disposable `postgres:17.11-alpine` container on
  127.0.0.1:55973 with its data on tmpfs, removed at the end. No demo stack, no other database and
  no public endpoint was touched.
- The API runs in-process through FastAPI's `TestClient`, from a loopback client address, with the
  development identity switched on as in the demo. The worker is the real one (`worker.run_once`:
  the real collector on the local fixture, BM25 in its child process).
- Only the `boue_bleue_toxique` bootstrap family (8 contributable pages). The held-out `ville_a`
  family was neither loaded nor read.
- No queue timing was measured, since the queue scalability measurements are Ilias's. The
  starvation case goes step by step, so its result does not depend on timing.

Baseline before adding anything: `uv run --locked pytest -q` gave 553 passed on `53e9284`. With
the harness only: 563 passed, 6 xfailed. With both limits (`0346eb4`): 583 passed, 2 xfailed.

## Findings, most severe first

| ID | Attack | Who can do it | What we saw at `53e9284` | Severity |
|---|---|---|---|---|
| GAP-5 | Freeze review with an invitation that names nobody | Anyone holding such an invitation | One re-submission of the seed: reviewable relationships went from 13 to 1 (all 5 suggestions and 7 of 8 observed links refused, "Affected input attribution is unknown"). Same after revoking the invitation. The HTTP correction gives 403. | High: one request, permanent |
| GAP-2 | Attribute evidence to the reviewer | A manager | Invitation naming the reviewer: 201. The contribution row says the reviewer supplied the seed. Reviewable relationships 13 to 1 ("Self-review is not permitted"). | High, but needs a malicious manager |
| GAP-4 | Hold back the update with a stream of contributions | Any invitation holder, until it expires (24 h at most, 20 min in the #63 demo) | 16 rounds of "submit, then one worker step": all 16 correction attempts got 409 "Contribution attribution is not processed", and no version was published during the stream. V2 appeared one worker step after the stream stopped. | Medium: temporary |
| GAP-1 | Unlimited uses of one invitation | Any invitation holder | 24 of 24 contributions accepted from one token (every page three times). Revision +24, 24 collection jobs, `investigation_jobs` grew by 221 KB (table size, so rounded to pages). | Medium |
| GAP-3 | A reviewer suppresses an observed link | A reviewer | A rejection of an `explicit_hyperlink` (collected, not a suggestion) was accepted (202) and the link is in `suppressed_by_correction` in the next version. The pages themselves stay (6 artifacts). | Medium: visible and reversible |
| GAP-6 | Anonymous report flood | Anyone who can reach the API | 40 of 40 back-to-back reports accepted, 82 jobs queued. Only loopback can reach it today. The [reliability audit](reliability-audit-2026-11-21.md) already measured 300 reports in 1.1 s. | Low on loopback, high if hosted |

GAP-5 and GAP-2 rank above the flood because they take one request, they last forever, and they
break exactly the part of the pitch about human correction. The floods stop by themselves when the
token expires.

Why GAP-5 works: the self-review check fails closed when it does not know who supplied a page,
which is right, since the unknown holder could be the reviewer. But an invitation without a
recipient adds "unknown" to the suppliers of every page it submits, including pages that were
already there. The seed is a registered contributable page and almost every relationship touches
it, so re-submitting it is enough.

Why GAP-4 works: a reassemble job waits while any contribution of its investigation is still
collecting, and a correction needs every contribution to be in the applied manifest. An attacker
who always gets a new contribution in before the worker's next claim keeps both conditions false.
The test plays the worst case (the attacker wins every race). How often a real client wins that
race under load is a queue question to measure together with Ilias.

## Blocked attacks

Each line is a passing test in the harness.

- **Duplicate reports** (`test_replayed_report_returns_one_receipt`): 20 concurrent identical
  reports give 1 receipt and 1 new investigation. The same key with another payload gives 409.
- **Report volume** (`test_report_volume_does_not_merge_or_strengthen_a_finding`): 6 reports of the
  same seed are 6 separate investigations, each with 1 contribution, and all 6 have the same
  evidence and the same findings. Nothing counts reports.
- **Repeated pages** (`test_repeated_pages_add_no_evidence_and_no_new_finding`): 10 re-submissions of
  pages already held keep the same 6 artifacts and the same 13 relationships.
- **Copied text** (`test_copied_text_is_shared_wording_not_agreement`): the exact copy
  (`copie_exacte`) and the seed are linked by `shared_text` (observed) and one `topical_similarity`
  suggestion. In BM25 mode there is no agreement or stance type and no support count, so a copy
  cannot become a second confirming source.
- **Invitation replay, revocation and scope** (`test_invitation_replay_revocation_and_scope`): 5
  replays return the identical response and create no job. After revocation both a new key and a
  replay get 401. Another investigation gives 404 and reading with the invitation gives 403. Expiry
  and the issuer losing authority (disabled, unverified, management or read revoked) are covered by
  the existing `test_invitation_authority_and_expiry` and
  `test_invitation_stops_when_its_issuer_loses_authority`.
- **Stale or replayed reviewer writes** (`test_reviewer_cannot_correct_from_a_stale_view`): stale
  revision 409, stale version hash 409, the same key with another reason 409, the same rejection
  under a new key against the old view 409. One event, one suppressed relationship.
- **Self-review on one's own evidence**: the existing
  `test_issuer_cannot_review_evidence_from_its_own_invitation` and
  `test_concurrent_invitations_preserve_all_suppliers_and_reviewer_scope`.
- **Private records** (`test_private_contributor_data_stays_out_of_investigation_reads`): after a
  contribution with a marker note, the state, version list, version and correction reads contain
  neither the note, the invitation token, either receipt token, the reporter or contributor
  principal IDs, nor the session label. The contributor's own receipt shows its one page, and a
  receipt token on the investigation read gives 403.

## Possible by design

These are pinned down by `test_limit_*` tests. Code alone cannot close them.

- **A shared invitation is one identity**: two holders of one token are both recorded as the named
  recipient. The contract already says the recipient is only the issuer's statement.
- **One reviewer is enough to reject**: the reviewer rejected all 5 suggestions in 5 requests,
  without waiting for reassembly, and V2 has no suggestion left. What stays: the 6 pages, V1
  unchanged and readable, and 5 events with the reviewer's ID and reason.
- **A revoked reviewer's rejections stay active**. In the fixture nobody can withdraw them until the
  operator gives a manager `correction:write`: without it the manager gets 403 "Operation
  permission required", with it the withdrawal is accepted and the link comes back in the next
  version.

## Side observation

The first re-submission of a page already held publishes a new version whose only change is
`coverage_limitations`: the union of depth-0 contributions replaces the "bounded scope" note with
"3 permitted URL(s) lie beyond the depth limit". Later repeats add nothing. No evidence changes,
but the history shows an update for a no-op. This belongs to the #38 reassembly.

## Mitigation

Agreed on 22 November: both of these, as separate commits on this branch. The use limit applies
cleanly without the recipient rule (checked by cherry-picking it onto the harness commit alone), so
either one can be dropped in review.

1. **Invitations must name a contributor** (`review/access.py`). `recipient_principal_id` is
   required. A recipient holding `correction:write`, `endorsement:write` or `invitation:manage` on
   the investigation or its collection gets 422 "Invitation recipient is unavailable", which also
   stops a manager naming itself. Each use checks the recipient again, like the issuer: if it gained
   such a grant, was disabled or lost verification, the invitation gives 401. A recipient-less row
   left from before is refused at use. No migration: the column stays nullable.
2. **One invitation admits 8 contributions** (`MAX_CONTRIBUTIONS_PER_INVITATION`, every page of the
   bootstrap family once). A ninth key gets the same 401 as a revoked invitation. A retry of an
   accepted key still returns its original 202. The count runs under the invitation row lock that
   the contribution path already holds, so 12 concurrent uses gave exactly 8 accepted.

Same attacks, before and after (both runs are in the results folder):

| Gap | At `53e9284` | At `0346eb4` (this branch) |
|---|---|---|
| GAP-5 | Invitation issued, seed re-submitted, 1 of 13 relationships still reviewable | Invitation refused (422), 13 of 13 reviewable |
| GAP-2 | Reviewer recorded as supplier, 1 of 13 reviewable | Invitation refused (422), 0 contributions recorded as the reviewer, 13 of 13 reviewable |
| GAP-1 | 24 of 24 accepted from one token | 8 accepted, 16 refused (401) |
| GAP-4 | All 16 rounds held the update and refused the correction | Held for 8 rounds, then V2 is published and the correction is accepted (202) |
| GAP-3 | Open | Open |
| GAP-6 | Open | Open |

What these limits do not do:

- The named recipient is still only the issuer's statement. A manager who hands the token to
  someone else, or uses it itself, is not detected (the issuer already counts as a supplier, so it
  cannot review those pages).
- A manager can name a contributor who later becomes a reviewer. Once the grant exists the
  invitation stops, but pages accepted before stay attributed to that person, so it cannot review
  them. Granting review rights to past contributors should be a deliberate operator decision.
- The bound is per token. A manager who issues 5 invitations allows 40 contributions. The queue
  has no per-investigation fairness, which is the queue measurements' topic.
- 8 is a fixture number. A family with more pages, or a real deployment, needs its own value.

GAP-3 (rejecting observed links) and GAP-6 (intake quota) are left for a team decision: the first
changes what a correction means, and the second only matters once the API is reachable by more
than one browser.

### Recommendation for the final demo

Include both. The #63 flow already names the contributor, who has no grants, and submits one or
two sources per invitation, so nothing visible changes. What changes is the answer to "can one
citizen block your reviewers?", which goes from yes to no. One thing for the runbook: a rehearsal
that keeps reusing the same invitation will get "invalid or expired" after 8 sources. Issue a fresh
invitation.

## Reproduce

Any disposable PostgreSQL 17 on loopback works, for example:

```bash
docker run -d --rm --name civiscope-abuse-pg -e POSTGRES_USER=civiscope \
  -e POSTGRES_PASSWORD=local-dev-placeholder -e POSTGRES_DB=civiscope \
  -p 127.0.0.1:55973:5432 --tmpfs /var/lib/postgresql/data postgres:17.11-alpine
cd apps/api
export CIVISCOPE_TEST_DATABASE_URL=postgresql://civiscope:local-dev-placeholder@127.0.0.1:55973/civiscope
ABUSE_HARNESS_RESULTS=/tmp/abuse-observations.json uv run --locked pytest -q -rxX tests/abuse
docker stop civiscope-abuse-pg
```

`-rxX` lists the open gaps with their reasons. Without `ABUSE_HARNESS_RESULTS` nothing is written.

## Not tested

- Real timing for GAP-4 and GAP-6 (needs the queue load setup).
- The #63 browser flow and the citizen dashboard and publication snapshot, which are not in #64.
- `verified` and `e5` retrieval modes.
- Endorsements: not implemented yet (the state always returns an empty list).
- Hosted mode: development identity refuses to start there.
