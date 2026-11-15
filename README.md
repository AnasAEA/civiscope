# Civiscope

Automated, evidence-linked investigation extended by citizen observations, built for Challenge 4 of
[Adopt AI 2026](https://hackathons-artefactadoptai.agorize.com/en/challenges/hackathon-desinformation-souverainete-democratique1)
(Grand Palais, Paris, December 2-4, 2026).

**Working vision:** one observation starts bounded automatic collection, related-material analysis
and an evolving investigation. Citizens supply missing traces and context; reviewers correct findings
and endorse consequential assessments. The website is the contribution and investigation workspace;
a background engine does the gathering and linking.

> **Implemented on this branch: local fixture checkpoint.** Reports persist in PostgreSQL, a durable
> worker explores a small synthetic linked corpus through the bounded collector's link and feed
> discovery, and a private receipt returns the stored machine summary. Health/readiness and the existing stack-status page also work.
> Retrieval, model calls, investigation UI and review workflows remain future work. The repository
> is private and has no license until the team decides how to publish it.

Start with the [MVP contract](docs/project/mvp.md), [current architecture and target components](docs/architecture/README.md)
and [dependency-ordered roadmap](docs/project/roadmap.md). The
[reconstructed report](docs/project/civiscope-project-and-implementation-report.md) explains the
research and tradeoffs. [ADR 0002](docs/decisions/0002-automated-investigation-direction.md) records
the planning direction; detailed contracts and team acceptance remain pending.

## Ground rules

See [evidence principles](docs/research/evidence-principles.md).

- Report volume does not establish truth or strengthen an assessment.
- Content similarity and timing do not prove coordination or attribution.
- Observations, machine findings and human assessments remain visibly separate; model prose is not evidence.
- Collection and analysis can run automatically. Human endorsement is a separate permission.
- Evidence, methods, gaps and corrections remain inspectable. No automated censorship or unreviewed public accusations.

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
| `make dev` | Migrates Postgres, starts the API, fixture worker and web app. Ctrl-C stops all three processes |
| `make test` | Runs the backend tests |
| `make lint` | Runs Ruff, ESLint, the TypeScript check and the repository safety check |
| `make format` | Formats the backend code and applies safe lint fixes |
| `make build` | Builds the web app for production |
| `make smoke` | Runs real Postgres integration tests and the report → worker → receipt path, then checks the web app |
| `make down` | Stops Postgres. Its data is kept |

To erase the local database as well, run `docker compose down --volumes`.

## What runs today

| Service | Address | Notes |
|---|---|---|
| Web app (Next.js) | `http://127.0.0.1:3000` | Development page showing live stack status |
| API (FastAPI) | `http://127.0.0.1:8000` | `/health`, `/ready`, `/docs`, `POST /reports`, `GET /receipts/{id}` |
| Fixture worker | Background process | Polls a leased Postgres queue; collects local authored material only |
| PostgreSQL 17 | `127.0.0.1:55432` | Reports, jobs/runs, artifact versions, private receipts. Loopback only |

`/health` is a liveness check: it only says the API process is running. `/ready` is the
readiness check: it answers `503` unless the API can reach PostgreSQL. The web page shows both
separately.

With `make dev` running, demonstrate the checkpoint in another terminal:

```bash
apps/api/.venv/bin/python scripts/checkpoint-smoke.py --api-url http://127.0.0.1:8000
```

See the [checkpoint guide](docs/architecture/checkpoint.md) for the accepted synthetic report,
private bearer token, persistence/lease decisions, tests and remaining work. Run `make setup` again
on an existing checkout to add the private local receipt signing key and checkpoint settings.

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
