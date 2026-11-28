# Governance and abuse: how it works, for the pitch and the jury

This describes the local invitation-based demo as audited on 22 November. Each claim points
to a test in [`apps/api/tests/abuse/`](../../apps/api/tests/abuse/) or to the
[abuse resistance audit](../evaluation/abuse-resistance-2026-11-22.md), which has the numbers. It
covers the branch with the invitation limits (`0346eb4`). All identities in the demo are local
fixture aliases created by a bootstrap script. For hosted modes and the citizen candidate, see
[architecture and release status](../architecture/README.md).

## How citizen contributions get in

There are two doors.

- **Anonymous report.** Anyone who can reach the API can report a registered seed URL. Anything
  else gets 422 before it is stored. Each report becomes its own investigation, with a private
  receipt only the reporter holds. It has no author, so nobody can ever review it, and nothing
  counts reports: six reports of the same page gave six identical, separate investigations.
- **Invitation.** To add a source to an existing investigation, a manager issues an invitation for
  that one investigation. It names the contributor, lasts 60 s to 24 h (20 min in the demo) and
  allows at most 8 sources. Only pages registered in that investigation's collection are accepted:
  no free URL and no pasted text. Each use checks again that the invitation is not expired or
  revoked, that the issuer still has its rights and that the named contributor is still only a
  contributor.

Repeating a source changes nothing in the findings. Ten re-submissions of pages we already had gave
the same 6 pages and the same 13 relationships. An exact copy of the article shows up as "shared
wording", never as a second source that agrees.

## Who can review and correct findings

Only people the operator set up on the server, marked as verified humans, with the `correction:write`
right on that investigation. That only works from the machine itself (loopback, no proxy), and the
reviewer mode refuses to start in hosted mode. A receipt or an invitation can never correct
anything (403).

A reviewer rejects one machine relationship of the current version and must give a reason. The
pages themselves are never deleted, and the old version stays readable. Every correction is an
event with its author and reason. The database refuses to edit or delete those events. A rejection
can be withdrawn by its author, or by a manager who also has correction rights.

Endorsement (a human signing an assessment) is specified but not built. There is no publication
endpoint: nothing leaves the system automatically.

## How review conflicts are detected

For every page in the current version, the server knows who supplied it: the bootstrap reporter,
or the contributor named on the invitation plus the manager who issued it (the manager held the
token, so it might have used it).

- A reviewer who supplied one of the two pages of a relationship gets 403 "Self-review is not
  permitted".
- If a supplier is unknown, review is refused too (403). We can't rule out that it was the reviewer.
- If a new source is not processed yet, review waits (409), so nobody decides on an outdated list
  of suppliers.
- A reviewer looking at an old version, or retrying with different content, gets 409.

## What happens when someone's authority is revoked

- Disabling a person stops all their requests at once (401).
- If the manager who issued an invitation loses its rights, the invitation stops working. Sources
  already accepted stay, with their attribution.
- If the named contributor is given review rights, is disabled or loses verification, the
  invitation stops too.
- Revoking an invitation stops it for new sources and for retries.
- A revoked reviewer's rejections stay in force until someone withdraws them. In the demo setup the
  manager can only do that once the operator also gives it correction rights. We tested exactly
  this: refused before the grant, accepted after it, and the link came back in the next version.

## How a malicious participant could still manipulate it

What we found and fixed on this branch: an invitation that named nobody let its holder make 12 of
the 13 relationships uncorrectable with a single request, and a manager could block the reviewer by
naming it as the contributor. Both are now refused when the invitation is created.

What is still possible:

- **Sharing a token.** Everyone holding the same invitation looks like the named contributor.
- **Slowing things down.** Sending sources one after another holds back the next version and makes
  corrections wait. That now stops after 8 sources per invitation, but a manager who hands out many
  invitations multiplies it.
- **One reviewer acting alone.** A reviewer rejected all 5 machine suggestions in 5 requests, and it
  can also reject a link that was actually observed in a page. Everything is visible and
  reversible, but nobody has to agree first.
- **A malicious manager** can still submit pages itself under a contributor's name. It just can't
  review them afterwards.
- **Floods of anonymous reports** are not rate limited. Today only the presenter's own machine can
  reach the API.

## What needs real identities, moderation and institutions

The software can only enforce what the operator configures. "Verified human" is a flag set by our
bootstrap script, and nobody checks a real person behind it. A real deployment would need:

- someone accountable who verifies identities and appoints managers and reviewers, and can remove
  them;
- a check that reviewers are independent of each other and of the contributors (two accounts can be
  the same person, or friends);
- a second reviewer for rejections, and a way to appeal a correction;
- a human decision before anything is published, which is why there is no publication endpoint;
- data protection for contributors, since a note about political content can reveal an opinion;
- rate limits and someone watching for abuse once the service is reachable from the internet.

## Showing it live

```bash
cd apps/api
CIVISCOPE_TEST_DATABASE_URL=<disposable Postgres> uv run --locked pytest -q -rxX tests/abuse
```

It runs every attack in about 30 s: 30 pass, and 2 are listed as known gaps with their reasons
(a reviewer can reject an observed link, and anonymous intake has no quota). The audit's
reproduce section has the full commands.
