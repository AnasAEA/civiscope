# Security and privacy

This project may later process politically sensitive communications, citizen reports and information
about individuals. Safe defaults start now, while the repository is empty of real data.

## Where things go

| Material | Location |
|---|---|
| Code, technical docs, synthetic data, issues | This repository (private) |
| Source PDFs, approved slides, meeting records, logistics | Team Google Drive folder (restricted) |
| CVs, consent forms, mentor kit and contact details, recordings | Local `private/` folder, outside this repository |

The local `private/` folder sits outside the Git working tree on purpose, so no `.gitignore` mistake
can publish it.

## Rules

- Keep the repository private. Going public, or adding a license, is a team decision.
- Never commit credentials or tokens. `.env.example` holds placeholders only and real `.env` files are
  ignored.
- No CVs, consent responses or personal contact data in code, examples, issues or CI logs.
- No real social-media data without a source and usage review.
- Label synthetic data as synthetic. See [`data/synthetic/`](../../data/synthetic/README.md).
- Do not publish allegations against identifiable real people, including in demos, slides and tests.
- No automatic censorship and no unreviewed public accusations.
- Review files for sensitive content before uploading them to GitHub or Drive.

## Planned automatic collection boundary

No collector exists yet. Before one is enabled, implement reviewed source origins/paths, purpose and
reuse conditions; independent URL/DNS/address/redirect validation; public-network egress controls;
and finite request, time, bytes and model-input budgets. Record failures and source-policy versions.
An input URL, page instruction or model proposal cannot authorize access to a new source or to the
local network. Loopback binding of the API does not prevent server-side request forgery.

Use an isolated developer-only fixture connector for authored offline pages. It must be unavailable
to public requests and disabled for hosted deployment. Never add a client-controlled exception for
private addresses. Treat fetched text as untrusted data; no HTML execution, shell, account credentials
or publication permissions are available to analysis models.

Collection may concern people who never contributed. A real pilot therefore needs a named operator,
source/rights review, lawful processing analysis, notice and purpose-specific retention before it
starts. Deletion planning includes excerpts, embeddings, derived relationships, controlled exports
and backup expiry. Immutable investigation history does not authorize retaining personal data forever.
See the [workflow contract](../architecture/investigation-workflow.md) and
[research qualifications](../research/2026-11-civiscope-audit/sources-second-pass.md).

## Before anything leaves the team

The rules require a technical repository to be submitted to a shared Drive, and say that team results
and presentations become public (see [hackathon information](hackathon.md)). Assume anything in this
repository may eventually be read by others. Before submitting, go through the repository again,
including its Git history and issues.

## What the tooling does

- `scripts/check-repo-safety.sh` runs in `make lint` and CI. It fails on `.env` files, document and
  data files outside `data/synthetic/`, common token formats, and email addresses that aren't on a
  short list of public ones. It can't spot every case, such as a name in a sentence.
- Postgres and both development servers listen on `127.0.0.1` only.
- The API keeps database credentials out of responses, startup errors and logs.
- CI runs with read-only repository permissions and needs no secrets.
- Dependabot alerts and security updates are on. GitHub secret scanning isn't available for this
  private repository, so the safety check above is the only automated guard against committed secrets.

If a secret is committed, treat it as compromised: revoke it first, then tell the team. Removing it
from history is not enough.

## Open questions

Which legal basis applies to processing citizen reports and public posts, how to handle data revealing
political opinions, and how long anything may be kept. These go to the CNIL mentors. See the
[mentor shortlist](../mentors/shortlist.md).
