# Audit harness

The scripts behind the [21 November reliability audit](../../../reliability-audit-2026-11-21.md).
They drive the normal API, worker and web app from outside and change no application code. Use them
on a disposable stack only: `stack.sh` refuses to run unless `.env` sets a `COMPOSE_PROJECT_NAME`
other than the default `civiscope`, so the development volume cannot be touched by mistake.

Setup used in the audit, in the repository's `.env`:

```dotenv
COMPOSE_PROJECT_NAME=civiscope-reliability-audit
POSTGRES_PORT=55642
DATABASE_URL=postgresql://civiscope:<password>@127.0.0.1:55642/civiscope
API_PORT=18642
WEB_PORT=13642
API_BASE_URL=http://127.0.0.1:18642
```

PID files, logs and the receipts the probe creates (with their private tokens, mode 600) go to
`$AUDIT_DIR`, by default `$TMPDIR/civiscope-audit`. `OFFLINE=1` starts every application process
under `sandbox-exec -f offline.sb` (macOS), which refuses non-loopback connections and DNS.

| File | What it does |
|---|---|
| `stack.sh` | `db-up`, `migrate`, `worker [mode]`, `api`, `web-build`, `web`, `web-dev`, `kill NAME [SIG]`, `db-stop`/`db-start`/`db-pause`/`db-unpause`, `ps`, `destroy` (`down --volumes` of the audit project only) |
| `worker_ts.py` | The unmodified worker entry point with timestamps in its log lines |
| `probe.py` | Submits one synthetic report, times it to a terminal state and checks every span through the evidence endpoint. `API_PORT` selects the API |
| `faults.py` | `kill_mid_job`, `kill_during_analysis`, `hung_analysis`, `expired_leases`, `db_outage stop|pause [seconds]`, `db_outage_mid_job`. Run with `apps/api/.venv/bin/python` |
| `inputs.py` | Duplicate, malformed, oversized and out-of-policy submissions |
| `adversarial.py` | The adversarial fictional corpus through the real collector, BM25 and assembly, served on loopback, not registered in the app |
| `backup_restore.sh` | `pg_dump` in the container, restore into `<project>-restore` on `POSTGRES_PORT + 1`, row count comparison |
| `offline.sb` | The sandbox profile |

Example, from the repository root after `make setup`:

```bash
H=docs/evaluation/results/reliability-audit-2026-11-21/harness
OFFLINE=1 $H/stack.sh db-up && OFFLINE=1 $H/stack.sh migrate
OFFLINE=1 $H/stack.sh worker && OFFLINE=1 $H/stack.sh api
API_PORT=18642 python3 -I $H/probe.py --seed boue
OFFLINE=1 apps/api/.venv/bin/python -I $H/faults.py hung_analysis
$H/stack.sh destroy
```

Some checks in the audit were done by hand and are not scripted here: the browser journey and the
API outage during polling (Chrome), the corrupted and removed fixture files, the edited database
row, the 3-page budget launcher, the flood and the e5 run. The audit report gives the exact steps.
