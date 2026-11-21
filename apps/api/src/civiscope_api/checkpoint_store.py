"""Atomic intake and lease-fenced, at-least-once Postgres execution."""

import hmac
from contextlib import contextmanager
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from civiscope_api.acquisition.govuk import (
    GOVUK_PILOT_COLLECTION_ID,
    GOVUK_POLICY,
    govuk_pilot_request,
)
from civiscope_api.checkpoint_corpus import acquisition_request
from civiscope_api.contracts import (
    AcquisitionRequest,
    ArtifactVersion,
    InvestigationRunResult,
    MachineInvestigationVersion,
    ReportSubmission,
)
from civiscope_api.receipts import (
    ReceiptResponse,
    ReportAccepted,
    machine_summary,
    receipt_token,
    stored_pages,
    token_digest,
)
from civiscope_api.settings import Settings

LEASE_SECONDS = 30
MAX_ATTEMPTS = 3


class IdempotencyConflict(Exception):
    pass


@contextmanager
def connection(settings: Settings):
    with psycopg.connect(
        str(settings.database_url),
        connect_timeout=settings.db_connect_timeout_seconds,
        row_factory=dict_row,
    ) as conn:
        yield conn


def _build_request(
    settings: Settings, job_id: UUID, report_id: UUID, report: ReportSubmission
) -> AcquisitionRequest:
    if report.collection_id == GOVUK_PILOT_COLLECTION_ID:
        if not settings.live_pilot_enabled:
            raise ValueError("the GOV.UK live pilot is disabled")
        return govuk_pilot_request(str(job_id), str(report_id), report.submitted_url)
    return acquisition_request(str(job_id), str(report_id), report.submitted_url)


def _purge_expired_live_pilot_rows(conn: psycopg.Connection, max_age_seconds: int) -> int:
    expired = conn.execute(
        """SELECT r.id AS report_id, j.id AS job_id
           FROM reports r JOIN investigation_jobs j ON j.report_id = r.id
           WHERE r.collection_id = %s
             AND r.created_at <= now() - %s * interval '1 second'
             AND NOT (j.status = 'running' AND j.lease_until > now())
           FOR UPDATE OF r, j SKIP LOCKED""",
        (GOVUK_PILOT_COLLECTION_ID, max_age_seconds),
    ).fetchall()
    if not expired:
        return 0
    report_ids = [row["report_id"] for row in expired]
    job_ids = [row["job_id"] for row in expired]
    conn.execute("DELETE FROM run_artifacts WHERE job_id = ANY(%s)", (job_ids,))
    conn.execute("DELETE FROM receipts WHERE report_id = ANY(%s)", (report_ids,))
    conn.execute("DELETE FROM investigation_jobs WHERE id = ANY(%s)", (job_ids,))
    conn.execute("DELETE FROM reports WHERE id = ANY(%s)", (report_ids,))
    conn.execute(
        """DELETE FROM artifact_versions a
           WHERE a.artifact->'provenance'->'source_policy'->>'policy_id' = %s
             AND NOT EXISTS (
                 SELECT 1 FROM run_artifacts ra WHERE ra.version_id = a.version_id
             )""",
        (GOVUK_POLICY.policy_id,),
    )
    return len(report_ids)


def purge_live_pilot(settings: Settings, *, max_age_seconds: int | None = None) -> int:
    """Delete live-pilot reports, jobs, receipts and orphaned artifacts past max_age_seconds."""
    age = settings.live_pilot_retention_seconds if max_age_seconds is None else max_age_seconds
    with connection(settings) as conn:
        return _purge_expired_live_pilot_rows(conn, age)


def submit(settings: Settings, report: ReportSubmission) -> ReportAccepted:
    report_id, job_id, receipt_id = uuid4(), uuid4(), uuid4()
    assert settings.receipt_signing_key is not None
    signing_key = settings.receipt_signing_key.get_secret_value()
    request = _build_request(settings, job_id, report_id, report)
    with connection(settings) as conn:
        if settings.live_pilot_enabled:
            _purge_expired_live_pilot_rows(conn, settings.live_pilot_retention_seconds)
        inserted = conn.execute(
            """INSERT INTO reports
               (id, collection_id, idempotency_key, payload_fingerprint, submission)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT (collection_id, idempotency_key) DO NOTHING RETURNING id""",
            (
                report_id,
                report.collection_id,
                report.idempotency_key,
                report.payload_fingerprint(),
                Jsonb(report.model_dump(mode="json")),
            ),
        ).fetchone()
        if inserted is None:
            existing = conn.execute(
                """SELECT r.payload_fingerprint, c.id FROM reports r
                   JOIN receipts c ON c.report_id = r.id
                   WHERE r.collection_id = %s AND r.idempotency_key = %s""",
                (report.collection_id, report.idempotency_key),
            ).fetchone()
            if existing["payload_fingerprint"] != report.payload_fingerprint():
                raise IdempotencyConflict
            receipt_id = existing["id"]
        else:
            conn.execute(
                "INSERT INTO investigation_jobs (id, report_id, request) VALUES (%s, %s, %s)",
                (
                    job_id,
                    report_id,
                    Jsonb(request.model_dump(mode="json")),
                ),
            )
            conn.execute(
                """INSERT INTO receipts (id, report_id, job_id, token_digest)
                   VALUES (%s, %s, %s, %s)""",
                (
                    receipt_id,
                    report_id,
                    job_id,
                    token_digest(receipt_token(receipt_id, signing_key)),
                ),
            )
    return ReportAccepted(
        receipt_id=receipt_id, private_token=receipt_token(receipt_id, signing_key)
    )


def _authorized(row: dict | None, token: str) -> bool:
    # Compare against a dummy digest when the receipt does not exist, so timing does not tell.
    expected = row["token_digest"] if row else "0" * 64
    return hmac.compare_digest(expected, token_digest(token)) and row is not None


def get_receipt(settings: Settings, receipt_id: UUID, token: str) -> ReceiptResponse | None:
    with connection(settings) as conn:
        _purge_expired_live_pilot_rows(conn, settings.live_pilot_retention_seconds)
        row = conn.execute(
            """SELECT c.token_digest, j.status, j.failure_reason, j.result, j.investigation
               FROM receipts c JOIN investigation_jobs j ON j.id = c.job_id WHERE c.id = %s""",
            (receipt_id,),
        ).fetchone()
    if not _authorized(row, token):
        return None
    result = InvestigationRunResult.model_validate(row["result"]) if row["result"] else None
    return ReceiptResponse(
        receipt_id=receipt_id,
        status=row["status"],
        failure_reason=row["failure_reason"],
        machine_version=machine_summary(result) if result and result.artifacts else None,
        investigation=MachineInvestigationVersion.model_validate(row["investigation"])
        if row["investigation"]
        else None,
    )


def get_receipt_artifact(
    settings: Settings, receipt_id: UUID, token: str, version_id: str
) -> ArtifactVersion | None:
    """One artifact version collected by this receipt's own run, as that run recorded it.

    Read from the job's run result, not from the shared artifact_versions table: a version stored
    first by another run carries that run's provenance, which this receipt must not see.
    """
    with connection(settings) as conn:
        _purge_expired_live_pilot_rows(conn, settings.live_pilot_retention_seconds)
        row = conn.execute(
            """SELECT c.token_digest, jsonb_path_query_first(
                   j.result, '$.artifacts[*] ? (@.version_id == $v)',
                   jsonb_build_object('v', %s::text)
               ) AS artifact
               FROM receipts c JOIN investigation_jobs j ON j.id = c.job_id WHERE c.id = %s""",
            (version_id, receipt_id),
        ).fetchone()
    if not _authorized(row, token) or row["artifact"] is None:
        return None
    return ArtifactVersion.model_validate(row["artifact"])


def claim(settings: Settings) -> dict | None:
    with connection(settings) as conn:
        _purge_expired_live_pilot_rows(conn, settings.live_pilot_retention_seconds)
        # A third crashed attempt is terminal; a stale worker cannot commit after recovery.
        conn.execute(
            """UPDATE investigation_jobs SET status = 'failed', finished_at = now(),
               failure_reason = 'worker_lease_expired', lease_until = NULL, lease_token = NULL
               WHERE status = 'running' AND lease_until < now() AND attempts >= %s""",
            (MAX_ATTEMPTS,),
        )
        return conn.execute(
            """WITH next_job AS (
                   SELECT id FROM investigation_jobs
                   WHERE (status = 'queued' AND available_at <= now())
                      OR (status = 'running' AND lease_until < now() AND attempts < %s)
                   ORDER BY created_at, id FOR UPDATE SKIP LOCKED LIMIT 1
               ) UPDATE investigation_jobs j SET status = 'running', attempts = attempts + 1,
                   lease_until = now() + %s * interval '1 second', lease_token = %s
               FROM next_job WHERE j.id = next_job.id RETURNING j.*""",
            (MAX_ATTEMPTS, LEASE_SECONDS, uuid4()),
        ).fetchone()


def finish(
    settings: Settings,
    job: dict,
    result: InvestigationRunResult,
    investigation: MachineInvestigationVersion | None = None,
) -> bool:
    if result.request.model_dump(mode="json") != job["request"]:
        raise ValueError("collector returned a result for a different request")
    if investigation is not None and investigation.run_id != result.run_id:
        raise ValueError("machine investigation version belongs to a different run")
    with connection(settings) as conn:
        current = conn.execute(
            """SELECT id FROM investigation_jobs WHERE id = %s AND status = 'running'
               AND lease_token = %s AND lease_until > now() FOR UPDATE""",
            (job["id"], job["lease_token"]),
        ).fetchone()
        if current is None:
            return False
        for artifact in result.artifacts:
            conn.execute(
                """INSERT INTO artifact_versions (version_id, artifact_id, content_digest, artifact)
                   VALUES (%s, %s, %s, %s) ON CONFLICT (version_id) DO NOTHING""",
                (
                    artifact.version_id,
                    artifact.artifact_id,
                    artifact.content_digest,
                    Jsonb(artifact.model_dump(mode="json")),
                ),
            )
        for page in stored_pages(result):
            conn.execute(
                """INSERT INTO run_artifacts (job_id, version_id, requested_url, source_url,
                       discovered_from_url, discovery_method, depth, fetched_at, content_digest)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (job_id, requested_url) DO NOTHING""",
                (
                    job["id"],
                    page.version_id,
                    page.requested_url,
                    page.source_url,
                    page.discovered_from_url,
                    page.discovery_method,
                    page.depth,
                    page.fetched_at,
                    page.content_digest,
                ),
            )
        status = "succeeded" if result.status.value == "complete" else result.status.value
        conn.execute(
            """UPDATE investigation_jobs SET status = %s, result = %s, machine_version_id = %s,
               investigation = %s, finished_at = now(), failure_reason = %s,
               lease_until = NULL, lease_token = NULL WHERE id = %s""",
            (
                status,
                Jsonb(result.model_dump(mode="json")),
                investigation.machine_version_id if investigation else None,
                Jsonb(investigation.model_dump(mode="json")) if investigation else None,
                result.stop_reason.value if status in ("failed", "blocked") else None,
                job["id"],
            ),
        )
    return True


def retry_or_fail(settings: Settings, job: dict) -> None:
    with connection(settings) as conn:
        conn.execute(
            """UPDATE investigation_jobs SET
               status = CASE WHEN attempts < %s THEN 'queued' ELSE 'failed' END,
               finished_at = CASE WHEN attempts >= %s THEN now() ELSE NULL END,
               available_at = now() + attempts * interval '1 second',
               failure_reason = 'collector_execution_error', lease_until = NULL, lease_token = NULL
               WHERE id = %s AND status = 'running' AND lease_token = %s AND lease_until > now()""",
            (MAX_ATTEMPTS, MAX_ATTEMPTS, job["id"], job["lease_token"]),
        )
