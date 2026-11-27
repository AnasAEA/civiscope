"""Operator enrollment for hosted mode: python -m civiscope_api.hosted.operator <command>.

Runs in the operator session over IAP with the operator database role, never in the API or the
worker. Each change and its audit row commit together. Accounts are named by their provider
subject (the Firebase UID), never by an e-mail address.

The open citizen platform (citizen-platform.md) adds, run with HOSTED_PARTICIPATION=open:
``mark-open`` once on a fresh hosted database, ``add-issuer`` and ``retire-issuer`` for the
trusted Firebase projects, ``grant-admin`` and ``revoke-admin`` one permission at a time. In an
open database ``bind`` (the first administrators) also gives the account its handle.
"""

import argparse
import re
import sys
from uuid import UUID, uuid4

import psycopg

from civiscope_api.checkpoint_store import connection
from civiscope_api.hosted import audit
from civiscope_api.hosted.environment import (
    DatabaseEnvironmentError,
    hold_markers,
    lock_markers,
    marked_environment,
    marked_platform,
)
from civiscope_api.hosted.public_requests import REF, REQUEST_ID, new_ref
from civiscope_api.hosted.routes import ACTIONS
from civiscope_api.settings import get_settings

PERMISSIONS = tuple(ACTIONS)
# Same list as citizen/policy.py and the admin_grants CHECK. Not imported: policy.py pulls in
# the review store, which the operator tool has no use for.
ADMIN_PERMISSIONS = (
    "admin:accounts",
    "admin:moderation",
    "admin:investigations",
    "admin:audit",
    "admin:config",
)
PROJECT = r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$"
HANDLE_TRIES = 5
# Commands that only make sense on an open platform database.
OPEN_COMMANDS = ("mark-open", "add-issuer", "retire-issuer", "grant-admin", "revoke-admin")
MARKING_COMMANDS = ("mark-hosted", "mark-open")
# A change waits for the write in progress on the same row, and never longer than this: a stuck
# request must not hang the operator's unbind or disable.
LOCK_TIMEOUT = "5s"


class OperatorError(Exception):
    pass


def _issuer(settings) -> str:
    if settings.hosted_identity_project_id is None:
        raise OperatorError("HOSTED_IDENTITY_PROJECT_ID is required")
    return f"https://securetoken.google.com/{settings.hosted_identity_project_id}"


def project_issuer(project: str) -> str:
    """The issuer of a Firebase project's ID tokens. Named by project, never by URL, so a typo
    can't list something that is not a Firebase issuer."""
    if not re.fullmatch(PROJECT, project):
        raise OperatorError(f"not a Google Cloud project ID: {project!r}")
    return f"https://securetoken.google.com/{project}"


def check_database(conn, settings, command: str) -> None:
    """What every command needs from the database, before it changes anything.

    Like hosted/environment.py's check, except for the issuer: the operator is the one who
    lists and retires issuers, so it must still work while the API's own issuer is missing or
    retired. The markers are read under the transition lock (environment.py): exclusive for the
    two marking commands, shared for the others. mark-hosted checks the rest for itself."""
    if command in MARKING_COMMANDS:
        lock_markers(conn)
    else:
        hold_markers(conn)
    if command == "mark-hosted":
        return
    if marked_environment(conn) != "hosted":
        raise DatabaseEnvironmentError("hosted mode needs a database marked hosted")
    platform = marked_platform(conn)
    if settings.hosted_participation == "open":
        if command != "mark-open" and platform != "open":
            raise DatabaseEnvironmentError("open participation needs a database marked open")
    else:
        if command in OPEN_COMMANDS:
            raise OperatorError(f"{command} runs with HOSTED_PARTICIPATION=open only")
        if platform == "open":
            raise DatabaseEnvironmentError(
                "this database is marked open; an invited API and its tools refuse it"
            )


def mark_hosted(conn) -> None:
    """Mark a freshly migrated database as hosted, once. A database that ever ran the local demo
    keeps its development credentials, so it is refused. Under the exclusive transition lock, so
    a local tool's write in progress is either seen here or refused after."""
    lock_markers(conn)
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
    account stays retired and the same account cannot be bound again. In an open database the
    account also gets its handle, like a registered citizen (handles.py needs one for
    everybody), and the issuer must be listed and current (the 0011 trigger checks it)."""
    # Shared transition lock before reading the marker that decides the handle: a mark-open in
    # progress finishes first, or waits for this bind and then refuses the database as used.
    hold_markers(conn)
    open_database = marked_platform(conn) == "open"
    principal_id = uuid4()
    conn.execute(
        """INSERT INTO principals (id, kind, credential_digest, enabled, identity_verified)
           VALUES (%s, 'human', NULL, true, %s)""",
        (principal_id, verified),
    )
    try:
        row = conn.execute(
            """INSERT INTO principal_identities (issuer, subject, principal_id, label)
               VALUES (%s, %s, %s, %s) ON CONFLICT (issuer, subject) DO NOTHING
               RETURNING subject""",
            (issuer, subject, principal_id, label),
        ).fetchone()
    except psycopg.errors.RaiseException as error:
        raise OperatorError(error.diag.message_primary) from None
    if row is None:
        raise OperatorError("this account already has a binding (unbound accounts stay retired)")
    if open_database:
        give_handle(conn, principal_id)
    audit.record(conn, "identity.bound", object_id=principal_id, detail={"verified": verified})
    return principal_id


def give_handle(conn, principal_id: UUID) -> str:
    """Drawn the way register_citizen draws it: citizen- and 8 random characters, a few tries
    on a collision. Each try in its own savepoint, so a collision doesn't end the transaction."""
    for _ in range(HANDLE_TRIES):
        try:
            with conn.transaction():
                return conn.execute(
                    """INSERT INTO principal_handles (principal_id, handle)
                       VALUES (%s, 'citizen-' || substr(replace(gen_random_uuid()::text, '-', ''),
                                                        1, 8))
                       RETURNING handle""",
                    (principal_id,),
                ).fetchone()["handle"]
        except psycopg.errors.UniqueViolation as error:
            if error.diag.constraint_name != "principal_handles_handle_key":
                raise
    raise OperatorError(f"no free handle after {HANDLE_TRIES} tries; run the command again")


def mark_open(conn) -> None:
    """Mark a hosted database as the open citizen platform, once, while it is still empty. An
    invited rehearsal never becomes open: the two modes never share a database. Under the
    exclusive transition lock: an invited bind in progress is seen as a used database, and a bind
    that waited for this sees the open marker (environment.py)."""
    lock_markers(conn)
    if marked_platform(conn) is not None:
        raise OperatorError("this database is already marked open")
    used = conn.execute(
        """SELECT EXISTS (SELECT 1 FROM principals)
               OR EXISTS (SELECT 1 FROM investigations) AS found"""
    ).fetchone()["found"]
    if used:
        raise OperatorError("mark-open needs a fresh database (no principal, no investigation)")
    conn.execute("INSERT INTO platform_mode (mode) VALUES ('open')")
    audit.record(conn, "platform.marked", detail={"mode": "open"})


def add_issuer(conn, project: str, label: str) -> str:
    issuer = project_issuer(project)
    if not 1 <= len(label) <= 80 or label != label.strip():
        raise OperatorError("the label is 1 to 80 characters, without spaces around it")
    row = conn.execute(
        """INSERT INTO identity_issuers (issuer, label) VALUES (%s, %s)
           ON CONFLICT (issuer) DO NOTHING RETURNING issuer""",
        (issuer, label),
    ).fetchone()
    if row is None:
        raise OperatorError("this issuer is already listed (a retired issuer stays retired)")
    audit.record(conn, "issuer.added", detail={"issuer": issuer})
    return issuer


def retire_issuer(conn, project: str) -> str:
    """Its sign-ins stop at once (401), and so do its administrators' grants. Final."""
    issuer = project_issuer(project)
    row = conn.execute(
        """UPDATE identity_issuers SET retired_at = clock_timestamp()
           WHERE issuer = %s AND retired_at IS NULL RETURNING issuer""",
        (issuer,),
    ).fetchone()
    if row is None:
        raise OperatorError("no listed, current issuer for this project")
    audit.record(conn, "issuer.retired", detail={"issuer": issuer})
    return issuer


def grant_admin(conn, principal_id: UUID, permission: str) -> None:
    """One admin permission. Already held: nothing changes. The 0011 trigger refuses a person
    who is not enabled, verified and open, whatever the operator typed."""
    if permission not in ADMIN_PERMISSIONS:
        raise OperatorError(f"unknown admin permission {permission}, expected {ADMIN_PERMISSIONS}")
    # The grant trigger runs before the foreign key would, so say it plainly first.
    if conn.execute("SELECT 1 FROM principals WHERE id = %s", (principal_id,)).fetchone() is None:
        raise OperatorError("unknown principal")
    try:
        row = conn.execute(
            """INSERT INTO admin_grants (principal_id, permission) VALUES (%s, %s)
               ON CONFLICT (principal_id, permission) WHERE revoked_at IS NULL DO NOTHING
               RETURNING id""",
            (principal_id, permission),
        ).fetchone()
    except psycopg.errors.RaiseException as error:
        raise OperatorError(error.diag.message_primary) from None
    if row is not None:
        audit.record(
            conn, "admin.granted", object_id=principal_id, detail={"permission": permission}
        )


def revoke_admin(conn, principal_id: UUID, permission: str) -> None:
    """Final for that grant row. Granting the permission again later makes a new row."""
    if permission not in ADMIN_PERMISSIONS:
        raise OperatorError(f"unknown admin permission {permission}, expected {ADMIN_PERMISSIONS}")
    row = conn.execute(
        """UPDATE admin_grants SET revoked_at = clock_timestamp()
           WHERE principal_id = %s AND permission = %s AND revoked_at IS NULL RETURNING id""",
        (principal_id, permission),
    ).fetchone()
    if row is None:
        raise OperatorError("no such admin grant")
    audit.record(conn, "admin.revoked", object_id=principal_id, detail={"permission": permission})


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
    commands.add_parser("mark-open", help="mark a fresh hosted database as the open platform")
    added = commands.add_parser("add-issuer", help="trust one more Firebase project's sign-ins")
    added.add_argument("--project", required=True, help="Firebase (Google Cloud) project ID")
    added.add_argument("--label", required=True)
    retired = commands.add_parser("retire-issuer", help="stop trusting a Firebase project, once")
    retired.add_argument("--project", required=True)
    for name in ("grant-admin", "revoke-admin"):
        command = commands.add_parser(name)
        command.add_argument("--principal", type=UUID, required=True)
        command.add_argument("--permission", required=True, choices=ADMIN_PERMISSIONS)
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
        with connection(settings, environment_check=False) as conn:
            # Before the check: it waits for the transition lock too.
            conn.execute("SELECT set_config('lock_timeout', %s, false)", (LOCK_TIMEOUT,))
            check_database(conn, settings, args.command)
            if args.command == "mark-hosted":
                mark_hosted(conn)
            elif args.command == "mark-open":
                mark_open(conn)
            elif args.command == "add-issuer":
                print(add_issuer(conn, args.project, args.label))
            elif args.command == "retire-issuer":
                print(retire_issuer(conn, args.project))
            elif args.command == "grant-admin":
                grant_admin(conn, args.principal, args.permission)
            elif args.command == "revoke-admin":
                revoke_admin(conn, args.principal, args.permission)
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
            f"refused: a request still holds what this command needs after {LOCK_TIMEOUT}; "
            "nothing was changed, run the command again",
            file=sys.stderr,
        )
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
