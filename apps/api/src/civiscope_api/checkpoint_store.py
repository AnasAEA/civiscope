"""Atomic intake and lease-fenced, at-least-once Postgres execution."""

import hashlib
import hmac
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from civiscope_api.acquisition.govuk import (
    GOVUK_PILOT_COLLECTION_ID,
    GOVUK_POLICY,
    govuk_pilot_request,
    is_isolated_live_pilot_schema,
)
from civiscope_api.checkpoint_corpus import (
    BUDGET,
    MAX_DEPTH,
    acquisition_request,
    contributable,
    contribution_request,
    family_for_policy,
)
from civiscope_api.contracts import (
    AcquisitionRequest,
    ArtifactVersion,
    InvestigationRunResult,
    MachineInvestigationVersion,
    ReportSubmission,
    SourcePolicyRef,
    stored_payload,
)
from civiscope_api.hosted import environment as database_environment
from civiscope_api.hosted.sources import HostedProfile, profile_for_policy
from civiscope_api.investigation.orchestration import version_changes
from civiscope_api.reassembly import ContributionInput, union_run
from civiscope_api.receipts import (
    SHARED_UPDATE_STATES,
    HostedReceiptResponse,
    IncludedVersion,
    Incorporation,
    ReaderDetail,
    ReceiptResponse,
    ReportAccepted,
    machine_summary,
    receipt_token,
    stored_pages,
    token_digest,
)
from civiscope_api.settings import Settings

LEASE_SECONDS = 30
# Live GOV.UK collection can take up to 20s (18s budget + 1s host rate limit), plus 10s analysis
# and finish margin. Synthetic jobs stay on LEASE_SECONDS.
LIVE_LEASE_SECONDS = 40
MAX_ATTEMPTS = 3
# How machine_version_id is computed today. Stored on each record, so a future scheme never
# has to rewrite old IDs.
ID_SCHEME = "mv-content-1"


class IdempotencyConflict(Exception):
    pass


class SchemaIsolationError(Exception):
    """Refused write or claim because synthetic and live-pilot schemas may never mix."""


def _is_live_pilot_request(request: object) -> bool:
    if not isinstance(request, dict):
        return False
    policy = request.get("source_policy")
    return (
        isinstance(policy, dict)
        and policy.get("policy_id") == GOVUK_POLICY.policy_id
        and policy.get("version") == GOVUK_POLICY.version
    )


def _is_hosted_request(request: object) -> bool:
    return (
        isinstance(request, dict) and profile_for_policy(request.get("source_policy")) is not None
    )


def lease_seconds_for(job: dict) -> int:
    """Lease duration: 40s for live (GOV.UK pilot or hosted) collection jobs, LEASE_SECONDS
    otherwise."""
    request = job.get("request")
    if job.get("kind") == "contribution" and (
        _is_live_pilot_request(request) or _is_hosted_request(request)
    ):
        return LIVE_LEASE_SECONDS
    return LEASE_SECONDS


_CORE_TABLES = ("reports", "investigations", "investigation_jobs", "machine_versions")


def _resolved_table_schemas(conn: psycopg.Connection) -> dict[str, str | None]:
    """Return the actual schema each core table resolves to on the connection's search_path."""
    rows = conn.execute(
        """SELECT t.name, n.nspname AS schema_name
           FROM unnest(%s::text[]) AS t(name)
           LEFT JOIN pg_class c ON c.oid = to_regclass(t.name)
           LEFT JOIN pg_namespace n ON n.oid = c.relnamespace""",
        (list(_CORE_TABLES),),
    ).fetchall()
    return {row["name"]: row["schema_name"] for row in rows}


def _require_schema_isolation(
    conn: psycopg.Connection, *, for_live_pilot: bool, expected_pilot_schema: str | None
) -> None:
    """Keep live-pilot runs in their own operator-owned disposable schema, never in public or a
    schema holding synthetic history. Checks full search_path and actual table resolution."""
    schemas = conn.execute("SELECT current_schemas(false) AS schemas").fetchone()["schemas"] or []
    resolved = _resolved_table_schemas(conn)
    if for_live_pilot:
        if not is_isolated_live_pilot_schema(expected_pilot_schema) or (
            list(schemas) != [expected_pilot_schema]
        ):
            raise SchemaIsolationError(
                "live pilot requires an isolated single-schema search_path matching configuration"
            )
        if any(schema_name != expected_pilot_schema for schema_name in resolved.values()):
            raise SchemaIsolationError(
                "live pilot tables must resolve exclusively inside the isolated pilot schema"
            )
        mixed = conn.execute(
            """SELECT EXISTS (SELECT 1 FROM investigations WHERE collection_id <> %s)
                      OR EXISTS (SELECT 1 FROM reports WHERE collection_id <> %s) AS mixed""",
            (GOVUK_PILOT_COLLECTION_ID, GOVUK_PILOT_COLLECTION_ID),
        ).fetchone()["mixed"]
        if mixed:
            raise SchemaIsolationError(
                "live pilot schema contains non-pilot history; refusing to mix profiles"
            )
        return
    if any(is_isolated_live_pilot_schema(name) for name in schemas) or any(
        is_isolated_live_pilot_schema(name) for name in resolved.values() if name is not None
    ):
        raise SchemaIsolationError(
            "synthetic operations are refused against a disposable live-pilot schema"
        )


@dataclass(frozen=True)
class BootstrapAttribution:
    """Who supplied a report, set by #18's trusted local bootstrap or, in hosted mode, by the
    verified identity of the caller. Never from a request body.

    Written in the same INSERT as the contribution: contributions are append-only, so an
    attribution can never be added or changed afterwards.
    """

    contributor_principal_id: UUID
    attributed_by_principal_id: UUID
    # 'hosted_identity': the submitter was verified, contributor and attributor are the caller.
    kind: str = "development_bootstrap"


@dataclass(frozen=True)
class ContributionInvitation:
    id: UUID
    recipient_id: UUID | None
    issuer_id: UUID


class ContributionAccepted(ReportAccepted):
    contribution_id: UUID
    investigation_id: UUID
    accepted_revision: int


HOSTED_IDLE_TIMEOUT = "30s"


@contextmanager
def connection(settings: Settings, *, environment_check: bool = True):
    """``environment_check=False`` is for the operator's ``mark-hosted`` only."""
    with psycopg.connect(
        str(settings.database_url),
        connect_timeout=settings.db_connect_timeout_seconds,
        row_factory=dict_row,
    ) as conn:
        if settings.hosted_api_enabled:
            # A hosted transaction left open (a stuck request or worker) must not keep holding
            # authority rows: an operator's unbind or disable would wait on it.
            conn.execute(
                "SELECT set_config('idle_in_transaction_session_timeout', %s, false)",
                (HOSTED_IDLE_TIMEOUT,),
            )
        if environment_check:
            database_environment.check(conn, settings)
        yield conn


def submit(settings: Settings, report: ReportSubmission) -> ReportAccepted:
    """Accept a report in its own transaction (POST /reports)."""
    assert settings.receipt_signing_key is not None
    with connection(settings) as conn:  # commits when the block ends without an error
        return intake(
            conn,
            report,
            settings.receipt_signing_key.get_secret_value(),
            live_pilot_enabled=settings.live_pilot_enabled,
            live_pilot_schema=settings.live_pilot_schema,
        )


def intake(
    conn: psycopg.Connection,
    report: ReportSubmission,
    signing_key: str,
    *,
    attribution: BootstrapAttribution | None = None,
    live_pilot_enabled: bool = False,
    live_pilot_schema: str | None = None,
    hosted_profile: HostedProfile | None = None,
    scoped_key: str | None = None,
    admit=None,
) -> ReportAccepted:
    """Store a new report with its investigation, contribution, job and receipt.

    A retry with the same idempotency key finds the first receipt and writes nothing; a retry
    cannot change who the report is attributed to. Runs on the caller's connection and never
    commits, so a caller can add writes to the same transaction. ``attribution`` is for the
    trusted bootstrap and hosted mode only; the local ``POST /reports`` never passes it, so those
    HTTP reports stay anonymous.

    Hosted mode passes its source profile, a key scoped to the caller and ``admit``, which is
    called only when the key is new, before anything is written.
    """
    report_id, job_id, receipt_id = uuid4(), uuid4(), uuid4()
    key = scoped_key or report.idempotency_key
    is_pilot = report.collection_id == GOVUK_PILOT_COLLECTION_ID
    if hosted_profile is not None:
        if attribution is None or attribution.kind != "hosted_identity":
            raise ValueError("a hosted report needs the caller's verified attribution")
        if report.collection_id != hosted_profile.name:
            raise ValueError("the report names another collection than its source profile")
        _require_schema_isolation(conn, for_live_pilot=False, expected_pilot_schema=None)
        request = hosted_profile.seed_request(str(job_id), str(report_id), report.submitted_url)
    elif is_pilot:
        if not live_pilot_enabled:
            raise ValueError("the GOV.UK live pilot is disabled")
        if attribution is not None:
            raise ValueError("the GOV.UK live pilot does not accept bootstrap attribution")
        _require_schema_isolation(
            conn, for_live_pilot=True, expected_pilot_schema=live_pilot_schema
        )
        request = govuk_pilot_request(str(job_id), str(report_id), report.submitted_url)
    else:
        if live_pilot_enabled:
            raise ValueError("live pilot mode only accepts the GOV.UK pilot collection")
        _require_schema_isolation(conn, for_live_pilot=False, expected_pilot_schema=None)
        # Family, policy and seed come from the server's registry, never from the payload.
        request = acquisition_request(str(job_id), str(report_id), report.submitted_url)

    if (
        admit is not None
        and not conn.execute(
            "SELECT 1 FROM reports WHERE collection_id = %s AND idempotency_key = %s",
            (report.collection_id, key),
        ).fetchone()
    ):
        admit()
    inserted = conn.execute(
        """INSERT INTO reports
           (id, collection_id, idempotency_key, payload_fingerprint, submission)
           VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (collection_id, idempotency_key) DO NOTHING RETURNING id""",
        (
            report_id,
            report.collection_id,
            key,
            report.payload_fingerprint(),
            Jsonb(report.model_dump(mode="json")),
        ),
    ).fetchone()
    if inserted is None:
        receipt_id = _existing_receipt(conn, report.collection_id, key, report, attribution)
    else:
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
        _wake_reassembly(conn, report_id)
    return ReportAccepted(
        receipt_id=receipt_id, private_token=receipt_token(receipt_id, signing_key)
    )


def _existing_receipt(
    conn: psycopg.Connection,
    collection_id: str,
    key: str,
    report: ReportSubmission,
    attribution: BootstrapAttribution | None,
    *,
    expected_fingerprint: str | None = None,
) -> UUID:
    """The receipt of an already accepted report. The same key with another payload conflicts,
    and a trusted retry naming another attribution can't reattribute it."""
    existing = conn.execute(
        """SELECT r.payload_fingerprint, c.id, n.contributor_principal_id,
                  n.attributed_by_principal_id
           FROM reports r JOIN receipts c ON c.report_id = r.id
           JOIN contributions n ON n.report_id = r.id
           WHERE r.collection_id = %s AND r.idempotency_key = %s""",
        (collection_id, key),
    ).fetchone()
    fingerprint = (
        expected_fingerprint if expected_fingerprint is not None else report.payload_fingerprint()
    )
    if existing["payload_fingerprint"] != fingerprint:
        raise IdempotencyConflict
    stored = (existing["contributor_principal_id"], existing["attributed_by_principal_id"])
    if attribution is not None and stored != (
        attribution.contributor_principal_id,
        attribution.attributed_by_principal_id,
    ):
        raise IdempotencyConflict
    return existing["id"]


def _insert_contribution(
    conn: psycopg.Connection,
    contribution_id: UUID,
    investigation_id: UUID,
    report_id: UUID,
    attribution: BootstrapAttribution | None,
    evidence_request_id: str | None = None,
) -> None:
    """Anonymous unless the trusted bootstrap names who supplied it, in this same INSERT."""
    if attribution is None:
        conn.execute(
            """INSERT INTO contributions (id, investigation_id, report_id, evidence_request_id)
               VALUES (%s, %s, %s, %s)""",
            (contribution_id, investigation_id, report_id, evidence_request_id),
        )
        return
    conn.execute(
        """INSERT INTO contributions (id, investigation_id, report_id, attribution_kind,
               contributor_principal_id, attributed_by_principal_id, attributed_at,
               evidence_request_id)
           VALUES (%s, %s, %s, %s, %s, %s, now(), %s)""",
        (
            contribution_id,
            investigation_id,
            report_id,
            attribution.kind,
            attribution.contributor_principal_id,
            attribution.attributed_by_principal_id,
            evidence_request_id,
        ),
    )


def _authorized(row: dict | None, token: str) -> bool:
    # Compare against a dummy digest when the receipt does not exist, so timing does not tell.
    expected = row["token_digest"] if row else "0" * 64
    return hmac.compare_digest(expected, token_digest(token)) and row is not None


def get_receipt(settings: Settings, receipt_id: UUID, token: str) -> ReceiptResponse | None:
    with connection(settings) as conn:
        _require_schema_isolation(
            conn,
            for_live_pilot=settings.live_pilot_enabled,
            expected_pilot_schema=settings.live_pilot_schema,
        )
        row = conn.execute(
            """SELECT c.token_digest, j.status, j.failure_reason, j.result, j.investigation
               FROM receipts c JOIN investigation_jobs j ON j.id = c.job_id WHERE c.id = %s""",
            (receipt_id,),
        ).fetchone()
    if not _authorized(row, token):
        return None
    return _receipt_response(receipt_id, row)


def _receipt_response(
    receipt_id: UUID, row: dict, model: type[ReceiptResponse] = ReceiptResponse, **extra
) -> ReceiptResponse:
    result = InvestigationRunResult.model_validate(row["result"]) if row["result"] else None
    return model(
        receipt_id=receipt_id,
        status=row["status"],
        failure_reason=row["failure_reason"],
        machine_version=machine_summary(result) if result and result.artifacts else None,
        investigation=MachineInvestigationVersion.model_validate(row["investigation"])
        if row["investigation"]
        else None,
        **extra,
    )


# Hosted receipts have no token: a receipt belongs to the principal its report or contribution
# is attributed to. Someone else's receipt and an unknown one are the same None.
_OWNED = """JOIN contributions n ON n.report_id = c.report_id
    AND n.contributor_principal_id = %(owner)s
    AND n.attribution_kind IN ('hosted_identity', 'invitation', 'citizen')"""


def owned_receipt_artifact(
    conn: psycopg.Connection, receipt_id: UUID, owner: UUID, version_id: str
) -> ArtifactVersion | None:
    """Same rule as get_receipt_artifact: only what this receipt's own run recorded."""
    row = conn.execute(
        f"""SELECT jsonb_path_query_first(
                j.result, '$.artifacts[*] ? (@.version_id == $v)',
                jsonb_build_object('v', %(v)s::text)
            ) AS artifact
            FROM receipts c {_OWNED} JOIN investigation_jobs j ON j.id = c.job_id
            WHERE c.id = %(receipt)s""",
        {"owner": owner, "receipt": receipt_id, "v": version_id},
    ).fetchone()
    return ArtifactVersion.model_validate(row["artifact"]) if row and row["artifact"] else None


def owned_receipts(
    conn: psycopg.Connection, owner: UUID, before: UUID | None, limit: int
) -> list[dict]:
    """The owner's receipts, newest first. ``before`` is the last receipt of the previous page;
    a receipt of someone else gives an empty page."""
    return conn.execute(
        f"""SELECT c.id AS receipt_id, n.investigation_id, c.created_at, j.status,
                   CASE n.attribution_kind WHEN 'hosted_identity' THEN 'report'
                        ELSE 'contribution' END AS kind,
                   i.collection_id
            FROM receipts c {_OWNED}
            JOIN investigation_jobs j ON j.id = c.job_id
            JOIN investigations i ON i.id = n.investigation_id
            WHERE %(before)s::uuid IS NULL OR (c.created_at, c.id) < (
                SELECT c.created_at, c.id FROM receipts c {_OWNED} WHERE c.id = %(before)s)
            ORDER BY c.created_at DESC, c.id DESC LIMIT %(limit)s""",
        {"owner": owner, "before": before, "limit": limit},
    ).fetchall()


# One statement, so one snapshot: a job that finishes between two reads can't make a receipt
# look failed or unknown. A reassemble job "covers" a contribution when its frozen manifest
# lists it. It assembled when finish() stored its result (succeeded, partial, or failed with
# no evidence at all); retry_or_fail and an exhausted lease never store one.
_INCORPORATION = f"""
WITH mine AS (
    SELECT n.id AS contribution_id, n.investigation_id, n.evidence_request_id,
           j.id AS job_id, j.status, j.failure_reason, j.result, j.investigation,
           EXISTS (SELECT 1 FROM run_artifacts a WHERE a.job_id = j.id) AS stored
    FROM receipts c {_OWNED} JOIN investigation_jobs j ON j.id = c.job_id
    WHERE c.id = %(receipt)s
), updates AS (
    SELECT r.id, r.status, r.finished_at, r.result IS NOT NULL AS assembled,
           r.parent_version_record_id, r.assembly_manifest,
           r.status = 'running' AND r.lease_until <= clock_timestamp()
               AND r.attempts >= %(max)s AS exhausted,
           r.status = 'running' AND r.lease_until > clock_timestamp() AS leased,
           r.assembly_manifest->'contributions' @> jsonb_build_array(
               jsonb_build_object('contribution_id', mine.contribution_id::text)) AS covers
    FROM investigation_jobs r JOIN mine ON r.investigation_id = mine.investigation_id
    WHERE r.kind = 'reassemble'
), first_assembled AS (
    SELECT * FROM updates
    WHERE covers AND assembled AND status NOT IN ('queued', 'running')
    ORDER BY finished_at, id LIMIT 1
), pending AS (
    -- At most one per investigation (investigation_jobs_one_reassemble).
    SELECT * FROM updates WHERE status IN ('queued', 'running')
)
SELECT mine.*,
    (SELECT r.ref FROM public_request_refs r
     WHERE r.investigation_id = mine.investigation_id
       AND r.evidence_request_id = mine.evidence_request_id AND r.withdrawn_at IS NULL) AS ref,
    f.id IS NOT NULL AS assembled,
    published.version_record_id AS published_record_id,
    published.sequence AS published_sequence,
    parent.version_record_id AS parent_record_id,
    parent.sequence AS parent_sequence,
    pending.status AS pending_status, pending.exhausted AS pending_exhausted,
    pending.leased AS pending_leased, pending.covers AS pending_covers,
    EXISTS (SELECT 1 FROM updates u
            WHERE u.covers AND u.status = 'failed' AND NOT u.assembled) AS failed
FROM mine
LEFT JOIN first_assembled f ON true
LEFT JOIN pending ON true
LEFT JOIN machine_versions published
    ON published.investigation_id = mine.investigation_id AND published.job_id = f.id
LEFT JOIN machine_versions parent
    ON parent.investigation_id = mine.investigation_id
   AND parent.version_record_id = f.parent_version_record_id
"""


def _incorporation_state(row: dict) -> str:
    if row["status"] in ("queued", "running"):
        return "collecting"
    if not row["stored"]:
        return "nothing_to_add"
    if row["assembled"]:
        # The update left a version: the one it published, or the one it started from when
        # nothing changed. Which one is NOT said here, because it tells whether a private case
        # already had these pages. No version at all would be inconsistent: say nothing.
        return "included" if row["published_record_id"] or row["parent_record_id"] else "unknown"
    if row["pending_status"] is not None:
        if row["pending_exhausted"]:
            # Out of attempts, marked failed at the next claim. If it doesn't include this
            # contribution, marking it failed schedules one that does.
            return "update_failed" if row["pending_covers"] else "update_queued"
        # A running update that started before this contribution was added is stale: it is
        # queued again when it finishes, without using an attempt.
        return (
            "update_running"
            if row["pending_leased"] and row["pending_covers"]
            else ("update_queued")
        )
    return "update_failed" if row["failed"] else "unknown"


def owned_receipt_detail(
    conn: psycopg.Connection, receipt_id: UUID, owner: UUID, can_read: Callable[[UUID], bool]
) -> HostedReceiptResponse | None:
    """The owner's receipt, and what happened to the contribution after collection, both from
    one snapshot. None if the receipt isn't the owner's.

    ``can_read`` says whether the owner can read the investigation now; only then is the reader
    detail (update state, version, request ID) filled.
    """
    row = conn.execute(
        _INCORPORATION, {"owner": owner, "receipt": receipt_id, "max": MAX_ATTEMPTS}
    ).fetchone()
    if row is None:
        return None
    state = _incorporation_state(row)
    reader = None
    if can_read(row["investigation_id"]):
        version = None
        if state == "included":
            record = row["published_record_id"] or row["parent_record_id"]
            sequence = row["published_sequence"] or row["parent_sequence"]
            version = IncludedVersion(version_record_id=record, sequence=sequence)
        reader = ReaderDetail(
            state=state, version=version, evidence_request_id=row["evidence_request_id"]
        )
    incorporation = Incorporation(
        investigation_id=row["investigation_id"],
        state="pending" if state in SHARED_UPDATE_STATES else state,
        addresses_request=row["evidence_request_id"] is not None,
        ref=row["ref"],
        reader=reader,
    )
    return _receipt_response(receipt_id, row, HostedReceiptResponse, incorporation=incorporation)


def get_receipt_artifact(
    settings: Settings, receipt_id: UUID, token: str, version_id: str
) -> ArtifactVersion | None:
    """One artifact version collected by this receipt's own run, as that run recorded it.

    Read from the job's run result, not from the shared artifact_versions table: a version stored
    first by another run carries that run's provenance, which this receipt must not see.
    """
    with connection(settings) as conn:
        _require_schema_isolation(
            conn,
            for_live_pilot=settings.live_pilot_enabled,
            expected_pilot_schema=settings.live_pilot_schema,
        )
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
               OR (status = 'running' AND lease_until <= clock_timestamp()
                   AND attempts < %(max)s))"""
EXHAUSTED = "status = 'running' AND lease_until <= clock_timestamp() AND attempts >= %(max)s"
# A reassemble job waits while a contribution of its investigation is still collecting.
DEFERRED = """(j.kind = 'reassemble' AND EXISTS (
    SELECT 1 FROM investigation_jobs c WHERE c.investigation_id = j.investigation_id
    AND c.kind = 'contribution' AND c.status IN ('queued', 'running')))"""
# How many queued candidates one claim looks at before giving up until the next poll.
CLAIM_SCAN = 20
MANIFEST_SCHEMA = "assembly-manifest-1"


def _lock_investigation(conn: psycopg.Connection, investigation_id, *, wait: bool) -> dict | None:
    """Lock an investigation row and return its state; None if busy and ``wait`` is False."""
    return conn.execute(
        """SELECT revision, applied_revision, current_version_record_id, applied_job_id, seed_url
           FROM investigations WHERE id = %s FOR UPDATE"""
        + ("" if wait else " SKIP LOCKED"),
        (investigation_id,),
    ).fetchone()


def _wake_reassembly(conn: psycopg.Connection, investigation_id) -> None:
    """Make sure a reassemble job is waiting (or running) for the investigation. At most one:
    new inputs coalesce into it. The caller holds the investigation lock, in the transaction
    that records the input, so a wakeup can never be lost.
    """
    row = conn.execute(
        """SELECT seed_url, source_policy_id, source_policy_version FROM investigations
           WHERE id = %s""",
        (investigation_id,),
    ).fetchone()
    job_id = uuid4()
    policy_ref = SourcePolicyRef(
        policy_id=row["source_policy_id"], version=row["source_policy_version"]
    )
    # Nominal: a reassemble job collects nothing. It identifies the union run (run_id = job).
    hosted = profile_for_policy(policy_ref)
    if hosted is not None:
        request = hosted.seed_request(str(job_id), str(investigation_id), row["seed_url"])
    elif policy_ref == GOVUK_POLICY.ref:
        request = govuk_pilot_request(str(job_id), str(investigation_id), row["seed_url"])
    else:
        request = AcquisitionRequest(
            run_id=str(job_id),
            investigation_id=str(investigation_id),
            seed_url=row["seed_url"],
            source_policy=policy_ref,
            max_depth=MAX_DEPTH,
            budget=BUDGET,
        )
    conn.execute(
        """INSERT INTO investigation_jobs (id, request, investigation_id, kind)
           VALUES (%s, %s, %s, 'reassemble')
           ON CONFLICT (investigation_id)
               WHERE kind = 'reassemble' AND status IN ('queued', 'running') DO NOTHING""",
        (job_id, Jsonb(request.model_dump(mode="json")), investigation_id),
    )


def _fail_exhausted_leases(conn: psycopg.Connection) -> None:
    """A third crashed attempt is terminal; a stale worker cannot commit after recovery."""
    rows = conn.execute(
        f"SELECT id, investigation_id FROM investigation_jobs WHERE {EXHAUSTED}",
        {"max": MAX_ATTEMPTS},
    ).fetchall()
    for row in rows:
        state = _lock_investigation(conn, row["investigation_id"], wait=False)
        if state is None:
            continue  # busy: the next claim retries
        failed = conn.execute(
            f"""UPDATE investigation_jobs SET status = 'failed', finished_at = now(),
                failure_reason = 'worker_lease_expired', lease_until = NULL, lease_token = NULL
                WHERE id = %(id)s AND {EXHAUSTED} RETURNING kind, snapshot_revision""",
            {"id": row["id"], "max": MAX_ATTEMPTS},
        ).fetchone()
        if failed is not None:
            _wake_after_failure(conn, row["investigation_id"], state, failed)


def _wake_after_failure(conn, investigation_id, state, failed) -> None:
    # A terminal contribution is still an input. Newer inputs coalesced into a failed assembly
    # still need a fresh attempt budget, while the failed revision itself must stay bounded.
    if failed["kind"] == "contribution" or state["revision"] > failed["snapshot_revision"]:
        _wake_reassembly(conn, investigation_id)


def active_rejections(conn: psycopg.Connection, investigation_id) -> dict[str, UUID]:
    from civiscope_api.review.store import active_rejection_events

    return active_rejection_events(conn, investigation_id)


def _assembly_manifest(conn: psycopg.Connection, job_id, investigation_id, state) -> dict | None:
    """The inputs of a reassemble job, read under the investigation lock. None while one of the
    investigation's contributions is still collecting: the job is deferred, not built without it.
    """
    rows = conn.execute(
        """SELECT c.id AS contribution_id, c.attribution_kind, c.contributor_principal_id,
                  c.attributed_by_principal_id, c.attributed_at, c.evidence_request_id,
                  j.id AS job_id, j.status
           FROM contributions c LEFT JOIN investigation_jobs j ON j.contribution_id = c.id
           WHERE c.investigation_id = %s ORDER BY c.created_at, c.id""",
        (investigation_id,),
    ).fetchall()
    if any(row["status"] in (None, "queued", "running") for row in rows):
        return None
    pages = conn.execute(
        "SELECT job_id, version_id, requested_url FROM run_artifacts WHERE job_id = ANY(%s)",
        ([row["job_id"] for row in rows],),
    ).fetchall()
    versions: dict[UUID, set[str]] = {}
    seed_versions: dict[UUID, str] = {}
    for page in pages:
        versions.setdefault(page["job_id"], set()).add(page["version_id"])
        if page["requested_url"] == state["seed_url"]:
            seed_versions.setdefault(page["job_id"], page["version_id"])
    contributions, artifacts = [], {}
    for row in rows:
        # None: anonymous, explicitly unknown. For an invitation this is the recipient the issuer
        # named, NOT an authenticated submitter (load_attributions adds the issuer).
        principal = row["contributor_principal_id"]
        principal = str(principal) if principal else None
        collected = sorted(versions.get(row["job_id"], ()))
        entry = {
            "contribution_id": str(row["contribution_id"]),
            "job_id": str(row["job_id"]),
            "outcome": row["status"],
            "attribution": {
                "kind": row["attribution_kind"],
                "contributor_principal_id": principal,
                "attributed_by_principal_id": str(row["attributed_by_principal_id"])
                if row["attributed_by_principal_id"]
                else None,
                "attributed_at": row["attributed_at"].isoformat() if row["attributed_at"] else None,
            },
            "artifact_version_ids": collected,
        }
        if row["evidence_request_id"] is not None:
            entry["evidence_request_id"] = row["evidence_request_id"]
        contributions.append(entry)
        for version_id in collected:
            entry = artifacts.setdefault(
                version_id, {"contribution_ids": [], "contributor_principal_ids": []}
            )
            entry["contribution_ids"].append(str(row["contribution_id"]))
            if principal not in entry["contributor_principal_ids"]:
                entry["contributor_principal_ids"].append(principal)
    rejections = active_rejections(conn, investigation_id)
    return {
        "schema": MANIFEST_SCHEMA,
        "investigation_id": str(investigation_id),
        "job_id": str(job_id),
        "snapshot_revision": state["revision"],
        "parent_version_record_id": str(state["current_version_record_id"])
        if state["current_version_record_id"]
        else None,
        # BM25 anchor (#38 decision B): the investigation's own seed URL, resolved to the version
        # the oldest contribution that collected it stored. Never "any page collected as a seed".
        "seed_url": state["seed_url"],
        "anchor_version_id": next(
            (seed_versions[row["job_id"]] for row in rows if row["job_id"] in seed_versions), None
        ),
        "contributions": contributions,
        "artifacts": dict(sorted(artifacts.items())),
        "rejected_relationship_ids": sorted(rejections),
        "active_correction_ids": sorted(str(event_id) for event_id in rejections.values()),
    }


def claim(settings: Settings) -> dict | None:
    """Lease the oldest available job whose investigation is not busy.

    The job also records the state it is computed against (revision, current version, applied
    job), read under the investigation lock: finish() refuses to save if any changed meanwhile. A
    reassemble job is claimed only once every contribution has finished collecting, and its
    inputs are frozen in ``assembly_manifest`` at the same moment.

    A hosted worker with a live window (HOSTED_LIVE_UNTIL) only takes a lease that ends by then.
    The check is part of the UPDATE that takes the lease, on the database clock that also ends
    it, so a worker that passed its own checks before a long warm-up still can't start a job past
    the cutoff, and finish() never stores one after it (it refuses once the lease is over).
    """
    deadline = settings.hosted_live_until if settings.hosted_api_enabled else None
    with connection(settings) as conn:
        _require_schema_isolation(
            conn,
            for_live_pilot=settings.live_pilot_enabled,
            expected_pilot_schema=settings.live_pilot_schema,
        )
        _fail_exhausted_leases(conn)
        candidates = conn.execute(
            f"""SELECT id, investigation_id, kind, request FROM investigation_jobs j
                WHERE {CLAIMABLE} AND NOT {DEFERRED}
                ORDER BY created_at, id LIMIT %(scan)s""",
            {"max": MAX_ATTEMPTS, "scan": CLAIM_SCAN},
        ).fetchall()
        for candidate in candidates:
            is_pilot_job = _is_live_pilot_request(candidate["request"])
            if is_pilot_job != settings.live_pilot_enabled:
                continue
            # A hosted worker runs hosted jobs only, and a local worker never runs them.
            if _is_hosted_request(candidate["request"]) != settings.hosted_api_enabled:
                continue
            state = _lock_investigation(conn, candidate["investigation_id"], wait=False)
            if state is None:
                continue
            manifest = None
            if candidate["kind"] == "reassemble":
                manifest = _assembly_manifest(
                    conn, candidate["id"], candidate["investigation_id"], state
                )
                if manifest is None:
                    continue  # a contribution started collecting since the scan
            job = conn.execute(
                f"""UPDATE investigation_jobs SET status = 'running', attempts = attempts + 1,
                    lease_until = clock_timestamp() + %(lease)s * interval '1 second',
                    lease_token = %(token)s,
                    snapshot_revision = %(revision)s, parent_version_record_id = %(parent)s,
                    snapshot_applied_job_id = %(applied)s, assembly_manifest = %(manifest)s
                    WHERE id = %(id)s AND {CLAIMABLE} AND (%(deadline)s::timestamptz IS NULL
                    OR clock_timestamp() + %(lease)s * interval '1 second'
                       <= %(deadline)s::timestamptz)
                    RETURNING *""",
                {
                    "lease": lease_seconds_for(candidate),
                    "deadline": deadline,
                    "token": uuid4(),
                    "revision": state["revision"],
                    "parent": state["current_version_record_id"],
                    "applied": state["applied_job_id"],
                    "manifest": Jsonb(manifest) if manifest is not None else None,
                    "id": candidate["id"],
                    "max": MAX_ATTEMPTS,
                },
            ).fetchone()
            # None: another worker took it between the scan and the lock, or the lease would
            # end after the deadline.
            if job is not None:
                return job
        return None


def previous_version(settings: Settings, job: dict) -> MachineInvestigationVersion | None:
    """The version that was current when ``job`` was claimed, or None if there was none.

    Assembly takes it as ``previous``, so the new version lists what changed since then.
    """
    if job.get("parent_version_record_id") is None:  # first version: nothing to load
        return None
    with connection(settings) as conn:
        return _load_version(conn, job)


def _load_version(conn: psycopg.Connection, job: dict) -> MachineInvestigationVersion | None:
    if job["parent_version_record_id"] is None:
        return None
    row = conn.execute(
        """SELECT id_scheme, version FROM machine_versions
           WHERE investigation_id = %s AND version_record_id = %s""",
        (job["investigation_id"], job["parent_version_record_id"]),
    ).fetchone()
    if row["id_scheme"] != ID_SCHEME:
        raise ValueError(f"unknown machine version ID scheme: {row['id_scheme']}")
    return MachineInvestigationVersion.model_validate(row["version"])


def union_for(settings: Settings, job: dict) -> InvestigationRunResult:
    """A reassemble job's input: the union of the stored runs its manifest names (decision A).

    Each contribution's own stored run is used (with its own provenance), never the shared
    artifact_versions copy, which may come from another investigation's run.
    """
    manifest = job["assembly_manifest"]
    entries = manifest["contributions"]
    with connection(settings) as conn:
        rows = {
            str(row["id"]): row
            for row in conn.execute(
                "SELECT id, status, result FROM investigation_jobs WHERE id = ANY(%s::uuid[])",
                ([entry["job_id"] for entry in entries],),
            )
        }
    inputs = []
    for entry in entries:
        row = rows[entry["job_id"]]
        run = InvestigationRunResult.model_validate(row["result"]) if row["result"] else None
        collected = sorted(a.version_id for a in run.artifacts) if run else []
        if row["status"] != entry["outcome"] or collected != entry["artifact_version_ids"]:
            raise ValueError("a contribution's stored run differs from the job's manifest")
        inputs.append(
            ContributionInput(entry["contribution_id"], entry["job_id"], row["status"], run)
        )
    return union_run(AcquisitionRequest.model_validate(job["request"]), inputs)


def finish(
    settings: Settings,
    job: dict,
    result: InvestigationRunResult,
    investigation: MachineInvestigationVersion | None = None,
) -> bool:
    """Store a finished job. All or nothing. Returns False, storing nothing, if the lease was lost.

    A contribution job stores its own run and receipt version, then wakes the investigation's
    reassemble job. A reassemble job publishes the union's version if the content changed; if the
    investigation changed since its claim it stores nothing and is queued again without using an
    attempt, so the next attempt starts from the new state.
    """
    if result.request.model_dump(mode="json") != job["request"]:
        raise ValueError("collector returned a result for a different request")
    if investigation is not None and investigation.run_id != result.run_id:
        raise ValueError("machine investigation version belongs to a different run")
    with connection(settings) as conn:
        _require_schema_isolation(
            conn,
            for_live_pilot=settings.live_pilot_enabled,
            expected_pilot_schema=settings.live_pilot_schema,
        )
        # Lock order everywhere: investigation, then job, so two workers can't deadlock.
        # Holding the investigation also makes publications on it one at a time.
        state = _lock_investigation(conn, job["investigation_id"], wait=True)
        # Lease fence: another attempt has taken this job over.
        claimed = conn.execute(
            """SELECT kind, snapshot_revision, parent_version_record_id, snapshot_applied_job_id,
                      assembly_manifest, lease_until
               FROM investigation_jobs WHERE id = %s AND investigation_id = %s
               AND status = 'running' AND lease_token = %s FOR UPDATE""",
            (job["id"], job["investigation_id"], job["lease_token"]),
        ).fetchone()
        if (
            claimed is None
            or claimed["lease_until"]
            <= conn.execute("SELECT clock_timestamp() AS checked_at").fetchone()["checked_at"]
        ):
            return False
        if claimed["kind"] == "contribution":
            _store_run(conn, job, result)
            _validate_evidence(conn, result, investigation)
            _wake_reassembly(conn, job["investigation_id"])
        else:
            if _stale(state, claimed) or not _same_contributions(conn, job, claimed):
                _requeue(conn, job)
                return False
            manifest = claimed["assembly_manifest"]
            if sorted(a.version_id for a in result.artifacts) != _manifest_artifact_ids(manifest):
                raise ValueError("the run was not built from the job's manifest")
            _validate_evidence(conn, result, investigation)
            parent = _load_version(conn, {**job, **claimed})
            parent_hash = parent.machine_version_id if parent is not None else None
            if investigation is not None:
                if investigation.investigation_id != str(job["investigation_id"]):
                    raise ValueError("the version belongs to another investigation")
                rejected = set(manifest["rejected_relationship_ids"])
                if (
                    any(r.relationship_id in rejected for r in investigation.relationships)
                    or not set(investigation.suppressed_by_correction) <= rejected
                ):
                    raise ValueError("the version disagrees with active corrections")
                changes = version_changes(
                    parent,
                    [a.version_id for a in investigation.artifacts],
                    investigation.relationships,
                    investigation.own_id_material(),
                )
                if investigation.changes != changes:
                    raise ValueError("the version was not compared with the current version")
            new = (
                investigation
                if investigation and investigation.machine_version_id != parent_hash
                else None
            )
            _publish(conn, job, new, state, parent_hash)
        # Publication and all preceding writes roll back if the lease expired during validation.
        if not _store_outcome(conn, job, result, investigation):
            conn.rollback()
            return False
    return True


def _validate_evidence(
    conn: psycopg.Connection,
    result: InvestigationRunResult,
    version: MachineInvestigationVersion | None,
) -> None:
    if version is None:
        if result.artifacts:
            raise ValueError("a run with evidence is missing its machine version")
        return
    # Validate the serialized snapshot too, since model_copy can bypass model validators.
    version = MachineInvestigationVersion.model_validate(version.model_dump(mode="json"))
    if (
        version.investigation_id != result.request.investigation_id
        or version.run_status != result.status
        or version.stop_reason != result.stop_reason
        or version.coverage_limitations != result.coverage_limitations
    ):
        raise ValueError("the version does not match the job's acquisition outcome")
    run_artifacts = {artifact.version_id: artifact for artifact in result.artifacts}
    if {a.version_id for a in version.artifacts} != run_artifacts.keys():
        raise ValueError("the version was not built from the job's manifest")
    stored = {
        row["version_id"]: ArtifactVersion.model_validate(row["artifact"])
        for row in conn.execute(
            "SELECT version_id, artifact FROM artifact_versions WHERE version_id = ANY(%s)",
            (list(run_artifacts),),
        )
    }
    for ref in version.artifacts:
        artifact = stored.get(ref.version_id)
        if (
            artifact is None
            or artifact.version_id != ref.version_id
            or artifact.artifact_id != ref.artifact_id
            or artifact.source_url != ref.source_url
            or artifact.text_digest != ref.text_digest
            or artifact.text != run_artifacts[ref.version_id].text
        ):
            raise ValueError("machine version artifact does not match stored evidence")
    if any(
        not stored[span.artifact_version_id].supports(span)
        for relationship in version.relationships
        for span in relationship.supporting_spans
    ):
        raise ValueError("machine version supporting span does not match stored evidence")


def _store_run(conn: psycopg.Connection, job: dict, result: InvestigationRunResult) -> None:
    """A contribution's collected pages and how each one entered its run."""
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


def _store_outcome(
    conn: psycopg.Connection,
    job: dict,
    result: InvestigationRunResult,
    investigation: MachineInvestigationVersion | None,
) -> bool:
    """The job's terminal status, its run and version (a contribution's receipt reads them)."""
    status = "succeeded" if result.status.value == "complete" else result.status.value
    return (
        conn.execute(
            """UPDATE investigation_jobs SET status = %s, result = %s, machine_version_id = %s,
           investigation = %s, finished_at = now(), failure_reason = %s,
           lease_until = NULL, lease_token = NULL WHERE id = %s AND lease_token = %s
           AND lease_until > clock_timestamp() RETURNING id""",
            (
                status,
                Jsonb(stored_payload(result)),
                investigation.machine_version_id if investigation else None,
                Jsonb(investigation.model_dump(mode="json")) if investigation else None,
                result.stop_reason.value if status in ("failed", "blocked") else None,
                job["id"],
                job["lease_token"],
            ),
        ).fetchone()
        is not None
    )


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


def _manifest_artifact_ids(manifest: dict) -> list[str]:
    """The manifest's artifact version IDs, sorted. The manifest is read back from JSONB, which
    does not keep key order (keys come back shortest first), so never use the order as stored."""
    return sorted(manifest["artifacts"])


def _same_contributions(conn: psycopg.Connection, job: dict, claimed: dict) -> bool:
    """Every contribution of the investigation is in the manifest: unprocessed evidence is never
    marked applied, even if an input was recorded without moving the revision."""
    current = conn.execute(
        """SELECT array_agg(id::text ORDER BY id::text) AS ids FROM contributions
           WHERE investigation_id = %s""",
        (job["investigation_id"],),
    ).fetchone()["ids"]
    included = sorted(c["contribution_id"] for c in claimed["assembly_manifest"]["contributions"])
    return (current or []) == included


def _requeue(conn: psycopg.Connection, job: dict) -> None:
    """Queue a stale job again, giving its attempt back: the conflict is not a failure."""
    conn.execute(
        """UPDATE investigation_jobs SET status = 'queued', attempts = attempts - 1,
           available_at = now(), lease_until = NULL, lease_token = NULL,
           snapshot_revision = NULL, parent_version_record_id = NULL,
           snapshot_applied_job_id = NULL, assembly_manifest = NULL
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
        _require_schema_isolation(
            conn,
            for_live_pilot=settings.live_pilot_enabled,
            expected_pilot_schema=settings.live_pilot_schema,
        )
        state = _lock_investigation(conn, job["investigation_id"], wait=True)
        failed = conn.execute(
            """UPDATE investigation_jobs SET
               status = CASE WHEN attempts < %s THEN 'queued' ELSE 'failed' END,
               finished_at = CASE WHEN attempts >= %s THEN now() ELSE NULL END,
               available_at = now() + attempts * interval '1 second',
               failure_reason = 'collector_execution_error', lease_until = NULL, lease_token = NULL
               WHERE id = %s AND investigation_id = %s AND status = 'running'
               AND lease_token = %s AND lease_until > clock_timestamp()
               RETURNING status, kind, snapshot_revision""",
            (MAX_ATTEMPTS, MAX_ATTEMPTS, job["id"], job["investigation_id"], job["lease_token"]),
        ).fetchone()
        if failed is not None and failed["status"] == "failed":
            _wake_after_failure(conn, job["investigation_id"], state, failed)


# --- Contributions and #18 integration hooks -----------------------------------------------------


class StaleRevision(Exception):
    """The investigation's revision is not the one the caller expected."""


def contribute(
    conn: psycopg.Connection,
    investigation_id: UUID,
    report: ReportSubmission,
    signing_key: str,
    *,
    attribution: BootstrapAttribution | None = None,
    invitation: ContributionInvitation | None = None,
    citizen_principal_id: UUID | None = None,
    evidence_request_id: str | None = None,
    hosted_profile: HostedProfile | None = None,
    admit=None,
) -> ReportAccepted | ContributionAccepted:
    """Store one registered source, its receipt and its work in the caller's transaction.

    The caller holds the investigation and invitation locks when passing a verified invitation.
    Trusted local callers retain investigation-scoped keys; invited keys are scoped to the invite;
    open-platform citizen contributions are scoped to (investigation, citizen, key).
    Hosted mode passes the investigation's source profile and ``admit``, called only for a new
    key, before anything is written.
    """
    if invitation is not None and citizen_principal_id is not None:
        raise ValueError("cannot pass both invitation and citizen_principal_id")
    _require_schema_isolation(conn, for_live_pilot=False, expected_pilot_schema=None)
    row = conn.execute(
        """SELECT collection_id, source_policy_id, source_policy_version FROM investigations
           WHERE id = %s FOR UPDATE""",
        (investigation_id,),
    ).fetchone()
    if row is None:
        raise LookupError("unknown investigation")
    if report.collection_id != row["collection_id"]:
        raise ValueError("the report names another collection than the investigation")
    policy_ref = SourcePolicyRef(
        policy_id=row["source_policy_id"], version=row["source_policy_version"]
    )
    family = None
    if hosted_profile is not None:
        if hosted_profile.policy.ref != policy_ref or not hosted_profile.accepts_page(
            report.submitted_url
        ):
            raise ValueError("not a page the investigation's source profile accepts")
    else:
        family = family_for_policy(policy_ref)
        if family is None or not contributable(family, report.submitted_url):
            raise ValueError(
                "not a registered in-policy HTML document of the investigation's family"
            )
    fingerprint = (
        report.payload_fingerprint()
        if evidence_request_id is None
        else hashlib.sha256(
            f"{report.payload_fingerprint()}:{evidence_request_id}".encode()
        ).hexdigest()
    )
    if invitation is not None:
        existing = conn.execute(
            """SELECT c.id, c.payload_fingerprint, c.accepted_revision, r.id AS receipt_id
               FROM contributions c JOIN receipts r ON r.report_id = c.report_id
               WHERE c.investigation_id = %s AND c.invitation_id = %s AND c.idempotency_key = %s""",
            (investigation_id, invitation.id, report.idempotency_key),
        ).fetchone()
        if existing is not None:
            if existing["payload_fingerprint"] != fingerprint:
                raise IdempotencyConflict
            return ContributionAccepted(
                contribution_id=existing["id"],
                investigation_id=investigation_id,
                accepted_revision=existing["accepted_revision"],
                receipt_id=existing["receipt_id"],
                private_token=receipt_token(existing["receipt_id"], signing_key),
            )
    elif citizen_principal_id is not None:
        existing = conn.execute(
            """SELECT c.id, c.payload_fingerprint, c.accepted_revision, r.id AS receipt_id
               FROM contributions c JOIN receipts r ON r.report_id = c.report_id
               WHERE c.investigation_id = %s AND c.contributor_principal_id = %s
                 AND c.idempotency_key = %s AND c.attribution_kind = 'citizen'""",
            (investigation_id, citizen_principal_id, report.idempotency_key),
        ).fetchone()
        if existing is not None:
            if existing["payload_fingerprint"] != fingerprint:
                raise IdempotencyConflict
            return ContributionAccepted(
                contribution_id=existing["id"],
                investigation_id=investigation_id,
                accepted_revision=existing["accepted_revision"],
                receipt_id=existing["receipt_id"],
                private_token=receipt_token(existing["receipt_id"], signing_key),
            )
    if admit is not None:
        admit()
    # Namespaced key: ':' is outside the public key alphabet, so it can't collide with the key of
    # a first report, and the same client key can be reused in another investigation.
    if invitation is not None:
        scope = f"{investigation_id}:{invitation.id}:{report.idempotency_key}"
        key = "invited:" + hashlib.sha256(scope.encode()).hexdigest()
    elif citizen_principal_id is not None:
        scope = f"{investigation_id}:{citizen_principal_id}:{report.idempotency_key}"
        key = "citizen:" + hashlib.sha256(scope.encode()).hexdigest()
    else:
        scope = f"{investigation_id}:{report.idempotency_key}"
        key = "contribution:" + hashlib.sha256(scope.encode()).hexdigest()
    report_id, job_id, receipt_id = uuid4(), uuid4(), uuid4()
    inserted = conn.execute(
        """INSERT INTO reports (id, collection_id, idempotency_key, payload_fingerprint, submission)
           VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (collection_id, idempotency_key) DO NOTHING RETURNING id""",
        (
            report_id,
            report.collection_id,
            key,
            fingerprint,
            Jsonb(report.model_dump(mode="json")),
        ),
    ).fetchone()
    if inserted is None:
        if invitation is not None or citizen_principal_id is not None:
            raise IdempotencyConflict
        receipt_id = _existing_receipt(
            conn,
            report.collection_id,
            key,
            report,
            attribution,
            expected_fingerprint=fingerprint,
        )
        return ReportAccepted(
            receipt_id=receipt_id, private_token=receipt_token(receipt_id, signing_key)
        )
    contribution_id = uuid4()
    revision = conn.execute(
        "UPDATE investigations SET revision = revision + 1 WHERE id = %s RETURNING revision",
        (investigation_id,),
    ).fetchone()["revision"]
    if invitation is not None:
        conn.execute(
            """INSERT INTO contributions (id, investigation_id, report_id, invitation_id,
                   attribution_kind, contributor_principal_id, attributed_by_principal_id,
                   attributed_at, idempotency_key, payload_fingerprint, accepted_revision,
                   evidence_request_id)
               VALUES (%s, %s, %s, %s, 'invitation', %s, %s, clock_timestamp(), %s, %s, %s, %s)""",
            (
                contribution_id,
                investigation_id,
                report_id,
                invitation.id,
                invitation.recipient_id,
                invitation.issuer_id,
                report.idempotency_key,
                fingerprint,
                revision,
                evidence_request_id,
            ),
        )
    elif citizen_principal_id is not None:
        conn.execute(
            """INSERT INTO contributions (id, investigation_id, report_id, invitation_id,
                   attribution_kind, contributor_principal_id, attributed_by_principal_id,
                   attributed_at, idempotency_key, payload_fingerprint, accepted_revision,
                   evidence_request_id)
               VALUES (%s, %s, %s, NULL, 'citizen', %s, %s, clock_timestamp(), %s, %s, %s, %s)""",
            (
                contribution_id,
                investigation_id,
                report_id,
                citizen_principal_id,
                citizen_principal_id,
                report.idempotency_key,
                fingerprint,
                revision,
                evidence_request_id,
            ),
        )
    else:
        _insert_contribution(
            conn, contribution_id, investigation_id, report_id, attribution, evidence_request_id
        )
    if hosted_profile is not None:
        request = hosted_profile.contribution_request(
            str(job_id), str(investigation_id), report.submitted_url
        )
    else:
        request = contribution_request(
            str(job_id), str(investigation_id), report.submitted_url, family
        )
    conn.execute(
        """INSERT INTO investigation_jobs
           (id, report_id, request, investigation_id, contribution_id, kind)
           VALUES (%s, %s, %s, %s, %s, 'contribution')""",
        (
            job_id,
            report_id,
            Jsonb(request.model_dump(mode="json")),
            investigation_id,
            contribution_id,
        ),
    )
    conn.execute(
        "INSERT INTO receipts (id, report_id, job_id, token_digest) VALUES (%s, %s, %s, %s)",
        (receipt_id, report_id, job_id, token_digest(receipt_token(receipt_id, signing_key))),
    )
    _wake_reassembly(conn, investigation_id)
    private_token = receipt_token(receipt_id, signing_key)
    if invitation is None and citizen_principal_id is None:
        return ReportAccepted(receipt_id=receipt_id, private_token=private_token)
    return ContributionAccepted(
        receipt_id=receipt_id,
        private_token=private_token,
        investigation_id=investigation_id,
        contribution_id=contribution_id,
        accepted_revision=revision,
    )


def request_reassembly(conn: psycopg.Connection, investigation_id, expected_revision: int) -> int:
    """#18 hook: an accepted correction moves the revision once and wakes reassembly.

    The caller holds the investigation lock (``FOR UPDATE``) and owns the transaction: this never
    commits, so the correction event and the queue change commit or roll back together. Returns
    the new revision; raises StaleRevision if the revision is not ``expected_revision``.
    """
    row = conn.execute(
        """UPDATE investigations SET revision = revision + 1
           WHERE id = %s AND revision = %s RETURNING revision""",
        (investigation_id, expected_revision),
    ).fetchone()
    if row is None:
        raise StaleRevision
    _wake_reassembly(conn, investigation_id)
    return row["revision"]


@dataclass(frozen=True)
class AppliedAttributions:
    """Who supplied the evidence of the investigation's applied job (same shape as #43 expects)."""

    investigation_id: UUID
    applied_job_id: UUID
    contribution_ids: frozenset[UUID]
    # Every principal that supplied, or may have supplied, each artifact version; None =
    # anonymous (unknown). For an invitation this is the named recipient and the issuer.
    artifact_contributors: dict[str, frozenset[UUID | None]]


def load_attributions(
    conn: psycopg.Connection, investigation_id, applied_job_id
) -> AppliedAttributions:
    """#18 hook: the attribution of every input of ``applied_job_id``, from its frozen manifest.

    Covers unchanged reruns too: applied_job_id moves on every reassembly, version or not.
    Raises LookupError if the job is not a job of that investigation.
    """
    row = conn.execute(
        """SELECT contribution_id, assembly_manifest FROM investigation_jobs
           WHERE id = %s AND investigation_id = %s""",
        (applied_job_id, investigation_id),
    ).fetchone()
    if row is None:
        raise LookupError("not a job of this investigation")
    manifest = row["assembly_manifest"]
    if manifest is None:
        # Applied before reassembly existed (backfill or 38a): its own contribution and pages.
        contribution = conn.execute(
            "SELECT id, contributor_principal_id FROM contributions WHERE id = %s",
            (row["contribution_id"],),
        ).fetchone()
        versions = conn.execute(
            "SELECT DISTINCT version_id FROM run_artifacts WHERE job_id = %s", (applied_job_id,)
        ).fetchall()
        supplier = frozenset({contribution["contributor_principal_id"]})
        return AppliedAttributions(
            investigation_id,
            applied_job_id,
            frozenset({contribution["id"]}),
            {v["version_id"]: supplier for v in versions},
        )
    suppliers = {
        version_id: {UUID(p) if p else None for p in entry["contributor_principal_ids"]}
        for version_id, entry in manifest["artifacts"].items()
    }
    # The recipient of an invitation is only who the issuer named. The token is handed to the
    # issuer, and nothing shows who used it, so the issuer may have supplied the page too. Read
    # from the contribution entries, which every manifest has, so older manifests get this too.
    for contribution in manifest["contributions"]:
        attribution = contribution["attribution"]
        if attribution["kind"] == "invitation":
            issuer = UUID(attribution["attributed_by_principal_id"])
            for version_id in contribution["artifact_version_ids"]:
                suppliers.setdefault(version_id, set()).add(issuer)
    return AppliedAttributions(
        investigation_id,
        applied_job_id,
        frozenset(UUID(c["contribution_id"]) for c in manifest["contributions"]),
        {version_id: frozenset(principals) for version_id, principals in suppliers.items()},
    )
