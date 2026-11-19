"""Atomic intake and lease-fenced, at-least-once Postgres execution."""

import hmac
from contextlib import contextmanager
from dataclasses import dataclass
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from civiscope_api.checkpoint_corpus import acquisition_request
from civiscope_api.contracts import (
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
# How machine_version_id is computed today. Stored on each record, so a future scheme never
# has to rewrite old IDs.
ID_SCHEME = "mv-content-1"


class IdempotencyConflict(Exception):
    pass


@dataclass(frozen=True)
class BootstrapAttribution:
    """Who supplied a report, set by #18's trusted local bootstrap. Never from an HTTP request.

    Written in the same INSERT as the contribution: contributions are append-only, so an
    attribution can never be added or changed afterwards.
    """

    contributor_principal_id: UUID
    attributed_by_principal_id: UUID


@contextmanager
def connection(settings: Settings):
    with psycopg.connect(
        str(settings.database_url),
        connect_timeout=settings.db_connect_timeout_seconds,
        row_factory=dict_row,
    ) as conn:
        yield conn


def submit(settings: Settings, report: ReportSubmission) -> ReportAccepted:
    """Accept a report in its own transaction (POST /reports)."""
    assert settings.receipt_signing_key is not None
    with connection(settings) as conn:  # commits when the block ends without an error
        return intake(conn, report, settings.receipt_signing_key.get_secret_value())


def intake(
    conn: psycopg.Connection,
    report: ReportSubmission,
    signing_key: str,
    *,
    attribution: BootstrapAttribution | None = None,
) -> ReportAccepted:
    """Store a new report with its investigation, contribution, job and receipt.

    A retry with the same idempotency key finds the first receipt and writes nothing; a retry
    cannot change who the report is attributed to. Runs on the caller's connection and never
    commits, so a caller can add writes to the same transaction. ``attribution`` is for the
    trusted bootstrap only; ``POST /reports`` never passes it, so HTTP reports stay anonymous.
    """
    report_id, job_id, receipt_id = uuid4(), uuid4(), uuid4()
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
            """SELECT r.payload_fingerprint, c.id, n.contributor_principal_id,
                      n.attributed_by_principal_id
               FROM reports r JOIN receipts c ON c.report_id = r.id
               JOIN contributions n ON n.report_id = r.id
               WHERE r.collection_id = %s AND r.idempotency_key = %s""",
            (report.collection_id, report.idempotency_key),
        ).fetchone()
        if existing["payload_fingerprint"] != report.payload_fingerprint():
            raise IdempotencyConflict
        stored = (existing["contributor_principal_id"], existing["attributed_by_principal_id"])
        if attribution is not None and stored != (
            attribution.contributor_principal_id,
            attribution.attributed_by_principal_id,
        ):
            raise IdempotencyConflict  # a trusted retry can't reattribute the first report
        receipt_id = existing["id"]
    else:
        # Family, policy and seed come from the server's registry, never from the payload.
        request = acquisition_request(str(job_id), str(report_id), report.submitted_url)
        # Investigation ID = report ID, as for backfilled reports. Revision 1 = report accepted;
        # applied 0 = no version yet.
        conn.execute(
            """INSERT INTO investigations (id, collection_id, source_policy_id,
                   source_policy_version, seed_url, revision, applied_revision)
               VALUES (%s, %s, %s, %s, %s, 1, 0)""",
            (
                report_id,
                report.collection_id,
                request.source_policy.policy_id,
                request.source_policy.version,
                str(request.seed_url),
            ),
        )
        contribution_id = uuid4()
        _insert_contribution(conn, contribution_id, report_id, report_id, attribution)
        conn.execute(
            """INSERT INTO investigation_jobs
               (id, report_id, request, investigation_id, contribution_id, kind)
               VALUES (%s, %s, %s, %s, %s, 'contribution')""",
            (job_id, report_id, Jsonb(request.model_dump(mode="json")), report_id, contribution_id),
        )
        conn.execute(
            """INSERT INTO receipts (id, report_id, job_id, token_digest)
               VALUES (%s, %s, %s, %s)""",
            (receipt_id, report_id, job_id, token_digest(receipt_token(receipt_id, signing_key))),
        )
    return ReportAccepted(
        receipt_id=receipt_id, private_token=receipt_token(receipt_id, signing_key)
    )


def _insert_contribution(
    conn: psycopg.Connection,
    contribution_id: UUID,
    investigation_id: UUID,
    report_id: UUID,
    attribution: BootstrapAttribution | None,
) -> None:
    """Anonymous unless the trusted bootstrap names who supplied it, in this same INSERT."""
    if attribution is None:
        conn.execute(
            "INSERT INTO contributions (id, investigation_id, report_id) VALUES (%s, %s, %s)",
            (contribution_id, investigation_id, report_id),
        )
        return
    conn.execute(
        """INSERT INTO contributions (id, investigation_id, report_id, attribution_kind,
               contributor_principal_id, attributed_by_principal_id, attributed_at)
           VALUES (%s, %s, %s, 'development_bootstrap', %s, %s, now())""",
        (
            contribution_id,
            investigation_id,
            report_id,
            attribution.contributor_principal_id,
            attribution.attributed_by_principal_id,
        ),
    )


def _authorized(row: dict | None, token: str) -> bool:
    # Compare against a dummy digest when the receipt does not exist, so timing does not tell.
    expected = row["token_digest"] if row else "0" * 64
    return hmac.compare_digest(expected, token_digest(token)) and row is not None


def get_receipt(settings: Settings, receipt_id: UUID, token: str) -> ReceiptResponse | None:
    with connection(settings) as conn:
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


# Lock order everywhere: the investigation row, then its job rows. claim() never waits for a
# lock: a job whose investigation is busy (intake, finish, another claim) is skipped this time.
CLAIMABLE = """((status = 'queued' AND available_at <= now())
               OR (status = 'running' AND lease_until < now() AND attempts < %(max)s))"""
EXHAUSTED = "status = 'running' AND lease_until < now() AND attempts >= %(max)s"
# How many queued candidates one claim looks at before giving up until the next poll.
CLAIM_SCAN = 20


def _lock_investigation(conn: psycopg.Connection, investigation_id, *, wait: bool) -> dict | None:
    """Lock an investigation row and return its state; None if busy and ``wait`` is False."""
    return conn.execute(
        """SELECT revision, applied_revision, current_version_record_id, applied_job_id
           FROM investigations WHERE id = %s FOR UPDATE"""
        + ("" if wait else " SKIP LOCKED"),
        (investigation_id,),
    ).fetchone()


def _fail_exhausted_leases(conn: psycopg.Connection) -> None:
    """A third crashed attempt is terminal; a stale worker cannot commit after recovery."""
    rows = conn.execute(
        f"SELECT id, investigation_id FROM investigation_jobs WHERE {EXHAUSTED}",
        {"max": MAX_ATTEMPTS},
    ).fetchall()
    for row in rows:
        if _lock_investigation(conn, row["investigation_id"], wait=False) is None:
            continue  # busy: the next claim retries
        conn.execute(
            f"""UPDATE investigation_jobs SET status = 'failed', finished_at = now(),
                failure_reason = 'worker_lease_expired', lease_until = NULL, lease_token = NULL
                WHERE id = %(id)s AND {EXHAUSTED}""",
            {"id": row["id"], "max": MAX_ATTEMPTS},
        )


def claim(settings: Settings) -> dict | None:
    """Lease the oldest available job whose investigation is not busy.

    The job also records the state it is computed against (revision and current version), read
    under the investigation lock: finish() refuses to save if either changed meanwhile.
    """
    with connection(settings) as conn:
        _fail_exhausted_leases(conn)
        candidates = conn.execute(
            f"""SELECT id, investigation_id FROM investigation_jobs WHERE {CLAIMABLE}
                ORDER BY created_at, id LIMIT %(scan)s""",
            {"max": MAX_ATTEMPTS, "scan": CLAIM_SCAN},
        ).fetchall()
        for candidate in candidates:
            state = _lock_investigation(conn, candidate["investigation_id"], wait=False)
            if state is None:
                continue
            job = conn.execute(
                f"""UPDATE investigation_jobs SET status = 'running', attempts = attempts + 1,
                    lease_until = now() + %(lease)s * interval '1 second', lease_token = %(token)s,
                    snapshot_revision = %(revision)s, parent_version_record_id = %(parent)s,
                    snapshot_applied_job_id = %(applied)s
                    WHERE id = %(id)s AND {CLAIMABLE} RETURNING *""",
                {
                    "lease": LEASE_SECONDS,
                    "token": uuid4(),
                    "revision": state["revision"],
                    "parent": state["current_version_record_id"],
                    "applied": state["applied_job_id"],
                    "id": candidate["id"],
                    "max": MAX_ATTEMPTS,
                },
            ).fetchone()
            if job is not None:  # None: another worker took it between the scan and the lock
                return job
        return None


def previous_version(settings: Settings, job: dict) -> MachineInvestigationVersion | None:
    """The version that was current when ``job`` was claimed, or None if there was none.

    Assembly takes it as ``previous``, so the new version lists what changed since then.
    """
    if job.get("parent_version_record_id") is None:  # first version: nothing to load
        return None
    with connection(settings) as conn:
        row = conn.execute(
            """SELECT id_scheme, version FROM machine_versions
               WHERE investigation_id = %s AND version_record_id = %s""",
            (job["investigation_id"], job["parent_version_record_id"]),
        ).fetchone()
    if row["id_scheme"] != ID_SCHEME:
        raise ValueError(f"unknown machine version ID scheme: {row['id_scheme']}")
    # Validation recomputes machine_version_id from the content, so a corrupted row is refused.
    return MachineInvestigationVersion.model_validate(row["version"])


def finish(
    settings: Settings,
    job: dict,
    result: InvestigationRunResult,
    investigation: MachineInvestigationVersion | None = None,
) -> bool:
    """Store a job's run and publish its version if the content changed. All or nothing.

    Returns False, storing nothing, when the lease was lost, or when the investigation changed
    since the claim. In that second case the job is queued again without using an attempt, so
    the next attempt starts from the new state.
    """
    if result.request.model_dump(mode="json") != job["request"]:
        raise ValueError("collector returned a result for a different request")
    if investigation is not None and investigation.run_id != result.run_id:
        raise ValueError("machine investigation version belongs to a different run")
    with connection(settings) as conn:
        # Lock order everywhere: investigation, then job, so two workers can't deadlock.
        # Holding the investigation also makes publications on it one at a time.
        state = _lock_investigation(conn, job["investigation_id"], wait=True)
        # Lease fence: another attempt has taken this job over.
        claimed = conn.execute(
            """SELECT snapshot_revision, parent_version_record_id, snapshot_applied_job_id
               FROM investigation_jobs WHERE id = %s AND status = 'running'
               AND lease_token = %s AND lease_until > now() FOR UPDATE""",
            (job["id"], job["lease_token"]),
        ).fetchone()
        if claimed is None:
            return False
        if _stale(state, claimed):
            _requeue(conn, job)
            return False
        parent_hash = None
        if state["current_version_record_id"] is not None:
            parent_hash = conn.execute(
                "SELECT machine_version_id FROM machine_versions WHERE version_record_id = %s",
                (state["current_version_record_id"],),
            ).fetchone()["machine_version_id"]
        # Same hash as the current version: nothing new to publish.
        new = (
            investigation
            if investigation and investigation.machine_version_id != parent_hash
            else None
        )
        if new is not None:
            compared_with = new.changes.previous_version_id if new.changes else None
            if compared_with != parent_hash:
                raise ValueError("the version was not compared with the current version")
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
        _publish(conn, job, new, state, parent_hash)
    return True


def _stale(state: dict, claimed: dict) -> bool:
    """Staleness fence: the investigation changed since the claim.

    A contribution was accepted or a version published (revision or pointer moved), or another
    job applied its result meanwhile (applied_job_id moved): an unchanged finish moves neither
    revision nor pointer, so without the third check a stale job would overwrite applied_job_id.
    """
    return (
        state["revision"],
        state["current_version_record_id"],
        state["applied_job_id"],
    ) != (
        claimed["snapshot_revision"],
        claimed["parent_version_record_id"],
        claimed["snapshot_applied_job_id"],
    )


def _requeue(conn: psycopg.Connection, job: dict) -> None:
    """Queue a stale job again, giving its attempt back: the conflict is not a failure."""
    conn.execute(
        """UPDATE investigation_jobs SET status = 'queued', attempts = attempts - 1,
           available_at = now(), lease_until = NULL, lease_token = NULL,
           snapshot_revision = NULL, parent_version_record_id = NULL,
           snapshot_applied_job_id = NULL
           WHERE id = %s""",
        (job["id"],),
    )


def _publish(
    conn: psycopg.Connection,
    job: dict,
    version: MachineInvestigationVersion | None,
    state: dict,
    parent_hash: str | None,
) -> None:
    """Append ``version`` (if any) as the next record, then mark the investigation up to date."""
    pointer, revision = state["current_version_record_id"], state["revision"]
    if version is not None:
        record_id = uuid4()
        conn.execute(
            """INSERT INTO machine_versions (version_record_id, investigation_id, sequence,
                   machine_version_id, job_id, previous_version_record_id,
                   previous_machine_version_id, input_revision, id_scheme, version)
               SELECT %s, %s, COALESCE(max(sequence), 0) + 1, %s, %s, %s, %s, %s, %s, %s
               FROM machine_versions WHERE investigation_id = %s""",
            (
                record_id,
                job["investigation_id"],
                version.machine_version_id,
                job["id"],
                pointer,
                parent_hash,
                revision,  # equal to the snapshot: the staleness fence checked it
                ID_SCHEME,
                Jsonb(version.model_dump(mode="json")),
                job["investigation_id"],
            ),
        )
        pointer, revision = record_id, revision + 1  # publishing is itself a change
    # Unchanged reruns also land here: the job is still the last one applied.
    conn.execute(
        """UPDATE investigations SET current_version_record_id = %s, revision = %s,
           applied_revision = %s, applied_job_id = %s WHERE id = %s""",
        (pointer, revision, revision, job["id"], job["investigation_id"]),
    )


def retry_or_fail(settings: Settings, job: dict) -> None:
    with connection(settings) as conn:
        _lock_investigation(conn, job["investigation_id"], wait=True)  # lock order
        conn.execute(
            """UPDATE investigation_jobs SET
               status = CASE WHEN attempts < %s THEN 'queued' ELSE 'failed' END,
               finished_at = CASE WHEN attempts >= %s THEN now() ELSE NULL END,
               available_at = now() + attempts * interval '1 second',
               failure_reason = 'collector_execution_error', lease_until = NULL, lease_token = NULL
               WHERE id = %s AND status = 'running' AND lease_token = %s AND lease_until > now()""",
            (MAX_ATTEMPTS, MAX_ATTEMPTS, job["id"], job["lease_token"]),
        )
