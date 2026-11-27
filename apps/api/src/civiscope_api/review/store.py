"""Correction transactions; #38 supplies attribution and queue operations on the same connection."""

import hmac
import re
from collections.abc import Callable
from typing import Literal, Protocol
from uuid import UUID, uuid4

import psycopg
from pydantic import ValidationError

from civiscope_api.checkpoint_store import ID_SCHEME, AppliedAttributions, connection
from civiscope_api.contracts import MachineInvestigationVersion
from civiscope_api.contracts.common import ContractModel, Identifier, UtcDatetime
from civiscope_api.hosted import admission, audit
from civiscope_api.receipts import token_digest
from civiscope_api.review.contracts import (
    Action,
    CorrectionAccepted,
    CorrectionEvent,
    CorrectionRequest,
    Reason,
    Revision,
)
from civiscope_api.settings import Settings


class AuthorHandle(ContractModel):
    handle: str


class CitizenCorrectionEvent(ContractModel):
    """Open-platform correction view: public handle instead of author_id, plus authority and
    disputed state. Citizen corrections are never authoritative findings."""

    correction_id: UUID
    investigation_id: UUID
    action: Action
    target_version_record_id: UUID
    relationship_id: Identifier
    prior_correction_id: UUID | None
    reason: Reason
    author: AuthorHandle
    authority: Literal["citizen", "admin_upheld"]
    disputed: bool
    created_at: UtcDatetime
    accepted_revision: Revision
    active: bool
    successor_id: UUID | None


class CitizenCorrectionAccepted(ContractModel):
    correction: CitizenCorrectionEvent
    update_pending: Literal[True] = True


def _open_mode(settings: Settings) -> bool:
    return settings.hosted_api_enabled and settings.hosted_participation == "open"


class CorrectionIntegration(Protocol):
    """Trusted #38 hooks. Never commit, open another connection or perform network work here."""

    def load_attributions(
        self, conn: psycopg.Connection, investigation_id: UUID, applied_job_id: UUID
    ) -> AppliedAttributions: ...

    def request_reassembly(
        self, conn: psycopg.Connection, investigation_id: UUID, expected_revision: int
    ) -> int: ...


class ReviewError(Exception):
    def __init__(self, status: int, detail: str):
        self.status = status
        self.detail = detail


EVENT_SELECT = """
    SELECT c.id AS correction_id, c.investigation_id, c.action, c.target_version_record_id,
           c.relationship_id, c.prior_correction_id, c.reason, c.author_id, c.created_at,
           c.accepted_revision, s.id AS successor_id,
           (s.id IS NULL AND c.action IN ('reject', 'supersede')) AS active
    FROM corrections c LEFT JOIN corrections s ON s.prior_correction_id = c.id
        AND s.investigation_id = c.investigation_id
"""


def active_rejection_events(conn: psycopg.Connection, investigation_id: UUID) -> dict[str, UUID]:
    """Read inside the investigation lock when snapshotting or changing active corrections."""
    return {
        row["relationship_id"]: row["id"]
        for row in conn.execute(
            """SELECT c.relationship_id, c.id FROM corrections c
               WHERE c.investigation_id = %s AND c.action IN ('reject', 'supersede')
                 AND NOT EXISTS (SELECT 1 FROM corrections s WHERE s.prior_correction_id = c.id)
            """,
            (investigation_id,),
        )
    }


def active_rejected_relationship_ids(conn: psycopg.Connection, investigation_id: UUID) -> set[str]:
    return set(active_rejection_events(conn, investigation_id))


class PrincipalLoader(Protocol):
    """A caller whose principal comes from somewhere else than a ``prn_`` token, like a hosted
    account bound by the operator (hosted/enrollment.py)."""

    def load(self, conn, lock: bool) -> dict: ...

    def authorize(
        self, conn, investigation_id: UUID, permission: str | None
    ) -> tuple[dict, dict, set[str]]: ...


Credential = str | PrincipalLoader


def is_hosted(token: Credential) -> bool:
    return not isinstance(token, str)


def require_principal(conn, token: Credential, *, lock: bool = False) -> dict:
    if is_hosted(token):
        return token.load(conn, lock)
    digest = token_digest(token)
    if re.fullmatch(r"prn_[A-Za-z0-9_-]{43}", token):
        row = conn.execute(
            "SELECT * FROM principals WHERE credential_digest = %s"
            + (" FOR SHARE" if lock else ""),
            (digest,),
        ).fetchone()
        expected = row["credential_digest"] if row else "0" * 64
        if hmac.compare_digest(digest, expected) and row and row["enabled"]:
            return row
    elif re.fullmatch(r"[0-9a-f]{64}", token):
        row = conn.execute(
            "SELECT token_digest FROM receipts WHERE token_digest = %s", (digest,)
        ).fetchone()
        if hmac.compare_digest(digest, row["token_digest"] if row else "0" * 64) and row:
            raise ReviewError(403, "Receipt credentials are read-only")
    elif re.fullmatch(r"inv_[A-Za-z0-9_-]{43}", token):
        row = conn.execute(
            """SELECT token_digest FROM invitation_capabilities WHERE token_digest = %s
               AND revoked_at IS NULL AND expires_at > clock_timestamp()""",
            (digest,),
        ).fetchone()
        if hmac.compare_digest(digest, row["token_digest"] if row else "0" * 64) and row:
            raise ReviewError(403, "Invitation credentials only allow contributions")
    raise ReviewError(401, "Valid bearer credential required")


def authorize_scope(
    conn, token: Credential, investigation_id: UUID, *, permission: str | None = None
) -> tuple[dict, dict, set[str]]:
    if is_hosted(token):
        return token.authorize(conn, investigation_id, permission)
    return authorize_principal_scope(
        conn,
        lambda lock: require_principal(conn, token, lock=lock),
        investigation_id,
        permission=permission,
    )


def authorize_principal_scope(
    conn,
    load_principal: Callable[[bool], dict],
    investigation_id: UUID,
    *,
    permission: str | None = None,
) -> tuple[dict, dict, set[str]]:
    """Apply the same investigation locks and grants to each trusted principal loader."""
    # Authenticate before resource lookup; acquire mutable authority locks AFTER the investigation.
    load_principal(False)
    investigation = conn.execute(
        "SELECT * FROM investigations WHERE id = %s"
        + (" FOR UPDATE" if permission else " FOR SHARE"),
        (investigation_id,),
    ).fetchone()
    if investigation is None:
        raise ReviewError(404, "Resource not found")
    principal = load_principal(True)
    permissions = {
        row["permission"]
        for row in conn.execute(
            """SELECT permission FROM principal_permissions WHERE principal_id = %s
               AND (investigation_id = %s OR collection_id = %s) FOR SHARE""",
            (principal["id"], investigation_id, investigation["collection_id"]),
        )
    }
    if "investigation:read" not in permissions:
        raise ReviewError(404, "Resource not found")
    if principal["kind"] != "human" or not principal["identity_verified"]:
        raise ReviewError(403, "Verified human identity required")
    if permission and permission not in permissions:
        raise ReviewError(403, "Operation permission required")
    return investigation, principal, permissions


def _event_row(conn, investigation_id: UUID, correction_id: UUID) -> dict:
    row = conn.execute(
        EVENT_SELECT + " WHERE c.investigation_id = %s AND c.id = %s",
        (investigation_id, correction_id),
    ).fetchone()
    if row is None:
        raise ReviewError(404, "Resource not found")
    return row


def _event(conn, investigation_id: UUID, correction_id: UUID) -> CorrectionEvent:
    return CorrectionEvent.model_validate(_event_row(conn, investigation_id, correction_id))


def _citizen_events(
    conn, rows: list[dict], *, include_hidden: bool = False
) -> list[CitizenCorrectionEvent]:
    """Project correction rows to open-platform DTOs with handles, authority and disputed state."""
    from civiscope_api.citizen import handles, policy

    if not rows:
        return []
    if include_hidden:
        visible = rows
    else:
        hidden = policy.hidden_ids(conn, "correction", [row["correction_id"] for row in rows])
        visible = [row for row in rows if row["correction_id"] not in hidden]
    if not visible:
        return []
    ids = [row["correction_id"] for row in visible]
    flags = {
        row["correction_id"]: (bool(row["disputed"]), bool(row["upheld"]))
        for row in conn.execute(
            """SELECT m.target_id AS correction_id,
                      bool_or(r.request_id IS NULL) AS disputed,
                      bool_or(r.outcome = 'upheld') AS upheld
               FROM moderation_requests m
               LEFT JOIN moderation_resolutions r ON r.request_id = m.id
               WHERE m.kind = 'dispute' AND m.target_kind = 'correction'
                 AND m.target_id = ANY(%s)
               GROUP BY m.target_id""",
            (ids,),
        ).fetchall()
    }
    handle_map = handles.handles(conn, [row["author_id"] for row in visible])
    events = []
    for row in visible:
        disputed, upheld = flags.get(row["correction_id"], (False, False))
        events.append(
            CitizenCorrectionEvent(
                correction_id=row["correction_id"],
                investigation_id=row["investigation_id"],
                action=row["action"],
                target_version_record_id=row["target_version_record_id"],
                relationship_id=row["relationship_id"],
                prior_correction_id=row["prior_correction_id"],
                reason=row["reason"],
                author=AuthorHandle(handle=handle_map[row["author_id"]]),
                authority="admin_upheld" if upheld else "citizen",
                disputed=disputed,
                created_at=row["created_at"],
                accepted_revision=row["accepted_revision"],
                active=row["active"],
                successor_id=row["successor_id"],
            )
        )
    return events


def _citizen_event(
    conn, investigation_id: UUID, correction_id: UUID, *, include_hidden: bool = False
) -> CitizenCorrectionEvent:
    from civiscope_api.citizen import policy

    row = _event_row(conn, investigation_id, correction_id)
    if not include_hidden and policy.content_state(conn, "correction", correction_id).hidden:
        raise ReviewError(404, "Resource not found")
    return _citizen_events(conn, [row], include_hidden=True)[0]


def validated_version(row: dict, investigation_id: UUID) -> MachineInvestigationVersion:
    try:
        version = MachineInvestigationVersion.model_validate(row["version"])
    except ValidationError:
        raise ReviewError(503, "Stored investigation failed validation") from None
    if (
        row.get("id_scheme", ID_SCHEME) != ID_SCHEME
        or version.investigation_id != str(investigation_id)
        or version.machine_version_id != row["machine_version_id"]
    ):
        raise ReviewError(503, "Stored investigation failed validation")
    return version


def _check_input_authority(
    conn, integration, investigation, principal_id, relationship, *, open_mode: bool = False
) -> None:
    applied_job_id = investigation["applied_job_id"]
    if applied_job_id is None:
        raise ReviewError(409, "Contribution attribution is not processed")
    attribution = integration.load_attributions(conn, investigation["id"], applied_job_id)
    contribution_ids = frozenset(
        row["id"]
        for row in conn.execute(
            "SELECT id FROM contributions WHERE investigation_id = %s", (investigation["id"],)
        )
    )
    if (
        attribution.investigation_id != investigation["id"]
        or attribution.applied_job_id != applied_job_id
        or attribution.contribution_ids != contribution_ids
    ):
        raise ReviewError(409, "Contribution attribution is not processed")
    authors: set[UUID] = set()
    for artifact_id in (relationship.source_version_id, relationship.target_version_id):
        supplied = attribution.artifact_contributors.get(artifact_id)
        if not supplied or None in supplied:
            raise ReviewError(403, "Affected input attribution is unknown")
        authors.update(supplied)
    if principal_id in authors:
        raise ReviewError(403, "Self-review is not permitted")
    if open_mode:
        # Closed or suspended authors keep their contributions; requiring active/verified would
        # freeze relationships involving them.
        known = conn.execute(
            "SELECT id FROM principals WHERE id = ANY(%s) AND kind = 'human'",
            (list(authors),),
        ).fetchall()
    else:
        known = conn.execute(
            "SELECT id FROM principals WHERE id = ANY(%s) AND kind = 'human' AND identity_verified",
            (list(authors),),
        ).fetchall()
    if {row["id"] for row in known} != authors:
        raise ReviewError(403, "Affected input attribution is unknown")


def submit_correction(
    settings: Settings,
    integration: CorrectionIntegration | None,
    token: Credential,
    investigation_id: UUID,
    request: CorrectionRequest,
) -> CorrectionAccepted | CitizenCorrectionAccepted:
    open_mode = _open_mode(settings)
    with connection(settings) as conn:
        if is_hosted(token):
            # Before any row lock of this transaction, see hosted/admission.py.
            admission.lock(conn)
        locked_admin_withdraw = False
        try:
            investigation, principal, permissions = authorize_scope(
                conn, token, investigation_id, permission="correction:write"
            )
        except ReviewError as error:
            if open_mode and error.status == 409 and request.action == "withdraw":
                try:
                    investigation, principal, permissions = authorize_scope(
                        conn, token, investigation_id, permission="admin:moderation"
                    )
                except ReviewError as admin_error:
                    if admin_error.status == 403:
                        raise error from None
                    raise
                locked_admin_withdraw = True
            else:
                raise
        replay = conn.execute(
            """SELECT id, payload_fingerprint FROM corrections WHERE investigation_id = %s
               AND author_id = %s AND idempotency_key = %s""",
            (investigation_id, principal["id"], request.idempotency_key),
        ).fetchone()
        if replay:
            if replay["payload_fingerprint"] != request.fingerprint():
                raise ReviewError(409, "Idempotency key payload conflict")
            if open_mode:
                return CitizenCorrectionAccepted(
                    correction=_citizen_event(
                        conn, investigation_id, replay["id"], include_hidden=True
                    )
                )
            return CorrectionAccepted(correction=_event(conn, investigation_id, replay["id"]))
        if integration is None:
            raise ReviewError(503, "Investigation persistence integration is not configured")

        prior = None
        admin_withdraw = False
        if request.action != "reject":
            prior = _event(conn, investigation_id, request.prior_correction_id)
            if open_mode:
                from civiscope_api.citizen import policy

                prior_hidden = policy.content_state(conn, "correction", prior.correction_id).hidden
                if request.action == "supersede":
                    if prior_hidden:
                        raise ReviewError(404, "Resource not found")
                    if principal["id"] != prior.author_id:
                        raise ReviewError(403, "Correction author or moderator required")
                else:
                    if (
                        principal["id"] == prior.author_id
                        and not locked_admin_withdraw
                        and not prior_hidden
                    ):
                        admin_withdraw = False
                        if "admin:moderation" in permissions:
                            try:
                                policy.require_recent_sign_in(
                                    token.identity, policy.ADMIN_WRITE_SIGN_IN_SECONDS
                                )
                                admin_withdraw = True
                            except ReviewError:
                                admin_withdraw = False
                    else:
                        try:
                            policy.require_admin(conn, token, "admin:moderation", write=True)
                        except ReviewError as err:
                            if err.detail == "Administrator access required":
                                if prior_hidden:
                                    raise ReviewError(404, "Resource not found") from None
                                raise ReviewError(
                                    403, "Correction author or moderator required"
                                ) from None
                            raise
                        admin_withdraw = True
            else:
                if principal["id"] != prior.author_id and "invitation:manage" not in permissions:
                    raise ReviewError(403, "Correction author or scoped manager required")

        if open_mode:
            if not admin_withdraw:
                from civiscope_api.citizen import controls

                controls.require_enabled(conn, settings, "corrections")
                try:
                    admission.admit_open_correction(conn, settings, principal, investigation_id)
                except admission.AdmissionRefused:
                    raise ReviewError(429, admission.REFUSED_DETAIL) from None
        elif is_hosted(token):
            try:
                admission.admit_correction(conn, settings, principal["id"], investigation_id)
            except admission.AdmissionRefused:
                raise ReviewError(429, admission.REFUSED_DETAIL) from None

        target = conn.execute(
            """SELECT * FROM machine_versions
               WHERE investigation_id = %s AND version_record_id = %s""",
            (investigation_id, request.target_version_record_id),
        ).fetchone()
        if target is None:
            raise ReviewError(404, "Resource not found")
        current = conn.execute(
            """SELECT * FROM machine_versions
               WHERE investigation_id = %s AND version_record_id = %s""",
            (investigation_id, investigation["current_version_record_id"]),
        ).fetchone()
        if (
            current is None
            or current["machine_version_id"] != request.expected_machine_version_id
            or investigation["revision"] != request.expected_revision
        ):
            raise ReviewError(409, "Stale investigation version")
        validated_version(current, investigation_id)
        version = validated_version(target, investigation_id)
        relationship = next(
            (r for r in version.relationships if r.relationship_id == request.relationship_id), None
        )
        if relationship is None:
            raise ReviewError(422, "Relationship is not present in target version")
        # GAP-3: a hosted reviewer can reject a machine suggestion, not a hyperlink or shared
        # text that was actually collected. The local demo keeps its documented behaviour until
        # the team decides.
        if (
            is_hosted(token)
            and request.action == "reject"
            and relationship.basis != "machine_inferred"
        ):
            raise ReviewError(422, "Only machine suggestions can be rejected")
        if request.action == "reject":
            if request.target_version_record_id != investigation["current_version_record_id"]:
                raise ReviewError(409, "Stale correction target")
            if request.relationship_id in active_rejected_relationship_ids(conn, investigation_id):
                raise ReviewError(409, "Relationship already rejected")
        else:
            assert prior is not None
            if not prior.active:
                raise ReviewError(409, "Correction already has a successor")
            if (
                prior.relationship_id != request.relationship_id
                or prior.target_version_record_id != request.target_version_record_id
            ):
                raise ReviewError(422, "Correction scope differs from prior event")
        _check_input_authority(
            conn, integration, investigation, principal["id"], relationship, open_mode=open_mode
        )
        revision = integration.request_reassembly(conn, investigation_id, investigation["revision"])
        stored_revision = conn.execute(
            "SELECT revision FROM investigations WHERE id = %s", (investigation_id,)
        ).fetchone()["revision"]
        if revision != investigation["revision"] + 1 or stored_revision != revision:
            raise ReviewError(503, "Reassembly integration failed validation")
        correction_id = uuid4()
        conn.execute(
            """INSERT INTO corrections (id, investigation_id, relationship_id,
               target_version_record_id, action, prior_correction_id, reason, author_id,
               accepted_revision, idempotency_key, payload_fingerprint)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (
                correction_id,
                investigation_id,
                request.relationship_id,
                request.target_version_record_id,
                request.action,
                request.prior_correction_id,
                request.reason,
                principal["id"],
                revision,
                request.idempotency_key,
                request.fingerprint(),
            ),
        )
        if is_hosted(token):
            audit.record(
                conn,
                "correction.accepted",
                actor_principal_id=principal["id"],
                investigation_id=investigation_id,
                object_id=correction_id,
                detail={"action": request.action, "accepted_revision": revision},
            )
        if open_mode:
            return CitizenCorrectionAccepted(
                correction=_citizen_event(
                    conn, investigation_id, correction_id, include_hidden=True
                )
            )
        return CorrectionAccepted(correction=_event(conn, investigation_id, correction_id))


def read_corrections(
    settings: Settings, token: Credential, investigation_id: UUID, *, state="active"
) -> list[CorrectionEvent] | list[CitizenCorrectionEvent]:
    with connection(settings) as conn:
        authorize_scope(conn, token, investigation_id)
        rows = conn.execute(
            EVENT_SELECT + " WHERE c.investigation_id = %s ORDER BY c.accepted_revision, c.id",
            (investigation_id,),
        ).fetchall()
        filtered = [row for row in rows if state == "all" or row["active"]]
        if _open_mode(settings):
            return _citizen_events(conn, filtered)
        return [CorrectionEvent.model_validate(row) for row in filtered]


def read_correction(
    settings: Settings, token: Credential, investigation_id: UUID, correction_id: UUID
) -> CorrectionEvent | CitizenCorrectionEvent:
    with connection(settings) as conn:
        authorize_scope(conn, token, investigation_id)
        if _open_mode(settings):
            return _citizen_event(conn, investigation_id, correction_id)
        return _event(conn, investigation_id, correction_id)
