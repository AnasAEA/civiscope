# Contributing

Four people, four weeks. These rules exist to keep `main` working, not to slow anyone down.

## Branches

Branch from `main` and name the branch `type/short-description`:

- `feat/report-intake`
- `fix/ready-timeout`
- `docs/mentor-notes`
- `chore/update-deps`

## Pull requests

- Keep each PR to one purpose. If a PR passes roughly 300 changed lines, consider splitting it.
- Link the issue with `Closes #123`.
- `main` only accepts changes through a pull request with green CI. Force-pushes and branch deletion
  are blocked. Force-pushing your own branch is fine until someone has reviewed it.
- Merges are squashed, so write the PR title as you would a commit message.

## Review

- Another team member reviews each PR, ideally the same day. This is a team agreement: GitHub doesn't
  require an approval, so that nobody is stuck during the event.
- During the event, aim for 30 minutes. If nobody is free, merge on green CI and ask for a review
  afterwards.
- Never skip review for changes touching evidence handling, review decisions, personal data or
  data collection.
- Review for correctness and for the [evidence principles](docs/research/evidence-principles.md),
  not for style. The tools handle style.

## Before you merge

```bash
make test
make lint
```

CI on `main` runs backend lint and three isolated PostgreSQL test shards, tests and builds
both web apps, checks hosted build isolation, and runs `make smoke` in parallel.
See [CI and browser checks](docs/architecture/README.md#ci-and-browser-checks)
for the workflow and the citizen-platform gates.

## Formatting

Ruff formats Python (`make format`). ESLint and `.editorconfig` cover the web app. VS Code picks up
the recommended extensions and settings from `.vscode/`.

## Architectural decisions

Write a short ADR in [`docs/decisions/`](docs/decisions/README.md) when a decision would be expensive
to reverse or affects other people's work. Two paragraphs are enough. Everything in the architecture
is provisional until the team has agreed to it.

## Blockers

Say so as soon as you notice, not at the next meeting.

1. Post in `#disinfo-civiscope`: what is blocked, what you tried, what you need, and from whom.
2. If it blocks a tracked task, add a comment on the issue and the `blocked` label.

## What must never be committed

Credentials, `.env` files, CVs, consent forms, mentor contact details, personal data, or real
social-media data that has not been through source and usage review. `make lint` catches some of
these, but not all of them. See [security and privacy](docs/project/security-and-privacy.md).
