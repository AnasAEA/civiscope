# Civiscope

Evidence-centered citizen vigilance and collaborative investigation platform, built for
Challenge 4 of the [Adopt AI 2026 Disinformation and Democratic Sovereignty Hackathon](https://hackathons-artefactadoptai.agorize.com/en/challenges/hackathon-desinformation-souverainete-democratique1)
(Grand Palais, Paris, December 2-4, 2026).

> **Status: development skeleton.** The product scope and application architecture are not
> final. Nothing here reports, classifies or investigates anything yet. The repository is
> private and has no license until the team decides how to publish it.

## Ground rules

These apply to every feature, demo and pitch. See [evidence principles](docs/research/evidence-principles.md).

- Report volume can raise review priority. It never establishes truth.
- Content similarity and timing are not proof of coordination.
- LLM output is not evidence.
- Automated results are never conclusions. A human reviewer decides, and can revise.

## Quick start

You need [uv](https://docs.astral.sh/uv/getting-started/installation/), Node.js 22 (includes
corepack), and Docker with the compose plugin. Docker must be running for `make dev` and `make smoke`.
Written for macOS, Linux and WSL. So far it has been run on macOS (Apple Silicon) and on Ubuntu in CI.

```bash
git clone https://github.com/AnasAEA/civiscope.git
cd civiscope
make setup   # checks tools, creates .env, installs from the lockfiles
make smoke   # proves the whole stack works on your machine
make dev     # http://127.0.0.1:3000
```

## Commands

| Command | What it does |
|---|---|
| `make setup` | Checks tools, creates `.env` if missing, installs dependencies from the lockfiles |
| `make dev` | Starts Postgres, the API and the web app with hot reload. Ctrl-C stops the API and web app |
| `make test` | Runs the backend tests |
| `make lint` | Runs Ruff, ESLint, the TypeScript check and the repository safety check |
| `make format` | Formats the backend code and applies safe lint fixes |
| `make build` | Builds the web app for production |
| `make smoke` | Boots the stack on spare ports and checks Postgres, API and web app together |
| `make down` | Stops Postgres. Its data is kept |

To erase the local database as well, run `docker compose down --volumes`.

## What runs today

| Service | Address | Notes |
|---|---|---|
| Web app (Next.js) | `http://127.0.0.1:3000` | Development page showing live stack status |
| API (FastAPI) | `http://127.0.0.1:8000` | `/health`, `/ready`, `/docs` |
| PostgreSQL 17 | `127.0.0.1:55432` | No schema yet. Loopback only |

`/health` is a liveness check: it only says the API process is running. `/ready` is the
readiness check: it answers `503` unless the API can reach PostgreSQL. The web page shows both
separately.

## Repository layout

```text
apps/api/        FastAPI application and tests
apps/web/        Next.js application
data/synthetic/  Synthetic sample data only, explicitly labelled
docs/            Project knowledge base, start at docs/README.md
scripts/         Scripts behind the make commands
```

## Working on the project

- Read the [contribution guide](CONTRIBUTING.md). It is short.
- Technical work is tracked in GitHub Issues, grouped into [roadmap](docs/project/roadmap.md) milestones.
- Material decisions go in [`docs/decisions/`](docs/decisions/README.md).
- CVs, consent forms, mentor contact details and other restricted files never go in this
  repository. See [security and privacy](docs/project/security-and-privacy.md).
