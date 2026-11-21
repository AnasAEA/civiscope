"""Controlled live-pilot validation runner against GOV.UK. Never run by the test suite.

Exercises the server-approved GOV.UK pilot seed in an operator-owned isolated PostgreSQL schema:
1. Verifies default-disabled intake and network-boundary refusal controls.
2. Runs POST /reports -> worker contribution job (public boundary + Atom feed + restricted search
   index + BM25 analysis process) -> worker reassembly job (immutable machine_versions record 1) ->
   GET /receipts/{id} and GET /receipts/{id}/artifacts/{version_id}.
3. Verifies exact evidence-span integrity and passes the live JSON payload through the unmodified
   apps/web TypeScript receipt parser and dossier projection functions.
4. Drops the isolated disposable schema on exit via operator cleanup without touching public or
   synthetic history.

Only URLs, digests, counts, timestamps, status codes and latencies are printed; no article text,
excerpts or personal names are emitted.

    cd apps/api && uv run python experiments/live_govuk.py
"""

import asyncio
import json
import subprocess
import sys
import time
from collections import Counter
from contextlib import contextmanager
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient

from civiscope_api import checkpoint_store, worker
from civiscope_api.acquisition import FeedSource, collect, public_boundary
from civiscope_api.acquisition.govuk import (
    GOVUK_PILOT_COLLECTION_ID,
    GOVUK_PILOT_SEED,
    GOVUK_POLICY,
    collect_govuk_pilot,
    drop_pilot_schema,
    govuk_pilot_request,
    provision_pilot_schema,
)
from civiscope_api.acquisition.rank import terms
from civiscope_api.checkpoint_corpus import COLLECTION_ID
from civiscope_api.contracts import (
    AcquisitionRequest,
    ArtifactVersion,
    FetchStatus,
    InvestigationRunResult,
    MachineInvestigationVersion,
)
from civiscope_api.main import create_app
from civiscope_api.settings import REPO_ROOT, Settings, get_settings

RELATED_COVERAGE = 0.5


@contextmanager
def isolated_pilot_schema(base_settings: Settings):
    """Operator lifecycle: create and migrate an isolated disposable schema, dropped on exit."""
    base_url = str(base_settings.database_url)
    schema, isolated_url = provision_pilot_schema(base_url)
    try:
        yield (
            schema,
            Settings(
                _env_file=None,
                database_url=isolated_url,
                checkpoint_enabled=True,
                checkpoint_environment="development",
                receipt_signing_key="controlled-live-pilot-ephemeral-signing-key",
                retrieval_mode="bm25",
                live_pilot_enabled=True,
                live_pilot_schema=schema,
            ),
        )
    finally:
        worker._ANALYSIS.stop()
        drop_pilot_schema(base_url, schema)


def summarize_collection(result: InvestigationRunResult, planner_steps=()) -> dict[str, object]:
    """Sanitized collection summary without article text or titles."""
    seed = result.artifacts[0] if result.artifacts else None
    title_terms = set(terms(seed.title or "")) if seed else set()
    documents = []
    for index, artifact in enumerate(result.artifacts):
        present = title_terms & set(terms(artifact.text))
        coverage = round(len(present) / len(title_terms), 2) if title_terms else 0.0
        declared = artifact.declared_published_at
        documents.append(
            {
                "role": "seed" if index == 0 else "discovered",
                "version_id": artifact.version_id,
                "url": artifact.source_url,
                "found_by": artifact.provenance.discovery_method.value,
                "connector": artifact.provenance.connector.value,
                "language": artifact.language,
                "declared_date_raw": declared.raw if declared else None,
                "declared_date_parsed": declared.parsed.isoformat()
                if declared and declared.parsed
                else None,
                "declared_date_source_field": declared.source_field if declared else None,
                "text_chars": len(artifact.text),
                "passage_count": len(artifact.passages),
                "content_digest": artifact.content_digest,
                "text_digest": artifact.text_digest,
                "seed_title_term_coverage": coverage,
                "lexically_related": coverage >= RELATED_COVERAGE,
            }
        )
    attempts = Counter(a.fetch_status.value for a in result.acquisitions)
    acquisitions_trace = [
        {
            "requested_url": a.requested_url,
            "final_url": a.final_url,
            "discovery_method": a.discovery_method.value,
            "discovery_parent_url": a.discovery_parent_url,
            "depth": a.depth,
            "fetch_status": a.fetch_status.value,
            "http_status": a.response.http_status if a.response else None,
            "body_bytes": a.response.body_bytes if a.response else None,
            "extraction_status": a.extraction_status.value,
            "outgoing_links_total": len(a.outgoing_links),
            "outgoing_links_in_policy": sum(1 for link in a.outgoing_links if link.in_policy),
        }
        for a in result.acquisitions
    ]
    discovery_trace = [
        {
            "url": entry.url,
            "method": entry.method.value,
            "parent_url": entry.parent_url,
            "depth": entry.depth,
            "decision": entry.decision.value,
            "relevance_score": round(entry.relevance_score, 4)
            if entry.relevance_score is not None
            else None,
        }
        for entry in result.discovery_trace
    ]
    return {
        "status": result.status.value,
        "stop_reason": result.stop_reason.value,
        "source_policy": result.request.source_policy.model_dump(),
        "request_budget": result.request.budget.model_dump(),
        "budget_used": result.budget.model_dump(),
        "fetch_attempts_by_status": dict(attempts),
        "fetched": attempts.get(FetchStatus.FETCHED.value, 0),
        "failed_or_blocked": sum(v for k, v in attempts.items() if k != "fetched"),
        "candidate_decisions": dict(
            Counter(f"{e.method.value}:{e.decision.value}" for e in result.discovery_trace)
        ),
        "candidate_urls": len({e.url for e in result.discovery_trace}) - 1,
        "additional_documents": max(0, len(documents) - 1),
        "lexically_related_documents": sum(1 for d in documents[1:] if d["lexically_related"]),
        "observed_relationships": dict(
            Counter(r.relationship_type.value for r in result.relationships)
        ),
        "coverage_limitations": [
            {"code": c.code.value, "detail": c.detail} for c in result.coverage_limitations
        ],
        "planner_steps": [
            {"gap": s.gap.code.value, "action": s.action.model_dump(), "results": s.results}
            for s in planner_steps
        ],
        "documents": documents,
        "acquisitions": acquisitions_trace,
        "discovery_trace": discovery_trace,
    }


async def run_boundary_refusal_checks(pilot_settings: Settings) -> dict[str, object]:
    """Run intake and network-boundary refusal checks without hitting internal targets."""
    default_settings = pilot_settings.model_copy(update={"live_pilot_enabled": False})
    default_client = TestClient(create_app(default_settings))
    enabled_client = TestClient(create_app(pilot_settings))

    def post(client: TestClient, collection_id: str, url: str) -> int:
        return client.post(
            "/reports",
            json={
                "collection_id": collection_id,
                "submitted_url": url,
                "contributor": {"session_ref": "refusal-check", "note": None},
                "idempotency_key": f"refusal-{uuid4().hex}",
            },
        ).status_code

    intake_checks = {
        "default_disabled_govuk_seed_status": post(
            default_client, GOVUK_PILOT_COLLECTION_ID, GOVUK_PILOT_SEED
        ),
        "live_seed_on_synthetic_collection_status": post(
            enabled_client, COLLECTION_ID, GOVUK_PILOT_SEED
        ),
        "synthetic_seed_on_live_collection_status": post(
            enabled_client,
            GOVUK_PILOT_COLLECTION_ID,
            "http://checkpoint.example/news/water-notice",
        ),
        "unapproved_govuk_url_status": post(
            enabled_client,
            GOVUK_PILOT_COLLECTION_ID,
            "https://www.gov.uk/government/news/unapproved-article",
        ),
        "arbitrary_external_origin_status": post(
            enabled_client,
            GOVUK_PILOT_COLLECTION_ID,
            "https://example.org/news/article",
        ),
    }

    dns_refusals = {}
    req = govuk_pilot_request(str(uuid4()), str(uuid4()), GOVUK_PILOT_SEED)
    for label, ip_literal in (
        ("loopback_ipv4", "127.0.0.1"),
        ("private_rfc1918", "10.0.0.1"),
        ("link_local_metadata", "169.254.169.254"),
        ("loopback_ipv6", "::1"),
        ("ipv4_mapped_ipv6", "::ffff:127.0.0.1"),
    ):

        async def fake_lookup(_host: str, _port: int, answer: str = ip_literal) -> list[str]:
            return [answer]

        blocked = await collect_govuk_pilot(
            req,
            "development",
            live_pilot_enabled=True,
            boundary=public_boundary(lookup=fake_lookup),
        )
        dns_refusals[label] = {
            "resolved_ip": ip_literal,
            "run_status": blocked.status.value,
            "stop_reason": blocked.stop_reason.value,
            "fetch_status": blocked.acquisitions[0].fetch_status.value,
            "page_fetch_attempts": blocked.budget.page_fetch_attempts,
            "bytes_received": blocked.budget.bytes_received,
            "boundary_detail": blocked.coverage_limitations[-1].detail,
        }

    return {"intake_refusals": intake_checks, "dns_boundary_refusals": dns_refusals}


def verify_unmodified_frontend(
    receipt_json: dict[str, object], artifacts_json: dict[str, dict[str, object]]
) -> dict[str, object]:
    """Run apps/web's unmodified TypeScript parsers and dossier projections on the live payload."""
    web_dir = REPO_ROOT / "apps" / "web"
    script = """
import { parseArtifact, parseReceipt } from "./lib/receipt-parse.ts";
import {
  buildHighlightedPassages,
  buildPageLookup,
  partitionChronology,
  partitionRelationships,
  placeLimitations,
  verifyDossierEvidence,
} from "./lib/investigation.ts";

const payload = JSON.parse(process.argv[1]);
const receipt = parseReceipt(payload.receipt);
if (!receipt || receipt.investigation.kind !== "ok" || !receipt.machineVersion) {
  throw new Error("Receipt failed frontend parse");
}
const version = receipt.investigation.version;
const dropped = receipt.investigation.dropped;
const artifactTexts = new Map();
const parsedArtifacts = {};
for (const [versionId, rawArtifact] of Object.entries(payload.artifacts)) {
  const parsed = parseArtifact(rawArtifact);
  if (!parsed) {
    throw new Error(`Artifact ${versionId} failed frontend parse`);
  }
  artifactTexts.set(versionId, parsed.text);
  parsedArtifacts[versionId] = {
    connector: parsed.provenance.connector,
    discovery_method: parsed.provenance.discovery_method,
    is_fixture_badge: parsed.provenance.connector !== "public",
    passage_count: parsed.passages.length,
  };
}
const { pages, submittedVersionId } = buildPageLookup(version, receipt.machineVersion);
const { observed, inferred } = partitionRelationships(version.relationships, submittedVersionId);
const chronology = partitionChronology(version.chronology);
const limitations = placeLimitations(version);
const integrity = verifyDossierEvidence(version.relationships, artifactTexts);

// Test span highlighting on the first relationship span if present.
let sampleHighlightApplied = false;
if (version.relationships.length > 0) {
  const firstSpan = version.relationships[0].supporting_spans[0];
  const rawArt = parseArtifact(payload.artifacts[firstSpan.artifact_version_id]);
  const highlighted = buildHighlightedPassages(rawArt.text, rawArt.passages, {
    start: firstSpan.start,
    end: firstSpan.end,
  });
  sampleHighlightApplied =
    highlighted.highlightApplied && highlighted.highlightedText === firstSpan.quote;
}

console.log(
  JSON.stringify({
    parsed_ok: true,
    dossier_is_fixture_badge: receipt.machineVersion.fixture !== false,
    dropped_counts: dropped,
    page_count: pages.size,
    submitted_version_id: submittedVersionId,
    observed_count: observed.length,
    inferred_count: inferred.length,
    chronology_exact_count: chronology.exact.length,
    chronology_not_exact_count: chronology.notExact.length,
    chronology_none_count: chronology.none.length,
    source_limitations_count: limitations.sources.length,
    quote_mismatch_count: integrity.mismatchCount,
    quote_unverified_count: integrity.unverifiedCount,
    sample_reader_highlight_verified: sampleHighlightApplied,
    artifacts: parsedArtifacts,
  })
);
"""
    proc = subprocess.run(
        [
            "node",
            "--experimental-strip-types",
            "--input-type=module",
            "-e",
            script,
            json.dumps({"receipt": receipt_json, "artifacts": artifacts_json}),
        ],
        cwd=web_dir,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout.strip())


async def main() -> None:
    base_settings = get_settings()
    with isolated_pilot_schema(base_settings) as (schema_name, pilot_settings):
        refusal_checks = await run_boundary_refusal_checks(pilot_settings)

        # Baseline (feed + links only, no search index planner) for comparison on the same seed.
        baseline_req = AcquisitionRequest(
            run_id="live-baseline-comparison",
            investigation_id="live-baseline-comparison",
            seed_url=GOVUK_PILOT_SEED,
            source_policy=GOVUK_POLICY.ref,
            max_depth=2,
            budget=govuk_pilot_request("a", "b", GOVUK_PILOT_SEED).budget,
        )
        t0 = time.monotonic()
        baseline_result = await collect(
            baseline_req,
            sources={GOVUK_POLICY.policy_id: FeedSource(GOVUK_POLICY)},
            boundary=public_boundary(),
        )
        baseline_elapsed = round(time.monotonic() - t0, 3)

        # Full end-to-end live pilot run through POST /reports -> worker -> GET /receipts.
        client = TestClient(create_app(pilot_settings))
        submit_resp = client.post(
            "/reports",
            json={
                "collection_id": GOVUK_PILOT_COLLECTION_ID,
                "submitted_url": GOVUK_PILOT_SEED,
                "contributor": {
                    "session_ref": "controlled-pilot-run",
                    "note": "Controlled live-pilot evaluation.",
                },
                "idempotency_key": f"govuk-pilot-{uuid4().hex[:16]}",
            },
        )
        assert submit_resp.status_code == 202, submit_resp.text
        accepted = submit_resp.json()
        receipt_id = accepted["receipt_id"]
        token = accepted["private_token"]
        auth = {"Authorization": f"Bearer {token}"}

        # Capture planner steps while still exercising collect_govuk_pilot's trust/boundary guards.
        from civiscope_api.acquisition.planner import GapQueryPlanner

        recorded_steps = []

        class _RecordingPlanner:
            def __init__(self) -> None:
                self._inner = GapQueryPlanner()

            def propose(self, state):
                action = self._inner.propose(state)
                recorded_steps.append((state.gap, action))
                return action

        planner = _RecordingPlanner()
        original_collect = worker.collect_govuk_pilot

        async def traced_collect(request, environment, *, live_pilot_enabled=False):
            return await original_collect(
                request,
                environment,
                live_pilot_enabled=live_pilot_enabled,
                planner=planner,
            )

        worker.collect_govuk_pilot = traced_collect
        try:
            worker_t0 = time.monotonic()
            worked_collect = await worker.run_once(pilot_settings)
            worked_reassemble = await worker.run_once(pilot_settings)
            worker_elapsed = round(time.monotonic() - worker_t0, 3)
        finally:
            worker.collect_govuk_pilot = original_collect

        assert worked_collect is True and worked_reassemble is True
        receipt_resp = client.get(f"/receipts/{receipt_id}", headers=auth)
        assert receipt_resp.status_code == 200
        receipt_json = receipt_resp.json()

        with checkpoint_store.connection(pilot_settings) as conn:
            job_row = conn.execute(
                "SELECT result, investigation FROM investigation_jobs "
                "WHERE kind = 'contribution' LIMIT 1"
            ).fetchone()
            mv_row = conn.execute(
                "SELECT version_record_id, sequence, machine_version_id, input_revision "
                "FROM machine_versions ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
        run_result = InvestigationRunResult.model_validate(job_row["result"])
        inv_version = MachineInvestigationVersion.model_validate(job_row["investigation"])

        artifacts_json: dict[str, dict[str, object]] = {}
        artifacts_by_id: dict[str, ArtifactVersion] = {}
        for ref in inv_version.artifacts:
            art_resp = client.get(
                f"/receipts/{receipt_id}/artifacts/{ref.version_id}", headers=auth
            )
            assert art_resp.status_code == 200
            raw_art = art_resp.json()
            artifacts_json[ref.version_id] = raw_art
            artifacts_by_id[ref.version_id] = ArtifactVersion.model_validate(raw_art)

        # Verify evidence-span integrity across all relationships.
        span_checks = []
        for rel in inv_version.relationships:
            for span in rel.supporting_spans:
                art = artifacts_by_id[span.artifact_version_id]
                actual_slice = art.text[span.start : span.end]
                exact_match = actual_slice == span.quote
                code_point_len_ok = len(list(span.quote)) == (span.end - span.start)
                span_checks.append(
                    {
                        "relationship_id": rel.relationship_id,
                        "basis": rel.basis,
                        "relationship_type": rel.relationship_type.value,
                        "method": f"{rel.method.name}:{rel.method.version}",
                        "score": getattr(rel, "score", None),
                        "artifact_version_id": span.artifact_version_id,
                        "start": span.start,
                        "end": span.end,
                        "quote_chars": len(span.quote),
                        "quote_sha256": checkpoint_store.token_digest(span.quote),
                        "exact_match": exact_match,
                        "code_point_length_ok": code_point_len_ok,
                    }
                )
                assert exact_match and code_point_len_ok

        frontend_check = verify_unmodified_frontend(receipt_json, artifacts_json)

        report = {
            "seed_url": GOVUK_PILOT_SEED,
            "collection_id": GOVUK_PILOT_COLLECTION_ID,
            "isolated_schema": schema_name,
            "baseline_feed_only": {
                "elapsed_seconds": baseline_elapsed,
                **summarize_collection(baseline_result),
            },
            "pilot_end_to_end": {
                "worker_total_elapsed_seconds": worker_elapsed,
                "receipt_status": receipt_json["status"],
                "receipt_fixture_flag": receipt_json["machine_version"]["fixture"],
                "machine_version_id": inv_version.machine_version_id,
                "published_version_record_id": str(mv_row["version_record_id"]),
                "published_sequence": mv_row["sequence"],
                "published_machine_version_id": mv_row["machine_version_id"],
                "methods": [m.model_dump() for m in inv_version.methods],
                "analysis_limitations": list(inv_version.analysis_limitations),
                "collection": summarize_collection(run_result),
                "planner_decisions": [
                    {"gap": gap.code.value, "action": action.model_dump()}
                    for gap, action in recorded_steps
                ],
                "relationships_total": len(inv_version.relationships),
                "relationships_by_basis": dict(Counter(r.basis for r in inv_version.relationships)),
                "evidence_spans_checked": len(span_checks),
                "evidence_spans_all_exact": all(
                    s["exact_match"] and s["code_point_length_ok"] for s in span_checks
                ),
                "evidence_spans": span_checks,
            },
            "frontend_compatibility": frontend_check,
            "boundary_and_intake_refusals": refusal_checks,
            "retention_cleanup": {
                "mechanism": "operator_drop_isolated_schema",
                "runtime_row_deletes": 0,
                "schema_dropped_on_exit": True,
            },
        }
    with psycopg.connect(str(base_settings.database_url)) as conn:
        schema_exists = conn.execute(
            "SELECT EXISTS (SELECT 1 FROM information_schema.schemata WHERE schema_name = %s)",
            (schema_name,),
        ).fetchone()[0]
    assert schema_exists is False
    report["retention_cleanup"]["schema_exists_after_drop"] = schema_exists
    json.dump(report, sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    asyncio.run(main())
