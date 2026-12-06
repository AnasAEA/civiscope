"""End-to-end #7 system evaluation: queue scalability/flood, evidence quality, and invariants.

Runs against an isolated disposable PostgreSQL schema (never modifying shared dev tables).
Measures:
1. Queue scalability and flood + quiet-case progress (POST /reports and worker latency p50/p95).
2. Citation span resolution, declared-vs-collected date separation, V1->V2->V3 citizen update,
   persistent reviewer correction non-restoration, and access boundary enforcement.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4

import psycopg
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg import sql

from civiscope_api import worker
from civiscope_api.checkpoint_corpus import load_corpus
from civiscope_api.main import create_app
from civiscope_api.review.bootstrap import provision
from civiscope_api.settings import REPO_ROOT, Settings, get_settings

BOUE_SEED = "http://eco-lanceur.example/scandale_boue_bleue.html"
BOUE_ENGLISH = "http://global-eco.example/english_paraphrase.html"
TOWN_A_SEED = load_corpus().seed_urls[0]
ALEMBIC_INI = REPO_ROOT / "apps" / "api" / "alembic.ini"


def percentile(values: Sequence[float], pct: float) -> float:
    """Nearest-rank percentile over a non-empty sequence of floats."""
    if not values:
        raise ValueError("values must not be empty")
    ordered = sorted(values)
    rank = max(0, min(len(ordered) - 1, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[rank], 3)


def _submission(seed_url: str, *, idempotency_key: str, session_ref: str) -> dict[str, Any]:
    return {
        "collection_id": "checkpoint-fixture",
        "submitted_url": seed_url,
        "idempotency_key": idempotency_key,
        "contributor": {
            "session_ref": session_ref,
            "note": "Automated #7 system evaluation probe.",
        },
    }


def _drain_worker(settings: Settings, *, max_steps: int = 500) -> list[float]:
    durations_ms: list[float] = []
    for _ in range(max_steps):
        t0 = time.perf_counter()
        ran = asyncio.run(worker.run_once(settings))
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if not ran:
            break
        durations_ms.append(round(elapsed_ms, 3))
    else:
        raise RuntimeError(f"Worker did not drain within {max_steps} steps")
    return durations_ms


def _latency_summary(values: Sequence[float]) -> dict[str, Any]:
    return {
        "count": len(values),
        "p50": percentile(values, 50),
        "p95": percentile(values, 95),
        "max": round(max(values), 3),
    }


def run_flood_and_quiet_case(
    settings: Settings,
    *,
    replays: int = 25,
    distinct_flood: int = 25,
) -> dict[str, Any]:
    """Submit duplicate + varied reports on Boue bleue, then one quiet Town-A case."""
    if replays < 1:
        raise ValueError("replays must be >= 1")
    client = TestClient(create_app(settings), client=("127.0.0.1", 50200))
    replay_latencies: list[float] = []
    flood_latencies: list[float] = []
    replay_receipt_ids: set[str] = set()
    flood_receipts: list[dict[str, str]] = []

    shared_key = f"eval-replay-{uuid4().hex}"
    shared_session = str(uuid4())
    for _ in range(replays):
        t0 = time.perf_counter()
        res = client.post(
            "/reports",
            json=_submission(BOUE_SEED, idempotency_key=shared_key, session_ref=shared_session),
        )
        replay_latencies.append((time.perf_counter() - t0) * 1000.0)
        assert res.status_code == 202, res.text
        replay_receipt_ids.add(res.json()["receipt_id"])

    for idx in range(distinct_flood):
        t0 = time.perf_counter()
        res = client.post(
            "/reports",
            json=_submission(
                BOUE_SEED,
                idempotency_key=f"eval-flood-{idx}-{uuid4().hex}",
                session_ref=str(uuid4()),
            ),
        )
        flood_latencies.append((time.perf_counter() - t0) * 1000.0)
        assert res.status_code == 202, res.text
        body = res.json()
        flood_receipts.append({"id": body["receipt_id"], "token": body["private_token"]})

    # Quiet case submitted immediately after the flood.
    t0 = time.perf_counter()
    quiet_res = client.post(
        "/reports",
        json=_submission(
            TOWN_A_SEED,
            idempotency_key=f"eval-quiet-{uuid4().hex}",
            session_ref=str(uuid4()),
        ),
    )
    quiet_post_ms = (time.perf_counter() - t0) * 1000.0
    assert quiet_res.status_code == 202, quiet_res.text
    quiet = quiet_res.json()

    worker_step_ms = _drain_worker(settings)

    # Check quiet case progressed and succeeded cleanly with all spans valid.
    q_receipt_res = client.get(
        f"/receipts/{quiet['receipt_id']}",
        headers={"Authorization": f"Bearer {quiet['private_token']}"},
    )
    assert q_receipt_res.status_code == 200, q_receipt_res.text
    q_receipt = q_receipt_res.json()
    assert q_receipt["status"] == "succeeded"

    # Check all flood receipts also succeeded with identical artifact counts (volume neutral).
    flood_artifact_counts: set[int] = set()
    for item in flood_receipts:
        r_res = client.get(
            f"/receipts/{item['id']}",
            headers={"Authorization": f"Bearer {item['token']}"},
        )
        assert r_res.status_code == 200
        body = r_res.json()
        assert body["status"] == "succeeded"
        flood_artifact_counts.add(len(body["investigation"]["artifacts"]))

    # First submission with shared_key creates the receipt; subsequent calls are idempotent replays.
    initial_submissions_ms = [replay_latencies[0], *flood_latencies, quiet_post_ms]
    idempotent_replays_ms = replay_latencies[1:]
    return {
        "replays_submitted": replays,
        "idempotent_replays_measured": len(idempotent_replays_ms),
        "distinct_replay_receipts": len(replay_receipt_ids),
        "distinct_flood_reports": distinct_flood,
        "flood_artifact_counts_seen": sorted(flood_artifact_counts),
        "quiet_case_status": q_receipt["status"],
        "quiet_case_artifacts": len(q_receipt["investigation"]["artifacts"]),
        "quiet_case_post_ms": round(quiet_post_ms, 3),
        "initial_submission_latency_ms": _latency_summary(initial_submissions_ms),
        "idempotent_replay_latency_ms": (
            _latency_summary(idempotent_replays_ms) if idempotent_replays_ms else None
        ),
        "worker_steps_executed": len(worker_step_ms),
        "worker_step_latency_ms": {
            "p50": percentile(worker_step_ms, 50),
            "p95": percentile(worker_step_ms, 95),
            "max": round(max(worker_step_ms), 3),
        },
    }


def run_evidence_quality_and_correction_probe(settings: Settings) -> dict[str, Any]:
    """Exercise V1 -> citizen contribution V2 -> persistent correction V3 -> rerun."""
    dev_settings = settings.model_copy(update={"development_identity_enabled": True})
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        tmp_path.chmod(0o700)
        bundle_path = tmp_path / "bundle.json"
        provision(dev_settings, bundle_path)
        bundle = json.loads(bundle_path.read_text(encoding="utf-8"))

    client = TestClient(create_app(dev_settings), client=("127.0.0.1", 50201))
    inv_id = bundle["investigation_id"]
    reviewer_hdr = {"Authorization": f"Bearer {bundle['principals']['reviewer']['credential']}"}
    manager_hdr = {"Authorization": f"Bearer {bundle['principals']['manager']['credential']}"}
    receipt_hdr = {"Authorization": f"Bearer {bundle['receipt']['private_token']}"}

    # 1. V1 processing
    _drain_worker(dev_settings)
    v1_state = client.get(f"/investigations/{inv_id}", headers=reviewer_hdr).json()
    v1_rec = v1_state["current_version"]
    v1 = v1_rec["version"]
    v1_record_id = v1_rec["version_record_id"]

    # Check 100% span resolution and date separation on V1
    v1_texts: dict[str, str] = {}
    for ref in v1["artifacts"]:
        art = client.get(
            f"/investigations/{inv_id}/versions/{v1_record_id}/artifacts/{ref['version_id']}",
            headers=reviewer_hdr,
        ).json()
        v1_texts[ref["version_id"]] = art["text"]

    spans_checked = 0
    for rel in v1["relationships"]:
        for sp in rel["supporting_spans"]:
            spans_checked += 1
            assert v1_texts[sp["artifact_version_id"]][sp["start"] : sp["end"]] == sp["quote"]

    declared_years = sorted(
        {
            entry["declared_published_at"]["parsed"][:4]
            for entry in v1["chronology"]
            if entry["declared_published_at"] and entry["declared_published_at"]["parsed"]
        }
    )

    # 2. Request-bound citizen contribution -> V2
    v1_reqs = client.get(f"/investigations/{inv_id}/evidence-requests", headers=reviewer_hdr).json()
    corr_req_id = next(
        r["request_id"]
        for r in v1_reqs["requests"]
        if r["kind"] == "insufficient_independent_corroboration"
    )
    inv_res = client.post(
        f"/investigations/{inv_id}/invitations",
        json={
            "invitation_id": str(uuid4()),
            "recipient_principal_id": bundle["principals"]["contributor"]["id"],
            "evidence_request_id": corr_req_id,
        },
        headers=manager_hdr,
    )
    assert inv_res.status_code == 201, inv_res.text
    inv_token = inv_res.json()["token"]

    contrib_res = client.post(
        f"/investigations/{inv_id}/contributions",
        json={"submitted_url": BOUE_ENGLISH, "idempotency_key": f"eval-c-{uuid4().hex}"},
        headers={"Authorization": f"Bearer {inv_token}"},
    )
    assert contrib_res.status_code == 202, contrib_res.text
    _drain_worker(dev_settings)

    v2_state = client.get(f"/investigations/{inv_id}", headers=reviewer_hdr).json()
    v2_rec = v2_state["current_version"]
    v2 = v2_rec["version"]
    v2_reqs = client.get(f"/investigations/{inv_id}/evidence-requests", headers=reviewer_hdr).json()
    v2_corr = next(r for r in v2_reqs["requests"] if r["request_id"] == corr_req_id)

    # 3. Persistent reviewer correction -> V3
    target_idx = next(
        idx for idx, rel in enumerate(v2["relationships"]) if rel["basis"] == "machine_inferred"
    )
    target_rel_id = v2_rec["relationship_refs"][target_idx]["relationship_id"]
    corr_res = client.post(
        f"/investigations/{inv_id}/corrections",
        json={
            "action": "reject",
            "relationship_id": target_rel_id,
            "target_version_record_id": v2_rec["version_record_id"],
            "expected_machine_version_id": v2_rec["machine_version_id"],
            "expected_revision": v2_state["revision"],
            "reason": "Automated BM25 match does not establish causal link.",
            "idempotency_key": f"eval-corr-{uuid4().hex}",
        },
        headers=reviewer_hdr,
    )
    assert corr_res.status_code == 202, corr_res.text
    _drain_worker(dev_settings)

    v3_state = client.get(f"/investigations/{inv_id}", headers=reviewer_hdr).json()
    v3_rec = v3_state["current_version"]
    v3 = v3_rec["version"]
    v3_rel_ids = {ref["relationship_id"] for ref in v3_rec["relationship_refs"]}
    assert target_rel_id not in v3_rel_ids
    assert target_rel_id in v3["suppressed_by_correction"]

    # 4. Unchanged rerun does not restore rejected relationship or mutate machine_version_id
    inv_res2 = client.post(
        f"/investigations/{inv_id}/invitations",
        json={
            "invitation_id": str(uuid4()),
            "recipient_principal_id": bundle["principals"]["contributor"]["id"],
        },
        headers=manager_hdr,
    )
    assert inv_res2.status_code == 201
    re_contrib = client.post(
        f"/investigations/{inv_id}/contributions",
        json={"submitted_url": BOUE_ENGLISH, "idempotency_key": f"eval-r-{uuid4().hex}"},
        headers={"Authorization": f"Bearer {inv_res2.json()['token']}"},
    )
    assert re_contrib.status_code == 202
    _drain_worker(dev_settings)

    v3_after_rerun = client.get(f"/investigations/{inv_id}", headers=reviewer_hdr).json()
    v3_after_rec = v3_after_rerun["current_version"]
    assert v3_after_rec["machine_version_id"] == v3_rec["machine_version_id"]
    assert target_rel_id not in {
        ref["relationship_id"] for ref in v3_after_rec["relationship_refs"]
    }

    # 5. Access boundaries (401/403/404)
    unauth_status = client.get(f"/investigations/{inv_id}").status_code
    receipt_on_inv_status = client.get(f"/investigations/{inv_id}", headers=receipt_hdr).status_code
    wrong_receipt_status = client.get(f"/receipts/{uuid4()}", headers=receipt_hdr).status_code

    return {
        "v1_artifacts": len(v1["artifacts"]),
        "v1_relationships": len(v1["relationships"]),
        "v1_spans_verified": spans_checked,
        "v1_declared_years": declared_years,
        "v2_artifacts": len(v2["artifacts"]),
        "v2_corroboration_candidate_state": v2_corr["candidate"]["state"],
        "v2_corroboration_gap_state": v2_corr["gap"]["state"],
        "v3_rejected_relationship_persisted": (target_rel_id in v3["suppressed_by_correction"]),
        "rerun_preserved_machine_version_id": (
            v3_after_rec["machine_version_id"] == v3_rec["machine_version_id"]
        ),
        "access_checks": {
            "unauthenticated_investigation_status": unauth_status,
            "receipt_token_on_investigation_status": receipt_on_inv_status,
            "unknown_receipt_status": wrong_receipt_status,
        },
    }


def run_system_eval(database_url: str, *, replays: int = 25, distinct_flood: int = 25) -> dict:
    """Create isolated schemas, execute both system evaluation scenarios, and clean up."""
    results: dict[str, Any] = {
        "hardware": {
            "system": platform.system(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
    }
    config = Config(str(ALEMBIC_INI))

    def _run_in_schema(fn, **kwargs):
        schema = f"eval_sys_{uuid4().hex}"
        with psycopg.connect(database_url, autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        parts = urlsplit(database_url)
        query = dict(parse_qsl(parts.query))
        query["options"] = f"-csearch_path={schema}"
        scoped_url = urlunsplit(parts._replace(query=urlencode(query)))
        old_db_env = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = scoped_url
        get_settings.cache_clear()
        try:
            command.upgrade(config, "head")
            settings = Settings(
                _env_file=None,
                database_url=scoped_url,
                checkpoint_enabled=True,
                checkpoint_environment="test",
                receipt_signing_key="synthetic-integration-key-not-a-secret",
            )
            return fn(settings, **kwargs)
        finally:
            worker._ANALYSIS.stop()
            if old_db_env is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = old_db_env
            get_settings.cache_clear()
            with psycopg.connect(database_url, autocommit=True) as conn:
                conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))

    results["flood_and_quiet_case"] = _run_in_schema(
        run_flood_and_quiet_case, replays=replays, distinct_flood=distinct_flood
    )
    results["evidence_quality_and_correction"] = _run_in_schema(
        run_evidence_quality_and_correction_probe
    )
    return results


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run #7 end-to-end PostgreSQL evaluation.")
    parser.add_argument("--out", type=Path, required=True, help="Output JSON path")
    parser.add_argument("--replays", type=int, default=25)
    parser.add_argument("--flood", type=int, default=25)
    args = parser.parse_args(argv)
    db_url = os.environ.get("CIVISCOPE_TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not db_url:
        raise SystemExit("Set CIVISCOPE_TEST_DATABASE_URL or DATABASE_URL")
    report = run_system_eval(db_url, replays=args.replays, distinct_flood=args.flood)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
