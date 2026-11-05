# 0001: Provisional development stack

**Status:** Proposed
**Date:** 2026-11-05
**Decided by:** Not yet reviewed by the team

## Context

The team needs a working repository before product decisions are made, and has four weeks and four
people. The stack must run on macOS (Apple Silicon), Linux and WSL with little setup, and must not
assume paid services or GPUs.

## Decision

- **Backend:** Python and FastAPI, managed with `uv`, tested with `pytest`, linted with Ruff.
  `requires-python` is `>=3.12`, and development uses 3.13.
- **Frontend:** Next.js 16 and TypeScript, with pnpm 10 pinned through corepack so nobody needs a
  global install.
- **Persistence:** PostgreSQL 17 through Docker Compose, with no schema yet.
- **Layout:** one repository with two independent apps, and no workspace tooling between them.
- **Tasks:** a Makefile over small shell scripts.
- **Containers:** only Postgres runs in Docker. Application containers wait for a deployment need,
  since the host workflow reloads faster and leaves fewer things to debug.

## Alternatives considered

- **Newest major versions.** TypeScript 7, ESLint 10 and pnpm 12 were available. We chose established
  lines, as these are not needed yet. ESLint 9 is marked unsupported upstream, but
  `eslint-config-next`'s React plugin only declares support up to ESLint 9. It is a development-only
  tool, so we accept this and will move when the plugin does. A `pnpm` override also pins a transitive
  lint dependency, `minimatch`, to a patched version. Remove it once upstream catches up.
- **Full stack in Compose.** Rejected for now because it adds Dockerfiles to maintain and slows reload.
- **Graph database.** Rejected for now because there are no requirements showing PostgreSQL won't do.

## Consequences

The team can start immediately and replace any part cheaply, since there is almost no code. Team
members with strong preferences should challenge this now. It should be revisited when the MVP is
defined, and when anything needs deploying.
