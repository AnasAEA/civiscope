"""Operator enrollment for hosted mode: python -m civiscope_api.hosted.operator <command>.

Runs in the operator session over IAP with the operator database role, never in the API or the
worker. Each change and its audit row commit together. Accounts are named by their provider
subject (the Firebase UID), never by an e-mail address.
"""

import argparse
import sys
from uuid import UUID, uuid4

import psycopg

from civiscope_api.checkpoint_store import connection
from civiscope_api.hosted import audit
from civiscope_api.hosted.environment import DatabaseEnvironmentError, marked_environment
from civiscope_api.hosted.public_requests import REF, REQUEST_ID, new_ref
from civiscope_api.hosted.routes import ACTIONS
from civiscope_api.settings import get_settings

PERMISSIONS = tuple(ACTIONS)
# A change waits for the write in progress on the same row, and never longer than this: a stuck
# request must not hang the operator's unbind or disable.
LOCK_TIMEOUT = "5s"


class OperatorError(Exception):
    pass


def _issuer(settings) -> str:
    if settings.hosted_identity_project_id is None:
        raise OperatorError("HOSTED_IDENTITY_PROJECT_ID is required")
    return f"https://securetoken.google.com/{settings.hosted_identity_project_id}"


def mark_hosted(conn) -> None:
    """Mark a freshly migrated database as hosted, once. A database that ever ran the local demo
    keeps its development credentials, so it is refused."""
    if marked_environment(conn) is not None:
        raise OperatorError("this database is already marked")
    leftovers = conn.execute(
        """SELECT EXISTS (SELECT 1 FROM principals WHERE credential_digest IS NOT NULL)
               OR EXISTS (SELECT 1 FROM contributions
                          WHERE attribution_kind = 'development_bootstrap') AS found"""
    ).fetchone()["found"]
    if leftovers:
        raise OperatorError("this database holds development credentials; use a fresh one")
    conn.execute("INSERT INTO database_environment (environment) VALUES ('hosted')")
    audit.record(conn, "environment.marked")


def bind(conn, issuer: str, subject: str, label: str | None, verified: bool) -> UUID:
    """A new principal for one provider account. A binding is kept after unbind, so an unbound
    account stays retired and the same account cannot be bound again."""
    principal_id = uuid4()
    conn.execute(
        """INSERT INTO principals (id, kind, credential_digest, enabled, identity_verified)
           VALUES (%s, 'human', NULL, true, %s)""",
        (principal_id, verified),
    )
    row = conn.execute(
        """INSERT INTO principal_identities (issuer, subject, principal_id, label)
           VALUES (%s, %s, %s, %s) ON CONFLICT (issuer, subject) DO NOTHING RETURNING subject""",
        (issuer, subject, principal_id, label),
    ).fetchone()
    if row is None:
        raise OperatorError("this account already has a binding (unbound accounts stay retired)")
    audit.record(conn, "identity.bound", object_id=principal_id, detail={"verified": verified})
    return principal_id


def unbind(conn, issuer: str, subject: str) -> UUID:
    row = conn.execute(
        """UPDATE principal_identities SET revoked_at = clock_timestamp()
           WHERE issuer = %s AND subject = %s AND revoked_at IS NULL RETURNING principal_id""",
        (issuer, subject),
    ).fetchone()
    if row is None:
        raise OperatorError("no active binding for this account")
    audit.record(conn, "identity.unbound", object_id=row["principal_id"])
    return row["principal_id"]


def revoke_sessions(conn, issuer: str, subject: str, clear: bool = False) -> UUID:
    """Refuse every session signed in before now (the token's ``auth_time``). The person signs
    in again to continue. Revoke the provider's refresh tokens too, so a stolen session cannot
    just mint a new ID token. ``--clear`` removes the cut-off."""
    row = conn.execute(
        """UPDATE principal_identities
           SET tokens_valid_after = CASE WHEN %s THEN NULL ELSE clock_timestamp() END
           WHERE issuer = %s AND subject = %s AND revoked_at IS NULL RETURNING principal_id""",
        (clear, issuer, subject),
    ).fetchone()
    if row is None:
        raise OperatorError("no active binding for this account")
    audit.record(conn, "sessions.revoked", object_id=row["principal_id"], detail={"cleared": clear})
    return row["principal_id"]


def set_enabled(conn, principal_id: UUID, enabled: bool) -> None:
    row = conn.execute(
        "UPDATE principals SET enabled = %s WHERE id = %s RETURNING id", (enabled, principal_id)
    ).fetchone()
    if row is None:
        raise OperatorError("unknown principal")
    action = "principal.enabled" if enabled else "principal.disabled"
    audit.record(conn, action, object_id=principal_id)


def grant(
    conn,
    principal_id: UUID,
    permission: str,
    *,
    collection_id: str | None = None,
    investigation_id: UUID | None = None,
) -> None:
    if permission not in PERMISSIONS:
        raise OperatorError(f"unknown permission {permission}, expected one of {PERMISSIONS}")
    if (collection_id is None) == (investigation_id is None):
        raise OperatorError("name exactly one of a collection or an investigation")
    row = conn.execute(
        """INSERT INTO principal_permissions
               (id, principal_id, permission, investigation_id, collection_id)
           VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING id""",
        (uuid4(), principal_id, permission, investigation_id, collection_id),
    ).fetchone()
    if row is not None:
        audit.record(
            conn,
            "grant.added",
            investigation_id=investigation_id,
            object_id=principal_id,
            detail={"permission": permission, "collection_id": collection_id},
        )


def revoke_grant(
    conn,
    principal_id: UUID,
    permission: str,
    *,
    collection_id: str | None = None,
    investigation_id: UUID | None = None,
) -> None:
    # Audit row FIRST: its reference to the investigation waits for a write in progress there
    # before we hold the grant. Same order as the API (investigation, then grants); the other
    # way round, that write would wait for our grant and we for its investigation, a deadlock.
    # Nothing is left behind if the grant doesn't exist: both are in one transaction.
    audit.record(
        conn,
        "grant.removed",
        investigation_id=investigation_id,
        object_id=principal_id,
        detail={"permission": permission, "collection_id": collection_id},
    )
    row = conn.execute(
        """DELETE FROM principal_permissions WHERE principal_id = %s AND permission = %s
           AND investigation_id IS NOT DISTINCT FROM %s AND collection_id IS NOT DISTINCT FROM %s
           RETURNING id""",
        (principal_id, permission, investigation_id, collection_id),
    ).fetchone()
    if row is None:
        raise OperatorError("no such grant")


def publish_request_ref(conn, investigation_id: UUID, evidence_request_id: str) -> str:
    """The public reference of a request approved for publication. Publishing it again gives the
    same one; a withdrawn reference is never given out again."""
    if not REQUEST_ID.fullmatch(evidence_request_id):
        raise OperatorError("expected an evidence request ID (erq_ and 32 hex characters)")
    if (
        conn.execute("SELECT 1 FROM investigations WHERE id = %s", (investigation_id,)).fetchone()
        is None
    ):
        raise OperatorError("unknown investigation")
    existing = conn.execute(
        """SELECT ref, withdrawn_at FROM public_request_refs
           WHERE investigation_id = %s AND evidence_request_id = %s""",
        (investigation_id, evidence_request_id),
    ).fetchone()
    if existing is not None:
        if existing["withdrawn_at"] is not None:
            raise OperatorError("this request's reference was withdrawn; it is never reused")
        return existing["ref"]
    ref = new_ref()
    conn.execute(
        """INSERT INTO public_request_refs (ref, investigation_id, evidence_request_id)
           VALUES (%s, %s, %s)""",
        (ref, investigation_id, evidence_request_id),
    )
    audit.record(
        conn,
        "reference.published",
        investigation_id=investigation_id,
        detail={"ref": ref, "evidence_request_id": evidence_request_id},
    )
    return ref


def withdraw_request_ref(conn, ref: str) -> None:
    if not REF.fullmatch(ref):
        raise OperatorError("expected a public request reference (prq_ and 26 characters)")
    row = conn.execute(
        """UPDATE public_request_refs SET withdrawn_at = clock_timestamp()
           WHERE ref = %s AND withdrawn_at IS NULL RETURNING investigation_id""",
        (ref,),
    ).fetchone()
    if row is None:
        raise OperatorError("no published reference with this value")
    audit.record(
        conn, "reference.withdrawn", investigation_id=row["investigation_id"], detail={"ref": ref}
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Hosted enrollment (operator session only)")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("mark-hosted", help="mark a fresh hosted database, once")
    b = commands.add_parser("bind", help="enroll a provider account as a new principal")
    b.add_argument("--subject", required=True)
    b.add_argument("--label", help="alias shown to invitation managers, never an address")
    b.add_argument("--verified", action="store_true", help="identity checked by the operator")
    for name in ("unbind", "revoke-sessions"):
        command = commands.add_parser(name)
        command.add_argument("--subject", required=True)
        if name == "revoke-sessions":
            command.add_argument("--clear", action="store_true")
    for name in ("disable", "enable"):
        commands.add_parser(name).add_argument("--principal", type=UUID, required=True)
    for name in ("grant", "revoke-grant"):
        command = commands.add_parser(name)
        command.add_argument("--principal", type=UUID, required=True)
        command.add_argument("--permission", required=True, choices=PERMISSIONS)
        scope = command.add_mutually_exclusive_group(required=True)
        scope.add_argument("--collection")
        scope.add_argument("--investigation", type=UUID)
    publish = commands.add_parser(
        "publish-request-ref", help="the public reference of a request approved for publication"
    )
    publish.add_argument("--investigation", type=UUID, required=True)
    publish.add_argument("--request", required=True, help="erq_ ID from the reviewed request set")
    commands.add_parser("withdraw-request-ref").add_argument("--ref", required=True)
    args = parser.parse_args(argv)

    settings = get_settings()
    if not settings.hosted_api_enabled:
        print(
            "refused: run with the hosted configuration (HOSTED_API_ENABLED=true)", file=sys.stderr
        )
        return 2
    # HOSTED_ACCESS_MODE is what the API serves. The operator writes enrollment with its own
    # login whatever the API's mode, so the read-only login check is not for this process.
    settings = settings.model_copy(update={"hosted_access_mode": "read_write"})
    try:
        # Every command but mark-hosted needs a database already marked hosted.
        marking = args.command == "mark-hosted"
        with connection(settings, environment_check=not marking) as conn:
            conn.execute("SELECT set_config('lock_timeout', %s, false)", (LOCK_TIMEOUT,))
            if marking:
                mark_hosted(conn)
            elif args.command == "bind":
                principal_id = bind(
                    conn, _issuer(settings), args.subject, args.label, args.verified
                )
                print(principal_id)
            elif args.command == "unbind":
                print(unbind(conn, _issuer(settings), args.subject))
            elif args.command == "revoke-sessions":
                print(revoke_sessions(conn, _issuer(settings), args.subject, args.clear))
            elif args.command == "publish-request-ref":
                print(publish_request_ref(conn, args.investigation, args.request))
            elif args.command == "withdraw-request-ref":
                withdraw_request_ref(conn, args.ref)
            elif args.command in ("disable", "enable"):
                set_enabled(conn, args.principal, args.command == "enable")
            else:
                change = grant if args.command == "grant" else revoke_grant
                change(
                    conn,
                    args.principal,
                    args.permission,
                    collection_id=args.collection,
                    investigation_id=args.investigation,
                )
    except (OperatorError, DatabaseEnvironmentError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    except psycopg.errors.LockNotAvailable:
        print(
            f"refused: a request still holds this row after {LOCK_TIMEOUT}; nothing was changed, "
            "run the command again",
            file=sys.stderr,
        )
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
