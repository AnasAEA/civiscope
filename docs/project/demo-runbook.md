# Demo runbook

For whoever runs the demo laptop on 2 to 4 December. Tested on `afceec5` with the measurements in
the [reliability audit](../evaluation/reliability-audit-2026-11-21.md). Everything listens on
127.0.0.1 and runs without internet once section 1 is done. Commands are from the repository root
unless they say otherwise.

The demo is a live run of the real pipeline over the two fictional fixture families: the collector
fetches the authored pages from a local fixture server, the worker runs BM25, and the web app reads
the result through the private receipt. Nothing in it is precomputed. Section 5 covers the labelled
fallbacks if the laptop itself fails.

## 1. The day before (internet needed)

1. Tools: Docker Desktop, uv, Node.js 22 (corepack comes with it), Git. `scripts/check-prereqs.sh`
   checks them.
2. Check out the commit you will present and keep the tree clean.
3. `make setup`. About 26 s on our connection, about 550 MB of uv and pnpm caches. It creates `.env`
   and writes `RECEIPT_SIGNING_KEY` into it; keep that file.
4. Give the demo its own Compose project and free ports. On Anas's Mac 55432 is already taken by a
   Homebrew Postgres and `civiscope_db-data` is the development database, so do not reuse them.

   ```bash
   lsof -nP -iTCP:55432 -iTCP:8000 -iTCP:3000 -sTCP:LISTEN   # must print nothing for ports you keep
   ```

   Then edit `.env` (the port appears in both lines):

   ```dotenv
   COMPOSE_PROJECT_NAME=civiscope-demo
   POSTGRES_PORT=55532
   DATABASE_URL=postgresql://civiscope:local-dev-placeholder@127.0.0.1:55532/civiscope
   ```

   With the default port taken, `make dev` stops with "bind: address already in use". It never
   falls back to the other database.
5. `docker compose pull db` so the Postgres image is local (415 MB unpacked).
6. Only if you will show e5: prepare the packages and the pinned weights while online (the model
   repository is about 1 GB with its ONNX files).

   ```bash
   cd apps/api
   uv run --locked --with sentence-transformers --with torch python -c "import torch, sentence_transformers"
   uv run --locked --with sentence-transformers --with torch python -c "from huggingface_hub import snapshot_download; snapshot_download('intfloat/multilingual-e5-small', revision='614241f622f53c4eeff9890bdc4f31cfecc418b3')"
   ```

7. Rehearse sections 2 and 3 once with Wi-Fi off, then section 6 (backup).

## 2. Start (no internet needed)

1. Start Docker Desktop and wait until `docker info` answers.
2. Check the fixtures are the reviewed ones. The `data/synthetic` manifests carry no digests, so Git
   is the only check:

   ```bash
   git status --porcelain -- data/synthetic apps/api/src/civiscope_api/fixtures   # must print nothing
   (cd apps/api && .venv/bin/python -m civiscope_api.corpus_check boue_bleue_toxique)   # exit 0, warnings only
   ```

   Do not use plain `make corpus` as a go signal: it fails on `alpes_token` (empty manifest) and
   `demo_dev`, which the demo does not serve.
3. Terminal 1: `make dev`. Wait for the `Web` and `API` lines (about 5 s on a fresh volume, 8 s for
   the first page while dev mode compiles).
4. Terminal 2, the real pipeline check:

   ```bash
   set -a; . ./.env; set +a
   apps/api/.venv/bin/python scripts/checkpoint-smoke.py --api-url "http://127.0.0.1:$API_PORT"
   ```

   It must print `Checkpoint passed: Town A 4 pages ...; training family 6 pages ...`. This is the
   only check that proves the worker, the corpus and retrieval work. `/ready` and the home page
   "System status" only look at the API and Postgres; they stay green with the worker stopped.
5. Open `http://127.0.0.1:3000` (or your `WEB_PORT`) in the presenting browser. Always use
   `127.0.0.1`, never `localhost`: the receipt cookie belongs to the host name. Open one receipt and
   one evidence page once, so dev mode has compiled them (under 1 s each).
6. Close heavy applications. The stack needs about 250 MB (BM25), plus about 600 MB with e5.

## 3. The journey

1. Home: pick "Boue bleue toxique" (French and English, 6 pages) or "Town A water notice"
   (4 pages), then "Start investigation".
2. Receipt: a run usually finishes in under a second, so you may only see "Collection finished".
   Say what the card says: it describes the job, it does not verify the claim.
3. Dossier badges: machine-generated, not reviewed or endorsed, synthetic fixture data.
4. Collected pages and "Collection coverage is incomplete": the run searched a limited scope.
   "Complete" in the summary means complete inside that scope.
5. Observed connections: hyperlinks with their link text, and identical passages, which do not show
   who copied whom or that publishers coordinated.
6. Machine suggestions: BM25 topical similarity, ranked, "not agreement, coordination, origin or
   truth". In Boue bleue the company's denial is a suggestion, which shows that related does not
   mean agreeing.
7. Chronology: declared publication dates are claims by each page, collection times are when we
   fetched them. In Boue bleue `date_contradictoire.html` declares 2024 and comes first. That is the
   misleading-date control, not the origin.
8. Click "Open in ..." on a shared passage: the evidence reader highlights the exact quoted
   characters in the stored text.
9. Mobile: use the browser's device toolbar in the same window. A phone or another browser has no
   access key for the receipt.

## 4. When something goes wrong

| What you see | Likely cause | Do this | Measured |
|---|---|---|---|
| Receipt stays "Queued" | Worker not running | Look at terminal 1. If `make dev` exited, run it again; the queued report is processed when the worker is back | 0.87 s after the worker restarts |
| Receipt shows "Unable to open this receipt ... try again in a moment" and stays | API restarted while the page polled (on main the page stops polling) | Reload the page. Fixed by #58 | Immediate |
| Receipt stays "Collecting" for up to 30 s | The worker died during that job; the job waits for its lease | Wait; it is retried automatically (3 attempts) | 29 to 31 s |
| Whole site unreachable, terminal 1 says "A development process exited" | One of worker, API or web crashed; `dev.sh` stops all three | `make dev` again. Postgres and the data are kept | 2.9 s |
| "This browser has no access key for this receipt" | Other browser, `localhost` instead of `127.0.0.1`, cookie older than 24 h, or cookies cleared | Submit a new report in this browser | Under 1 s |
| Submission or receipt says the service could not complete the request | Postgres down or paused | `docker compose ps`; `docker compose start db` | Back within 0.1 s of Postgres |
| Every submission fails, `/ready` is green | A fixture file changed or the corpus cannot load (API log: "corpus file does not match its manifest digest") | `git status`, restore the file, restart `make dev` | n/a |
| Dossier has no machine suggestions and says retrieval did not finish | Analysis timed out (10 s) | Nothing to fix for the run; the next one starts a fresh analysis process | Next job normal |
| `make dev` fails with "address already in use" | Port taken | Section 1.4 | n/a |

## 5. Offline fallback

**Primary: the live run, offline.** Sections 2 and 3 need no internet. In the audit the API, worker,
web server, migrations and tests ran with every non-loopback connection refused, and both scenarios,
the evidence reader and worker restart recovery worked. To check a laptop the same way on macOS
without turning off Wi-Fi, prefix the processes with
`sandbox-exec -f docs/evaluation/results/reliability-audit-2026-11-21/harness/offline.sb`. Turning
Wi-Fi off once before the event is still the real test.

e5 (optional), after section 1.6, in place of the BM25 worker:

```bash
cd apps/api
RETRIEVAL_MODE=e5 uv run --offline --locked --with sentence-transformers --with torch python -m civiscope_api.worker
```

It refuses to start if the packages or the pinned weights are missing, instead of switching mode.
Model loading took 7.1 s offline. `make dev` always starts the BM25 worker, so stop that worker first
(run the three processes by hand, see `scripts/dev.sh`).

**Fallback 1: a stored run, labelled.** If the laptop cannot collect live, show a real earlier run
from a backup. It is a replay of stored results, so say so: "this is a run we recorded on <date>, the
collection times on screen are from then". The dossier shows those collection times.

1. Less than 24 h before the session, in the presenting browser, run both scenarios live and note the
   receipt URLs. The receipt cookie lasts 24 h and cannot be recreated without a new submission.
2. Back it up (section 6).
3. To show it, restore into a separate project (section 6), start an API and web on other ports
   pointing at it, and open the noted URLs on `127.0.0.1` with the new web port. The cookie is
   accepted on any port of the same host.

**Fallback 2: a screen recording of a real run.** Record sections 3.1 to 3.8 on the final build.
Put "Recorded run, <date>, not live" in the file name and on the first frame, and say it out loud.
Not recorded yet: the UI is still changing.

Never present either fallback as live computation.

## 6. Backup, restore and reset

A Docker volume is not a backup. These commands were tested on disposable projects (dump 0.7 s,
restore 0.7 s for 365 reports). Run them with the demo `.env` loaded (`set -a; . ./.env; set +a`).

Backup (use the container's `pg_dump`; a host `pg_dump` older than 17 refuses the server):

```bash
mkdir -p backups
docker compose exec -T db pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom \
  > "backups/civiscope-$(date +%Y%m%d-%H%M).dump"
shasum -a 256 backups/civiscope-*.dump > backups/SHA256SUMS
```

Restore into a separate instance (its own project, volume and port):

```bash
export RESTORE_PROJECT="${COMPOSE_PROJECT_NAME:-civiscope}-restore" RESTORE_PORT=$((POSTGRES_PORT + 1))
COMPOSE_PROJECT_NAME=$RESTORE_PROJECT POSTGRES_PORT=$RESTORE_PORT docker compose up --detach --wait db
COMPOSE_PROJECT_NAME=$RESTORE_PROJECT POSTGRES_PORT=$RESTORE_PORT docker compose exec -T db \
  pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --exit-on-error < backups/<file>.dump
```

Serve it, each in its own terminal with `.env` loaded and `RESTORE_PORT` set as above. The API
listens on `API_PORT + 1` and the web app on `WEB_PORT + 1`:

```bash
cd apps/api && DATABASE_URL="${DATABASE_URL/:$POSTGRES_PORT\//:$RESTORE_PORT/}" \
  .venv/bin/uvicorn civiscope_api.main:create_app --factory --host 127.0.0.1 --port $((API_PORT + 1))
```

```bash
cd apps/web && API_BASE_URL="http://127.0.0.1:$((API_PORT + 1))" \
  node_modules/.bin/next dev --hostname 127.0.0.1 --port $((WEB_PORT + 1))
```

Check it: the restored API answers the same receipts as the original, and the read-time checks
(`text_digest`, `machine_version_id`) fail with 500 on any altered row. To check a fresh run on the
restored copy, start a worker with the same `DATABASE_URL` override and run `checkpoint-smoke.py`
against the restored API; it reuses the stored artifact versions.

Keep `.env` with the dump: receipts stay readable with any key, but the same `RECEIPT_SIGNING_KEY`
is needed for resubmitted reports to get their original tokens.

Clean up only what the restore created:

```bash
COMPOSE_PROJECT_NAME=$RESTORE_PROJECT POSTGRES_PORT=$RESTORE_PORT docker compose down --volumes
```

Reset the demo database (after a backup, and only with your own `COMPOSE_PROJECT_NAME` set, never
the shared default): stop `make dev`, then `docker compose down --volumes`, then `make dev`. There is
nothing to seed: the fixtures are files, and the smoke check in 2.4 creates the first reports.

`make down` stops Postgres and keeps the data.

Never downgrade a demo database below migration `0005` (`alembic downgrade 0004_content_version_ids`
or lower). It drops investigations, contributions and version records, and once contributions exist
the upgrade back to head can fail. To go back to an earlier state, restore a backup or reset as above.

## 7. Go/no-go checklist

Go only if every line is true on the presenting laptop, on the day:

- [ ] The presented commit is checked out, `git status` is clean, and `.env` has its own
      `COMPOSE_PROJECT_NAME` and free ports.
- [ ] Wi-Fi off rehearsal done at least once on this laptop: `make dev` and both scenarios worked.
- [ ] `docker info` answers; the Postgres image is local.
- [ ] `git status --porcelain -- data/synthetic apps/api/src/civiscope_api/fixtures` prints nothing
      and `corpus_check boue_bleue_toxique` exits 0.
- [ ] `make dev` running in a visible terminal.
- [ ] `checkpoint-smoke.py` printed "Checkpoint passed" less than 10 minutes before presenting.
- [ ] One receipt per scenario opened in the presenting browser on `127.0.0.1`, with all of: dossier
      badges, coverage warning, observed connections, machine suggestions with their disclaimer,
      chronology with declared and collected columns, evidence reader with a highlight.
- [ ] Mobile view checked with the device toolbar.
- [ ] A backup from today exists and was restored once into a separate project.
- [ ] Fallback 1 prepared less than 24 h ago, or the team knows it is not available.
- [ ] Everyone presenting can say the difference between an observed connection, a machine suggestion
      and a verified claim, and knows that a replay or recording must be announced as one.

No-go: the smoke check fails, a fixture path is modified, or a recovery from section 4 did not work
in rehearsal. Then use fallback 1 or 2 and say so.
