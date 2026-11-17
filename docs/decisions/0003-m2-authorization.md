# 0003: Separate receipt, invitation and reviewer authority

**Status:** Proposed
**Date:** 2026-11-17
**Decided by:** Pending Abdel and independent architecture review.

## Context

#38's issue and update-loop notes suggested using receipt bearers for contributions. Existing
receipts are private read capabilities. M2 needs an explicit mutation contract before persistence
and UI work can rely on it; #18 also needs independent reviewer authority.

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
