# Civiscope

Civiscope collects related publications from a submitted link, builds a versioned investigation,
and connects findings to the saved source passages. Citizens can supply missing evidence and
reviewers can correct relationships. We built it for Challenge 4 of
[Adopt AI Paris 2026](https://hackathons-artefactadoptai.agorize.com/en/challenges/hackathon-desinformation-souverainete-democratique1).

## What is available

| Path | What to expect |
|---|---|
| Local demo | Submit a fictional story, follow its private receipt, and open the resulting dossier. The separate [citizen update demo](docs/project/citizen-update-demo.md) walks through an invited contribution, version comparison and reviewer correction. |
| Hosted reader and restricted workspace | The reader serves approved catalog snapshots. Its default build leaves the workspace off. The gated workspace uses Firebase sign-in and a private API for scoped reports, invitations, receipts and review. See the [hosted workspace guide](apps/web/hosted/WORKSPACE.md). |
| Open citizen accounts and administration | The account flows, citizen dashboard and admin console are built but not deployed. The [architecture status](docs/architecture/README.md#citizen-platform-candidate) lists the release and hosted acceptance gates. |

Report volume does not establish truth. Similarity and timing do not prove coordination.
The dossier distinguishes observed evidence, machine suggestions and human review. See the
[evidence principles](docs/research/evidence-principles.md) and the [recorded evaluations](docs/evaluation/README.md).

## Quick start

You need repository access, Git, [uv](https://docs.astral.sh/uv/getting-started/installation/),
Node.js 22 with Corepack, Docker with the Compose plugin, and curl. Use the versions in
[.nvmrc](.nvmrc) and [apps/api/.python-version](apps/api/.python-version) to match the project
defaults. Corepack uses pnpm 10.34.9 from [package.json](apps/web/package.json). Setup installs
from [uv.lock](apps/api/uv.lock) and [pnpm-lock.yaml](apps/web/pnpm-lock.yaml).

```bash
git clone https://github.com/AnasAEA/civiscope.git
cd civiscope
make setup
make smoke
make dev
```

Open `http://127.0.0.1:3000` and choose a fictional story. The web app and FastAPI run on the
host. PostgreSQL 17 runs in Docker on `127.0.0.1:55432`. The local API listens on port 8000.
`/health` checks the API process, and `/ready` checks its database connection. The
[checkpoint guide](docs/architecture/checkpoint.md) describes the original fixture and receipt path.

| Command | What it does |
|---|---|
| `make setup` | Checks tools, creates a local `.env` if needed and installs locked dependencies |
| `make dev` | Migrates local PostgreSQL and starts the API, fixture worker and web app |
| `make smoke` | Uses spare ports for PostgreSQL integration tests and an end-to-end smoke check |
| `make test` | Runs the backend suite. Database tests require a test database, and hosted tests that use Firebase Admin require the `hosted` extra |
| `make lint` | Runs Ruff, ESLint, TypeScript and the repository safety check |
| `make build` | Builds the local web app. Use `corepack pnpm build:hosted` in `apps/web` for the separate hosted build |
| `make corpus` | Checks synthetic manifests against their files. Use `FAMILY=name` for one family |
| `make down` | Stops the development PostgreSQL container and keeps its data |

Run `make help` for the full command list.

## Repository layout

| Path | Contents |
|---|---|
| `apps/api/` | FastAPI, the worker, Alembic migrations, tests and evaluation scripts |
| `apps/web/` | Local Next.js app, separate hosted app, shared UI and browser checks |
| `data/synthetic/` | Authored corpus, manifests and held-out controls |
| `deploy/` | Reader and private staging runbooks, build inputs and recovery scripts |
| `docs/` | Architecture, decisions, project and evaluation records |
| `scripts/` | Local setup, smoke tests and rehearsal harnesses |

See the [documentation index](docs/README.md) and the [contribution guide](CONTRIBUTING.md).

## Licensing

The repository is private. The team has yet to choose a project license. Inter, Google Sans Flex
and Newsreader carry their own [SIL Open Font License and copyright notices](apps/web/app/fonts/OFL.txt).
Photographs come from Unsplash and Earth imagery from NASA; the credits are listed in the site footer.
