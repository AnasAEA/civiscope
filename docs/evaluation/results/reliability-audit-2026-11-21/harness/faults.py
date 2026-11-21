"""Fault injection against the disposable audit stack. One JSON line per scenario.

Run with the API venv's interpreter so psycopg is importable:
  apps/api/.venv/bin/python faults.py <scenario>
Only the audit Compose project and processes started by stack.sh are touched.
"""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

BIN = Path(__file__).resolve().parent
S = Path(os.environ.get("AUDIT_DIR", Path(os.environ.get("TMPDIR", "/tmp")) / "civiscope-audit"))
REPO = Path(
    subprocess.run(
        ["git", "-C", str(BIN), "rev-parse", "--show-toplevel"], capture_output=True, text=True
    ).stdout.strip()
)
sys.path.insert(0, str(BIN))
import probe  # noqa: E402

ENV = dict(
    line.split("=", 1)
    for line in (REPO / ".env").read_text().splitlines()
    if "=" in line and not line.startswith("#")
)
DSN = ENV["DATABASE_URL"]
API = f"http://127.0.0.1:{ENV['API_PORT']}"


def stack(*args, offline=True):
    env = dict(os.environ, OFFLINE="1" if offline else "0")
    return subprocess.run(
        [str(BIN / "stack.sh"), *args], env=env, capture_output=True, text=True
    ).stdout.strip()


def pid(name):
    try:
        return int((S / "run" / f"{name}.pid").read_text())
    except FileNotFoundError:
        return None


def children(parent):
    out = subprocess.run(["pgrep", "-P", str(parent)], capture_output=True, text=True).stdout
    return [int(p) for p in out.split()]


def analysis_child(parent):
    """The spawned analysis process, not multiprocessing's resource tracker."""
    for c in children(parent):
        cmd = subprocess.run(
            ["ps", "-o", "command=", "-p", str(c)], capture_output=True, text=True
        ).stdout
        if "spawn_main" in cmd:
            return c
    raise RuntimeError("no analysis child")


def alive(p):
    try:
        os.kill(p, 0)
        return True
    except ProcessLookupError:
        return False


def db(sql, args=()):
    with psycopg.connect(DSN, row_factory=dict_row, connect_timeout=3) as conn:
        cur = conn.execute(sql, args)
        return cur.fetchall() if cur.description else None


def job_for(receipt_id):
    rows = db(
        """SELECT j.id, j.status, j.attempts, j.failure_reason, j.lease_until, j.result IS NOT NULL
                  AS has_result, j.investigation->'analysis_limitations' AS lim
           FROM receipts r JOIN investigation_jobs j ON j.id = r.job_id WHERE r.id = %s""",
        (receipt_id,),
    )
    return rows[0] if rows else None


def submit(seed="boue"):
    (status, accepted), _ = probe.submit(API, seed)
    assert status == 202, status
    probe.save({"label": "fault", "seed": seed, **accepted, "token": accepted["private_token"]})
    return accepted["receipt_id"], accepted["private_token"]


def wait_status(receipt_id, want, timeout):
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        job = job_for(receipt_id)
        if job and job["status"] in want:
            return time.monotonic() - start, job
        time.sleep(0.1)
    return None, job_for(receipt_id)


def worker_up(mode=None):
    stack("worker", *([mode] if mode else []))
    deadline = time.monotonic() + 30
    log = S / "logs" / "worker.log"
    start_size = 0
    while time.monotonic() < deadline:
        if "analysis process ready" in log.read_text()[start_size:]:
            return
        time.sleep(0.05)


def report(name, **data):
    line = json.dumps({"scenario": name, **data}, default=str)
    print(line, flush=True)
    with (S / "logs" / "faults.jsonl").open("a") as stream:
        stream.write(line + "\n")


# --------------------------------------------------------------------------------------------


def kill_mid_job():
    """SIGKILL the worker while it works through a backlog; time recovery of the stranded job."""
    stack("kill", "worker", "TERM")
    time.sleep(1)
    receipts = [submit("boue" if i % 2 else "town_a") for i in range(40)]
    (S / "logs" / "worker.log").write_text("")
    worker_up()
    time.sleep(0.6)
    worker = pid("worker")
    child = children(worker)
    os.kill(worker, signal.SIGKILL)
    killed_at = time.monotonic()
    (S / "run" / "worker.pid").unlink()
    stranded = db("SELECT id, attempts, lease_until FROM investigation_jobs WHERE status='running'")
    time.sleep(1.5)
    orphans = [c for c in child if alive(c)]
    worker_up()
    restarted_at = time.monotonic()
    ids = {str(r["id"]) for r in stranded}
    while True:
        rows = db(
            "SELECT id, status, attempts FROM investigation_jobs WHERE id = ANY(%s::uuid[])",
            (list(ids),),
        )
        if all(r["status"] not in ("queued", "running") for r in rows):
            break
        if time.monotonic() - killed_at > 120:
            break
        time.sleep(0.2)
    recovered = time.monotonic() - killed_at
    terminal = db(
        """SELECT status, count(*) FROM investigation_jobs j JOIN receipts r ON r.job_id=j.id
           WHERE r.id = ANY(%s::uuid[]) GROUP BY status""",
        ([r for r, _ in receipts],),
    )
    report(
        "worker_killed_mid_job",
        stranded_running_jobs=len(stranded),
        stranded=[{"attempts": r["attempts"]} for r in stranded],
        stranded_final=[{"status": r["status"], "attempts": r["attempts"]} for r in rows],
        orphan_analysis_children=len(orphans),
        seconds_kill_to_stranded_terminal=round(recovered, 1),
        backlog_after_restart_terminal=terminal,
        restart_delay_s=round(restarted_at - killed_at, 1),
    )


def kill_during_analysis():
    """Freeze the analysis child (a hung model), then SIGKILL the parent worker mid-analysis."""
    worker = pid("worker")
    analysis = analysis_child(worker)
    os.kill(analysis, signal.SIGSTOP)
    rid, _ = submit("boue")
    elapsed, job = wait_status(rid, {"running"}, 10)
    time.sleep(1.0)  # collection is ~50 ms; now the parent waits on the frozen child
    os.kill(worker, signal.SIGKILL)
    killed_at = time.monotonic()
    (S / "run" / "worker.pid").unlink()
    time.sleep(1.0)
    os.kill(analysis, signal.SIGCONT)
    time.sleep(1.0)
    orphan = alive(analysis)
    state_after_kill = job_for(rid)
    worker_up()
    took, job = wait_status(rid, {"succeeded", "partial", "failed", "blocked"}, 90)
    report(
        "worker_killed_during_analysis",
        state_after_kill={k: state_after_kill[k] for k in ("status", "attempts", "has_result")},
        orphan_analysis_child=orphan,
        seconds_kill_to_terminal=round(time.monotonic() - killed_at, 1),
        final={k: job[k] for k in ("status", "attempts", "failure_reason")},
        limitations=job["lim"],
    )


def hung_analysis():
    """Freeze the analysis child with the worker alive: the 10 s bound must fall back cleanly."""
    worker = pid("worker")
    analysis = analysis_child(worker)
    os.kill(analysis, signal.SIGSTOP)
    rid, token = submit("boue")
    took, job = wait_status(rid, {"succeeded", "partial", "failed", "blocked"}, 60)
    replaced = [c for c in children(worker) if c != analysis]
    status, body = probe.call(API, f"/receipts/{rid}", token=token)
    inv = body["investigation"]
    rid2, _ = submit("boue")
    took2, job2 = wait_status(rid2, {"succeeded", "partial", "failed", "blocked"}, 30)
    report(
        "analysis_child_hung",
        seconds_to_terminal=round(took, 1),
        status=job["status"],
        inferred=sum(1 for r in inv["relationships"] if r["basis"] == "machine_inferred"),
        observed=sum(1 for r in inv["relationships"] if r["basis"] == "observed"),
        limitations=inv["analysis_limitations"],
        frozen_child_still_alive=alive(analysis),
        new_child_started=bool(replaced),
        next_job_seconds=round(took2, 2),
        next_job_inferred=len(
            [
                r
                for r in probe.call(API, f"/receipts/{rid2}", token=_token(rid2))[1][
                    "investigation"
                ]["relationships"]
                if r["basis"] == "machine_inferred"
            ]
        ),
    )


def _token(rid):
    for line in (S / "run" / "receipts.jsonl").read_text().splitlines():
        entry = json.loads(line)
        if entry["receipt_id"] == rid:
            return entry["token"]
    return None


def expired_leases():
    """Three expired leases make a job terminal; a stale worker cannot finish after recovery."""
    stack("kill", "worker", "TERM")
    time.sleep(1)
    rid, _ = submit("town_a")
    sys.path.insert(0, str(REPO / "apps" / "api" / "src"))
    os.environ.update(
        {
            k: v
            for k, v in ENV.items()
            if k
            in (
                "DATABASE_URL",
                "RECEIPT_SIGNING_KEY",
                "CHECKPOINT_ENABLED",
                "CHECKPOINT_ENVIRONMENT",
            )
        }
    )
    from civiscope_api import checkpoint_store
    from civiscope_api.settings import Settings

    settings = Settings()
    stale = checkpoint_store.claim(settings)  # a worker that then dies
    db(
        "UPDATE investigation_jobs SET lease_until = now() - interval '1 second' WHERE id=%s",
        (stale["id"],),
    )
    second = checkpoint_store.claim(settings)  # recovery claim by another worker
    import asyncio

    from civiscope_api.checkpoint_corpus import collect_corpus
    from civiscope_api.contracts import AcquisitionRequest

    result = asyncio.run(
        collect_corpus(AcquisitionRequest.model_validate(stale["request"]), "development")
    )
    stale_finish = checkpoint_store.finish(settings, stale, result)
    db(
        "UPDATE investigation_jobs SET lease_until = now() - interval '1 second' WHERE id=%s",
        (second["id"],),
    )
    third = checkpoint_store.claim(settings)
    db(
        "UPDATE investigation_jobs SET lease_until = now() - interval '1 second' WHERE id=%s",
        (third["id"],),
    )
    fourth = checkpoint_store.claim(settings)  # marks the job failed, claims nothing else
    job = job_for(rid)
    report(
        "expired_leases",
        claims=[c["attempts"] if c else None for c in (stale, second, third)],
        stale_worker_finish_accepted=stale_finish,
        fourth_claim=None if fourth is None else str(fourth["id"]),
        final={k: job[k] for k in ("status", "attempts", "failure_reason", "has_result")},
    )
    worker_up()


def db_outage(kind="stop", seconds="8"):
    seconds = float(seconds)
    """Postgres stopped (connection refused) or paused (connections hang) while work arrives."""
    before = len((S / "logs" / "worker.log").read_text())
    rid_pre, _ = submit("town_a")
    wait_status(rid_pre, {"succeeded"}, 10)
    subprocess.run(
        [str(BIN / "stack.sh"), f"db-{'stop' if kind == 'stop' else 'pause'}"], capture_output=True
    )
    down_at = time.monotonic()
    timings = {}
    for label, fn in (
        ("ready", lambda: probe.call(API, "/ready", timeout=10)),
        ("submit", lambda: probe.submit(API, "town_a")[0]),
        (
            "receipt",
            lambda: probe.call(API, f"/receipts/{rid_pre}", token=_token(rid_pre), timeout=10),
        ),
    ):
        s = time.monotonic()
        try:
            status, body = fn()
        except Exception as error:
            status, body = type(error).__name__, None
        timings[label] = {
            "status": status,
            "seconds": round(time.monotonic() - s, 2),
            "body": body if label != "receipt" else None,
        }
    time.sleep(max(0, seconds - (time.monotonic() - down_at)))
    subprocess.run(
        [str(BIN / "stack.sh"), "db-start" if kind == "stop" else "db-unpause"], capture_output=True
    )
    up_at = time.monotonic()
    ready_after = None
    while time.monotonic() - up_at < 30:
        try:
            if probe.call(API, "/ready", timeout=3)[0] == 200:
                ready_after = time.monotonic() - up_at
                break
        except Exception:
            pass
        time.sleep(0.1)
    rid, _ = submit("boue")
    took, job = wait_status(rid, {"succeeded", "partial", "failed"}, 60)
    worker_log = (S / "logs" / "worker.log").read_text()[before:]
    report(
        f"postgres_{kind}",
        outage_seconds=round(up_at - down_at, 1),
        during=timings,
        api_ready_seconds_after_db_back=round(ready_after, 2) if ready_after else None,
        next_report_seconds=round(took, 2) if took else None,
        next_report_status=job["status"],
        worker_alive=alive(pid("worker")),
        worker_log_db_warnings=worker_log.count("database unavailable"),
        worker_log_tail=[line[24:140] for line in worker_log.splitlines()[-3:]],
    )


def db_outage_mid_job():
    """Pause Postgres between claim and finish: the job must not be lost."""
    worker = pid("worker")
    analysis = analysis_child(worker)
    os.kill(analysis, signal.SIGSTOP)  # hold the job in analysis so the pause lands mid-job
    rid, _ = submit("boue")
    wait_status(rid, {"running"}, 10)
    subprocess.run([str(BIN / "stack.sh"), "db-pause"], capture_output=True)
    paused_at = time.monotonic()
    os.kill(analysis, signal.SIGCONT)
    time.sleep(6)
    subprocess.run([str(BIN / "stack.sh"), "db-unpause"], capture_output=True)
    took, job = wait_status(rid, {"succeeded", "partial", "failed"}, 90)
    report(
        "postgres_paused_mid_job",
        seconds_pause_to_terminal=round(time.monotonic() - paused_at, 1),
        final={k: job[k] for k in ("status", "attempts", "failure_reason")},
        worker_alive=alive(pid("worker")),
    )


if __name__ == "__main__":
    scenario = sys.argv[1]
    args = sys.argv[2:]
    globals()[scenario](*args)
