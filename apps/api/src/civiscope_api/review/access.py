"""Invitation writes and private reads over the investigation store."""

import hmac
import re
from datetime import datetime
from secrets import token_urlsafe
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, ValidationError

from civiscope_api import checkpoint_store
from civiscope_api.contracts import ArtifactVersion, MachineInvestigationVersion, ReportSubmission
from civiscope_api.contracts.common import ContractModel, HttpUrlStr
from civiscope_api.gaps.contracts import GapState, RequestId
from civiscope_api.gaps.store import read_current_requests
from civiscope_api.hosted import admission, audit
from civiscope_api.hosted.enrollment import EnrolledCaller
from civiscope_api.hosted.sources import profile_for_collection
from civiscope_api.receipts import token_digest
from civiscope_api.review.contracts import IdempotencyKey
from civiscope_api.review.store import (
    Credential,
    ReviewError,
    authorize_scope,
    is_hosted,
    require_principal,
    validated_version,
)
from civiscope_api.settings import Settings


class InvitationRequest(ContractModel):
    invitation_id: UUID
    # Required: without a named contributor, every page the token submits gets an unknown
    # supplier, and the self-review check then refuses review of those pages for good.
    recipient_principal_id: UUID
    expires_in_seconds: Annotated[int, Field(strict=True, ge=60, le=86400)] = 86400
    evidence_request_id: RequestId | None = None


class InvitationIssued(ContractModel):
    invitation_id: UUID
    investigation_id: UUID
    token: str
    permission: Literal["contribution:create"] = "contribution:create"
    expires_at: datetime
    evidence_request_id: RequestId | None = None


class ContributionRequest(ContractModel):
    submitted_url: HttpUrlStr
    note: Annotated[str, StringConstraints(max_length=2000)] | None = None
    idempotency_key: IdempotencyKey
    evidence_request_id: RequestId | None = None


class RelationshipRef(ContractModel):
    relationship_id: str
    content_fingerprint: str
    relationship_index: int


class VersionRecord(ContractModel):
    version_record_id: UUID
    investigation_id: UUID
    sequence: int
    machine_version_id: str
    previous_version_record_id: UUID | None
    input_revision: int
    created_at: datetime
    version: MachineInvestigationVersion
    relationship_refs: list[RelationshipRef]


class VersionHistory(ContractModel):
    items: list[VersionRecord]
    next_after_sequence: int | None


class InvestigationState(ContractModel):
    investigation_id: UUID
    revision: int
    applied_revision: int
    update_pending: bool
    current_version: VersionRecord | None
    active_correction_ids: list[UUID]
    endorsements: tuple[()] = ()


class CitizenInvestigationState(InvestigationState):
    title: str | None = None
    created_by: dict[str, str] | None = None
    locked: bool = False
    lock_action_id: UUID | None = None
    following: bool = False


# Any of these makes a principal a reviewer or a manager of the investigation. Such a principal
# can't be the contributor an invitation names: the issuer would record it as the supplier of
# pages it never saw, and the self-review check would then bar it from reviewing them.
INVITATION_REFUSED = "Invitation is not usable"
REVIEW_OR_MANAGE_PERMISSIONS = ("correction:write", "endorsement:write", "invitation:manage")


def _contributor_only(conn, recipient_id: UUID, investigation: dict) -> bool:
    """True if the recipient is an enabled verified human with no review or management grant on
    this investigation or its collection. Checked at issue and again at each use, so a grant
    added later stops the invitation like a lost issuer authority does.
    """
    recipient = conn.execute(
        """SELECT id FROM principals WHERE id = %s AND enabled AND identity_verified
           AND kind = 'human' FOR SHARE""",
        (recipient_id,),
    ).fetchone()
    if recipient is None:
        return False
    grant = conn.execute(
        """SELECT permission FROM principal_permissions WHERE principal_id = %s
           AND (investigation_id = %s OR collection_id = %s) AND permission = ANY(%s)
           FOR SHARE""",
        (
            recipient_id,
            investigation["id"],
            investigation["collection_id"],
            list(REVIEW_OR_MANAGE_PERMISSIONS),
        ),
    ).fetchone()
    return grant is None


def issue_invitation(
    settings: Settings, token: Credential, investigation_id: UUID, body: InvitationRequest
):
    with checkpoint_store.connection(settings) as conn:
        investigation, manager, _ = authorize_scope(
            conn, token, investigation_id, permission="invitation:manage"
        )
        if not _contributor_only(conn, body.recipient_principal_id, investigation):
            raise ReviewError(422, "Invitation recipient is unavailable")
        if body.evidence_request_id is not None:
            current_requests, _, _ = read_current_requests(
                conn, investigation_id, include_claims=settings.claim_evidence_requests
            )
            target_request = (
                current_requests.get(body.evidence_request_id)
                if current_requests is not None and current_requests.state == "available"
                else None
            )
            if target_request is None or target_request.gap.state is GapState.RESOLVED:
                raise ReviewError(422, "Evidence request is not open in this investigation")

        secret = "inv_" + token_urlsafe(32)
        row = conn.execute(
            """INSERT INTO invitation_capabilities
                   (id, investigation_id, issued_by_principal_id, recipient_principal_id,
                    token_digest, created_at, expires_at, evidence_request_id)
               SELECT %s, %s, %s, %s, %s, t, t + %s * interval '1 second', %s
               FROM (SELECT clock_timestamp() AS t) now
               ON CONFLICT (id) DO NOTHING RETURNING expires_at""",
            (
                body.invitation_id,
                investigation_id,
                manager["id"],
                body.recipient_principal_id,
                token_digest(secret),
                body.expires_in_seconds,
                body.evidence_request_id,
            ),
        ).fetchone()
        if row is None:
            raise ReviewError(409, "Invitation ID already used")
        if is_hosted(token):
            audit.record(
                conn,
                "invitation.issued",
                actor_principal_id=manager["id"],
                investigation_id=investigation_id,
                object_id=body.invitation_id,
                detail={"bound_to_request": body.evidence_request_id is not None},
            )
        return InvitationIssued(
            invitation_id=body.invitation_id,
            investigation_id=investigation_id,
            token=secret,
            expires_at=row["expires_at"],
            evidence_request_id=body.evidence_request_id,
        )


def revoke_invitation(
    settings: Settings, token: Credential, investigation_id: UUID, invitation_id: UUID
):
    with checkpoint_store.connection(settings) as conn:
        _, manager, _ = authorize_scope(
            conn, token, investigation_id, permission="invitation:manage"
        )
        row = conn.execute(
            """SELECT revoked_at FROM invitation_capabilities
               WHERE investigation_id = %s AND id = %s FOR UPDATE""",
            (investigation_id, invitation_id),
        ).fetchone()
        if row is None:
            raise ReviewError(404, "Resource not found")
        if row["revoked_at"] is not None:
            return  # already revoked: still 204, nothing new to record
        conn.execute(
            """UPDATE invitation_capabilities SET revoked_at = clock_timestamp()
               WHERE investigation_id = %s AND id = %s""",
            (investigation_id, invitation_id),
        )
        if is_hosted(token):
            audit.record(
                conn,
                "invitation.revoked",
                actor_principal_id=manager["id"],
                investigation_id=investigation_id,
                object_id=invitation_id,
            )


ISSUER_PERMISSIONS = frozenset({"investigation:read", "invitation:manage"})

# Enough for every registered page of the bootstrap family once. Without a bound, one token kept
# submitting until it expired, and while any contribution is collecting the investigation is not
# republished and every correction gets 409.
MAX_CONTRIBUTIONS_PER_INVITATION = 8


def _used_up(conn, invitation_id: UUID, investigation_id: UUID, idempotency_key: str) -> bool:
    """True once the invitation has all its contributions and this key is not one of them, so a
    retry of an accepted key still gets its original answer. The caller holds the invitation row
    lock: two uses can't both take the last place.
    """
    used = conn.execute(
        """SELECT count(*) AS n, coalesce(bool_or(idempotency_key = %s), false) AS replay
           FROM contributions WHERE investigation_id = %s AND invitation_id = %s""",
        (idempotency_key, investigation_id, invitation_id),
    ).fetchone()
    return used["n"] >= MAX_CONTRIBUTIONS_PER_INVITATION and not used["replay"]


def _issuer_still_authorized(conn, issuer_id: UUID, investigation: dict) -> bool:
    """An invitation never outlives its issuer's authority: the issuer must still be able to
    issue it now (enabled verified human with read and management on this investigation).

    Locks the principal and grant rows like authorize_scope, after the investigation, so a
    revocation committed first is always seen. Contributions already accepted are not touched.
    """
    issuer = conn.execute(
        """SELECT id FROM principals WHERE id = %s AND enabled AND identity_verified
           AND kind = 'human' FOR SHARE""",
        (issuer_id,),
    ).fetchone()
    if issuer is None:
        return False
    granted = {
        row["permission"]
        for row in conn.execute(
            """SELECT permission FROM principal_permissions WHERE principal_id = %s
               AND (investigation_id = %s OR collection_id = %s) FOR SHARE""",
            (issuer_id, investigation["id"], investigation["collection_id"]),
        )
    }
    return granted >= ISSUER_PERMISSIONS


def submit_contribution(
    settings: Settings,
    token: str | None,
    investigation_id: UUID,
    body: ContributionRequest,
    *,
    caller: EnrolledCaller | None = None,
) -> checkpoint_store.ContributionAccepted:
    """``token`` is the invitation secret. In hosted mode the caller's verified identity comes
    with it and must be the invitation's named recipient."""

    def refused() -> ReviewError:
        # Hosted: the caller is signed in, so a bad invitation must not look like a bad sign-in
        # (401 makes the web app ask for sign-in again). One 403 for every reason, so a stolen,
        # revoked, expired, used-up or foreign invitation tells its holder nothing.
        if caller is not None:
            return ReviewError(403, INVITATION_REFUSED)
        return ReviewError(401, "Valid invitation required")

    with checkpoint_store.connection(settings) as conn:
        caller_principal = None
        if caller is not None:
            # Before any row lock of this transaction, see hosted/admission.py.
            admission.lock(conn)
            caller_principal = require_principal(conn, caller)
            if token is None or not re.fullmatch(r"inv_[A-Za-z0-9_-]{43}", token):
                raise refused()
        elif token is None or not re.fullmatch(r"inv_[A-Za-z0-9_-]{43}", token):
            require_principal(conn, token or "")
            raise ReviewError(403, "Invitation credential required")
        digest = token_digest(token)
        invitation = conn.execute(
            """SELECT id, investigation_id, token_digest FROM invitation_capabilities
               WHERE token_digest = %s AND revoked_at IS NULL AND expires_at > clock_timestamp()""",
            (digest,),
        ).fetchone()
        expected = invitation["token_digest"] if invitation else "0" * 64
        if not hmac.compare_digest(digest, expected) or invitation is None:
            raise refused()
        if invitation["investigation_id"] != investigation_id:
            if caller is not None:
                raise refused()
            raise ReviewError(404, "Resource not found")

        investigation = conn.execute(
            """SELECT id, collection_id, current_version_record_id
               FROM investigations WHERE id = %s FOR UPDATE""",
            (investigation_id,),
        ).fetchone()
        if caller is not None:
            # Load the caller AGAIN, locked, now that the investigation is: the same order as
            # authorize_principal_scope. An unbind, cut-off or disable that committed while this
            # request waited is seen here, and a later one waits until this write commits.
            caller_principal = require_principal(conn, caller, lock=True)
        invitation = conn.execute(
            """SELECT * FROM invitation_capabilities WHERE id = %s AND investigation_id = %s
               FOR UPDATE""",
            (invitation["id"], investigation_id),
        ).fetchone()
        if (
            invitation is None
            or invitation["revoked_at"] is not None
            or invitation["expires_at"]
            <= conn.execute("SELECT clock_timestamp() AS now").fetchone()["now"]
        ):
            raise refused()
        recipient = invitation["recipient_principal_id"]
        # A recipient-less row can only predate the required recipient; it stays unusable.
        if recipient is None or not _contributor_only(conn, recipient, investigation):
            raise refused()
        # A hosted invitation is only usable by the person it names, signed in as themselves.
        if caller_principal is not None and caller_principal["id"] != recipient:
            raise refused()
        if not _issuer_still_authorized(conn, invitation["issued_by_principal_id"], investigation):
            raise refused()
        if _used_up(conn, invitation["id"], investigation_id, body.idempotency_key):
            raise refused()
        # Request addressing is authorized by the invitation itself (bound by the manager at
        # issue time), NEVER by probing the live investigation state with an invitation token.
        bound_request_id = invitation["evidence_request_id"]
        if body.evidence_request_id is not None:
            if bound_request_id is None or body.evidence_request_id != bound_request_id:
                raise ReviewError(422, "Contribution request does not match invitation")
            addressed_request_id: str | None = body.evidence_request_id
        else:
            addressed_request_id = bound_request_id
        report = ReportSubmission(
            collection_id=investigation["collection_id"],
            submitted_url=body.submitted_url,
            contributor={"session_ref": "invited", "note": body.note},
            idempotency_key=body.idempotency_key,
        )
        assert settings.receipt_signing_key is not None
        profile, admit = None, None
        if caller_principal is not None:
            profile = profile_for_collection(settings, investigation["collection_id"])
            if profile is None:
                raise ReviewError(422, "URL is outside the investigation's source policy")

            def admit():
                admission.admit_contribution(
                    conn, settings, caller_principal["id"], investigation_id
                )

        try:
            accepted = checkpoint_store.contribute(
                conn,
                investigation_id,
                report,
                settings.receipt_signing_key.get_secret_value(),
                invitation=checkpoint_store.ContributionInvitation(
                    invitation["id"], recipient, invitation["issued_by_principal_id"]
                ),
                evidence_request_id=addressed_request_id,
                hosted_profile=profile,
                admit=admit,
            )
        except checkpoint_store.IdempotencyConflict:
            raise ReviewError(409, "Idempotency key payload conflict") from None
        except admission.AdmissionRefused:
            raise ReviewError(429, admission.REFUSED_DETAIL) from None
        except ValueError:
            raise ReviewError(422, "URL is outside the investigation's source policy") from None
        assert isinstance(accepted, checkpoint_store.ContributionAccepted)
        if caller_principal is not None and not audit.recorded(conn, accepted.contribution_id):
            audit.record(
                conn,
                "contribution.accepted",
                actor_principal_id=caller_principal["id"],
                investigation_id=investigation_id,
                object_id=accepted.contribution_id,
                detail={
                    "invitation_id": str(invitation["id"]),
                    "addresses_request": addressed_request_id is not None,
                },
            )
        return accepted


def submit_open_contribution(
    settings: Settings,
    caller: Credential,
    investigation_id: UUID,
    body: ContributionRequest,
) -> checkpoint_store.ContributionAccepted:
    """Open-platform contribution without an invitation header."""
    import hashlib

    from civiscope_api.citizen import controls
    from civiscope_api.receipts import receipt_token

    assert settings.receipt_signing_key is not None
    signing_key = settings.receipt_signing_key.get_secret_value()
    with checkpoint_store.connection(settings) as conn:
        # Lock order: admission -> investigation -> caller -> controls.
        admission.lock(conn)
        investigation, principal, _ = authorize_scope(
            conn, caller, investigation_id, permission="contribution:write"
        )
        report = ReportSubmission(
            collection_id=investigation["collection_id"],
            submitted_url=body.submitted_url,
            contributor={"session_ref": "citizen", "note": body.note},
            idempotency_key=body.idempotency_key,
        )
        fingerprint = (
            report.payload_fingerprint()
            if body.evidence_request_id is None
            else hashlib.sha256(
                f"{report.payload_fingerprint()}:{body.evidence_request_id}".encode()
            ).hexdigest()
        )
        replay = conn.execute(
            """SELECT c.id, c.payload_fingerprint, c.accepted_revision, r.id AS receipt_id
               FROM contributions c JOIN receipts r ON r.report_id = c.report_id
               WHERE c.investigation_id = %s AND c.contributor_principal_id = %s
                 AND c.idempotency_key = %s AND c.attribution_kind = 'citizen'""",
            (investigation_id, principal["id"], body.idempotency_key),
        ).fetchone()
        if replay is not None:
            if replay["payload_fingerprint"] != fingerprint:
                raise ReviewError(409, "Idempotency key payload conflict")
            return checkpoint_store.ContributionAccepted(
                contribution_id=replay["id"],
                investigation_id=investigation_id,
                accepted_revision=replay["accepted_revision"],
                receipt_id=replay["receipt_id"],
                private_token=receipt_token(replay["receipt_id"], signing_key),
            )
        controls.require_enabled(conn, settings, "contributions")
        profile = profile_for_collection(settings, investigation["collection_id"])
        if profile is None or not profile.accepts_page(body.submitted_url):
            raise ReviewError(422, "URL is outside the collection's source profile")
        if body.evidence_request_id is not None:
            current_requests, _, _ = read_current_requests(
                conn, investigation_id, include_claims=settings.claim_evidence_requests
            )
            target_request = (
                current_requests.get(body.evidence_request_id)
                if current_requests is not None and current_requests.state == "available"
                else None
            )
            if target_request is None or target_request.gap.state is not GapState.OPEN:
                raise ReviewError(409, "Evidence request is not open")
        try:
            accepted = checkpoint_store.contribute(
                conn,
                investigation_id,
                report,
                signing_key,
                citizen_principal_id=principal["id"],
                evidence_request_id=body.evidence_request_id,
                hosted_profile=profile,
                admit=lambda: admission.admit_open_contribution(
                    conn, settings, principal, investigation_id
                ),
            )
        except checkpoint_store.IdempotencyConflict:
            raise ReviewError(409, "Idempotency key payload conflict") from None
        except admission.AdmissionRefused:
            raise ReviewError(429, admission.REFUSED_DETAIL) from None
        except ValueError:
            raise ReviewError(422, "URL is outside the collection's source profile") from None
        assert isinstance(accepted, checkpoint_store.ContributionAccepted)
        if not audit.recorded(conn, accepted.contribution_id):
            audit.record(
                conn,
                "contribution.accepted",
                actor_principal_id=principal["id"],
                investigation_id=investigation_id,
                object_id=accepted.contribution_id,
                detail={
                    "attribution_kind": "citizen",
                    "addresses_request": body.evidence_request_id is not None,
                },
            )
        return accepted


def _version_record(row: dict, investigation_id: UUID) -> VersionRecord:
    version = validated_version(row, investigation_id)
    return VersionRecord(
        version_record_id=row["version_record_id"],
        investigation_id=investigation_id,
        sequence=row["sequence"],
        machine_version_id=row["machine_version_id"],
        previous_version_record_id=row["previous_version_record_id"],
        input_revision=row["input_revision"],
        created_at=row["created_at"],
        version=version,
        relationship_refs=[
            RelationshipRef(
                relationship_id=relationship.relationship_id,
                content_fingerprint=relationship.content_fingerprint,
                relationship_index=index,
            )
            for index, relationship in enumerate(version.relationships)
        ],
    )


def _stored_record(conn, investigation_id: UUID, version_record_id: UUID) -> dict:
    row = conn.execute(
        "SELECT * FROM machine_versions WHERE investigation_id = %s AND version_record_id = %s",
        (investigation_id, version_record_id),
    ).fetchone()
    if row is None:
        raise ReviewError(404, "Resource not found")
    return row


def read_state(
    settings: Settings, token: Credential, investigation_id: UUID
) -> InvestigationState | CitizenInvestigationState:
    open_mode = settings.hosted_api_enabled and settings.hosted_participation == "open"
    with checkpoint_store.connection(settings) as conn:
        investigation, principal, _ = authorize_scope(conn, token, investigation_id)
        pointer = investigation["current_version_record_id"]
        row = _stored_record(conn, investigation_id, pointer) if pointer is not None else None
        active = [
            event["id"]
            for event in conn.execute(
                """SELECT c.id FROM corrections c WHERE c.investigation_id = %s
                   AND c.action IN ('reject', 'supersede')
                   AND NOT EXISTS (SELECT 1 FROM corrections s WHERE s.prior_correction_id = c.id)
                   ORDER BY c.accepted_revision, c.id""",
                (investigation_id,),
            )
        ]
        if open_mode:
            from civiscope_api.citizen import handles, policy

            hidden = policy.hidden_ids(conn, "correction", active)
            active = [cid for cid in active if cid not in hidden]
            topic = conn.execute(
                "SELECT title, created_by FROM investigation_topics WHERE investigation_id = %s",
                (investigation_id,),
            ).fetchone()
            locked = policy.content_state(conn, "investigation", investigation_id).locked
            lock_action_id = None
            if locked:
                lock_row = conn.execute(
                    """SELECT id, action FROM moderation_actions
                       WHERE target_kind = 'investigation' AND target_id = %s
                         AND action IN ('lock', 'unlock')
                       ORDER BY created_at DESC, id DESC
                       LIMIT 1""",
                    (investigation_id,),
                ).fetchone()
                if lock_row is not None and lock_row["action"] == "lock":
                    lock_action_id = lock_row["id"]
            following = (
                conn.execute(
                    """SELECT 1 FROM investigation_follows
                       WHERE principal_id = %s AND investigation_id = %s""",
                    (principal["id"], investigation_id),
                ).fetchone()
                is not None
            )
            return CitizenInvestigationState(
                investigation_id=investigation_id,
                revision=investigation["revision"],
                applied_revision=investigation["applied_revision"],
                update_pending=investigation["revision"] != investigation["applied_revision"],
                current_version=_version_record(row, investigation_id) if row is not None else None,
                active_correction_ids=active,
                title=topic["title"] if topic else None,
                created_by=handles.author(conn, topic["created_by"]) if topic else None,
                locked=locked,
                lock_action_id=lock_action_id,
                following=following,
            )
        return InvestigationState(
            investigation_id=investigation_id,
            revision=investigation["revision"],
            applied_revision=investigation["applied_revision"],
            update_pending=investigation["revision"] != investigation["applied_revision"],
            current_version=_version_record(row, investigation_id) if row is not None else None,
            active_correction_ids=active,
        )


def read_history(
    settings: Settings, token: Credential, investigation_id: UUID, after_sequence: int, limit: int
) -> VersionHistory:
    with checkpoint_store.connection(settings) as conn:
        authorize_scope(conn, token, investigation_id)
        rows = conn.execute(
            """SELECT * FROM machine_versions WHERE investigation_id = %s AND sequence > %s
               ORDER BY sequence LIMIT %s""",
            (investigation_id, after_sequence, limit + 1),
        ).fetchall()
        return VersionHistory(
            items=[_version_record(row, investigation_id) for row in rows[:limit]],
            next_after_sequence=rows[limit - 1]["sequence"] if len(rows) > limit else None,
        )


def read_version(
    settings: Settings, token: Credential, investigation_id: UUID, version_record_id: UUID
) -> VersionRecord:
    with checkpoint_store.connection(settings) as conn:
        authorize_scope(conn, token, investigation_id)
        return _version_record(
            _stored_record(conn, investigation_id, version_record_id), investigation_id
        )


def read_artifact(
    settings: Settings,
    token: Credential,
    investigation_id: UUID,
    version_record_id: UUID,
    version_id: str,
) -> ArtifactVersion:
    with checkpoint_store.connection(settings) as conn:
        authorize_scope(conn, token, investigation_id)
        row = _stored_record(conn, investigation_id, version_record_id)
        version = validated_version(row, investigation_id)
        ref = next((a for a in version.artifacts if a.version_id == version_id), None)
        if ref is None:
            raise ReviewError(404, "Resource not found")
        # Each publication's run has the exact acquisition provenance used in its assembly.
        stored = conn.execute(
            """SELECT jsonb_path_query_first(j.result, '$.artifacts[*] ? (@.version_id == $v)',
                      jsonb_build_object('v', %s::text)) AS artifact
               FROM investigation_jobs j WHERE j.id = %s AND j.investigation_id = %s""",
            (version_id, row["job_id"], investigation_id),
        ).fetchone()
        if not stored or stored["artifact"] is None:
            raise ReviewError(503, "Stored evidence is unavailable")
        try:
            artifact = ArtifactVersion.model_validate(stored["artifact"])
        except ValidationError:
            raise ReviewError(503, "Stored evidence failed validation") from None
        if (
            artifact.version_id != ref.version_id
            or artifact.artifact_id != ref.artifact_id
            or artifact.text_digest != ref.text_digest
            or artifact.source_url != ref.source_url
        ):
            raise ReviewError(503, "Stored evidence failed validation")
        return artifact
