# 0003: Separate receipt, invitation and reviewer authority

**Status:** Accepted in [PR #42](https://github.com/AnasAEA/civiscope/pull/42)
**Date:** 2026-11-17
**Decided by:** Abdel approved `8fbde9a`; the project owner confirmed independent architecture
review and authorized the SHA-guarded squash merge on 2026-11-17.

## Context

#38's issue and update-loop notes suggested using receipt bearers for contributions. Existing
receipts are private read capabilities. M2 needs an explicit mutation contract before persistence
and UI work can rely on it; #18 also needs independent reviewer authority.
The latest #18 decision restores corrections and endorsements to M2 after #38.

## Decision proposed for review

Keep receipts read-only and tied to their own run. Issue expiring, revocable, investigation-scoped
contribution invitations only through server-authorized managers. Verify human review authority
server-side; allow individually provisioned credentials only in the isolated development checkpoint.
Use immutable publication records alongside content hashes, revision checks and lease-fenced
transactions. The exact [API/authorization](../architecture/m2-authorization-contract.md) and
[persistence](../architecture/update-loop.md) contracts define requests, constraints and tests.

## Alternatives and consequences

Automatically giving the first anonymous reporter an invitation also makes it a management decision;
we prefer explicit operator grants without adding account/ownership infrastructure. Bearer invites
do not establish a person's identity, so hosted endorsement stays disabled pending verified identity
and conflict attribution. Unknown affected-input attribution blocks reviewer writes. A separate publication
ID handles content returning to an earlier hash without rewriting history or transferring endorsement.
The extra row identity and revision fields are small, but #38 must adopt them before migration.

For the 20 November demo, a local bootstrap creates reporter, invited contributor, manager,
correcting reviewer and separate endorsing reviewer principals. It creates and attributes the
first report in the same transaction before workers start. Normal HTTP reports stay anonymous;
no request field or receipt can retrospectively assign them an identity. This avoids adding a
login/account flow for the demo, but the reviewable loop must start from the bootstrapped receipt.
